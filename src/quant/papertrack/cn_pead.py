"""cn_pead — the deployable market-neutral guidance-PEAD book, as a paper-track BookSpec.

The A-share guidance-PEAD edge: firms pre-announce earnings (earnings guidance) days before the full report, and the
surprise drifts. Retail can't short single A-shares, so the deployable form is LONG a basket
of the biggest positive guidance surprises + SHORT the index (IF/IC futures, which ARE shortable) to
strip market beta — a market-neutral sleeve. The surprise is the guidance YoY-change midpoint,
strictly point-in-time by ``pub_date`` (announcement date); the hedge leg is a synthetic ``INDEX``
price column.

Two pieces: :func:`pead_neutral_weights` computes the causal monthly target-weight panel from a
spliced close panel + a fin_forecast-schema guidance frame; :func:`cn_pead_neutral_book` wraps that
precomputed panel into a :class:`~quant.papertrack.spec.BookSpec` whose callback replays it through
the full ``LiveEngine`` path. Keeping the weight math here (not in the fornax script) makes it
testable on synthetic panels.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.papertrack.spec import BookSpec, Schedule


def _month_end_mask(index: pd.DatetimeIndex) -> np.ndarray:
    s = pd.Series(np.arange(len(index)), index=index)
    last = s.groupby([index.year, index.month]).transform("max").to_numpy()
    return np.asarray(s.to_numpy() == last)


def pead_neutral_weights(
    close: pd.DataFrame,
    guidance: pd.DataFrame,
    *,
    frac: float = 0.2,
    index_col: str = "INDEX",
    min_names: int = 1,
) -> pd.DataFrame:
    """Causal monthly market-neutral guidance-PEAD target weights over ``close``'s (date x code) grid.

    ``guidance`` is fin_forecast-schema (``code / pub_date / profit_ratio_min / profit_ratio_max``);
    the surprise is the YoY-change midpoint, made visible only from ``pub_date`` onward (PIT, no
    lookahead). On each month-end bar the top ``frac`` of visible surprises are held long
    (equal-weight, summing to +1) and ``index_col`` is shorted at -1 — net-zero market exposure.
    Non-rebalance bars are left flat; the book callback forward-holds the latest rebalance.
    """
    stock_cols = [c for c in close.columns if c != index_col]
    g = guidance.copy()
    g["mid"] = (g["profit_ratio_min"].astype(float) + g["profit_ratio_max"].astype(float)) / 2.0
    g["pub_date"] = pd.to_datetime(g["pub_date"], utc=True)
    surprise = (
        g.pivot_table(index="pub_date", columns="code", values="mid", aggfunc="last")
        .sort_index()
        .ffill()  # carry each firm's last guidance forward BEFORE the daily reindex
        .reindex(close.index, method="ffill")
        .reindex(columns=stock_cols)
    )

    w = pd.DataFrame(0.0, index=close.index, columns=close.columns)
    for i in np.flatnonzero(_month_end_mask(close.index)):
        row_surprise = surprise.iloc[i].dropna()
        if len(row_surprise) < min_names:
            continue
        k = max(1, int(len(row_surprise) * frac))
        winners = row_surprise.nlargest(k).index
        w.iloc[i, w.columns.get_indexer(winners)] = 1.0 / k  # long basket, sums to +1
        if index_col in w.columns:
            w.iloc[i, w.columns.get_loc(index_col)] = -1.0  # short the index hedge leg
    return w


def cn_pead_neutral_book(
    weights: pd.DataFrame,
    universe: tuple[str, ...],
    *,
    name: str = "cn_pead_neutral",
    initial_cash: float = 400_000.0,
    expected_fee_bps: float | None = None,
) -> BookSpec:
    """Wrap a precomputed causal weight panel into the market-neutral guidance-PEAD BookSpec.

    The callback forward-holds the latest rebalance at or before ``asof`` (returning ``None`` during
    warm-up before the first rebalance), so replaying the book is a pure lookup — the causal signal
    was already frozen into ``weights``.
    """

    def target_weights(panel: object, asof: pd.Timestamp, field: str) -> dict[str, float] | None:
        rows = weights.loc[:asof]
        rows = rows[rows.abs().sum(axis=1) > 0]
        if rows.empty:
            return None  # warm-up: keep current targets
        latest = rows.iloc[-1]
        return {c: float(v) for c, v in latest.items() if abs(v) > 0}

    return BookSpec(
        name=name,
        market="cn.stock",
        universe=universe,
        target_weights=target_weights,
        schedule=Schedule.monthly(),
        initial_cash=initial_cash,  # propshop scale (AUM < $0.5M)
        # qs-243k: RiskManager's max_position_pct/max_gross_exposure now cap SELLs
        # too (previously "ceiling only bites BUYs" — the INDEX short leg below
        # was literally uncapped). This book's true target gross is long ~1.0 +
        # short 1.0 = ~2.0, and a single-name basket (min_names=1) or the INDEX
        # leg alone can be up to 100% of equity in one order — both caps are
        # sized with headroom for that now that they actually apply to the short.
        max_position_pct=1.05,  # one INDEX short (or degenerate 1-name basket) = ~100%
        max_gross_exposure=2.5,  # long basket ~1.0 + short INDEX ~1.0 = ~2.0 target gross
        slippage_bps=2.0,
        min_trade_notional=500.0,
        cost_scenario="central",  # measured A-share single-side central cost
        expected_fee_bps=expected_fee_bps,
    )
