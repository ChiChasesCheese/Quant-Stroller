"""Spec for the EODHD archive health monitor + repair (``quant.data.archive_health``).

Builds a fake data-lake root (``raw/eodhd/…`` + ``_state/{manifest,done,failures}``) with
one healthy axis, one STALE axis, a recorded failure, a zero-byte parquet, a corrupt
parquet, and a missing manifested file — then asserts the report classifies each and that
``apply_repairs`` performs only the cheap, safe, idempotent fixes.

Hermetic: no network, no real archive, contracts are written into a temp dir so the test
does not depend on ``config/data_contracts/`` drifting.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from quant.data.archive_health import run_health_check
from quant.data.quality import Severity

ASOF = datetime(2026, 7, 18, tzinfo=UTC)


def _write_contract(dir_: Path, cid: str, path: str, sla: int | None, **extra: object) -> None:
    lines = [
        f"id: {cid}",
        "source: eodhd",
        "stage: raw",
        f"path: {path}",
        "grain: code x date",
        "schema:",
        "  date: object",
        "  close: float",
        "coverage:",
        "  start: '1999-01-01'",
        "  end: rolling",
    ]
    if sla is not None:
        lines.append(f"freshness_sla_days: {sla}")
    for k, v in extra.items():
        lines.append(f"{k}: {v}")
    (dir_ / f"{cid.replace('.', '_')}.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _manifest_line(
    root: Path, key: str, rel_path: str | None, fetched: datetime, **meta: object
) -> str:
    rec: dict[str, object] = {
        "key": key,
        "path": rel_path,
        "fetched_at": fetched.isoformat(timespec="seconds"),
        **meta,
    }
    return json.dumps(rec)


@pytest.fixture
def contracts_dir(tmp_path: Path) -> Path:
    d = tmp_path / "contracts"
    d.mkdir()
    # eod: rolling, 14d SLA — will be FRESH (fetched at asof)
    _write_contract(d, "us.eod", "eod/{exchange}/{code}.parquet", 14)
    # dividends: rolling, 30d SLA — will be STALE (last fetch 90d ago)
    _write_contract(d, "us.dividends", "div/{exchange}/{code}.json", 30)
    # symbol_lists: frozen-ish, key prefix aliases to ``list``
    _write_contract(d, "us.symbol_lists", "symbol_lists/{exchange}.json", 90, cadence="static")
    return d


@pytest.fixture
def lake(tmp_path: Path) -> Path:
    """A fake lake with a healthy file, a zero-byte + corrupt + missing manifested file."""
    root = tmp_path / "lake"
    raw = root / "raw" / "eodhd"
    state = root / "_state"
    (raw / "eod" / "US").mkdir(parents=True)
    (raw / "div" / "US").mkdir(parents=True)
    (raw / "symbol_lists").mkdir(parents=True)

    # healthy eod parquet
    good = raw / "eod" / "US" / "AAPL.parquet"
    pd.DataFrame({"date": ["2026-07-17"], "close": [1.0]}).to_parquet(good, index=False)
    # zero-byte eod parquet (interrupted write) — manifested with rows>0
    empty = raw / "eod" / "US" / "MSFT.parquet"
    empty.write_bytes(b"")
    # corrupt eod parquet (non-empty garbage) — only caught in deep mode
    corrupt = raw / "eod" / "US" / "TSLA.parquet"
    corrupt.write_bytes(b"not a parquet file at all")
    # a healthy symbol-list + div file
    (raw / "symbol_lists" / "US.json").write_text("[{}]", encoding="utf-8")
    (raw / "div" / "US" / "KO.json").write_text("[{}]", encoding="utf-8")

    state.mkdir()
    fresh = ASOF
    stale = ASOF - timedelta(days=90)
    lines = [
        _manifest_line(
            root, "eod/US/AAPL/2026-07-18", "raw/eodhd/eod/US/AAPL.parquet", fresh, rows=1
        ),
        _manifest_line(
            root, "eod/US/MSFT/2026-07-18", "raw/eodhd/eod/US/MSFT.parquet", fresh, rows=5
        ),
        _manifest_line(
            root, "eod/US/TSLA/2026-07-18", "raw/eodhd/eod/US/TSLA.parquet", fresh, rows=9
        ),
        # manifested but the file was never written / removed out of band
        _manifest_line(
            root, "eod/US/GONE/2026-07-18", "raw/eodhd/eod/US/GONE.parquet", fresh, rows=3
        ),
        _manifest_line(root, "div/US/KO/2026-05", "raw/eodhd/div/US/KO.json", stale, count=2),
        _manifest_line(root, "list/US/2026-07", "raw/eodhd/symbol_lists/US.json", fresh, count=1),
    ]
    (state / "manifest.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (state / "done.txt").write_text(
        "\n".join(
            [
                "eod/US/AAPL/2026-07-18",
                "eod/US/MSFT/2026-07-18",
                "eod/US/TSLA/2026-07-18",
                "eod/US/GONE/2026-07-18",
                "div/US/KO/2026-05",
                "list/US/2026-07",
                "eod/US/ORPHAN/2026-07-18",  # done but never manifested → divergence
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (state / "failures.jsonl").write_text(
        json.dumps(
            {
                "key": "eod/US/BADSYM/2026-07-18",
                "error": "OSError: giving up",
                "at": "2026-07-18T00:00:00+00:00",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    return root


def _axis(report: object, axis_id: str) -> object:
    return next(a for a in report.axes if a.axis_id == axis_id)  # type: ignore[attr-defined]


def test_degrades_off_fornax(tmp_path: Path, contracts_dir: Path) -> None:
    report = run_health_check(tmp_path / "nope", contracts_dir=contracts_dir, asof=ASOF)
    assert report.degraded is True
    assert report.critical is False
    assert report.axes == []
    assert "DEGRADED" in report.format()


def test_fresh_axis_is_ok(lake: Path, contracts_dir: Path) -> None:
    report = run_health_check(lake, contracts_dir=contracts_dir, asof=ASOF)
    eod = _axis(report, "us.eod")
    freshness = next(c for c in eod.checks if c.name == "freshness")  # type: ignore[attr-defined]
    assert freshness.severity is Severity.OK


def test_stale_axis_flagged(lake: Path, contracts_dir: Path) -> None:
    report = run_health_check(lake, contracts_dir=contracts_dir, asof=ASOF)
    div = _axis(report, "us.dividends")
    freshness = next(c for c in div.checks if c.name == "freshness")  # type: ignore[attr-defined]
    assert freshness.severity is Severity.WARN
    assert "STALE" in freshness.message
    assert freshness.detail["lag_days"] == 90


def test_failures_surfaced(lake: Path, contracts_dir: Path) -> None:
    report = run_health_check(lake, contracts_dir=contracts_dir, asof=ASOF)
    failures = next(c for c in report.checks if c.name == "failures")
    assert failures.severity is Severity.WARN
    assert failures.detail["count"] == 1
    assert failures.detail["by_prefix"] == {"eod": 1}


def test_zerobyte_and_missing_are_critical(lake: Path, contracts_dir: Path) -> None:
    report = run_health_check(lake, contracts_dir=contracts_dir, asof=ASOF)
    eod = _axis(report, "us.eod")
    integrity = next(c for c in eod.checks if c.name == "integrity")  # type: ignore[attr-defined]
    assert integrity.severity is Severity.FAIL
    # zero-byte MSFT (empty) + missing GONE are caught without deep mode
    assert integrity.detail["by_kind"].get("empty") == 1
    assert integrity.detail["by_kind"].get("missing") == 1
    assert report.critical is True


def test_deep_catches_corrupt_parquet(lake: Path, contracts_dir: Path) -> None:
    shallow = run_health_check(lake, contracts_dir=contracts_dir, asof=ASOF)
    eod_shallow = _axis(shallow, "us.eod")
    integ_shallow = next(c for c in eod_shallow.checks if c.name == "integrity")  # type: ignore[attr-defined]
    assert "corrupt" not in integ_shallow.detail["by_kind"]

    deep = run_health_check(lake, contracts_dir=contracts_dir, asof=ASOF, deep=True)
    eod_deep = _axis(deep, "us.eod")
    integ_deep = next(c for c in eod_deep.checks if c.name == "integrity")  # type: ignore[attr-defined]
    assert integ_deep.detail["by_kind"].get("corrupt") == 1


def test_done_manifest_divergence(lake: Path, contracts_dir: Path) -> None:
    report = run_health_check(lake, contracts_dir=contracts_dir, asof=ASOF)
    div = next(c for c in report.checks if c.name == "state_divergence")
    assert div.severity is Severity.WARN
    assert "eod/US/ORPHAN/2026-07-18" in div.detail["done_not_manifest"]


def test_dry_run_suggests_but_does_not_touch(lake: Path, contracts_dir: Path) -> None:
    report = run_health_check(lake, contracts_dir=contracts_dir, asof=ASOF, deep=True)
    assert report.repairs  # suggestions exist
    assert all(r.applied is False for r in report.repairs)
    # files untouched, done.txt untouched
    assert (lake / "raw" / "eodhd" / "eod" / "US" / "MSFT.parquet").exists()
    assert "eod/US/MSFT/2026-07-18" in (lake / "_state" / "done.txt").read_text()


def test_apply_repairs_deletes_and_clears_and_worklists(lake: Path, contracts_dir: Path) -> None:
    report = run_health_check(
        lake, contracts_dir=contracts_dir, asof=ASOF, deep=True, apply_repairs=True
    )
    state = lake / "_state"
    eod = lake / "raw" / "eodhd" / "eod" / "US"

    # empty + corrupt parquet deleted; healthy AAPL kept
    assert not (eod / "MSFT.parquet").exists()
    assert not (eod / "TSLA.parquet").exists()
    assert (eod / "AAPL.parquet").exists()

    # their checkpoints cleared so the archiver re-fetches; missing GONE cleared too
    done = (state / "done.txt").read_text()
    assert "eod/US/MSFT/2026-07-18" not in done
    assert "eod/US/TSLA/2026-07-18" not in done
    assert "eod/US/GONE/2026-07-18" not in done
    assert "eod/US/AAPL/2026-07-18" in done  # healthy checkpoint retained

    # failed key written to the repair worklist
    worklist = (state / "repair_worklist.txt").read_text()
    assert "eod/US/BADSYM/2026-07-18" in worklist

    applied = [r for r in report.repairs if r.applied]
    assert any(r.action == "delete_corrupt_parquet" for r in applied)
    assert any(r.action == "clear_done_key" for r in applied)


def test_apply_repairs_is_idempotent(lake: Path, contracts_dir: Path) -> None:
    first = run_health_check(
        lake, contracts_dir=contracts_dir, asof=ASOF, deep=True, apply_repairs=True
    )
    assert first.critical is True
    # second run: broken files already gone, nothing left to delete → no CRITICAL integrity
    second = run_health_check(
        lake, contracts_dir=contracts_dir, asof=ASOF, deep=True, apply_repairs=True
    )
    eod = _axis(second, "us.eod")
    integrity = next(c for c in eod.checks if c.name == "integrity")  # type: ignore[attr-defined]
    assert integrity.severity is Severity.OK
    # worklist not duplicated
    worklist_lines = [
        line
        for line in (lake / "_state" / "repair_worklist.txt").read_text().splitlines()
        if "BADSYM" in line
    ]
    assert len(worklist_lines) == 1


def test_mass_delete_is_refused(tmp_path: Path, contracts_dir: Path) -> None:
    """A blown archive (many corrupt files) must page a human, never be mass-deleted."""
    root = tmp_path / "blown"
    raw = root / "raw" / "eodhd" / "eod" / "US"
    raw.mkdir(parents=True)
    state = root / "_state"
    state.mkdir()
    lines = []
    done = []
    for i in range(10):
        p = raw / f"S{i}.parquet"
        p.write_bytes(b"")  # all zero-byte
        key = f"eod/US/S{i}/2026-07-18"
        lines.append(_manifest_line(root, key, f"raw/eodhd/eod/US/S{i}.parquet", ASOF, rows=3))
        done.append(key)
    (state / "manifest.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (state / "done.txt").write_text("\n".join(done) + "\n", encoding="utf-8")

    report = run_health_check(
        root, contracts_dir=contracts_dir, asof=ASOF, apply_repairs=True, max_repairs=3
    )
    cap = next(c for c in report.checks if c.name == "repair_cap")
    assert cap.severity is Severity.FAIL
    assert report.critical is True
    # nothing deleted
    assert all((raw / f"S{i}.parquet").exists() for i in range(10))
