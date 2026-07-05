"""Sampled portfolio-level e2e check (BACKLOG 基础设施: 组合级 e2e 闸, pragmatic path).

NautilusEngine is single-instrument, so a ~100-name monthly book can't cross the
execution gate whole. The pragmatic check: take the book's largest positions by
traded dollar volume, replay each name's long leg through Nautilus's matching
engine (:class:`~quant.strategy.replay.WeightReplayStrategy`), and compare the
realized annualized return per name against the vectorized assumption (next-bar
close-to-close with per-side fees). A small median gap validates the vectorized
slippage model on the very names that carry the book; a large one means the
vectorized numbers are fiction for this universe. Both legs (v2): the largest longs
AND the largest shorts are sampled, so a dollar-neutral L/S book's short leg crosses
the gate too (the vectorized short is constant-WEIGHT while Nautilus holds fixed
SHARES — the gap this measures widens for large single-name moves).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from quant.strategy.replay import WeightReplayStrategy


def sample_top_names(
    weights: pd.DataFrame,
    close: pd.DataFrame,
    volume: pd.DataFrame,
    *,
    top: int = 5,
    side: str = "long",
) -> list[str]:
    """The held names on ``side`` (``"long"`` = weight>0, ``"short"`` = weight<0) with the
    highest median traded dollar volume — the positions that dominate execution cost, hence
    the ones worth the e2e re-check."""
    held = (weights.lt(0) if side == "short" else weights.gt(0)).any()
    codes = [str(c) for c in weights.columns[held]]
    if not codes:
        return []
    dollar = (close[codes] * volume[codes]).median()
    return [str(c) for c in dollar.sort_values(ascending=False).head(top).index]


def _vector_leg_return(
    weights: pd.Series, close: pd.Series, fee_bps: float, *, side: str = "long"
) -> float:
    """Annualized net return of one leg under the vectorized convention: the position earning
    bar t's return was decided at t-1; fees on |Δposition|. A ``"short"`` leg holds while the
    weight is negative and earns the NEGATED asset return (profits when the price falls)."""
    if side == "short":
        pos = weights.clip(upper=0.0).lt(0).astype(float)
        signed = -1.0
    else:
        pos = weights.clip(lower=0.0).gt(0).astype(float)
        signed = 1.0
    ret = close.pct_change(fill_method=None).fillna(0.0)
    fee = fee_bps / 10_000.0
    net = signed * pos.shift(1, fill_value=0.0) * ret - pos.diff().abs().fillna(pos) * fee
    total = float((1.0 + net).prod())
    years = len(net) / 252.0
    return float(total ** (1.0 / years) - 1.0) if years > 0 and total > 0 else float("nan")


@dataclass
class SampledE2E:
    table: pd.DataFrame  # per name: vector_cagr, e2e_cagr, gap_bps
    median_gap_bps: float
    verdict: str  # "ok" | "warn"


def sampled_e2e_check(
    weights: pd.DataFrame,
    bars_by_code: dict[str, pd.DataFrame],
    *,
    top: int = 5,
    fee_bps: float = 10.0,
    warn_gap_bps: float = 200.0,
    engine: object | None = None,
    market_prefix: str = "us.stock",
) -> SampledE2E:
    """Replay the top sampled long AND short legs through NautilusEngine and tabulate the
    per-name CAGR gap (e2e minus vectorized, in bps/yr) with a ``side`` column. ``engine=None``
    builds a NautilusEngine with ``commission_bps=fee_bps`` so both paths share one cost basis.
    """
    if engine is None:
        from quant.backtest.nautilus_engine import NautilusEngine

        engine = NautilusEngine(commission_bps=fee_bps)

    def _naive(b: pd.DataFrame, col: str) -> pd.Series:
        s = b.set_index("ts")[col]
        idx = pd.DatetimeIndex(s.index)
        s.index = idx.tz_localize(None) if idx.tz is not None else idx
        return s

    # vector math runs on tz-naive dates (weight panels are naive); the engine gets
    # the ORIGINAL bars untouched (Nautilus needs tz-aware timestamps to match fills).
    close = pd.DataFrame({c: _naive(b, "close") for c, b in bars_by_code.items()}).sort_index()
    volume = pd.DataFrame({c: _naive(b, "volume") for c, b in bars_by_code.items()}).sort_index()
    widx = pd.DatetimeIndex(pd.to_datetime(weights.index))
    w = weights.copy()
    w.index = widx.tz_localize(None) if widx.tz is not None else widx
    w = w.reindex(index=close.index).fillna(0.0)

    rows = []
    # both legs: the largest longs AND the largest shorts by traded dollar volume, each
    # replayed on its own side so a dollar-neutral book's short leg crosses the gate too.
    for side in ("long", "short"):
        for code in sample_top_names(w, close, volume, top=top, side=side):
            bars = bars_by_code[code]
            leg = w[code]
            vector_cagr = _vector_leg_return(leg, close[code], fee_bps, side=side)
            res = engine.run(  # type: ignore[attr-defined]
                bars,
                WeightReplayStrategy(leg, side=side),
                symbol=f"{market_prefix}.{code}",
                periods_per_year=252,
            )
            e2e_cagr = float(res.cagr)
            gap_bps = (e2e_cagr - vector_cagr) * 10_000.0
            rows.append(
                {
                    "code": code,
                    "side": side,
                    "vector_cagr": vector_cagr,
                    "e2e_cagr": e2e_cagr,
                    "gap_bps": gap_bps,
                }
            )

    table = pd.DataFrame(rows)
    median_gap = float(np.nanmedian(table["gap_bps"])) if len(table) else float("nan")
    verdict = "ok" if np.isfinite(median_gap) and abs(median_gap) <= warn_gap_bps else "warn"
    return SampledE2E(table=table, median_gap_bps=median_gap, verdict=verdict)
