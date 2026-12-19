"""BookNautilusEngine — whole-book (multi-instrument) event-driven execution gate.

The complete resolution of the portfolio-level e2e backlog ticket: the entire weight panel
crosses NautilusTrader's matching engine in ONE run — every name registered
as an instrument, one replay strategy rebalancing to the panel's targets, one
shared cash account. (It replaced — and retired — the earlier sampled per-leg
proxy `quant.experiment.sampled_e2e`, removed 2026-07-10: replaying legs standalone
at a fixed $1M non-compounding notional booked a *convention* difference as an
execution gap — a +27.7%/yr momentum book was flagged -711bps when the true
whole-book number is -32bps. See docs/changelog.md.) What the whole-book run measures:

- **capital granularity**: targets are sized off the book's real NAV (a propshop
  $0.5M, not $1M-per-leg), so integer-share / board-lot truncation shows up at its
  true magnitude — the small-capital constraint CLAUDE.md says must never be waived;
- **cash coupling**: all names draw on one account, so the book compounds (and
  starves) as a real account would, instead of each leg living in its own $1M vacuum;
- **one equity curve**: the book's realized NAV from real fills, directly comparable
  to the vectorized book (``quant.experiment.book_e2e``).

Config is single-sourced, never hardcoded here: board lot / tick / fee come from
``instrument_spec(market)`` (config/markets/<market>.yaml), the per-order commission floor
from ``market_min_fee(market)`` (``fees.min_fee``, charged per order via
:func:`fill_commission`, qs-qhxw), structural constraints
(no-short, ±price-limit, T+1) from ``MarketStructure.from_market(market)`` — the
same tested layer the research gate uses — and annualization from the market's real
trading calendar (``daily_periods_per_year``).

The pure helpers (rebalance schedule, lot sizing, fills -> book equity) live at
module level so they are testable without the [nautilus] extra.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

import numpy as np
import pandas as pd

from quant.backtest.metrics import BacktestResult, compute_metrics
from quant.config import market_config
from quant.core.clock import daily_periods_per_year
from quant.core.cost_model import market_min_fee
from quant.core.instruments import instrument_spec, quote_currency
from quant.core.market_structure import (
    ConstructFn,
    MarketStructure,
    enforce_t_plus_1_intraday,
)
from quant.core.symbols import Symbol
from quant.core.types import Account, Order
from quant.core.types import OrderSide as CoreOrderSide
from quant.core.types import OrderType as CoreOrderType
from quant.core.types import Position as CorePosition
from quant.portfolio.sizing import (
    OrderRule,
    target_shares,
)

# Nautilus RiskEngine order-submit throttle for the book replay (qs-m7rp). The library
# default ``100/00:00:01`` is a live-venue message-rate guard, but a whole book submits ALL
# of a rebalance's orders on one bar timestamp, so a >100-name book had every order past
# the 100th denied ("Exceeded MAX_ORDER_SUBMIT_RATE"). A backtest has no venue message
# budget to protect: lift only the rate cap, high enough that any book trades in full on
# one bar. Pre-trade checks (``bypass``) stay on.
BOOK_ORDER_SUBMIT_RATE = "1000000/00:00:01"


class _RiskVerdict(Protocol):
    """Structural twin of :class:`~quant.execution.risk.RiskCheck` -- a Protocol, not an
    import (see :class:`RiskGate`'s docstring for why)."""

    ok: bool
    reason: str


class RiskGate(Protocol):
    """Structural twin of :class:`~quant.execution.risk.RiskManager`'s ``check`` method,
    accepted here as a Protocol rather than imported concretely.

    ``quant.backtest`` cannot import ``quant.execution`` (:class:`RiskManager` lives there):
    ``quant.execution.policy`` already imports ``quant.backtest.execution`` (research-cost
    seam), so the reverse edge would close a cycle the ``quant-acyclic-siblings``
    import-linter contract (``.importlinter``) forbids between top-level ``quant.*``
    siblings. A Protocol lets :class:`BookNautilusEngine` call an object shaped like
    :class:`~quant.execution.risk.RiskManager` -- i.e. a real ``RiskManager`` instance,
    unchanged -- without either package naming the other (qs-snpp). See ``CONTEXT.md``'s
    "Protocol cycle-breaking" entry for the general pattern (one of four instances listed there)."""

    def check(
        self, order: Order, account: Account, mark_price: float, now: Any = None
    ) -> _RiskVerdict: ...


def rebalance_dates(weights: pd.DataFrame, *, tol: float = 1e-9) -> pd.Series:
    """Boolean mask of the panel rows that are actual trade instructions.

    A row rebalances when any target weight moved by more than ``tol`` vs the prior
    row (the first non-zero row is the initial deployment). Constant stretches — a
    monthly panel forward-filled to daily — produce no churn, and sub-``tol`` float
    jitter from upstream math is not a trade."""
    prev = weights.shift(1, fill_value=0.0)
    changed = (weights - prev).abs().gt(tol).any(axis=1)
    return changed


#: A book's market: one ``market_full`` for every column (the common single-market book), or a
#: per-column mapping ``code -> market_full`` for a mixed book (qs-k2rm: CFFEX IC contracts +
#: a cn.stock ETF residual). Every per-market rule -- board lot, fee, no-short, T+1, price
#: limit, the instrument symbol -- is then resolved per column from that column's own yaml.
BookMarket = str | Mapping[str, str]


def markets_by_code(market: BookMarket, codes: Iterable[object]) -> dict[str, str]:
    """Resolve each column's ``market_full``. A ``str`` applies to every column; a mapping
    must name every column (a silent default would size the unnamed leg on the wrong rules,
    which is the very defect a mapping exists to remove)."""
    keys = [str(c) for c in codes]
    if isinstance(market, str):
        return dict.fromkeys(keys, market)
    named = {str(k): str(v) for k, v in market.items()}
    missing = [c for c in keys if c not in named]
    if missing:
        raise ValueError(f"book market mapping has no market for columns {missing}")
    return {c: named[c] for c in keys}


#: The currency a book's bars are quoted in, when the market yaml cannot say (qs-2ytu.26). Same
#: shape as :data:`BookMarket`: one ISO code for every column, or ``code -> currency`` for some
#: (an unnamed column falls back to its market's :func:`~quant.core.instruments.quote_currency`).
#: A DM4 pod feeding a TO listing under ``us.stock`` declares ``{"CA_EQ": "CAD"}`` here.
BookCurrency = str | Mapping[str, str]


def book_account_currency(
    markets: Mapping[str, str],
    *,
    currency: BookCurrency | None = None,
    account_currency: str | None = None,
    fx_translated: bool = False,
) -> str:
    """Resolve the book ledger's currency and refuse bars quoted in any other (qs-2ytu.26).

    The whole-book engine keeps ONE cash ledger and the vector book sums one return panel, so
    every column's prices must be in the account's currency or the FX P&L of a foreign leg
    silently drops out of the verdict (a CNY close added to USD cash as dollars). Each column's
    currency is ``currency`` (when it names that column) else its market's
    :func:`~quant.core.instruments.quote_currency`. ``account_currency=None`` takes the one
    currency the columns share; a book spanning two currencies has no such default and is
    refused, as :func:`book_periods_per_year` refuses two calendars.

    A column quoted in a currency other than the account's is refused unless the caller
    passes ``fx_translated=True``: the explicit statement that those bars were already
    converted into the account currency at each bar's FX rate (podAD ``to_usd_bars``).
    Returns the account currency."""
    named = (
        dict.fromkeys(markets, currency)
        if isinstance(currency, str)
        else {str(k): str(v) for k, v in (currency or {}).items()}
    )
    ccy = {c: named.get(c) or quote_currency(m, c) for c, m in markets.items()}
    unknown = sorted(c for c, v in ccy.items() if v is None)
    if unknown:
        raise ValueError(
            f"book currency unknown for columns {unknown}: their market quotes per instrument "
            "-- declare it with currency= (qs-2ytu.26)"
        )
    known = {c: str(v).upper() for c, v in ccy.items()}
    if account_currency is None:
        found = sorted(set(known.values()))
        if len(found) > 1:
            raise ValueError(
                f"book spans currencies {found} on one cash ledger: pass account_currency= and "
                "FX-translate the other legs (fx_translated=True) -- qs-2ytu.26"
            )
        return found[0] if found else ""
    account = account_currency.upper()
    foreign = {c: v for c, v in known.items() if v != account}
    if foreign and not fx_translated:
        raise ValueError(
            f"book ledger is {account} but columns are quoted in another currency {foreign}: "
            "translate their bars into the account currency and pass fx_translated=True "
            "(qs-2ytu.26)"
        )
    return account


def book_periods_per_year(markets: Iterable[str]) -> int:
    """Annualization off the markets' shared trading calendar. A mixed book whose markets
    trade different calendars has no single bar clock -- refuse rather than pick one (the
    caller can pass ``periods_per_year`` explicitly)."""
    try:
        cals = {str(market_config(m).get("calendar", "")) for m in set(markets)}
    except Exception:
        return 252
    if len(cals) > 1:
        raise ValueError(
            f"mixed book spans calendars {sorted(cals)}: pass periods_per_year explicitly"
        )
    try:
        return daily_periods_per_year(next(iter(cals), ""))
    except Exception:
        return 252


def enforce_by_market(
    weights: pd.DataFrame, close: pd.DataFrame, markets: Mapping[str, str]
) -> pd.DataFrame:
    """``MarketStructure.enforce`` applied to each market's columns under that market's own
    rules (column order preserved). A single-market book is exactly one ``enforce`` call."""
    groups: dict[str, list[Any]] = {}
    for c in weights.columns:
        groups.setdefault(markets[str(c)], []).append(c)
    if len(groups) == 1:
        (mkt,) = groups
        return MarketStructure.from_market(mkt).enforce(weights, close)
    out = weights.copy()
    for mkt, cols in groups.items():
        out[cols] = MarketStructure.from_market(mkt).enforce(
            weights[cols], close.reindex(columns=cols)
        )
    return out


def fill_commission(
    prior_notional: float, notional: float, *, rate_bps: float, min_fee: float = 0.0
) -> float:
    """Commission booked on ONE fill of an order, under the broker's per-order floor (qs-qhxw).

    An order's total commission is ``max(min_fee, rate_bps x order notional)`` -- the floor
    (``fees.min_fee`` in the market yaml: A-shares 5 CNY/order, IB $1/order) is per *order*, not per fill.
    A matching engine may split one order into several fills (Nautilus does when the bar's
    volume is thin), so each fill is charged the *increment* of that total: ``prior_notional``
    is what earlier fills of the same order already traded. A single-fill order therefore pays
    exactly ``max(min_fee, rate x notional)``; ``min_fee=0`` is the plain proportional fee.
    The one rule both :class:`BookNautilusEngine`'s in-run cash and
    :func:`reconstruct_book_equity` apply, so the two can never disagree on what a fill cost."""
    rate = rate_bps / 1e4
    before = max(min_fee, prior_notional * rate) if prior_notional > 0.0 else 0.0
    return max(min_fee, (prior_notional + notional) * rate) - before


def reconstruct_book_equity(
    close: pd.DataFrame,
    fills: pd.DataFrame,
    *,
    starting_balance: float,
    commission_bps: float | Mapping[str, float] = 0.0,
    min_fee: float | Mapping[str, float] = 0.0,
) -> pd.Series:
    """Per-bar mark-to-market book NAV from real fills + a (date x code) close panel.

    ``fills`` columns: ``ts`` / ``code`` / ``qty`` (signed: BUY > 0, SELL < 0) / ``px``,
    plus an optional ``order`` id grouping the fills of one order. Each fill is booked on the
    first close at-or-after its timestamp (event-engine fills can land between daily closes);
    cash pays :func:`fill_commission` -- ``commission_bps`` of notional, floored per order at
    ``min_fee`` (quote currency) -- each one rate, or a per-code mapping for a mixed-market
    book (qs-k2rm). Without an ``order`` column every fill is its own order. The multi-asset
    generalization of ``NautilusEngine._reconstruct_equity``."""

    def rate(code: str) -> float:
        if isinstance(commission_bps, Mapping):
            return float(commission_bps[code])
        return float(commission_bps)

    def floor(code: str) -> float:
        if isinstance(min_fee, Mapping):
            return float(min_fee.get(code, 0.0))
        return float(min_fee)

    idx = close.index
    cash = starting_balance
    pos: dict[str, float] = dict.fromkeys(close.columns.astype(str), 0.0)
    events: dict[int, list[tuple[str, float, float, object]]] = {}
    if len(fills):
        locs = idx.searchsorted(pd.to_datetime(fills["ts"]).to_numpy())
        orders = fills["order"] if "order" in fills.columns else pd.Series(range(len(fills)))
        for loc, code, qty, px, oid in zip(
            locs, fills["code"], fills["qty"], fills["px"], orders, strict=True
        ):
            if loc >= len(idx):  # fill after the last close: cannot be marked, drop
                continue
            events.setdefault(int(loc), []).append((str(code), float(qty), float(px), oid))

    traded: dict[object, float] = {}  # order id -> notional its earlier fills already traded
    last_px = dict.fromkeys(close.columns.astype(str), float("nan"))
    out = []
    for i in range(len(idx)):
        for code, qty, px, oid in events.get(i, []):
            notional = abs(qty) * px
            fee = fill_commission(
                traded.get(oid, 0.0), notional, rate_bps=rate(code), min_fee=floor(code)
            )
            traded[oid] = traded.get(oid, 0.0) + notional
            cash -= qty * px + fee
            pos[code] = pos.get(code, 0.0) + qty
        row = close.iloc[i]
        mtm = 0.0
        for code, q in pos.items():
            if q == 0.0:
                continue
            px_t = row.get(code)
            if px_t is not None and px_t == px_t:  # not NaN
                last_px[code] = float(px_t)
            mtm += q * last_px[code]
        out.append(cash + mtm)
    return pd.Series(out, index=idx, name="equity")


@dataclass
class ShareLedger:
    """:func:`share_ledger` output: the close-fill account's orders, NAV and share holdings."""

    fills: pd.DataFrame  # ts / code / qty (signed) / px / order -- one fill per order
    equity: pd.Series
    holdings: pd.DataFrame  # post-trade shares per (row, code)


def share_ledger(
    weights: pd.DataFrame,
    close: pd.DataFrame,
    *,
    starting_balance: float,
    lot: float | Mapping[str, float],
    commission_bps: float | Mapping[str, float] = 0.0,
    min_fee: float | Mapping[str, float] = 0.0,
    order_rule: OrderRule | None = None,
    price_limit_pct: float | None = None,
    rebalance_on: pd.DatetimeIndex | None = None,
    tol: float = 1e-9,
) -> ShareLedger:
    """Close-fill twin of :class:`BookNautilusEngine`'s order loop -- a share-space account
    with no matching engine (qs-2ytu.10).

    Same rebalance rows (:func:`rebalance_dates` + ``rebalance_on``), same sizing
    (:func:`~quant.portfolio.sizing.target_shares` off the row's NAV), same order filter
    (:meth:`~quant.portfolio.sizing.OrderRule.order_qty` against the account's real holding),
    same sub-lot skip, same price-limit suppression (``|close move| >= price_limit_pct``), same
    per-order commission (:func:`fill_commission`). What it drops is only what needs the event
    engine: every order fills whole at that row's close. That makes it the vectorised side of an
    engine-agreement check, and (via :func:`share_ledger_construct`) the holdings the research gate
    sees under a share-space rule. ``weights`` are taken as already market-enforced (no-short,
    limit carry) -- this applies no structural rule but the order-level price-limit block."""
    rule = order_rule if order_rule is not None else OrderRule()
    cols = list(weights.columns)
    codes = [str(c) for c in cols]

    def per_code(v: float | Mapping[str, float]) -> list[float]:
        return [float(v[c]) if isinstance(v, Mapping) else float(v) for c in codes]

    lots, rates, floors = per_code(lot), per_code(commission_bps), per_code(min_fee)
    px = close.reindex(index=weights.index, columns=cols).to_numpy(dtype=float)
    tgt_w = weights.fillna(0.0).to_numpy(dtype=float)
    reb = rebalance_dates(weights, tol=tol)
    if rebalance_on is not None:
        sched = pd.DatetimeIndex(pd.to_datetime(rebalance_on))
        sched = sched.tz_localize(None) if sched.tz is not None else sched
        reb = reb | pd.Series(weights.index.isin(sched), index=weights.index)
    reb_np = reb.to_numpy(dtype=bool)
    blocked = np.zeros_like(px, dtype=bool)
    if price_limit_pct is not None:
        with np.errstate(divide="ignore", invalid="ignore"):
            move = np.abs(px[1:] / px[:-1] - 1.0)
        blocked[1:] = np.nan_to_num(move, nan=0.0) >= price_limit_pct

    cash = float(starting_balance)
    pos = np.zeros(len(cols))
    last = np.full(len(cols), np.nan)
    held = np.zeros_like(px)
    equity = np.zeros(len(px))
    fills: list[dict[str, Any]] = []
    for i, ts in enumerate(weights.index):
        row = px[i]
        priced = np.isfinite(row) & (row > 0.0)
        last[priced] = row[priced]
        if reb_np[i]:
            nav = cash + float(np.nansum(pos * last))
            live = priced & ~blocked[i] & ((tgt_w[i] != 0.0) | (pos != 0.0))
            for j in np.flatnonzero(live):
                p = float(row[j])
                tgt = target_shares(nav, float(tgt_w[i, j]), p, lot=lots[j])
                qty = rule.order_qty(tgt, float(pos[j]), p, lot=lots[j])
                if abs(qty) < max(lots[j], 1.0):
                    continue
                fee = fill_commission(0.0, abs(qty) * p, rate_bps=rates[j], min_fee=floors[j])
                cash -= qty * p + fee
                pos[j] += qty
                fills.append({"ts": ts, "code": codes[j], "qty": qty, "px": p, "order": len(fills)})
        held[i] = pos
        equity[i] = cash + float(np.nansum(pos * last))
    return ShareLedger(
        fills=pd.DataFrame(fills, columns=["ts", "code", "qty", "px", "order"]),
        equity=pd.Series(equity, index=weights.index, name="equity"),
        holdings=pd.DataFrame(held, index=weights.index, columns=cols),
    )


def share_ledger_construct(
    order_rule: OrderRule | None,
    *,
    capital: float,
    market: str,
    price_key: str = "close",
    commission_bps: float | None = None,
    min_fee: float | None = None,
) -> ConstructFn:
    """``construct=`` hook: the weights a ``capital``-sized share account HOLDS under
    ``order_rule`` (qs-2ytu.10) -- so the research gate (VectorEngine) sees the same share-space
    holdings the execution gate trades, instead of the frictionless target panel.

    Runs :func:`share_ledger` on ``bundle[price_key]`` (the price the account trades lots at)
    with the market yaml's board lot, fee, ``min_fee`` and price limit (overridable), and emits
    each rebalance row's post-trade holding weight (``shares x price / NAV``), carried between
    rebalances -- VectorEngine's constant-weight convention. Causal: row ``t`` reads prices up
    to ``t`` only. Compose it LAST (after the market's own enforcement), since it consumes the
    final target panel."""
    spec = instrument_spec(market)
    limit = MarketStructure.from_market(market).price_limit_pct
    rate = spec.fee_bps if commission_bps is None else commission_bps
    floor = market_min_fee(market) if min_fee is None else min_fee

    def _construct(weights: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        if weights.empty:
            return weights
        price = bundle[price_key].reindex(index=weights.index, columns=weights.columns)
        led = share_ledger(
            weights,
            price,
            starting_balance=capital,
            lot=spec.lot_size,
            commission_bps=rate,
            min_fee=floor,
            order_rule=order_rule,
            price_limit_pct=limit,
        )
        value = led.holdings * price.ffill().fillna(0.0)
        w = value.div(led.equity.where(led.equity > 0.0), axis=0).fillna(0.0)
        reb = rebalance_dates(weights)
        return w.where(reb, np.nan).ffill().fillna(0.0)

    return _construct


@dataclass
class BookBacktestResult:
    """Whole-book run output: NAV curve + the full execution audit trail.

    ``fills`` (ts/code/qty/px, qty signed) are the real matching-engine fills;
    ``skipped`` (ts/code/reason/detail) records every instruction the book could NOT
    express — undeployable sub-lot positions, unpriced names, venue-denied orders —
    the audit that separates "the strategy chose not to trade" from "the account
    physically couldn't". ``constraints`` aggregates the structural clips applied
    upstream (short gross dropped by a no-short market, limit-carried cells, board-lot
    truncation)."""

    equity: pd.Series
    fills: pd.DataFrame
    skipped: pd.DataFrame
    constraints: dict[str, float]
    periods_per_year: int
    metrics: BacktestResult = field(repr=False)

    def summary(self) -> dict[str, float]:
        return self.metrics.summary()


def _is_intraday(index: pd.Index) -> bool:
    """More than one bar on any calendar day — the only case T+1 needs an intraday rule."""
    days = pd.DatetimeIndex(index).normalize()
    return bool(days.duplicated().any())


def naive_panel(bars_by_code: dict[str, pd.DataFrame], col: str) -> pd.DataFrame:
    """(date x code) panel of ``col`` with tz-naive index — the weight panels' timezone."""

    def one(b: pd.DataFrame) -> pd.Series:
        s = b.set_index("ts")[col] if "ts" in b.columns else b[col]
        idx = pd.DatetimeIndex(s.index)
        s.index = idx.tz_localize(None) if idx.tz is not None else idx
        return s

    return pd.DataFrame({c: one(b) for c, b in bars_by_code.items()}).sort_index()


class BookNautilusEngine:
    """Run an entire (date x code) weight panel through ONE NautilusTrader backtest.

    Every name is registered as an instrument on a shared MARGIN account; a single
    replay strategy rebalances to the panel's targets on the dates the panel actually
    changes, sizing each order off the book's live NAV and the market's board lot.
    All market parameters come from ``config/markets/<market>.yaml`` — fee via
    ``instrument_spec``, structural constraints via ``MarketStructure`` — never from
    this class.

    **Risk-gate adjudication (qs-snpp, 2026-07-29).** This engine wires two DIFFERENT
    risk mechanisms and deliberately treats them differently:

    - Nautilus's own per-order ``RiskEngine`` runs with library defaults (pre-trade checks
      on, ``max_notional_per_order={}`` i.e. no cap) EXCEPT the order-submit throttle, lifted
      to :data:`BOOK_ORDER_SUBMIT_RATE` (qs-m7rp): the default ``100/s`` denied every order
      past the 100th on a rebalance bar, so >100-name books could not express their targets.
      The notional cap stays unset on purpose. The IB TradingNode shell's ``$125k`` fat-finger cap
      (``settings().ib_max_notional_per_order_usd``, qs-9d0t) is an IB-venue-specific
      backstop; ``book_e2e``/this engine runs every market this repo supports
      (cn.stock/crypto/fx/...), most of which never touch IB — baking one venue's constant
      into a market-agnostic gate would be exactly the parallel-API problem CLAUDE.md warns
      against, and would make a portfolio-level execution gate's verdict depend on an
      unrelated venue's config. See ``quant.execution.ib_node``'s two-shell table for the
      live-side accounting this defers to.
    - The repo's OWN :class:`~quant.execution.risk.RiskManager` (``max_position_pct`` /
      ``max_gross_exposure`` / ...) IS wired, but opt-in via ``risk=`` — never on by default
      (``risk=None`` preserves every pre-qs-snpp caller's behavior exactly). Unlike the IB
      notional cap, ``max_position_pct``/``max_gross_exposure`` are NOT baked into
      ``target_weights()`` output anywhere (verified: no book's weight function clips to its
      own spec's cap) — they are enforced ONLY by ``RiskManager.check()`` at runtime, in
      ``quant.papertrack.track.run_track``'s live path. Omitting them from ``book_e2e`` would
      let the gate pass a decision the live path would have partially refused — silently
      measuring a scenario that will never actually deploy. A caller building ``risk=`` off
      the SAME ``BookSpec`` values ``run_track`` uses (``RiskManager(max_position_pct=
      spec.max_position_pct, max_gross_exposure=spec.max_gross_exposure)``) makes this
      engine's verdict track the live gate instead of silently disagreeing with it. A denial
      records into :attr:`BookBacktestResult.skipped` with ``reason="risk_denied"`` — same
      audit convention as ``"lot"``/``"price_limit"`` — so "chose not to trade" (weight=0)
      stays visually distinct from "risk refused it" (weight nonzero, order denied). Accepted
      via the :class:`RiskGate` Protocol, never a concrete import (see its docstring)."""

    def __init__(
        self,
        *,
        starting_balance: float = 500_000.0,
        commission_bps: float | None = None,
        min_fee: float | None = None,
        leverage: float = 2.0,
        prob_slippage: float = 0.0,
        random_seed: int | None = None,
        risk: RiskGate | None = None,
        order_rule: OrderRule | None = None,
        account_currency: str | None = None,
    ) -> None:
        # $0.5M default: the propshop capital ceiling (CLAUDE.md capital-scale constraint) — board-lot
        # granularity must be measured at the capital that will actually trade the book.
        self.starting_balance = starting_balance
        self.commission_bps = commission_bps  # None -> instrument_spec(market).fee_bps
        # per-ORDER commission floor in quote currency (qs-qhxw): None -> the market yaml's
        # fees.min_fee (market_min_fee: A-shares 5 CNY, IB $1, crypto/FX 0); 0.0 switches it off.
        # The floor applies to whatever commission_bps resolves to: max(min_fee, rate x notional).
        self.min_fee = min_fee
        self.leverage = leverage  # venue margin headroom; gross > 1 books (L/S) need > 1
        self.prob_slippage = prob_slippage
        self.random_seed = random_seed
        self.risk = risk  # None -> no repo RiskManager gate (see class docstring, qs-snpp)
        # share-space min-ticket / ±b-lot filter on resizes (qs-2ytu.10); None -> identity
        self.order_rule = order_rule if order_rule is not None else OrderRule()
        # currency of the ONE cash ledger (qs-2ytu.26); None -> the currency the book's columns
        # share (us.stock USD, cn.stock / cn.futures CNY), see book_account_currency
        self.account_currency = account_currency

    def run(
        self,
        weights: pd.DataFrame,
        bars_by_code: dict[str, pd.DataFrame],
        *,
        market: BookMarket = "us.stock",
        periods_per_year: int | None = None,
        rebalance_on: pd.DatetimeIndex | None = None,
        tol: float = 1e-9,
        currency: BookCurrency | None = None,
        fx_translated: bool = False,
    ) -> BookBacktestResult:
        """``rebalance_on`` adds explicit trade dates on top of the panel's own change
        dates — a constant-weight book never *changes*, so without a schedule it
        buys-and-drifts forever; a monthly schedule trades the drift back to target.

        ``market`` is one ``market_full`` for the whole book, or a per-column mapping for a
        mixed-market book (qs-k2rm): each column then trades on its own yaml's lot, fee and
        structure, all on one shared cash account.

        Currency guard (qs-2ytu.26): every priced column must be quoted in the account's
        currency (``account_currency``), each column's currency being ``currency`` where it
        names one, else its market yaml's. A foreign-quoted column raises ``ValueError``
        unless ``fx_translated=True`` declares its bars already converted into the account
        currency -- see :func:`book_account_currency`."""
        from quant.backtest.nautilus_engine import _clean_ohlc

        markets = markets_by_code(market, weights.columns)
        structures = {m: MarketStructure.from_market(m) for m in set(markets.values())}
        commission = {
            c: instrument_spec(m).fee_bps if self.commission_bps is None else self.commission_bps
            for c, m in markets.items()
        }
        floors = {
            c: market_min_fee(m) if self.min_fee is None else self.min_fee
            for c, m in markets.items()
        }
        if periods_per_year is None:
            periods_per_year = book_periods_per_year(markets.values())

        skipped: list[dict[str, Any]] = []
        w = weights.copy()
        widx = pd.DatetimeIndex(pd.to_datetime(w.index))
        w.index = widx.tz_localize(None) if widx.tz is not None else widx

        # names the book wants but has no bars for — audit, then drop from the run
        unpriced = [c for c in w.columns if str(c) not in bars_by_code]
        for c in unpriced:
            leg = w[c]
            hot = leg[leg.abs() > tol]
            if len(hot):
                skipped.append(
                    {
                        "ts": hot.index[0],
                        "code": str(c),
                        "reason": "unpriced",
                        "detail": f"no bars for {c!r}; {len(hot)} weighted rows dropped",
                    }
                )
        w = w.drop(columns=unpriced)
        markets = {c: m for c, m in markets.items() if c not in set(map(str, unpriced))}
        book_account_currency(
            markets,
            currency=currency,
            account_currency=self.account_currency,
            fx_translated=fx_translated,
        )

        bars_clean = {str(c): _clean_ohlc(b) for c, b in bars_by_code.items()}
        close = naive_panel(bars_by_code, "close")
        w = w.reindex(index=close.index).fillna(0.0)

        # structural constraints from the market yaml, applied on the SAME tested layer
        # the research gate uses (no duplicated rule logic in the event loop)
        constraints: dict[str, float] = {}
        no_short = [c for c in w.columns if not structures[markets[str(c)]].allow_short]
        if no_short:
            # share of the WHOLE book's gross that a no-short leg drops (= the single-market
            # short_gross_fraction when every column is no-short)
            gross = float(w.abs().to_numpy().sum())
            short = float(w[no_short].clip(upper=0.0).abs().to_numpy().sum())
            constraints["short_gross_clipped"] = short / gross if gross > tol else 0.0
        pre = w
        w = enforce_by_market(w, close, markets)
        t_plus_1 = [c for c in w.columns if not structures[markets[str(c)]].same_day_resell]
        if t_plus_1 and _is_intraday(w.index):
            w[t_plus_1] = enforce_t_plus_1_intraday(w[t_plus_1], pd.DatetimeIndex(w.index))
        constraints["constrained_cells"] = float((pre != w).to_numpy().sum())

        # limit-locked (code, day) pairs: even a NAV-drift delta on an unchanged weight
        # must not trade a name the venue cannot fill that day. The weight-level carry in
        # MarketStructure.enforce keeps the *panel* honest; this keeps *orders* honest.
        limit_blocked: dict[str, set[int]] = {}
        moves = close.pct_change(fill_method=None).abs()
        for c in moves.columns:
            if str(c) not in markets:
                continue
            limit = structures[markets[str(c)]].price_limit_pct
            if limit is None:
                continue
            days = moves.index[moves[c] >= limit]
            limit_blocked[str(c)] = {int(pd.Timestamp(d).tz_localize("UTC").value) for d in days}

        fills, lot_audit, truncated_notional = self._replay(
            w,
            bars_clean,
            markets,
            commission,
            floors,
            tol=tol,
            limit_blocked=limit_blocked,
            rebalance_on=rebalance_on,
            risk=self.risk,
        )
        skipped.extend(lot_audit)
        constraints["lot_truncated_notional"] = truncated_notional

        close_aware = pd.DataFrame({c: b["close"] for c, b in bars_clean.items()}).sort_index()
        equity = reconstruct_book_equity(
            close_aware,
            fills,
            starting_balance=self.starting_balance,
            commission_bps=commission,
            min_fee=floors,
        )
        metrics = compute_metrics(equity, periods_per_year=periods_per_year)
        skipped_df = pd.DataFrame(skipped, columns=["ts", "code", "reason", "detail"])
        return BookBacktestResult(
            equity=equity,
            fills=fills,
            skipped=skipped_df,
            constraints=constraints,
            periods_per_year=periods_per_year,
            metrics=metrics,
        )

    # ---- the one Nautilus run: all instruments, one strategy, shared account ------
    def _replay(
        self,
        weights: pd.DataFrame,
        bars_clean: dict[str, pd.DataFrame],
        markets: Mapping[str, str],
        commission_bps: Mapping[str, float],
        min_fee: Mapping[str, float],
        *,
        tol: float,
        limit_blocked: dict[str, set[int]] | None = None,
        rebalance_on: pd.DatetimeIndex | None = None,
        risk: RiskGate | None = None,
    ) -> tuple[pd.DataFrame, list[dict[str, Any]], float]:
        from decimal import Decimal

        from nautilus_trader.backtest.engine import BacktestEngine, BacktestEngineConfig
        from nautilus_trader.backtest.models import FillModel
        from nautilus_trader.config import LoggingConfig
        from nautilus_trader.model.data import BarType
        from nautilus_trader.model.enums import AccountType, OmsType, OrderSide
        from nautilus_trader.model.objects import Money
        from nautilus_trader.persistence.wranglers import BarDataWrangler
        from nautilus_trader.risk.config import RiskEngineConfig
        from nautilus_trader.trading.strategy import Strategy as NautilusStrategy
        from nautilus_trader.trading.strategy import StrategyConfig

        from quant.backtest.nautilus_engine import _instrument_for

        codes = [str(c) for c in weights.columns]
        lots = {c: instrument_spec(markets[c]).lot_size for c in codes}
        instruments = {c: _instrument_for(f"{markets[c]}.{c}") for c in codes}
        # qs-30mv: instruments are built FROM instrument_spec too (see _instrument_for's
        # docstring), so `lots` above and `ins.lot_size` below can never silently disagree
        # -- but ENFORCEMENT still happens only via `lots` (target_shares, below).
        # nautilus-trader 1.221.0's own Instrument.make_qty does not quantize to lot
        # multiples (only to size_increment's decimal precision), so instrument.lot_size
        # is correct, spec-sourced metadata but not a substitute for the Python rounding.
        iid_to_code = {ins.id: c for c, ins in instruments.items()}
        bar_types = {
            c: BarType.from_str(f"{ins.id}-1-MINUTE-LAST-EXTERNAL")
            for c, ins in instruments.items()
        }

        # per-code target weight, keyed by bar timestamp (ns) — the panel's own change
        # dates, plus any explicit schedule (drift-reset for constant-weight books)
        reb = rebalance_dates(weights, tol=tol)
        if rebalance_on is not None:
            sched = pd.DatetimeIndex(pd.to_datetime(rebalance_on))
            sched = sched.tz_localize(None) if sched.tz is not None else sched
            reb = reb | pd.Series(weights.index.isin(sched), index=weights.index)
        reb_rows = weights[reb]
        targets: dict[str, dict[int, float]] = {c: {} for c in codes}
        for ts, row in reb_rows.iterrows():
            ns = int(pd.Timestamp(ts).tz_localize("UTC").value)
            for c in codes:
                targets[c][ns] = float(row[c])

        # one NAV per rebalance timestamp (qs-2ytu.18). Nautilus delivers the bars of one
        # timestamp one instrument at a time, so a NAV recomputed per bar would mark names
        # whose bar has not arrived yet at the PREVIOUS close and would already include the
        # fees of names sized earlier on that bar -- each name of one rebalance sized off a
        # different NAV, and every flipped lot rounding an extra order (+11.7% orders on
        # podAA's cheap500 B0). Instead the book is marked once, at the first bar of the
        # rebalance timestamp, before any of its orders, at every name's close AT that
        # timestamp (all printed at the same instant -- no look-ahead), carried forward over
        # a name's missing bars: exactly the twin's (``share_ledger``) per-row NAV.
        marks = pd.DataFrame({c: bars_clean[c]["close"] for c in codes}).sort_index().ffill()
        mark_ns = pd.DatetimeIndex(marks.index).as_unit("ns").asi8
        mark_px = marks.to_numpy(dtype=float)

        blocked = limit_blocked or {}
        cash = [self.starting_balance]  # single-cell holders so the closure can mutate
        pos: dict[str, float] = dict.fromkeys(codes, 0.0)
        last_close: dict[str, float] = {}
        fills_out: list[dict[str, Any]] = []
        lot_audit: list[dict[str, Any]] = []
        truncated = [0.0]  # cumulative |rounded-away| notional across all rebalances
        starting = self.starting_balance
        order_traded: dict[str, float] = {}  # client order id -> notional already filled
        rule = self.order_rule
        snap_ns, snap_nav = [-1], [0.0]  # the current rebalance's timestamp and frozen NAV

        def _rebalance_nav(ns: int) -> float:
            """The NAV every name of the rebalance at ``ns`` is sized off (see above)."""
            if snap_ns[0] != ns:
                i = int(np.searchsorted(mark_ns, ns, side="right")) - 1
                nav = cash[0]
                for j, c in enumerate(codes):
                    q = pos[c]
                    if q:
                        m = float(mark_px[i, j]) if i >= 0 else float("nan")
                        nav += q * (m if m == m else last_close.get(c, 0.0))
                snap_ns[0], snap_nav[0] = ns, nav
            return snap_nav[0]

        class _BookConfig(StrategyConfig, frozen=True):  # type: ignore[call-arg,misc]
            pass

        class _BookReplay(NautilusStrategy):  # type: ignore[misc]
            def on_start(self) -> None:
                for bt in bar_types.values():
                    self.subscribe_bars(bt)

            def on_bar(self, bar) -> None:  # type: ignore[no-untyped-def]
                code = iid_to_code.get(bar.bar_type.instrument_id)
                if code is None:
                    return
                px = float(bar.close)
                last_close[code] = px
                target_w = targets[code].get(int(bar.ts_event))
                if target_w is None:
                    return
                if int(bar.ts_event) in blocked.get(code, ()):
                    lot_audit.append(
                        {
                            "ts": pd.Timestamp(bar.ts_event, unit="ns", tz="UTC"),
                            "code": code,
                            "reason": "price_limit",
                            "detail": "limit-locked day: order suppressed, rebalance deferred",
                        }
                    )
                    return
                lot = lots[code]
                nav = _rebalance_nav(int(bar.ts_event))
                tgt = target_shares(nav, target_w, px, lot=lot)
                raw = nav * target_w / px
                if abs(raw - tgt) > tol:
                    # partial rounding residue only aggregates; a skip row is reserved
                    # for a position the account cannot express AT ALL (sub-lot target)
                    truncated[0] += abs(raw - tgt) * px
                    if tgt == 0.0 and abs(target_w) > tol and pos[code] == 0.0:
                        lot_audit.append(
                            {
                                "ts": pd.Timestamp(bar.ts_event, unit="ns", tz="UTC"),
                                "code": code,
                                "reason": "lot",
                                "detail": (
                                    f"undeployable: target {raw:.1f} sh < one lot ({lot:g})"
                                ),
                            }
                        )
                delta = rule.order_qty(tgt, pos[code], px, lot=lot)
                if abs(delta) < max(lot, 1.0):
                    return
                if risk is not None:
                    # The repo's OWN RiskManager (qs-snpp) -- opt-in, structural (RiskGate
                    # Protocol, see the class docstring for why this stays a Protocol and not
                    # a concrete import). Denial records into lot_audit (same "the account
                    # couldn't do this" audit convention as a lot/price-limit skip) and
                    # leaves `pos[code]` untouched -- exactly what a real order rejection
                    # does: nothing fills, nothing else about the book changes.
                    verdict = risk.check(
                        Order(
                            client_id=f"book-{code}",
                            symbol=Symbol.parse(f"{markets[code]}.{code}"),
                            side=CoreOrderSide.BUY if delta > 0 else CoreOrderSide.SELL,
                            type=CoreOrderType.MARKET,
                            qty=abs(delta),
                        ),
                        Account(
                            cash=cash[0],
                            equity=nav,
                            positions=[
                                CorePosition(
                                    symbol=Symbol.parse(f"{markets[c]}.{c}"),
                                    qty=q,
                                    avg_price=last_close.get(c, px),
                                    market_price=last_close.get(c, px),
                                )
                                for c, q in pos.items()
                                if q != 0.0
                            ],
                        ),
                        px,
                    )
                    if not verdict.ok:
                        lot_audit.append(
                            {
                                "ts": pd.Timestamp(bar.ts_event, unit="ns", tz="UTC"),
                                "code": code,
                                "reason": "risk_denied",
                                "detail": verdict.reason,
                            }
                        )
                        return
                instrument = instruments[code]
                qty = instrument.make_qty(abs(delta))
                side = OrderSide.BUY if delta > 0 else OrderSide.SELL
                self.submit_order(self.order_factory.market(instrument.id, side, qty))

            def on_order_filled(self, event) -> None:  # type: ignore[no-untyped-def]
                code = iid_to_code.get(event.instrument_id)
                if code is None:
                    return
                px = float(event.last_px)
                qty = float(event.last_qty)
                if event.order_side == OrderSide.SELL:
                    qty = -qty
                # mirror reconstruct_book_equity exactly (same fill_commission, same per-order
                # floor keyed on the order id), so in-run NAV sizing and the reported equity
                # can never disagree on what a fill did to the book
                oid = str(event.client_order_id)
                notional = abs(qty) * px
                fee = fill_commission(
                    order_traded.get(oid, 0.0),
                    notional,
                    rate_bps=commission_bps[code],
                    min_fee=min_fee[code],
                )
                order_traded[oid] = order_traded.get(oid, 0.0) + notional
                cash[0] -= qty * px + fee
                pos[code] = pos.get(code, 0.0) + qty
                fills_out.append(
                    {
                        "ts": pd.Timestamp(event.ts_event, unit="ns", tz="UTC"),
                        "code": code,
                        "qty": qty,
                        "px": px,
                        "order": oid,
                    }
                )

            def on_order_denied(self, event) -> None:  # type: ignore[no-untyped-def]
                lot_audit.append(_order_refusal(event, "denied"))

            def on_order_rejected(self, event) -> None:  # type: ignore[no-untyped-def]
                lot_audit.append(_order_refusal(event, "rejected"))

        def _order_refusal(event: Any, reason: str) -> dict[str, Any]:
            code = iid_to_code.get(getattr(event, "instrument_id", None))
            return {
                "ts": pd.Timestamp(event.ts_event, unit="ns", tz="UTC"),
                "code": code if code is not None else str(getattr(event, "instrument_id", "?")),
                "reason": reason,
                "detail": str(getattr(event, "reason", "")),
            }

        engine = BacktestEngine(
            config=BacktestEngineConfig(
                logging=LoggingConfig(bypass_logging=True),
                risk_engine=RiskEngineConfig(max_order_submit_rate=BOOK_ORDER_SUBMIT_RATE),
            )
        )
        fill_model = (
            FillModel(prob_slippage=self.prob_slippage, random_seed=self.random_seed)
            if self.prob_slippage > 0
            else None
        )
        for venue in {ins.id.venue for ins in instruments.values()}:
            currency = next(
                ins.quote_currency for ins in instruments.values() if ins.id.venue == venue
            )
            engine.add_venue(
                venue=venue,
                oms_type=OmsType.NETTING,
                account_type=AccountType.MARGIN,
                base_currency=currency,
                starting_balances=[Money(starting, currency)],
                default_leverage=Decimal(str(self.leverage)),
                fill_model=fill_model,
            )
        for c, ins in instruments.items():
            engine.add_instrument(ins)
            engine.add_data(
                BarDataWrangler(bar_type=bar_types[c], instrument=ins).process(bars_clean[c])
            )
        engine.add_strategy(_BookReplay(config=_BookConfig()))
        engine.run()
        engine.dispose()
        fills = pd.DataFrame(fills_out, columns=["ts", "code", "qty", "px", "order"])
        return fills, lot_audit, truncated[0]
