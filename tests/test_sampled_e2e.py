"""Sampled portfolio-level e2e check: weight replay -> Nautilus fills vs vectorized leg.

WeightReplayStrategy tests are pure; the end-to-end check is guarded by importorskip
so the core suite stays green without the [nautilus] extra.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.experiment.sampled_e2e import _vector_leg_return, sample_top_names
from quant.strategy.replay import WeightReplayStrategy


def _bars(n: int = 260, lo: float = 100.0, hi: float = 130.0) -> pd.DataFrame:
    idx = pd.date_range("2023-01-02", periods=n, freq="B", tz="UTC")
    px = np.linspace(lo, hi, n)
    eps = (hi - lo) / n * 0.1
    return pd.DataFrame(
        {"ts": idx, "open": px, "high": px + eps, "low": px - eps, "close": px, "volume": 1e6}
    )


def test_weight_replay_signals() -> None:
    bars = _bars(10)
    ts = pd.to_datetime(bars["ts"])
    w = pd.Series(0.0, index=ts)
    w.iloc[2:5] = 0.1  # held bars 2-4
    w.iloc[7:] = 0.2  # re-entered at 7
    sig = WeightReplayStrategy(w).signals(bars)
    assert list(np.flatnonzero(sig.long_entries)) == [2, 7]
    assert list(np.flatnonzero(sig.long_exits)) == [5]
    assert sig.short_entries is None


def test_weight_replay_ignores_short_weights() -> None:
    bars = _bars(6)
    w = pd.Series([-0.1, -0.1, 0.0, 0.3, 0.3, 0.0], index=pd.to_datetime(bars["ts"]))
    sig = WeightReplayStrategy(w).signals(bars)
    assert list(np.flatnonzero(sig.long_entries)) == [3]
    assert list(np.flatnonzero(sig.long_exits)) == [5]


def test_sample_top_names_picks_held_by_dollar_volume() -> None:
    idx = pd.date_range("2023-01-02", periods=20, freq="B")
    close = pd.DataFrame({"A": 10.0, "B": 100.0, "C": 50.0}, index=idx)
    volume = pd.DataFrame({"A": 1e6, "B": 1e6, "C": 1e6}, index=idx)
    weights = pd.DataFrame({"A": 0.1, "B": 0.0, "C": 0.1}, index=idx)  # B never held
    assert sample_top_names(weights, close, volume, top=2) == ["C", "A"]


def test_vector_leg_return_buy_and_hold_matches_price_path() -> None:
    bars = _bars()
    close = bars.set_index("ts")["close"]
    w = pd.Series(0.1, index=close.index)
    cagr = _vector_leg_return(w, close, fee_bps=0.0)
    # continuous holding, zero fee: CAGR ~ the price path's own annualized return
    total = close.iloc[-1] / close.iloc[1]  # position starts earning from bar 1
    expected = total ** (252.0 / len(close)) - 1.0
    assert cagr == pytest.approx(expected, rel=0.02)


def test_sampled_e2e_check_small_gap_on_clean_path() -> None:
    pytest.importorskip("nautilus_trader")
    from quant.experiment.sampled_e2e import sampled_e2e_check

    bars = _bars()
    ts = pd.to_datetime(bars["ts"])
    weights = pd.DataFrame({"AAA": pd.Series(0.1, index=ts)})
    out = sampled_e2e_check(weights, {"AAA": bars}, top=1, fee_bps=10.0)
    assert list(out.table["code"]) == ["AAA"]
    assert np.isfinite(out.median_gap_bps)
    # a single always-long leg on a smooth path: both engines see the same trade;
    # the residual gap is fill/rounding detail, far under the warn threshold
    assert abs(out.median_gap_bps) < 200.0
    assert out.verdict == "ok"


# ---- short-leg support (BACKLOG: long-short 执行闸) --------------------------


def test_weight_replay_short_side_emits_short_signals() -> None:
    bars = _bars(10)
    ts = pd.to_datetime(bars["ts"])
    w = pd.Series(0.0, index=ts)
    w.iloc[2:5] = -0.1  # short held bars 2-4
    w.iloc[7:] = -0.2  # re-short at 7
    sig = WeightReplayStrategy(w, side="short").signals(bars)
    assert sig.short_entries is not None and sig.short_exits is not None
    assert list(np.flatnonzero(sig.short_entries)) == [2, 7]
    assert list(np.flatnonzero(sig.short_exits)) == [5]
    assert not sig.long_entries.any()  # long side stays empty in short mode


def test_vector_leg_return_short_wins_when_price_falls() -> None:
    idx = pd.date_range("2021-01-04", periods=260, freq="B")
    faller = pd.Series(np.linspace(200, 100, 260), index=idx)  # -50% over ~1y
    w_short = pd.Series(-0.1, index=idx)  # continuously short (sign carries the side)
    long_c = _vector_leg_return(w_short.abs(), faller, fee_bps=0.0, side="long")
    short_c = _vector_leg_return(w_short, faller, fee_bps=0.0, side="short")
    assert long_c < 0  # long a faller loses
    assert short_c > 0  # short a faller wins


def test_sample_top_names_short_side_picks_negative_weights() -> None:
    idx = pd.date_range("2023-01-02", periods=20, freq="B")
    close = pd.DataFrame({"A": 10.0, "B": 100.0, "C": 50.0}, index=idx)
    volume = pd.DataFrame({"A": 1e6, "B": 1e6, "C": 1e6}, index=idx)
    weights = pd.DataFrame({"A": -0.1, "B": 0.1, "C": -0.1}, index=idx)  # A,C short; B long
    assert sample_top_names(weights, close, volume, top=2, side="short") == ["C", "A"]


def _faller(n: int = 260) -> pd.DataFrame:
    idx = pd.date_range("2021-01-04", periods=n, freq="B", tz="UTC")
    px = np.linspace(200.0, 100.0, n)
    return pd.DataFrame(
        {"ts": idx, "open": px, "high": px * 1.001, "low": px * 0.999, "close": px, "volume": 1e6}
    )


def test_nautilus_replays_a_short_leg_profitably_on_a_faller() -> None:
    pytest.importorskip("nautilus_trader")
    from quant.backtest.nautilus_engine import NautilusEngine

    bars = _faller()
    w = pd.Series(-0.5, index=pd.to_datetime(bars["ts"]))  # short throughout
    res = NautilusEngine(commission_bps=1.0).run(
        bars, WeightReplayStrategy(w, side="short"), symbol="us.stock.FALL", periods_per_year=252
    )
    assert res.total_return > 0  # shorting a -50% path makes money


def test_sampled_e2e_check_covers_both_legs() -> None:
    pytest.importorskip("nautilus_trader")
    from quant.experiment.sampled_e2e import sampled_e2e_check

    # both legs on ONE shared calendar (a disjoint range would pad a leg with 0/NaN and
    # fabricate a return at the boundary). MODEST moves (~10%): the vectorized convention is
    # constant-WEIGHT (daily rebalanced) while Nautilus holds fixed SHARES — the two diverge
    # for large directional moves (that gap is exactly what this check exists to measure), so
    # the tight-gap fidelity claim is only meaningful on small moves. LONGX rises, SHORTX falls.
    idx = pd.date_range("2023-01-02", periods=260, freq="B", tz="UTC")

    def _mk(lo: float, hi: float) -> pd.DataFrame:
        px = np.linspace(lo, hi, 260)
        return pd.DataFrame(
            {
                "ts": idx,
                "open": px,
                "high": px * 1.001,
                "low": px * 0.999,
                "close": px,
                "volume": 1e6,
            }
        )

    ts = pd.to_datetime(idx)
    weights = pd.DataFrame({"LONGX": pd.Series(0.1, index=ts), "SHORTX": pd.Series(-0.1, index=ts)})
    out = sampled_e2e_check(
        weights, {"LONGX": _mk(100.0, 110.0), "SHORTX": _mk(110.0, 100.0)}, top=1, fee_bps=10.0
    )
    assert set(out.table["side"]) == {"long", "short"}
    # the short leg profits in BOTH conventions (shorting a faller) — the sign is right.
    short_row = out.table[out.table["side"] == "short"].iloc[0]
    assert short_row["vector_cagr"] > 0 and short_row["e2e_cagr"] > 0
    # and on a modest move both engines agree to within the warn threshold.
    assert np.isfinite(out.median_gap_bps)
    assert abs(out.median_gap_bps) < 250.0
