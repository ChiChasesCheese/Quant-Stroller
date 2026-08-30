"""NVDA-class adj divergence diagnosis — hermetic (qs-thq).

Locates *why* two adjusted closes disagree on returns: dividend-like periodic
spikes vs a mid-history policy drift cluster (the 2016-05 FMP class) vs a
one-shot split-ratio mismatch. Also detects mixed OHLC/close adjustment axes
in a single bars frame (baseline_cache NVDA symptom).

The code under test lives in ``research/adj_diagnostics.py`` (moved out of
``quant.data.reconcile`` at qs-6yyk.22 — zero ``src/`` consumers), loaded here the
same way ``tests/experiment/test_seeds_screen_parity.py`` loads ``research/seeds_battery.py``.
"""

from __future__ import annotations

import importlib.util
import sys

import numpy as np
import pandas as pd
import pytest

from tests.conftest import REPO_ROOT


def _load_adj_diagnostics():  # type: ignore[no-untyped-def]
    path = REPO_ROOT / "research" / "adj_diagnostics.py"
    spec = importlib.util.spec_from_file_location("adj_diagnostics", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    # frozen dataclasses need their module registered in sys.modules before exec —
    # `from __future__ import annotations` defers dataclass field-type resolution to a
    # sys.modules[cls.__module__] lookup that a bare module_from_spec() has not set up yet.
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


_adj = _load_adj_diagnostics()
check_split_boundary = _adj.check_split_boundary
diagnose_adj_divergence = _adj.diagnose_adj_divergence
ohlc_close_adj_consistency = _adj.ohlc_close_adj_consistency


def _bars(returns: list[float], start: str = "2016-01-04") -> pd.DataFrame:
    dates = pd.bdate_range(start, periods=len(returns) + 1, tz="UTC")
    close = [100.0]
    for r in returns:
        close.append(close[-1] * (1.0 + r))
    return pd.DataFrame({"ts": dates, "close": close})


_CLEAN = [0.001, -0.002, 0.003, -0.001, 0.002] * 20  # 100 return days


def test_agreeing_series_diagnosis_is_empty() -> None:
    a = _bars(_CLEAN)
    d = diagnose_adj_divergence(a, a.copy(), left="eodhd", right="yahoo", symbol="NVDA")
    assert d.n_divergent == 0
    assert d.clusters == []
    assert d.first_divergent is None
    assert "agree" in d.summary.lower() or "no divergence" in d.summary.lower()


def test_dividend_like_periodic_spikes_classified() -> None:
    # Same path, but every ~63 business days one source injects a ~2% phantom return
    # (classic dividend-adjustment policy mismatch).
    polluted = list(_CLEAN)
    for i in (20, 83):
        polluted[i] += 0.02
    d = diagnose_adj_divergence(
        _bars(_CLEAN), _bars(polluted), left="eodhd", right="fmp", symbol="NVDA"
    )
    assert d.n_divergent >= 2
    assert d.first_divergent is not None
    assert any(c.hypothesis == "dividend_like" for c in d.clusters)


def test_mid_history_policy_drift_cluster_classified() -> None:
    # From index 40 onward, every return day differs by ~50 bps — the NVDA↔FMP
    # 2016-05 class (dense cluster after a start date, not sparse ex-div spikes).
    polluted = list(_CLEAN)
    for i in range(40, len(polluted)):
        polluted[i] += 0.005
    d = diagnose_adj_divergence(
        _bars(_CLEAN, start="2016-01-04"),
        _bars(polluted, start="2016-01-04"),
        left="eodhd",
        right="fmp",
        symbol="NVDA",
        gap_days=5,
    )
    assert d.n_divergent >= 50
    assert d.first_divergent is not None
    # first divergence lands around the drift onset (~2016-03)
    assert d.first_divergent >= "2016-02-01"
    assert any(c.hypothesis == "level_policy_drift" for c in d.clusters)
    drift = next(c for c in d.clusters if c.hypothesis == "level_policy_drift")
    assert drift.n_days >= 40


def test_split_ratio_mismatch_one_shot_classified() -> None:
    # One large phantom return (~75% = forgetting a 4:1 on one side), then agree again.
    polluted = list(_CLEAN)
    polluted[30] += 0.75
    d = diagnose_adj_divergence(
        _bars(_CLEAN), _bars(polluted), left="eodhd", right="yahoo", symbol="NVDA"
    )
    assert d.n_divergent >= 1
    assert any(c.hypothesis == "split_ratio_mismatch" for c in d.clusters)


def test_ohlc_close_mixed_adj_axes_detected() -> None:
    # Historical OHLC unadjusted, close fully split-adjusted (x40), recent bars consistent.
    n = 80
    idx = pd.bdate_range("2016-01-04", periods=n, tz="UTC")
    # first 60: raw OHLC ~40, close ~1; last 20: both ~40
    ohlc = np.concatenate([np.full(60, 40.0), np.full(20, 40.0)])
    close = np.concatenate([np.full(60, 1.0), np.full(20, 40.0)])
    bars = pd.DataFrame(
        {
            "ts": idx,
            "open": ohlc,
            "high": ohlc * 1.01,
            "low": ohlc * 0.99,
            "close": close,
            "volume": np.full(n, 1e6),
        }
    )
    rep = ohlc_close_adj_consistency(bars)
    assert rep["mixed_adj_axes"] is True
    assert rep["historical_median_ratio"] == pytest.approx(1.0 / 40.0, rel=0.05)
    assert abs(rep["recent_median_ratio"] - 1.0) < 0.05


def test_ohlc_close_consistent_bars_not_flagged() -> None:
    n = 40
    idx = pd.bdate_range("2024-01-02", periods=n, tz="UTC")
    close = np.linspace(100.0, 120.0, n)
    bars = pd.DataFrame(
        {
            "ts": idx,
            "open": close,
            "high": close * 1.01,
            "low": close * 0.99,
            "close": close,
            "volume": np.full(n, 1e6),
        }
    )
    rep = ohlc_close_adj_consistency(bars)
    assert rep["mixed_adj_axes"] is False


def test_ohlc_close_ratio_climb_without_full_heal_still_mixed() -> None:
    # baseline-NVDA shape: hist ~1/40, later window ~1/10 (one split absorbed, not all).
    n = 80
    idx = pd.bdate_range("2016-01-04", periods=n, tz="UTC")
    ohlc = np.full(n, 40.0)
    close = np.concatenate([np.full(60, 1.0), np.full(20, 4.0)])  # 1/40 → 1/10
    bars = pd.DataFrame(
        {
            "ts": idx,
            "open": ohlc,
            "high": ohlc * 1.01,
            "low": ohlc * 0.99,
            "close": close,
            "volume": np.full(n, 1e6),
        }
    )
    rep = ohlc_close_adj_consistency(bars)
    assert rep["mixed_adj_axes"] is True
    assert abs(rep["recent_median_ratio"] - 0.1) < 0.02


# ---------------------------------------------------------------------------
# check_split_boundary — ground truth vs a public split fact (qs-thq)
# ---------------------------------------------------------------------------


def test_correctly_adjusted_series_is_consistent_at_split_date() -> None:
    # A properly split-adjusted close is continuous: no trace of the 10:1 ratio at all.
    bars = _bars(_CLEAN, start="2024-05-01")
    rep = check_split_boundary(bars, date="2024-06-10", factor=10.0)
    assert rep.consistent is True
    assert rep.max_abs_ret_window is not None
    assert rep.max_abs_ret_window < 0.20


def test_unadjusted_crossing_is_flagged_inconsistent() -> None:
    # Simulate a vendor that forgot to fold a 10:1 split: raw print divides by 10 on the day.
    dates = pd.bdate_range("2024-05-01", periods=41, tz="UTC")
    close = [100.0 + 0.1 * i for i in range(41)]
    split_i = 20  # 2024-06-10 lands near here given bdate_range from 2024-05-01
    for i in range(split_i, len(close)):
        close[i] = close[i] / 10.0
    bars = pd.DataFrame({"ts": dates, "close": close})
    rep = check_split_boundary(bars, date=str(dates[split_i].date()), factor=10.0)
    assert rep.consistent is False
    assert rep.max_abs_ret_window is not None
    assert rep.max_abs_ret_window > 0.5


def test_no_bars_in_window_reports_inconclusive() -> None:
    bars = _bars(_CLEAN, start="2016-01-04")
    rep = check_split_boundary(bars, date="2024-06-10", factor=10.0)
    assert rep.consistent is False
    assert rep.max_abs_ret_window is None
    assert "cannot check" in rep.note
