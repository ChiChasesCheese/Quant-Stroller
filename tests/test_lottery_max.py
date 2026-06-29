"""Tests for the MAX-effect (Bali-Cakici-Whitelaw 2011) lottery alpha + strategy."""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.lottery import MaxReturn
from quant.strategy.max_lottery_avoid import MaxLotteryAvoid


def _bars(returns: list[float], start: str = "2024-01-01") -> pd.DataFrame:
    idx = pd.date_range(start, periods=len(returns) + 1, freq="D", tz="UTC")
    close = pd.Series(100.0, index=idx, dtype=float)
    for i, r in enumerate(returns, start=1):
        close.iloc[i] = close.iloc[i - 1] * (1.0 + r)
    return pd.DataFrame(
        {
            "ts": idx,
            "open": close.values,
            "high": close.values,
            "low": close.values,
            "close": close.values,
            "volume": 1.0,
        }
    ).reset_index(drop=True)


def _close_panel(
    returns_by_name: dict[str, list[float]], start: str = "2010-01-01"
) -> pd.DataFrame:
    n = max(len(rs) for rs in returns_by_name.values())
    idx = pd.date_range(start, periods=n + 1, freq="B", tz="UTC")
    out: dict[str, pd.Series] = {}
    for name, rs in returns_by_name.items():
        close = pd.Series(100.0, index=idx, dtype=float)
        for i, r in enumerate(rs, start=1):
            close.iloc[i] = close.iloc[i - 1] * (1.0 + r)
        out[name] = close
    return pd.DataFrame(out)


# ---------------------------------------------------------------------------
# MaxReturn factor
# ---------------------------------------------------------------------------


def test_max_return_name_and_window() -> None:
    f = MaxReturn(window=21)
    assert f.name == "max_return_21"
    assert f.window == 21


def test_max_return_invalid_window() -> None:
    try:
        MaxReturn(window=1)
    except ValueError:
        return
    raise AssertionError("window=1 should raise")


def test_max_return_matches_hand_calc() -> None:
    # 5 returns; max-over-window-3 picks the largest in each trailing 3-step group.
    returns = [0.01, -0.02, 0.05, 0.00, -0.01]
    bars = _bars(returns)
    s = MaxReturn(window=3).compute(bars)
    # ret[1..5] = [0.01, -0.02, 0.05, 0.00, -0.01]; the first valid MAX is at idx 3
    # (needs 3 returns), so MAX[3] = max(0.01, -0.02, 0.05) = 0.05; MAX[4] = max(-0.02, 0.05, 0.00) = 0.05;
    # MAX[5] = max(0.05, 0.00, -0.01) = 0.05.
    assert np.isnan(s.iloc[2])  # need 3 valid returns; only 2 ready
    assert abs(s.iloc[3] - 0.05) < 1e-9
    assert abs(s.iloc[4] - 0.05) < 1e-9
    # idx 5 covers ret[3..5] = [0.05, 0.00, -0.01] -> max == 0.05
    assert abs(s.iloc[5] - 0.05) < 1e-9


def test_max_return_handles_nan_returns() -> None:
    bars = _bars([0.0] * 10)
    bars.loc[3:5, "close"] = np.nan
    s = MaxReturn(window=5).compute(bars)
    # Despite mid-series NaN, the factor returns a Series of the right length.
    assert len(s) == len(bars)


def test_max_return_truncation_invariant() -> None:
    """The classical lookahead test: the factor value at bar t must be identical
    whether the full series or the prefix [:t+1] is passed."""
    returns = [0.01, -0.02, 0.05, 0.00, -0.01, 0.03, 0.02, -0.04, 0.01, 0.00]
    bars_full = _bars(returns)
    s_full = MaxReturn(window=4).compute(bars_full)
    # Run with a strict prefix; the value at the prefix's last index must match.
    for cut in range(6, len(bars_full)):
        bars_prefix = bars_full.iloc[: cut + 1].reset_index(drop=True)
        s_prefix = MaxReturn(window=4).compute(bars_prefix)
        v_full = s_full.iloc[cut]
        v_prefix = s_prefix.iloc[cut]
        # Either both NaN, or both equal.
        if pd.isna(v_full):
            assert pd.isna(v_prefix)
        else:
            assert v_full == v_prefix


