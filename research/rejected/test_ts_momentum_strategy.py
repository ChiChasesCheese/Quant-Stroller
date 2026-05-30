"""Tests for the rejected TSMomentum strategy.

Preserved as a reference for future portfolio-level revival of this signal.
Not run by the project pytest suite (lives under research/rejected/, which
is outside the ``tests/`` root). To execute manually::

    uv run pytest research/rejected/test_ts_momentum_strategy.py -q

The strategy module ``ts_momentum_strategy`` sits in this same folder.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from ts_momentum_strategy import TSMomentum


def _flat_bars(n: int = 300, price: float = 100.0) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(price, index=idx, dtype=float)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def _bars_from_close(close: np.ndarray) -> pd.DataFrame:
    n = len(close)
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    s = pd.Series(close.astype(float), index=idx)
    return pd.DataFrame(
        {"ts": idx, "open": s, "high": s, "low": s, "close": s, "volume": 1.0}
    ).reset_index(drop=True)


def test_tsmom_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        TSMomentum(lookbacks=())
    with pytest.raises(ValueError):
        TSMomentum(lookbacks=(1, 21))
    with pytest.raises(ValueError):
        TSMomentum(lookbacks=(21, 63), entry_votes=0)
    with pytest.raises(ValueError):
        TSMomentum(lookbacks=(21, 63), entry_votes=3)
    with pytest.raises(ValueError):
        TSMomentum(lookbacks=(21, 63), entry_votes=2, exit_votes=2)
    with pytest.raises(ValueError):
        TSMomentum(lookbacks=(21, 63), entry_votes=2, exit_votes=-1)


def test_tsmom_name_encodes_params() -> None:
    s = TSMomentum(lookbacks=(21, 63, 126, 252), entry_votes=3, exit_votes=2)
    assert s.name == "tsmom_lk21_63_126_252_e3_x2"


def test_tsmom_flat_price_no_signals() -> None:
    strat = TSMomentum(lookbacks=(5, 10, 20, 50), entry_votes=3, exit_votes=2)
    sig = strat.signals(_flat_bars(200))
    assert not sig.long_entries.any()
    assert not sig.long_exits.any()
    assert sig.long_entries.dtype == bool
    assert sig.long_exits.dtype == bool


def test_tsmom_short_input_no_crash() -> None:
    strat = TSMomentum(lookbacks=(21, 63, 126, 252))
    sig = strat.signals(_flat_bars(50))
    assert len(sig.long_entries) == 50
    assert len(sig.long_exits) == 50
    assert not sig.long_entries.any()


def test_tsmom_handles_leading_nan_close() -> None:
    rng = np.random.default_rng(1)
    n = 600
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    close[:80] = np.nan
    bars = _bars_from_close(close)
    sig = TSMomentum(lookbacks=(21, 63, 126), entry_votes=2, exit_votes=1).signals(bars)
    assert len(sig.long_entries) == n
    assert not sig.long_entries.iloc[:80].any()


def test_tsmom_enters_on_persistent_uptrend() -> None:
    lookbacks = (21, 63, 126, 252)
    n = 500
    close = np.linspace(100.0, 200.0, n)
    bars = _bars_from_close(close)
    strat = TSMomentum(lookbacks=lookbacks, entry_votes=3, exit_votes=2)
    sig = strat.signals(bars)
    assert sig.long_entries.sum() == 1
    assert sig.long_exits.sum() == 0
    first_entry = int(sig.long_entries[sig.long_entries].index[0])
    third_shortest = sorted(lookbacks)[strat.entry_votes - 1]
    assert first_entry == third_shortest + 1


def test_tsmom_exits_on_downtrend_after_entry() -> None:
    n_up = 400
    n_dn = 400
    close = np.r_[
        np.linspace(100, 200, n_up),
        np.linspace(200, 100, n_dn),
    ]
    bars = _bars_from_close(close)
    strat = TSMomentum(lookbacks=(21, 63, 126, 252), entry_votes=3, exit_votes=2)
    sig = strat.signals(bars)
    assert sig.long_entries.sum() == 1
    assert sig.long_exits.sum() == 1
    entry_idx = int(sig.long_entries[sig.long_entries].index[0])
    exit_idx = int(sig.long_exits[sig.long_exits].index[0])
    assert exit_idx > entry_idx
    assert exit_idx > n_up


def test_tsmom_hysteresis_keeps_state_in_dead_band() -> None:
    lookbacks = (5, 10, 20, 40)
    strict = TSMomentum(lookbacks=lookbacks, entry_votes=3, exit_votes=2)
    no_hyst = TSMomentum(lookbacks=lookbacks, entry_votes=2, exit_votes=1)
    close_up = np.linspace(100.0, 200.0, 200)
    close_flat = np.full(200, 200.0)
    close_dn = np.linspace(200.0, 80.0, 200)
    close = np.r_[close_up, close_flat, close_dn]
    bars = _bars_from_close(close)
    sig_s = strict.signals(bars)
    sig_h = no_hyst.signals(bars)
    assert sig_s.long_entries.sum() >= 1
    assert sig_h.long_entries.sum() >= 1
    assert sig_s.long_exits.sum() >= 1
    assert sig_h.long_exits.sum() >= 1
    s_changes = int(sig_s.long_entries.sum() + sig_s.long_exits.sum())
    h_changes = int(sig_h.long_entries.sum() + sig_h.long_exits.sum())
    assert s_changes <= h_changes


def test_tsmom_no_lookahead() -> None:
    rng = np.random.default_rng(3)
    n = 800
    close = 100 + np.cumsum(rng.normal(0, 1, n))
    bars_full = _bars_from_close(close)
    bars_short = bars_full.iloc[:600].reset_index(drop=True)
    strat = TSMomentum(lookbacks=(21, 63, 126, 252), entry_votes=3, exit_votes=2)
    sig_full = strat.signals(bars_full)
    sig_short = strat.signals(bars_short)
    pd.testing.assert_series_equal(
        sig_full.long_entries.iloc[:600].reset_index(drop=True),
        sig_short.long_entries.reset_index(drop=True),
        check_names=False,
    )
    pd.testing.assert_series_equal(
        sig_full.long_exits.iloc[:600].reset_index(drop=True),
        sig_short.long_exits.reset_index(drop=True),
        check_names=False,
    )


def test_tsmom_two_horizon_canonical() -> None:
    close = np.r_[
        np.linspace(100, 200, 300),
        np.linspace(200, 100, 300),
    ]
    bars = _bars_from_close(close)
    strat = TSMomentum(lookbacks=(21, 63), entry_votes=2, exit_votes=1)
    sig = strat.signals(bars)
    assert sig.long_entries.sum() == 1
    assert sig.long_exits.sum() == 1
    entry_idx = int(sig.long_entries[sig.long_entries].index[0])
    exit_idx = int(sig.long_exits[sig.long_exits].index[0])
    assert exit_idx > entry_idx
    assert exit_idx > 300
