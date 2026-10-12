"""IB raw-zone reader (``quant.data.raw_ib``) + the pure helpers of ``research/ib_archive.py``.

The reader is tested against a parquet written the way the archiver writes it (vendor-verbatim
IB rows + a UTC ``ts``), so the two halves of the seam are checked against the same shape. The
archiver helpers are loaded from the script file: research scripts are not a package.
"""

from __future__ import annotations

import importlib.util
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from quant.data import raw_ib

REPO = Path(__file__).resolve().parents[2]


def _load_archiver():
    spec = importlib.util.spec_from_file_location("ib_archive", REPO / "research" / "ib_archive.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # ``@dataclass`` resolves annotations via sys.modules
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def fx_root(tmp_path: Path) -> Path:
    """A raw root with EURUSD 1d MIDPOINT/BID/ASK archived the way the archiver writes them."""
    base = tmp_path / "raw" / "ib" / "forex" / "EURUSD" / "1d"
    base.mkdir(parents=True)
    ts = pd.to_datetime(["20240102", "20240103", "20240103", "20240104"], format="%Y%m%d", utc=True)
    for what, px in (("MIDPOINT", 1.10), ("BID", 1.0999), ("ASK", 1.1001)):
        pd.DataFrame(
            {
                "date": ["20240102", "20240103", "20240103", "20240104"],
                "open": px,
                "high": px + 0.001,
                "low": px - 0.001,
                "close": [px, px, px + 0.0002, px],  # dup date w/ vendor revision
                "volume": -1.0,
                "wap": -1.0,
                "barCount": -1,
                "ts": ts,
            }
        ).to_parquet(base / f"{what}.parquet", index=False)
    return tmp_path


def test_bars_contract_and_sentinel_volume(fx_root: Path) -> None:
    df = raw_ib.ib_forex_bars("EURUSD", root=fx_root)
    assert list(df.columns) == ["ts", "open", "high", "low", "close", "volume"]
    assert str(df["ts"].dt.tz) == "UTC"
    assert df["ts"].is_monotonic_increasing and df["ts"].is_unique
    assert len(df) == 3  # duplicate ts collapsed, later row (vendor revision) kept
    assert df.loc[
        df["ts"] == pd.Timestamp("2024-01-03", tz="UTC"), "close"
    ].item() == pytest.approx(1.1002)
    assert (df["volume"] == 0.0).all()  # IB's -1 sentinel is not a quantity


def test_window_and_missing(fx_root: Path) -> None:
    df = raw_ib.ib_forex_bars("EURUSD", root=fx_root, start="2024-01-03", end="2024-01-03")
    assert len(df) == 1
    assert raw_ib.ib_forex_bars("GBPUSD", root=fx_root).empty
    assert raw_ib.ib_forex_bars("EURUSD", timeframe="1h", root=fx_root).empty
    assert raw_ib.ib_forex_pairs(root=fx_root) == ["EURUSD"]
    assert raw_ib.ib_forex_pairs(root=fx_root / "nowhere") == []


def test_spread_bps(fx_root: Path) -> None:
    sp = raw_ib.ib_forex_spread("EURUSD", root=fx_root)
    assert list(sp.columns) == ["ts", "bid", "ask", "spread_bps"]
    assert len(sp) == 3
    # 2 pips on 1.10 ≈ 1.82 bps
    assert sp["spread_bps"].iloc[0] == pytest.approx(0.0002 / 1.1 * 1e4, rel=1e-6)
    assert raw_ib.ib_forex_spread("GBPUSD", root=fx_root).empty


def test_archiver_contract_fields() -> None:
    m = _load_archiver()
    assert m.fx_contract_fields("usdjpy") == {
        "symbol": "USD",
        "currency": "JPY",
        "secType": "CASH",
        "exchange": "IDEALPRO",
    }
    with pytest.raises(ValueError):
        m.fx_contract_fields("EUR/USD")
    assert len(m.FX_PAIRS) == 14 and len(set(m.FX_PAIRS)) == 14


def test_archiver_hourly_paging_covers_head() -> None:
    m = _load_archiver()
    now = datetime(2026, 8, 17, tzinfo=UTC)
    head = datetime(2005, 3, 9, tzinfo=UTC)
    ends = m.hourly_end_stamps(head, now, step=timedelta(days=730))
    assert ends[0] == ""  # first page ends "now" in IB's empty-string form
    assert ends[1] == "20240817-00:00:00"
    # last page's window start reaches the head: pages * step >= span
    assert len(ends) * timedelta(days=730) >= now - head
    assert m.hourly_end_stamps(now - timedelta(days=10), now) == [""]


def test_archiver_bars_frame_daily_vs_intraday() -> None:
    m = _load_archiver()
    daily = m.bars_frame(
        [{"date": "20240102", "close": 1.0}, {"date": "20240102", "close": 1.0}], intraday=False
    )
    assert len(daily) == 1 and daily["ts"].iloc[0] == pd.Timestamp("2024-01-02", tz="UTC")
    intra = m.bars_frame(
        [{"date": "1755551700", "close": 1.0}, {"date": "1755548100", "close": 1.0}], intraday=True
    )
    assert list(intra["ts"]) == [
        pd.Timestamp(1755548100, unit="s", tz="UTC"),
        pd.Timestamp(1755551700, unit="s", tz="UTC"),
    ]
    assert m.bars_frame([], intraday=True).empty
