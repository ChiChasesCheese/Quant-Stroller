"""Market-structure layer — turn a *desired* weight panel into an *achievable* one.

Equity markets impose structural constraints a naive backtest ignores: China A-shares
can't be shorted by retail, have ±10% daily price limits (you can't buy at limit-up or
sell at limit-down), and settle T+1 (shares bought today can't be sold until the next day).
This layer applies those rules **causally** so a cross-sectional factor is tested as a real
account would trade it, not as an idealized one.

It is built to drop into the gated research pipeline as a ``construct=`` hook
(`run_experiment(construct=MarketStructure.from_market("cn.stock").as_construct())`), so the
rules compose with the signal and are checked for lookahead by the truncation-invariance
gate — no engine changes. Rules are read from ``config/markets/<market>.yaml`` (`trading:`),
so US (`allow_short: true`, no limit) is a no-op and behavior there is unchanged.

Derivative markets add a second axis (:class:`InstrumentKind`): an option is not a linear
claim on the underlying, so its short side needs no borrow but does lock margin, and its
columns have a finite tradeable life. Those rules live on this same seam rather than in a
parallel options stack.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

import numpy as np
import pandas as pd

from quant.config import market_config

ConstructFn = Callable[[pd.DataFrame, dict[str, pd.DataFrame]], pd.DataFrame]


def compose_constructs(*fns: ConstructFn | None) -> ConstructFn:
    """Chain construct hooks left-to-right — each one shapes the previous one's output.

    The algebra that lets ``construct=`` stop being a single *slot* two parties have to fight
    over. Before this existed, ``run_experiment`` auto-applied a named market's
    :meth:`MarketStructure.enforce` **only when the caller passed no construct**, so handing it
    any portfolio-shaping hook — even an identity — silently switched off A-share no-short and
    price-limit enforcement, and nothing in the ledger row said so (qs-e1nu.2). With a
    composition operator the harness never has to choose: it appends the market's own hook after
    whatever the caller brought.

    ``None`` entries are skipped (so an optional hook needs no call-site branch) and no argument
    at all yields the identity, which keeps ``compose_constructs()`` a valid "nothing to do"
    answer rather than something callers must guard against.
    """
    steps = tuple(fn for fn in fns if fn is not None)

    def _composed(weights: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        out = weights
        for fn in steps:
            out = fn(out, bundle)
        return out

    return _composed


class TradeMode(StrEnum):
    """The directionality a signal trades — the configurable knob (freqtrade's ``can_short``).

    A strategy declares its intent; a market declares what it supports (``allow_short``). The
    experiment layer checks the two *up front* (see ``trade_mode_gate``) instead of silently
    dropping shorts and leaving you to discover the un-tradeable headline after the fact."""

    LONG_ONLY = "long_only"
    LONG_SHORT = "long_short"
    SHORT_ONLY = "short_only"


class InstrumentKind(StrEnum):
    """*What* a market trades — orthogonal to :class:`TradeMode` (which *direction*).

    ``LINEAR`` (spot, perp, equity, FX) is the implicit default everywhere today: one unit of
    the traded thing is one unit of the underlying, and a short needs someone to lend you that
    unit. ``OPTION`` is structurally different in three ways that a spot backtest gets wrong:

    1. **A short needs no borrow.** Writing an option creates the contract; there is no locate
       and no borrow fee. So a short-premium book is achievable here even though the same
       ``short_only`` weights are un-tradeable in ``cn.stock``.
    2. **Size is per contract.** ``contract_size`` units of the underlying per contract
       (Deribit BTC/ETH options: 1), so notional is contracts x size x underlying, not shares.
    3. **The short side is margined.** A written option locks initial margin
       (``short_margin_pct`` of the underlying's notional) — the constraint that actually caps
       a seller book's size, and the one the naked-carry diagnostic ignored."""

    LINEAR = "linear"
    OPTION = "option"


def weights_mode(weights: pd.DataFrame, *, tol: float = 1e-9) -> TradeMode:
    """Classify the directionality a (date x asset) weight panel actually uses."""
    arr = weights.to_numpy()
    has_long = bool((arr > tol).any())
    has_short = bool((arr < -tol).any())
    if has_long and has_short:
        return TradeMode.LONG_SHORT
    if has_short:
        return TradeMode.SHORT_ONLY
    return TradeMode.LONG_ONLY


def short_gross_fraction(weights: pd.DataFrame, *, tol: float = 1e-9) -> float:
    """Fraction of gross exposure that is short — how much of the book a no-short market drops."""
    gross = float(weights.abs().to_numpy().sum())
    if gross <= tol:
        return 0.0
    short = float(weights.clip(upper=0.0).abs().to_numpy().sum())
    return short / gross


@dataclass(frozen=True)
class MarketStructure:
    """Per-market trading constraints. Defaults are permissive (a no-op, like US equities)."""

    allow_short: bool = True
    price_limit_pct: float | None = None
    same_day_resell: bool = True
    instrument_kind: InstrumentKind = InstrumentKind.LINEAR
    contract_size: float = 1.0
    short_margin_pct: float | None = None

    @classmethod
    def from_market(cls, market_full: str) -> MarketStructure:
        """Read the ``trading:`` block of ``config/markets/<market>.yaml`` (e.g. ``cn.stock``)."""
        trading = market_config(market_full).get("trading", {})
        margin = trading.get("short_margin_pct")
        return cls(
            allow_short=bool(trading.get("allow_short", True)),
            price_limit_pct=trading.get("price_limit_pct"),
            same_day_resell=bool(trading.get("same_day_resell", True)),
            instrument_kind=InstrumentKind(trading.get("instrument_kind", "linear")),
            contract_size=float(trading.get("contract_size", 1.0)),
            short_margin_pct=None if margin is None else float(margin),
        )

    @property
    def is_option(self) -> bool:
        """Whether this market trades options (per-contract, borrow-free shorts, margined)."""
        return self.instrument_kind is InstrumentKind.OPTION

    @property
    def short_requires_borrow(self) -> bool:
        """Whether going short here means borrowing the underlying from somebody.

        True for a shortable *linear* market (equities/FX/perps need a locate or a lender);
        False for options, where a short is a contract you *write*. This is why an option
        market answers ``supports(SHORT_ONLY)`` with a plain yes — selling premium is the
        base case, not an exotic permission."""
        return self.allow_short and not self.is_option

    @property
    def max_mode(self) -> TradeMode:
        """The most permissive directionality this market allows."""
        return TradeMode.LONG_SHORT if self.allow_short else TradeMode.LONG_ONLY

    def supports(self, mode: TradeMode) -> bool:
        """Whether a signal trading ``mode`` is achievable here (shorting needs ``allow_short``)."""
        if mode in (TradeMode.LONG_SHORT, TradeMode.SHORT_ONLY):
            return self.allow_short
        return True

    def short_margin(self, weights: pd.DataFrame) -> pd.Series:
        """Initial margin locked by the short leg of ``weights``, per date, as a fraction of NAV.

        ``short_margin_pct`` x the short gross of the book: on an option market a written
        contract is not "free negative exposure", it ties up collateral, and that is what caps
        how much premium a small account can actually sell. Raises when the market declares no
        margin schedule — a silent 0.0 would read as "margin is free", which is never true;
        markets that need one must put ``short_margin_pct`` in their yaml."""
        if self.short_margin_pct is None:
            raise ValueError(
                "market declares no trading.short_margin_pct — cannot compute short margin"
            )
        short_gross = weights.clip(upper=0.0).abs().sum(axis=1)
        return short_gross * self.short_margin_pct

    def enforce(self, weights: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
        """Constrain a (date x asset) weight panel to what this market actually allows.

        No-short clips longs-only; the price limit carries the prior tradeable weight on any
        day a name moved by ≥ the limit (limit-up/down → no fill). Causal: the limit test
        uses today's close vs yesterday's, both known at the close you trade on. (T+1 is a
        no-op at daily granularity — see :func:`enforce_t_plus_1_intraday` for intraday.)"""
        w = weights
        if not self.allow_short:
            w = w.clip(lower=0.0)
        if self.price_limit_pct is not None:
            limit_day = close.pct_change(fill_method=None).abs() >= self.price_limit_pct
            limit_day = limit_day.reindex_like(w).fillna(False)
            w = w.mask(limit_day).ffill().fillna(0.0)
        return w

    def as_construct(self, *, hedge_cols: Sequence[str] = ()) -> ConstructFn:
        """Adapter for ``run_experiment(construct=...)`` — applies :meth:`enforce`.

        ``hedge_cols`` names legs *declared* to trade somewhere the single-name rules don't
        reach (an index-futures short hedging an A-share basket): those columns pass through
        untouched, every other column is enforced. Empty — the default — enforces the whole
        panel and is byte-for-byte the original one-line adapter.

        Both paths treat a weight column MISSING from ``close`` the same way — no price-limit
        test is possible for it, so only the no-short rule applies. That takes a ``reindex``
        rather than a plain ``[free]`` lookup: the latter raises ``KeyError`` where the
        whole-panel path (which reindexes inside :meth:`enforce`) quietly carries on, and a
        seam whose behavior depends on whether you declared a hedge is a seam that will be
        debugged twice."""
        hedges = tuple(hedge_cols)

        def _construct(weights: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
            if not hedges:
                return self.enforce(weights, bundle["close"])
            w = weights.copy()
            free = [c for c in w.columns if c not in hedges]
            w[free] = self.enforce(w[free], bundle["close"].reindex(columns=free))
            return w

        return _construct


def no_trade_band(band: float, *, tol: float = 1e-12) -> ConstructFn:
    """``construct=`` hook: a relative no-trade band around each rebalance target (qs-2ytu.9).

    A wide equal-weight book that "trades back to target" on every rebalance sends one small
    drift-correction order per held name — on a 500-name A-share book at <$0.5M most of them are
    a few hundred CNY, under the 5-CNY per-order commission floor (podI2 measured 99.6% of fills
    below it). The band suppresses exactly those orders: on a rebalance row (any weight differs
    from the previous row), a name that is held on both sides (same sign) and whose drifted
    holding is within ``band x |target|`` of its target **keeps its drifted holding** — no order.
    Entries, exits and out-of-band names go to target; if the kept names push gross long above
    ``max(1, sum of targets)`` the traded names absorb the overshoot (a band never levers the
    book). Rows between rebalances carry the last emitted row, like the input panel does.

    The drifted holding is the previous emitted row grown by each name's close-to-close return
    and renormalised by the book's NAV (cash earns 0) — only closes up to row ``t`` are read, so
    the hook is causal and composes ahead of the market's own enforcement through
    :func:`compose_constructs` / ``run_experiment(construct=[...])``. ``band=0`` is the identity.

    Engine caveat (measured, not hidden): VectorEngine holds constant weights by construction,
    so it sees a kept name's re-marked weight as a trade and cannot see the drift trades the band
    removes. ``BookNautilusEngine`` does not realise the saving either (podS, REJECT): it re-sizes
    every name from its weight against the account's real lot-rounded holding, which differs from
    this frictionless drift by about a board lot, so kept names still get one-lot orders (cheap500
    at CNY 3.6M: 88% of fills on kept names, min-fee drag 104 -> 91 bps/yr at ``band=0.25``).
    Suppressing those orders needs a share-space rule at order sizing, not a weight-space hook."""
    if band < 0.0:
        raise ValueError(f"band must be >= 0, got {band}")

    def _construct(weights: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        if band == 0.0 or weights.empty:
            return weights
        close = bundle["close"].reindex(index=weights.index, columns=weights.columns)
        rets = np.nan_to_num(close.pct_change(fill_method=None).to_numpy(dtype=float))
        tgt = weights.fillna(0.0).to_numpy(dtype=float)
        out = np.zeros_like(tgt)
        held = np.zeros(tgt.shape[1])
        for i in range(len(tgt)):
            if i > 0:
                nav = 1.0 + float(held @ rets[i])
                held = held * (1.0 + rets[i]) / nav if nav > 0.0 else held
                if not (np.abs(tgt[i] - tgt[i - 1]) > tol).any():
                    out[i] = out[i - 1]
                    continue
            row = tgt[i]
            keep = (row * held > 0.0) & (np.abs(row - held) <= band * np.abs(row))
            new = np.where(keep, held, row)
            cap = max(1.0, float(row.clip(min=0.0).sum()))
            over = float(new.clip(min=0.0).sum()) - cap
            traded_long = (~keep) & (new > 0.0)
            room = float(new[traded_long].sum())
            if over > tol and room > 0.0:
                new[traded_long] *= max(0.0, (room - over) / room)
            out[i] = new
            held = new.copy()
        return pd.DataFrame(out, index=weights.index, columns=weights.columns)

    return _construct


def enforce_contract_life(
    weights: pd.DataFrame,
    expiry: Mapping[str, date | pd.Timestamp],
    *,
    listed: Mapping[str, date | pd.Timestamp] | None = None,
) -> pd.DataFrame:
    """Zero any weight on a dated contract outside its tradeable life (options, futures).

    Two ways a naive option panel cheats and neither is caught by the usual gates: holding a
    contract *after* it expired (the column simply stops moving, so the backtest carries a
    free position), and holding one *before* it listed (a PIT violation — that strike did not
    exist yet, so the signal that picked it saw the future). Columns are matched by name (the
    option code, ``BTC-28MAR25-100000-C``); a column absent from ``expiry`` is left untouched.

    Dates compare at day granularity in UTC. The expiry date itself is tradeable — Deribit
    settles at 08:00 UTC *on* that date, so a daily bar stamped that day is the last real one."""
    days = pd.DatetimeIndex(weights.index)
    if days.tz is not None:
        days = days.tz_convert("UTC").tz_localize(None)
    days = days.normalize()
    out = weights.copy()
    for col in out.columns:
        alive = pd.Series(True, index=out.index)
        if col in expiry:
            alive &= pd.Series(days <= pd.Timestamp(expiry[col]).normalize(), index=out.index)
        if listed is not None and col in listed:
            alive &= pd.Series(days >= pd.Timestamp(listed[col]).normalize(), index=out.index)
        out[col] = out[col].where(alive, 0.0)
    return out


def enforce_t_plus_1_intraday(weights: pd.DataFrame, index: pd.DatetimeIndex) -> pd.DataFrame:
    """T+1 for intraday panels: within a trading day a position may only ratchet up.

    Conservative model — shares bought today can't be resold today, so within each calendar
    day the weight is the running max of the desired weight. This also forbids selling
    *prior* holdings intraday (a faithful buy/sell-decomposed model is a follow-up), but it
    never permits an illegal same-day resell. A no-op at daily granularity (one bar per day)."""
    day = pd.DatetimeIndex(index).normalize()
    return weights.groupby(day).cummax()