def test_max_return_empty_returns() -> None:
    # Empty bars (no rows beyond the initial closes) -> all NaN factor.
    idx = pd.date_range("2024-01-01", periods=3, freq="D", tz="UTC")
    bars = pd.DataFrame(
        {
            "ts": idx,
            "open": 100.0,
            "high": 100.0,
            "low": 100.0,
            "close": 100.0,
            "volume": 1.0,
        }
    )
    s = MaxReturn(window=5).compute(bars)
    assert len(s) == 3
    assert s.isna().all()


# ---------------------------------------------------------------------------
# MaxLotteryAvoid strategy
# ---------------------------------------------------------------------------


def test_strategy_construct_validation() -> None:
    for kwargs in (
        {"max_window": 1},
        {"keep_frac": 0.0},
        {"keep_frac": 1.0},
        {"holding_period": 0},
        {"max_window": 5, "min_valid_history": 2},
    ):
        try:
            MaxLotteryAvoid(**kwargs)  # type: ignore[arg-type]
        except ValueError:
            continue
        raise AssertionError(f"expected ValueError for {kwargs}")


def test_target_weights_shape_and_sum() -> None:
    # 5 names, 80 bars, identical returns except one has a single spike.
    n = 80
    base = [0.001] * n
    spike = base.copy()
    spike[40] = 0.30  # huge lottery-like return mid-series
    panel = _close_panel(
        {
            "A": base,
            "B": base,
            "C": base,
            "D": base,
            "LOTTO": spike,
        }
    )
    w = MaxLotteryAvoid(max_window=21, keep_frac=0.6, holding_period=5).target_weights(panel)
    assert w.shape == panel.shape
    assert ((w.sum(axis=1) <= 1.0 + 1e-9) & (w.sum(axis=1) >= -1e-9)).all()
    # The LOTTO name has the highest MAX once the window covers the spike;
    # with keep_frac=0.6, it should be dropped (rank > 3 out of 5) for a window
    # of bars right after the spike.
    post_spike = w.iloc[50]
    assert post_spike["LOTTO"] == 0.0


def test_target_weights_no_lookahead() -> None:
    """Truncation invariance for the cross-sectional weights."""
    rng = np.random.default_rng(0)
    panel = _close_panel({f"S{i}": list(rng.normal(0.0005, 0.02, size=120)) for i in range(8)})
    strat = MaxLotteryAvoid(max_window=21, keep_frac=0.6, holding_period=5)
    w_full = strat.target_weights(panel)
    cut = 90
    w_prefix = strat.target_weights(panel.iloc[: cut + 1])
    # weights at the prefix's last index must match the full-history weights.
    pd.testing.assert_series_equal(
        w_full.iloc[cut], w_prefix.iloc[cut], check_names=False, atol=1e-12
    )


def test_target_weights_empty_panel() -> None:
    panel = pd.DataFrame(
        index=pd.date_range("2024-01-01", periods=10, freq="B", tz="UTC"),
        columns=["A", "B"],
        dtype=float,
    )
    w = MaxLotteryAvoid(max_window=2, keep_frac=0.5, holding_period=1).target_weights(panel)
    # No valid history -> no weights anywhere.
    assert (w.fillna(0.0) == 0.0).all().all()


def test_target_weights_with_nan_columns() -> None:
    """A name that comes online mid-sample shouldn't pollute the rank."""
    n = 80
    panel = _close_panel(
        {
            "A": [0.001] * n,
            "B": [0.001] * n,
            "C": [0.001] * n,
            "D": [0.001] * n,
        }
    )
    # Make column D NaN for the first 30 bars (recent IPO).
    panel.iloc[:30, panel.columns.get_loc("D")] = np.nan
    strat = MaxLotteryAvoid(max_window=21, keep_frac=0.5, holding_period=5, min_valid_history=30)
    w = strat.target_weights(panel)
    # D is ineligible in the very early bars (insufficient history); its weight there is 0.
    assert w.iloc[15]["D"] == 0.0
    # After 30+max_window bars it can participate.
    assert w.iloc[-1].sum() > 0
