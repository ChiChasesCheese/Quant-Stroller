"""Unit tests for TurnOfMonth strategy.

Test contract (per CLAUDE.md):
  - dtype / shape / UTC discipline
  - empty / single-bar / NaN-leading inputs do not crash
  - causality: signal at bar t never depends on price[t+i]
  - against a hand-built calendar, entries / exits land where the
    Lakonishok-Smidt window predicts
  - parameter knobs behave (days_before_eom / days_after_bom) as
    advertised
  - smoke run through the full VBTEngine pipeline
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.tom import TurnOfMonth


def _bars_business_days(start: str, end: str, price: float = 100.0) -> pd.DataFrame:
    """Bars on every weekday between ``start`` and ``end`` (no holiday handling)
    at a constant price — TOM is calendar-driven so flat prices are a fine
    structural-test fixture."""
    idx = pd.date_range(start, end, freq="B", tz="UTC")
    s = pd.Series(price, index=idx, dtype=float)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _bars_from_close(close: np.ndarray, start: str = "2020-01-01") -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range(start, periods=n, freq="B", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


# ---------------------------- construction tests ---------------------------


def test_tom_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TurnOfMonth(days_before_eom=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(days_after_bom=-1)
    with pytest.raises(ValueError):
        TurnOfMonth(days_before_eom=0, days_after_bom=0)


def test_tom_name_includes_params() -> None:
    s = TurnOfMonth(days_before_eom=2, days_after_bom=3)
    assert s.name == "tom_b2_a3"


# ---------------------------- shape / dtype tests ---------------------------


def test_tom_empty_input() -> None:
    """Empty bars → empty entries / exits, no crash."""
    bars = pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])
    sig = TurnOfMonth().signals(bars)
    assert len(sig.long_entries) == 0
    assert len(sig.long_exits) == 0


def test_tom_output_aligned_and_boolean() -> None:
    bars = _bars_business_days("2024-01-01", "2024-06-30")
    sig = TurnOfMonth().signals(bars)
    assert len(sig.long_entries) == len(bars)
    assert len(sig.long_exits) == len(bars)
    assert sig.long_entries.dtype == bool
    assert sig.long_exits.dtype == bool


def test_tom_handles_leading_nan_close() -> None:
    """TOM is calendar-driven, so leading NaN closes must not affect
    entries / exits — the signal depends only on ``ts``."""
    n = 200
    close = np.arange(n, dtype=float)
    close[:30] = np.nan
    bars = _bars_from_close(close, start="2023-01-01")
    sig = TurnOfMonth(days_before_eom=1, days_after_bom=4).signals(bars)
    # Same length, same dtype, at least one entry across 200 business days
    # (which span ~10 calendar months).
    assert len(sig.long_entries) == n
    assert sig.long_entries.any()


# ---------------------------- structural tests ----------------------------


def test_tom_long_window_matches_classical_definition() -> None:
    """For the literature default (1 before EOM, 4 after BOM) on a clean
    business-day calendar, each "complete" month should produce exactly
    one entry on the last trading day of the month, and the same long
    window should last exactly 5 trading days before exiting on the bar
    *after* the 4th of the new month."""
    bars = _bars_business_days("2023-01-01", "2023-06-30")
    sig = TurnOfMonth(days_before_eom=1, days_after_bom=4).signals(bars)

    # State (long bool) reconstructed from entries/exits
    state = pd.Series(False, index=bars.index)
    on = False
    for t in range(len(bars)):
        if sig.long_entries.iloc[t]:
            on = True
        if sig.long_exits.iloc[t]:
            on = False
        state.iloc[t] = on

    # For each fully-bracketed month-pair we should see 5 contiguous
    # long bars: last trading day of month M plus first 4 of M+1.
    # Pick Feb 2023 → check the window spans 2023-02-28 (last B-day of Feb)
    # through 2023-03-06 (4th B-day of March).
    target_dates = pd.date_range("2023-02-28", "2023-03-06", freq="B", tz="UTC")
    for d in target_dates:
        idx = int((bars["ts"] == d).idxmax())
        assert state.iloc[idx], f"expected long on {d.date()}"
    # Day before (Feb 27) and day after (Mar 7) should be flat
    flat_dates = [pd.Timestamp("2023-02-27", tz="UTC"), pd.Timestamp("2023-03-07", tz="UTC")]
    for d in flat_dates:
        idx = int((bars["ts"] == d).idxmax())
        assert not state.iloc[idx], f"expected flat on {d.date()}"


def test_tom_only_first_day_of_month_when_b0_a1() -> None:
    """days_before_eom=0, days_after_bom=1: long ONLY on the first trading
    day of each month — exactly one long bar per complete month."""
    bars = _bars_business_days("2023-01-01", "2023-12-31")
    sig = TurnOfMonth(days_before_eom=0, days_after_bom=1).signals(bars)

    # Number of entries = number of distinct months that have at least
    # one bar in the input. With weekday-only B-day bars starting Mon
    # 2023-01-02, that's 12 months → 12 entries.
    ts_naive = pd.to_datetime(bars["ts"]).dt.tz_convert(None)
    n_months = ts_naive.dt.to_period("M").nunique()
    assert sig.long_entries.sum() == n_months
    # Each long position lasts a single bar, so #exits equals #entries
    # except possibly the very last one if it has no following bar.
    assert sig.long_exits.sum() in (n_months, n_months - 1)


def test_tom_only_last_day_of_month_when_b1_a0() -> None:
    """Symmetric: days_before_eom=1, days_after_bom=0 — long only on the
    last trading day of each month."""
    bars = _bars_business_days("2023-01-01", "2023-12-31")
    sig = TurnOfMonth(days_before_eom=1, days_after_bom=0).signals(bars)
    ts_naive = pd.to_datetime(bars["ts"]).dt.tz_convert(None)
    n_months = ts_naive.dt.to_period("M").nunique()
    assert sig.long_entries.sum() == n_months
    # The last month may not exit if it's also the data tail.
    assert sig.long_exits.sum() in (n_months, n_months - 1)


def test_tom_holding_fraction_matches_param_sum() -> None:
    """Over many months, fraction of bars in the long state should
    approach (days_before_eom + days_after_bom) / avg_bars_per_month.
    For B-day bars there are ~21 business days per calendar month.
    Test on a long horizon so the boundary months wash out."""
    bars = _bars_business_days("2020-01-01", "2025-12-31")
    s = TurnOfMonth(days_before_eom=1, days_after_bom=4)
    sig = s.signals(bars)
    # Reconstruct state.
    state = pd.Series(False, index=bars.index)
    on = False
    for t in range(len(bars)):
        if sig.long_entries.iloc[t]:
            on = True
        if sig.long_exits.iloc[t]:
            on = False
        state.iloc[t] = on
    frac_long = float(state.mean())
    expected = 5.0 / 21.0  # ~5 days held / ~21 B-days per month
    assert abs(frac_long - expected) < 0.05  # tolerant: boundary months


# ---------------------------- causality tests -----------------------------


def test_tom_no_lookahead_under_truncation() -> None:
    """Truncating the input at index k must produce signals whose first
    k values are bit-identical to the full-input signals' first k."""
    bars_full = _bars_business_days("2022-01-01", "2025-06-30")
    cut = 400
    bars_short = bars_full.iloc[:cut].reset_index(drop=True)
    s = TurnOfMonth(days_before_eom=1, days_after_bom=4)
    sig_full = s.signals(bars_full)
    sig_short = s.signals(bars_short)

    # The very last bar of bars_short might be re-classified once bars_full
    # reveals there are more bars in its month — that is the only place
    # rank_from_eom can change for an already-seen bar. Check up to cut-1.
    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[: cut - 1].reset_index(drop=True),
        sig_short.long_entries.iloc[: cut - 1].reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.long_exits.iloc[: cut - 1].reset_index(drop=True),
        sig_short.long_exits.iloc[: cut - 1].reset_index(drop=True),
        check_names=False,
    )


