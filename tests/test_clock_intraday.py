"""Intraday session helpers on top of the calendar abstraction. No network."""

from __future__ import annotations

import pandas as pd

from quant.core.clock import bars_per_year, session_mask


def test_bars_per_year_crypto_24x7() -> None:
    assert bars_per_year("24x7", "1m") == 1440 * 365
    assert bars_per_year("24x7", "1h") == 24 * 365
    assert bars_per_year("24x7", "1d") == 365


def test_bars_per_year_equity_rth() -> None:
    # XNYS regular session is 6.5h = 390 minutes over ~252 sessions/year.
    assert 248 <= bars_per_year("XNYS", "1d") <= 256
    assert 95_000 <= bars_per_year("XNYS", "1m") <= 100_000
    # 1h buckets per 6.5h session -> ~6-7 per session
    assert 1500 <= bars_per_year("XNYS", "1h") <= 1800


def test_session_mask_crypto_all_true() -> None:
    idx = pd.date_range("2024-01-03 00:00", periods=48, freq="30min", tz="UTC")
    mask = session_mask(idx, "24x7")
    assert mask.all()
    assert len(mask) == len(idx)


def test_session_mask_equity_keeps_rth_drops_overnight() -> None:
    # 2024-01-03 is a winter Wednesday: EST = UTC-5, so RTH 09:30-16:00 ET = 14:30-21:00 UTC.
    idx = pd.to_datetime(
        [
            "2024-01-03 13:00",  # 08:00 ET pre-market -> closed
            "2024-01-03 16:00",  # 11:00 ET -> open
            "2024-01-03 20:00",  # 15:00 ET -> open
            "2024-01-03 22:00",  # 17:00 ET after close -> closed
        ],
        utc=True,
    )
    mask = session_mask(idx, "XNYS")
    assert mask.tolist() == [False, True, True, False]


def test_session_mask_equity_drops_weekend() -> None:
    # 2024-01-06 is a Saturday -> no session at all.
    idx = pd.to_datetime(["2024-01-06 16:00"], utc=True)
    assert not session_mask(idx, "XNYS").iloc[0]
