"""shared_intraday — reader contract for ``us.intraday_1h_shared`` (qs-a1kv).

Pins the three normalizations the contract's hazards demand: UTC ``ts`` + New-York
``session_date``, the 16:00 closing print dropped, and split adjustment taken from the daily
vendor scale of the bar's session date (bars with no daily basis are dropped, not guessed).
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from quant.data.shared_intraday import (
    BAR_COLS,
    SHARED_ROOT_ENV,
    shared_eodhd_root,
    shared_intraday_1h_bars,
    shared_intraday_1h_panels,
)


def _hourly(day: str, opens: list[float]) -> list[dict[str, object]]:
    """Seven regular-session bars (EDT, UTC-4) + the zero-range 16:00 closing print."""
    rows: list[dict[str, object]] = []
    for i, px in enumerate(opens):
        ts = pd.Timestamp(f"{day} 13:30", tz="UTC") + pd.Timedelta(hours=i)
        rows.append(
            {
                "datetime": ts.strftime("%Y-%m-%d %H:%M:%S"),
                "open": px,
                "high": px + 1,
                "low": px - 1,
                "close": px + 0.5,
                "volume": 1000.0,
            }
        )
    last = opens[-1] + 0.5
    rows.append(
        {
            "datetime": f"{day} 20:00:00",
            "open": last,
            "high": last,
            "low": last,
            "close": last,
            "volume": float("nan"),
        }
    )
    return rows


@pytest.fixture()
def roots(tmp_path: Path) -> tuple[Path, Path]:
    shared = tmp_path / "shared"
    (shared / "intraday" / "1h" / "US").mkdir(parents=True)
    rows = _hourly("2024-06-07", [1200.0] * 7) + _hourly("2024-06-10", [120.0] * 7)
    # shuffled + one duplicate: the reader must sort and de-duplicate on ts
    df = pd.DataFrame(rows[::-1] + rows[:1])
    df.to_parquet(shared / "intraday" / "1h" / "US" / "SPLT.parquet")

    raw = tmp_path / "raw_root"
    (raw / "raw" / "eodhd" / "eod" / "US").mkdir(parents=True)
    # 10:1 split effective 2024-06-10: the pre-split day's adjusted_close is close/10
    pd.DataFrame(
        {
            "date": ["2024-06-07", "2024-06-10"],
            "open": [1200.0, 120.0],
            "high": [1210.0, 121.0],
            "low": [1190.0, 119.0],
            "close": [1200.0, 120.0],
            "adjusted_close": [120.0, 120.0],
            "volume": [1e6, 1e7],
        }
    ).to_parquet(raw / "raw" / "eodhd" / "eod" / "US" / "SPLT.parquet")
    return shared, raw


def test_unadjusted_read_normalizes_time_and_drops_the_closing_print(
    roots: tuple[Path, Path],
) -> None:
    shared, _ = roots
    bars = shared_intraday_1h_bars("SPLT", root=shared, adjust=False)
    assert list(bars.columns) == BAR_COLS
    assert len(bars) == 14  # 2 days x 7 bars; closing prints + the duplicate are gone
    assert bars["ts"].is_monotonic_increasing and bars["ts"].dt.tz is not None
    assert bars["volume"].notna().all()
    first = bars.iloc[0]
    assert first["ts"] == pd.Timestamp("2024-06-07 13:30", tz="UTC")
    assert first["session_date"] == pd.Timestamp("2024-06-07")
    assert first["open"] == 1200.0  # raw basis: the split step is still in the series


def test_adjust_applies_the_daily_vendor_scale_by_session_date(roots: tuple[Path, Path]) -> None:
    shared, raw = roots
    bars = shared_intraday_1h_bars("SPLT", root=shared, raw_root=raw)
    pre = bars[bars["session_date"] == pd.Timestamp("2024-06-07")]
    post = bars[bars["session_date"] == pd.Timestamp("2024-06-10")]
    assert pre["open"].tolist() == pytest.approx([120.0] * 7)
    assert pre["high"].tolist() == pytest.approx([120.1] * 7)
    assert post["open"].eq(120.0).all()
    assert bars["volume"].eq(1000.0).all()  # share counts stay raw, as in raw_bars


def test_bars_without_a_daily_basis_are_dropped_not_guessed(roots: tuple[Path, Path]) -> None:
    shared, raw = roots
    eod = raw / "raw" / "eodhd" / "eod" / "US" / "SPLT.parquet"
    pd.read_parquet(eod).iloc[1:].to_parquet(eod)  # the pre-split day loses its daily row
    bars = shared_intraday_1h_bars("SPLT", root=shared, raw_root=raw)
    assert set(bars["session_date"]) == {pd.Timestamp("2024-06-10")}


def test_window_and_missing_code(roots: tuple[Path, Path]) -> None:
    shared, _ = roots
    bars = shared_intraday_1h_bars("SPLT", root=shared, adjust=False, start="2024-06-08")
    assert set(bars["session_date"]) == {pd.Timestamp("2024-06-10")}
    missing = shared_intraday_1h_bars("NOPE", root=shared)
    assert missing.empty and list(missing.columns) == BAR_COLS


def test_panels_align_codes_and_skip_absent_ones(roots: tuple[Path, Path]) -> None:
    shared, raw = roots
    panels = shared_intraday_1h_panels(["SPLT", "NOPE"], root=shared, raw_root=raw)
    assert set(panels) == {"open", "high", "low", "close", "volume"}
    assert list(panels["close"].columns) == ["SPLT"]
    assert panels["close"].shape == (14, 1)


def test_root_resolution(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv(SHARED_ROOT_ENV, raising=False)
    default = shared_eodhd_root()
    assert default.is_absolute() and default.parts[-2:] == ("dataset", "eodhd")
    monkeypatch.setenv(SHARED_ROOT_ENV, str(tmp_path))
    assert shared_eodhd_root() == tmp_path
    assert shared_eodhd_root(tmp_path / "x") == tmp_path / "x"
