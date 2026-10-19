"""shared_calendar — reader contract for ``us.calendar_earnings`` (qs-m85d)."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.data.shared_calendar import COLS, shared_earnings_calendar


def _write(root: Path, name: str, rows: list[dict[str, object]]) -> None:
    d = root / "calendar" / "earnings"
    d.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_parquet(d / name)


def _row(code: str, rd: str, timing: object, actual: float, est: object, pct: object) -> dict:
    return {
        "code": code,
        "report_date": rd,
        "date": "2024-03-31",
        "before_after_market": timing,
        "currency": "USD",
        "actual": actual,
        "estimate": est,
        "difference": None,
        "percent": pct,
    }


def test_normalizes_codes_timing_and_dedups_overlapping_windows(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "earnings_2024_0101.parquet",
        [
            _row("AAPL.US", "2024-05-02", "AfterMarket", 1.5, 1.4, 7.1),
            _row("GIG_old.US", "2024-05-03", None, 0.05, 0.04, 25.0),
            _row("SAP.F", "2024-05-03", "BeforeMarket", 1.0, 1.0, 0.0),
        ],
    )
    _write(
        tmp_path,
        "earnings_2024_0401.parquet",
        [  # later window revises AAPL
            _row("AAPL.US", "2024-05-02", "AfterMarket", 1.53, 1.4, 9.3),
            _row("NOEST.US", "2024-05-06", "BeforeMarket", 0.2, None, 12.0),
        ],
    )
    cal = shared_earnings_calendar(root=tmp_path)
    assert list(cal.columns) == COLS
    assert list(cal["code"]) == ["AAPL", "GIG_old", "NOEST"]  # US only, _old entity kept
    aapl = cal.iloc[0]
    assert aapl["surprise"] == 9.3 and aapl["timing"] == "AfterMarket"  # last window wins
    assert cal.iloc[1]["timing"] is None
    assert pd.isna(cal.iloc[2]["surprise"])  # no estimate -> no surprise
    assert set(shared_earnings_calendar(root=tmp_path, country=None)["exchange"]) == {"US", "F"}


def test_empty_mirror(tmp_path: Path) -> None:
    cal = shared_earnings_calendar(root=tmp_path)
    assert cal.empty and list(cal.columns) == COLS
