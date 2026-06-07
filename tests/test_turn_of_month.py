"""Unit tests for the TurnOfMonth strategy.

Contract (per CLAUDE.md):
  - dtype / shape / UTC discipline
  - empty / NaN-heavy inputs do not crash
  - causality: the weight at bar t never depends on data after t
  - hand-verified TOM-window membership: defaults produce the
    Lakonishok-Smidt 1988 "last day of T-1 + first 3 of T" window.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.turn_of_month import TurnOfMonth, _tom_mask_from_index


def _trading_day_index(start: str, end: str) -> pd.DatetimeIndex:
    """US-equity-style trading day index (Mon-Fri only)."""
    return pd.bdate_range(start, end, tz="UTC")


def _flat_panel(idx: pd.DatetimeIndex, cols: list[str], price: float = 100.0) -> pd.DataFrame:
    return pd.DataFrame(price, index=idx, columns=cols, dtype=float)


# ---------------------- helper-function tests ----------------------


def test_tom_mask_default_window_is_4_days_per_month() -> None:
    """Default (1, 3) → for any full calendar month, exactly 4 in-window
    trading days: last of prior month + first 3 of current."""
    idx = _trading_day_index("2023-01-01", "2023-12-31")
    mask = _tom_mask_from_index(idx, days_before=1, days_after=3)
    months = mask.groupby([idx.year, idx.month]).sum()
    # First and last months can be clipped at the panel boundary; the
    # interior months must each contribute 1 (last_of_T) + 3 (first_of_T+1)
    # but those land in different months — so each interior month sees
    # exactly 1 + 3 = 4 in-window days.
    interior = months.iloc[1:-1]
    assert (interior == 4).all(), f"expected 4 in-window days per month, got {interior.values}"


def test_tom_mask_marks_last_day_of_prev_month() -> None:
    """Concrete check: 2023-01-31 (last trading day of Jan) must be in-window
    when days_before >= 1."""
    idx = _trading_day_index("2023-01-01", "2023-03-31")
    mask = _tom_mask_from_index(idx, days_before=1, days_after=0)
    # Jan 2023's last trading day is the 31st (Tuesday). It's the only Jan day flagged.
    jan_flags = mask[mask.index.month == 1]
    assert jan_flags.sum() == 1
    assert pd.Timestamp("2023-01-31", tz="UTC") in jan_flags[jan_flags].index


def test_tom_mask_marks_first_3_days_of_month() -> None:
    idx = _trading_day_index("2023-01-01", "2023-03-31")
    mask = _tom_mask_from_index(idx, days_before=0, days_after=3)
    # Feb 2023: first 3 trading days are Wed Feb 1, Thu Feb 2, Fri Feb 3.
    feb_in = mask[(mask.index.month == 2) & mask]
    assert list(feb_in.index.day[:3]) == [1, 2, 3]
    assert mask[(mask.index.month == 2)].sum() == 3


def test_tom_mask_zero_zero_raises() -> None:
    idx = _trading_day_index("2023-01-01", "2023-03-31")
    with pytest.raises(ValueError):
        _tom_mask_from_index(idx, days_before=-1, days_after=3)


def test_tom_mask_handles_short_month() -> None:
    """For a single-day month (clipped panel), the mask should not crash."""
    idx = pd.DatetimeIndex([pd.Timestamp("2023-02-01", tz="UTC")])
    mask = _tom_mask_from_index(idx, days_before=1, days_after=3)
    # The lone bar is both the first AND the last of its month → True.
    assert bool(mask.iloc[0])


# ----------------------- constructor tests ------------------------


def test_constructor_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TurnOfMonth(days_before=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(days_after=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(days_before=0, days_after=0)
    with pytest.raises(ValueError):
        TurnOfMonth(in_weight=1.5)
    with pytest.raises(ValueError):
        TurnOfMonth(out_weight=-0.1)
    with pytest.raises(ValueError):
        TurnOfMonth(in_weight=0.5, out_weight=0.8)  # out > in


# ----------------------- target_weights tests ----------------------


def test_target_weights_shape_and_dtype() -> None:
    idx = _trading_day_index("2023-01-01", "2023-12-31")
    cols = ["SPY", "QQQ", "IWM"]
    close = _flat_panel(idx, cols)
    w = TurnOfMonth().target_weights(close)
    assert w.shape == close.shape
    assert (w.dtypes == np.float64).all()
    assert list(w.columns) == cols


def test_target_weights_in_window_sum_to_one() -> None:
    """On in-window days with default in_weight=1.0 the row should sum
    to exactly 1.0 — fully invested, equal-weight across the basket."""
    idx = _trading_day_index("2023-01-01", "2023-06-30")
    cols = ["SPY", "QQQ", "IWM"]
    close = _flat_panel(idx, cols)
    strat = TurnOfMonth(days_before=1, days_after=3, in_weight=1.0, out_weight=0.0)
    w = strat.target_weights(close)
    mask = _tom_mask_from_index(idx, 1, 3)
    row_sum = w.sum(axis=1)
    assert np.allclose(row_sum[mask].values, 1.0)
    assert np.allclose(row_sum[~mask].values, 0.0)


def test_target_weights_equal_weight_within_basket() -> None:
    idx = _trading_day_index("2023-01-01", "2023-03-31")
    cols = ["SPY", "QQQ", "IWM", "TLT"]
    close = _flat_panel(idx, cols)
    w = TurnOfMonth().target_weights(close)
    mask = _tom_mask_from_index(idx, 1, 3)
    in_w = w[mask]
    # All non-zero entries should equal 1/4
    nonzero = in_w.values[in_w.values > 0]
    assert np.allclose(nonzero, 0.25)


def test_target_weights_skip_not_yet_listed_assets() -> None:
    """Leading NaN columns (asset not yet listed) must not receive weight."""
    idx = _trading_day_index("2023-01-01", "2023-06-30")
    cols = ["SPY", "QQQ"]
    close = pd.DataFrame(100.0, index=idx, columns=cols)
    # QQQ "starts trading" at 2023-04-01
    close.loc[close.index < pd.Timestamp("2023-04-01", tz="UTC"), "QQQ"] = np.nan
    w = TurnOfMonth().target_weights(close)
    mask = _tom_mask_from_index(idx, 1, 3)
    # Before QQQ listing: in-window rows should have 100% on SPY
    pre = w[mask & (w.index < pd.Timestamp("2023-04-01", tz="UTC"))]
    assert np.allclose(pre["SPY"].values, 1.0)
    assert np.allclose(pre["QQQ"].values, 0.0)
    # After QQQ listing: 50/50
    post = w[mask & (w.index >= pd.Timestamp("2023-04-01", tz="UTC"))]
    assert np.allclose(post["SPY"].values, 0.5)
    assert np.allclose(post["QQQ"].values, 0.5)


def test_target_weights_assets_subset() -> None:
    """The ``assets`` whitelist must restrict the basket to the listed cols."""
    idx = _trading_day_index("2023-01-01", "2023-06-30")
    close = _flat_panel(idx, ["SPY", "QQQ", "BND"])
    w = TurnOfMonth(assets=["SPY", "QQQ"]).target_weights(close)
    assert np.allclose(w["BND"].values, 0.0)
    # SPY+QQQ should still cover the full in-window allocation
    mask = _tom_mask_from_index(idx, 1, 3)
    assert np.allclose((w["SPY"] + w["QQQ"])[mask].values, 1.0)


def test_target_weights_no_lookahead() -> None:
    """Truncating the panel must leave the prefix of weights bit-identical."""
    idx = _trading_day_index("2022-01-01", "2024-12-31")
    cols = ["SPY", "QQQ"]
    rng = np.random.default_rng(0)
    close = pd.DataFrame(
        100 + np.cumsum(rng.normal(0, 1, (len(idx), len(cols))), axis=0),
        index=idx,
        columns=cols,
    )
    strat = TurnOfMonth()
    w_full = strat.target_weights(close)
    w_short = strat.target_weights(close.iloc[:400])
    pd.testing.assert_frame_equal(
        w_full.iloc[:400].reset_index(drop=True),
        w_short.reset_index(drop=True),
        check_names=False,
    )


def test_target_weights_out_weight_holds_basket_outside_window() -> None:
    idx = _trading_day_index("2023-01-01", "2023-06-30")
    close = _flat_panel(idx, ["SPY", "QQQ"])
    strat = TurnOfMonth(in_weight=1.0, out_weight=0.3)
    w = strat.target_weights(close)
    mask = _tom_mask_from_index(idx, 1, 3)
    out_rows = w[~mask].sum(axis=1)
    assert np.allclose(out_rows.values, 0.3)


def test_runs_under_portfolio_engine() -> None:
    """Full smoke test through PortfolioEngine. Synthetic in-window-only
    return regime should produce a positive equity curve."""
    from quant.backtest.portfolio_engine import PortfolioEngine

    idx = _trading_day_index("2020-01-01", "2024-12-31")
    cols = ["SPY", "QQQ"]
    mask = _tom_mask_from_index(idx, 1, 3)
    # +0.40% on in-window days, 0 elsewhere — a clean concentrated alpha.
    daily_ret = pd.Series(np.where(mask, 0.004, 0.0), index=idx)
    close = pd.DataFrame(
        {c: 100 * (1 + daily_ret).cumprod() for c in cols},
        index=idx,
    )
    strat = TurnOfMonth()
    w = strat.target_weights(close)
    engine = PortfolioEngine(init_cash=10_000, fees_bps=5.0, periods_per_year=252)
    res = engine.run(close, w)
    assert res.total_return > 0
    assert res.sharpe > 1.0
    assert np.isfinite(res.max_drawdown)


def test_close_index_must_be_datetime() -> None:
    """Integer-indexed close panel is invalid (no calendar to detect TOM)."""
    close = pd.DataFrame(100.0, index=range(200), columns=["SPY"], dtype=float)
    with pytest.raises(TypeError):
        TurnOfMonth().target_weights(close)