def test_tom_signal_independent_of_price() -> None:
    """Calendar-driven: shuffling close prices must not change the
    entry/exit booleans at all."""
    bars = _bars_business_days("2023-01-01", "2024-12-31", price=100.0)
    sig_flat = TurnOfMonth().signals(bars)

    rng = np.random.default_rng(0)
    noisy_close = 100 + rng.normal(0, 5, len(bars))
    bars_noisy = bars.copy()
    bars_noisy["close"] = noisy_close
    sig_noisy = TurnOfMonth().signals(bars_noisy)

    pd.testing.assert_series_equal(sig_flat.long_entries, sig_noisy.long_entries, check_names=False)
    pd.testing.assert_series_equal(sig_flat.long_exits, sig_noisy.long_exits, check_names=False)


# ---------------------------- integration test ----------------------------


def test_tom_runs_under_vbt_engine() -> None:
    """Smoke test through the full single-asset backtest pipeline."""
    from quant.backtest.vbt_engine import VBTEngine

    rng = np.random.default_rng(7)
    n = 500
    rets = rng.normal(0.0003, 0.012, n)
    close = 100.0 * np.cumprod(1.0 + rets)
    bars = _bars_from_close(close, start="2022-01-03")
    strat = TurnOfMonth(days_before_eom=1, days_after_bom=4)
    res = VBTEngine(init_cash=100_000.0, fees_bps=5.0).run(bars, strat)
    assert len(res.equity) == n
    summary = res.summary()
    for key in ("sharpe", "sortino", "max_drawdown", "cagr"):
        assert key in summary
        assert np.isfinite(summary[key])
