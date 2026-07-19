"""Warehouse tiers bulk / funds / news of the EODHD archiver (qs-0yn.2/.3/.4).

- bulk: whole-exchange last-day EOD in one call → bulk/<EX>/<date>.json (daily freshness).
- funds: FUND-type US symbols' NAV via the eod endpoint → eod/US/<code>.parquet.
- news: US news articles (fulltext+sentiment), incremental, deduped on link → news/US/<code>.json.
Pinned on mocked _get — no network. Loaded via importlib (scripts/ not importable).
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from unittest.mock import Mock

_SPEC = importlib.util.spec_from_file_location(
    "eodhd_archive", Path(__file__).resolve().parents[2] / "scripts" / "eodhd_archive.py"
)
assert _SPEC and _SPEC.loader
archive = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(archive)


def _archiver(tmp_path: Path) -> object:
    return archive.Archiver(tmp_path, "k", archive.Budget("k", 10**9))


def _done(tmp_path: Path) -> set[str]:
    p = tmp_path / "_state" / "done.txt"
    return set(p.read_text().split()) if p.exists() else set()


def _seed_us(tmp_path: Path, rows: list[dict[str, str]]) -> None:
    d = tmp_path / "raw" / "eodhd" / "symbol_lists"
    d.mkdir(parents=True, exist_ok=True)
    (d / "US.json").write_text(json.dumps(rows))


def test_bulk_writes_dated_snapshot_and_is_daily_idempotent(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    arch = _archiver(tmp_path)
    monkeypatch.setattr(
        arch, "_get", lambda *a, **k: [{"code": "AAPL", "date": "2026-07-17", "close": 210.0}]
    )
    arch.tier_bulk(["US"])
    assert (tmp_path / "raw" / "eodhd" / "bulk" / "US" / "2026-07-17.json").exists()
    assert any(k.startswith("bulk/US/") for k in _done(tmp_path))

    arch2 = _archiver(tmp_path)  # same calendar day already pulled → no fetch
    spy = Mock(return_value=[{"code": "AAPL", "date": "2026-07-17", "close": 210.0}])
    monkeypatch.setattr(arch2, "_get", spy)
    arch2.tier_bulk(["US"])
    spy.assert_not_called()


def test_funds_pulls_only_fund_types_into_eod(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    _seed_us(
        tmp_path,
        [{"Code": "VFINX", "Type": "FUND"}, {"Code": "AAPL", "Type": "Common Stock"}],
    )
    arch = _archiver(tmp_path)
    monkeypatch.setattr(
        arch,
        "_get",
        lambda *a, **k: [{"date": "2024-01-02", "close": 437.5, "adjusted_close": 425.2}],
    )
    arch.tier_funds(limit=None)
    assert (tmp_path / "raw" / "eodhd" / "eod" / "US" / "VFINX.parquet").exists()  # fund NAV
    assert not (tmp_path / "raw" / "eodhd" / "eod" / "US" / "AAPL.parquet").exists()  # not a fund
    assert any(k.startswith("eod/US/VFINX/") for k in _done(tmp_path))


def test_news_incremental_deduped_on_link(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    _seed_us(tmp_path, [{"Code": "AAPL", "Type": "Common Stock"}])
    news_dir = tmp_path / "raw" / "eodhd" / "news" / "US"
    news_dir.mkdir(parents=True)
    (news_dir / "AAPL.json").write_text(
        json.dumps([{"date": "2024-01-01", "link": "u1", "title": "old"}])
    )
    arch = _archiver(tmp_path)
    monkeypatch.setattr(
        arch,
        "_get",
        lambda *a, **k: [
            {"date": "2024-01-01", "link": "u1", "title": "old-restated"},  # same link → updates
            {"date": "2024-02-01", "link": "u2", "title": "new"},
        ],
    )
    arch.tier_news(limit=None, only={"AAPL"})
    got = json.loads((news_dir / "AAPL.json").read_text())
    assert [a["link"] for a in got] == ["u1", "u2"]  # deduped on link, date-sorted
    assert got[0]["title"] == "old-restated"  # revision wins
    assert any(k.startswith("news/US/AAPL/") for k in _done(tmp_path))
