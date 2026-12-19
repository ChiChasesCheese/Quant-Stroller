"""Position-sizing / exposure constraints on a (dates x tickers) weight panel.

These are the cross-sectional analogue of freqtrade's stake sizing and
``max_open_trades``: pure, *causal* weight -> weight transforms that clip per-name
exposure (``cap_position``), bound or fix a date's gross book (``cap_gross`` /
``scale_to_gross``), and cap the number of concurrent positions (``max_positions``).

Each acts independently per date (no cross-time leakage, so they never look ahead),
is NaN-safe (a missing name is treated as a flat 0 position), and is idempotent where
that makes sense (re-applying the same constraint is a no-op). They take only the
weight panel plus keyword knobs, so they drop straight into ``run_experiment``'s
``construct`` hook, which has signature ``(weights, bundle) -> weights`` — wrap with a
lambda that ignores the bundle::

    construct=lambda w, b: cap_gross(w, max_gross=1.0)
    construct=lambda w, b: cap_position(max_positions(w, k=10), max_weight=0.15)
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from quant.core.cost_model import min_fee_floor_bps


def target_shares(nav: float, weight: float, price: float, *, lot: float) -> float:
    """Shares needed to hold ``weight`` of ``nav`` at ``price``, truncated toward zero
    to a whole multiple of the board ``lot`` (config/markets/<market>.yaml ``lot_size``).

    ``lot=0.0`` means fractional sizing (crypto / FX) — no rounding. Truncation (not
    round-half-up) is deliberate: a book must never exceed its target, and a position
    worth less than one lot is undeployable — the small-capital granularity constraint
    both :class:`~quant.backtest.book_engine.BookNautilusEngine` (backtest) and
    :class:`~quant.execution.engine.LiveEngine` (live/paper) share via this one function,
    so a board-lot rule is never re-derived at each call site (qs-6b3).

    ``nav <= 0`` returns flat (0.0), never a share count: ``raw = nav * weight /
    price`` FLIPS SIGN when ``nav`` is negative, so a would-be short (``weight <
    0``) at negative nav computes a large POSITIVE target — i.e. the formula
    reads a blown-out account as a reason to size UP a now-wrong-direction
    position, exactly backwards from what any real broker's margin call would
    do (liquidate, don't re-lever). No engine caller currently floors equity at
    zero, so an unhedged/under-hedged book that ever marks negative (found
    re-running ``cn_pead_neutral`` through the hardened path — a crude
    synthetic-index short leg with no vol-target de-lever, MaxDD run to -152%,
    reconcile correlation collapsing to 0.09 from the sign-flipping daily
    resize) spirals instead of flattening. This is the floor: once the account
    is wiped out, every symbol's target is 0 — the engine's next tick submits
    exit orders for whatever is still held, never a fresh (mis-signed) entry."""
    if price <= 0 or nav <= 0:
        return 0.0
    raw = nav * weight / price
    if lot <= 0:
        return raw
    lots = int(raw / lot)  # int() truncates toward zero, for both signs
    return lots * lot


@dataclass(frozen=True)
class OrderRule:
    """Share-space order filter applied at order-sizing time (qs-2ytu.10).

    The step after :func:`target_shares`: given the lot-rounded ``target`` and the account's
    ACTUAL ``held`` shares, which order (signed shares) is sent? A weight-space no-trade band
    (``quant.core.market_structure.no_trade_band``) cannot answer this -- it compares a target to a
    *modelled* drift, while the engine compares it to a lot-rounded, limit-deferred real holding,
    so the two differ by about a board lot and every "kept" name still got a one-lot order
    (podS / qs-2ytu.9: 88% of cheap500 fills, all under the 5-CNY commission floor). This rule
    is decided in shares, against the real holding, so it can suppress exactly those orders.

    A **resize** (a name held on both sides, same sign) is skipped when
    ``|target - held| <= band_lots x lot`` or ``|target - held| x price < min_ticket``. Entries,
    full exits and sign flips always go through -- the rule never strands a position the book
    wants gone, nor refuses one it wants opened. The default ``OrderRule()`` is the identity
    (``target - held``), so an engine given no rule trades exactly as before.

    One rule, every share-space caller: :class:`~quant.backtest.book_engine.BookNautilusEngine`
    (execution gate) and its close-fill twin :func:`~quant.backtest.book_engine.share_ledger`
    (the vectorised side, also the ``construct=`` hook the research gate sees)."""

    min_ticket: float = 0.0  # quote currency; skip a resize whose notional is below this
    band_lots: float = 0.0  # skip a resize of at most this many board lots

    def __post_init__(self) -> None:
        if self.min_ticket < 0.0 or self.band_lots < 0.0:
            raise ValueError(f"OrderRule knobs must be >= 0, got {self}")

    def order_qty(self, target: float, held: float, price: float, *, lot: float) -> float:
        """Signed shares to send to move ``held`` toward ``target`` (0.0 = no order)."""
        delta = target - held
        if delta == 0.0:
            return 0.0
        resize = held != 0.0 and target != 0.0 and (held > 0.0) == (target > 0.0)
        if not resize:
            return delta
        if lot > 0.0 and abs(delta) <= self.band_lots * lot * (1.0 + 1e-12):
            return 0.0
        if abs(delta) * price < self.min_ticket:
            return 0.0
        return delta


def cap_position(weights: pd.DataFrame, *, max_weight: float = 0.1) -> pd.DataFrame:
    """Clip each name's |weight| to ``max_weight`` (per-name exposure cap), keeping sign.

    A 0.4 weight with ``max_weight=0.1`` becomes 0.1, a -0.4 becomes -0.1, and anything
    already inside the band is untouched. Operates element-wise so it is trivially causal
    and idempotent; NaN (a name absent from the universe) is read as a flat 0.
    """
    return weights.fillna(0.0).clip(lower=-max_weight, upper=max_weight)


def cap_gross(weights: pd.DataFrame, *, max_gross: float = 1.0) -> pd.DataFrame:
    """Scale a date's weights down pro-rata when its gross (Σ|w|) exceeds ``max_gross``.

    Dates already within budget pass through unchanged; an over-budget date is multiplied
    by ``max_gross / gross`` (< 1), so every name on that date shrinks by the same factor
    and the gross lands exactly on ``max_gross``. All-zero dates stay zero. Per-date, so
    no look-ahead, and idempotent (a capped book is already within budget). Usable as
    ``construct=lambda w, b: cap_gross(w, max_gross=1.0)``.
    """
    w = weights.fillna(0.0)
    gross = w.abs().sum(axis=1)
    scale = (max_gross / gross.where(gross > 0.0)).clip(upper=1.0).fillna(1.0)
    return w.mul(scale, axis=0)


def scale_to_gross(weights: pd.DataFrame, *, gross: float = 1.0) -> pd.DataFrame:
    """Scale each date to exactly ``gross`` L1 exposure; all-zero rows stay zero.

    Unlike :func:`cap_gross` this both levers up and trims down — every non-zero date ends
    with Σ|w| == ``gross``, preserving the relative weights (direction) within the date.
    A date with no position (all zeros) has no exposure to normalise and is left at zero.
    Per-date (causal) and idempotent. Usable as ``construct=lambda w, b: scale_to_gross(w)``.
    """
    w = weights.fillna(0.0)
    l1 = w.abs().sum(axis=1)
    scale = (gross / l1.where(l1 > 0.0)).fillna(0.0)
    return w.mul(scale, axis=0)


def max_positions(weights: pd.DataFrame, *, k: int = 10) -> pd.DataFrame:
    """Keep only the ``k`` largest-|weight| names per date, zero the rest (max_open_trades).

    The cross-sectional take on freqtrade's ``max_open_trades``: on each date the names are
    ranked by |weight| and all but the top ``k`` are set to 0. Ties are broken
    deterministically by column order (``rank(method="first")``), so the result is stable
    and reproducible. Dates holding fewer than ``k`` names are unchanged. Per-date (causal),
    NaN-safe (missing -> 0), and idempotent. Usable as
    ``construct=lambda w, b: max_positions(w, k=10)``.
    """
    w = weights.fillna(0.0)
    keep = w.abs().rank(axis=1, ascending=False, method="first") <= k
    return w.where(keep, 0.0)


@dataclass(frozen=True)
class LotAllocation:
    """Result of :func:`lot_allocate` — whole-lot holdings for a small book.

    Attributes:
        lots: whole lots per name (0 for dropped names; index = input weights' index).
        dropped: names whose per-name budget could not afford a single lot (plus names with
            missing/non-positive prices) — their capital was redistributed to the survivors.
        cash_left: capital not deployed after flooring and the greedy top-up.
        fee_floor_bps: the per-order minimum commission (``min_fee``) re-expressed as bps of each
            kept name's DEPLOYED notional (``lots·price·lot_size``). 0 for dropped/zero-lot names
            (no ticket) and when ``min_fee=0``. This is the microcap turnover penalty made explicit — a
            5-CNY floor on a ~1,000-CNY single lot is ~50 bps/side.
    """

    lots: pd.Series
    dropped: list[str]
    cash_left: float
    fee_floor_bps: pd.Series


def lot_allocate(
    weights: pd.Series,
    prices: pd.Series,
    *,
    capital: float,
    lot_size: int = 100,
    min_fee: float = 0.0,
) -> LotAllocation:
    """Turn target weights into whole-lot holdings for a small book (lot-size-aware sizing).

    A-shares trade in ``lot_size``-share board lots, so a per-name budget below one lot's
    cost buys NOTHING — with a propshop-sized book (~10k CNY per name) every stock above
    ~100 CNY silently became cash under naive flooring. This makes the granularity explicit:

    1. drop names with missing/non-positive prices or whose budget ``w_i/Σw · capital``
       can't afford one lot, and redistribute their capital to the survivors (dropping only
       ever RAISES survivors' budgets, so one round converges);
    2. floor each survivor's budget to whole lots;
    3. greedily top up with the leftover cash (largest affordable lot first) until no kept
       name's lot fits, so the cash drag is below the cheapest kept lot.

    ``min_fee`` (the broker's per-order minimum commission, in quote currency — A-share 5 CNY/order, IB
    $1/order; 0 = none) does not change the lots; it populates :attr:`LotAllocation.fee_floor_bps` so
    the small-ticket cost of a microcap sleeve is visible next to its sizing.
    """
    px = prices.reindex(weights.index)
    lot_cost = px * lot_size
    valid = px.notna() & (px > 0)
    w = weights.where(valid, 0.0).clip(lower=0.0)

    # 1. skip-and-redistribute (monotone -> single round, loop kept as a guard)
    for _ in range(len(w) + 1):
        total = float(w.sum())
        if total <= 0:
            break
        budget = w / total * capital
        unaffordable = valid & (w > 0) & (budget < lot_cost)
        if not bool(unaffordable.any()):
            break
        w = w.where(~unaffordable, 0.0)

    dropped = [str(c) for c in weights.index[(weights > 0) & (w <= 0)]]
    lots = pd.Series(0, index=weights.index, dtype=int)
    zero_floor = pd.Series(0.0, index=weights.index, dtype=float)
    total = float(w.sum())
    if total <= 0:
        return LotAllocation(
            lots=lots, dropped=dropped, cash_left=float(capital), fee_floor_bps=zero_floor
        )

    # 2. floor to whole lots
    budget = w / total * capital
    kept = w > 0
    lots[kept] = (budget[kept] // lot_cost[kept]).astype(int)

    # 3. greedy top-up: spend leftover cash one lot at a time, priciest affordable first,
    #    so the residual cash ends below the cheapest kept name's lot.
    cash = float(capital - (lots * lot_cost).fillna(0.0).sum())
    kept_costs = lot_cost[kept & (lots > 0)].sort_values(ascending=False)
    progressed = True
    while progressed:
        progressed = False
        for name, cost in kept_costs.items():
            if cost <= cash:
                lots[name] += 1
                cash -= float(cost)
                progressed = True

    # Per-order minimum commission as bps of each kept name's DEPLOYED notional (lots·price·lot).
    # Names with no ticket (dropped / zero lots / min_fee=0) report 0, never inf.
    deployed = (lots * lot_cost).astype(float)
    fee_floor_bps = deployed.map(lambda n: min_fee_floor_bps(min_fee, float(n)))
    return LotAllocation(lots=lots, dropped=dropped, cash_left=cash, fee_floor_bps=fee_floor_bps)
