"""All-exchange warehouse tiers of the EODHD archiver (qs-0yn.1).

`listsx`/`eodx` extend the core six-exchange coverage to every stock exchange EODHD carries
at this plan tier: fetch the exchange registry, archive each exchange's symbol list, then
per-ticker EOD under eod/<EX>/. Pinned on mocked _get — no network. Loaded via importlib
(scripts/ is not an importable package), mirroring test_archive_concurrency.py.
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


def test_all_exchanges_fetches_caches_and_records(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    reg = [{"Code": "TW", "Name": "Taiwan"}, {"Code": "SA", "Name": "Brazil"}]
    arch = _archiver(tmp_path)
    monkeypatch.setattr(arch, "_get", lambda *a, **k: reg)
    got = arch.all_exchanges()
    assert got == reg
    cached = tmp_path / "raw" / "eodhd" / "symbol_lists" / "_exchanges.json"
    assert json.loads(cached.read_text()) == reg
    assert any(k.startswith("exchanges/") for k in _done(tmp_path))

    # second call with the key present and _get disarmed → served from cache, no fetch
    arch2 = _archiver(tmp_path)
    spy = Mock(return_value=[])
    monkeypatch.setattr(arch2, "_get", spy)
    assert arch2.all_exchanges() == reg
    spy.assert_not_called()


def test_exchange_codes_all_drops_core_virtual(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    reg = [{"Code": c} for c in ("US", "FOREX", "CC", "TW", "SA", "MX")]
    arch = _archiver(tmp_path)
    monkeypatch.setattr(arch, "_get", lambda *a, **k: reg)
    assert arch._exchange_codes("all") == ["MX", "SA", "TW"]  # core US/FOREX/CC dropped
    assert arch._exchange_codes("TW,SA") == ["TW", "SA"]  # explicit list verbatim


def test_lists_global_writes_per_exchange_files_and_keys(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    arch = _archiver(tmp_path)
    monkeypatch.setattr(arch, "_get", lambda *a, **k: [{"Code": "2330", "Type": "Common Stock"}])
    arch.tier_lists_global(["TW"])
    assert (tmp_path / "raw" / "eodhd" / "symbol_lists" / "TW.json").exists()
    assert any(k.startswith("list/TW/") for k in _done(tmp_path))


def test_eod_global_pulls_per_ticker_under_exchange_dir(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    lists = tmp_path / "raw" / "eodhd" / "symbol_lists"
    lists.mkdir(parents=True)
    (lists / "TW.json").write_text(json.dumps([{"Code": "2330", "Type": "Common Stock"}]))
    arch = _archiver(tmp_path)
    monkeypatch.setattr(
        arch,
        "_get",
        lambda *a, **k: [{"date": "2024-01-02", "close": 600.0, "adjusted_close": 600.0}],
    )
    arch.tier_eod_global(["TW"], limit=None)
    assert (tmp_path / "raw" / "eodhd" / "eod" / "TW" / "2330.parquet").exists()
    assert any(k.startswith("eod/TW/2330/") for k in _done(tmp_path))


def test_eod_global_skips_exchange_without_list(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    arch = _archiver(tmp_path)
    spy = Mock(return_value=[])
    monkeypatch.setattr(arch, "_get", spy)
    arch.tier_eod_global(["ZZ"], limit=None)  # no ZZ.json → skip, no fetch
    spy.assert_not_called()


# -- survivorship: non-US exchanges must archive delisted too (qs-m74 hard guarantee) ---------
def test_lists_global_also_fetches_delisted(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """Non-US EOD was listed-only → survivorship bias. listsx must pull the delisted feed too."""
    arch = _archiver(tmp_path)
    calls: list[dict[str, object]] = []

    def fake_get(path: str, params: dict[str, object], weight: int) -> list[dict[str, str]]:
        calls.append({"path": path, **params})
        return [{"Code": "DEAD1", "Type": "Common Stock"}]

    monkeypatch.setattr(arch, "_get", fake_get)
    arch.tier_lists_global(["TW"])
    lists = tmp_path / "raw" / "eodhd" / "symbol_lists"
    assert (lists / "TW.json").exists()
    assert (lists / "TW_delisted.json").exists()  # the survivorship fix
    assert any(c.get("delisted") for c in calls)  # delisted=1 actually requested
    assert any(k.startswith("list/TW_delisted/") for k in _done(tmp_path))


def test_eod_global_freezes_delisted_codes(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """A delisted non-US code gets a frozen (dateless) key like US, so history is pulled once."""
    lists = tmp_path / "raw" / "eodhd" / "symbol_lists"
    lists.mkdir(parents=True)
    (lists / "TW.json").write_text(json.dumps([{"Code": "2330", "Type": "Common Stock"}]))
    (lists / "TW_delisted.json").write_text(json.dumps([{"Code": "DEAD1", "Type": "Common Stock"}]))
    arch = _archiver(tmp_path)
    monkeypatch.setattr(
        arch,
        "_get",
        lambda *a, **k: [{"date": "2010-01-04", "close": 1.0, "adjusted_close": 1.0}],
    )
    arch.tier_eod_global(["TW"], limit=None)
    keys = _done(tmp_path)
    assert "eod/TW/DEAD1" in keys  # delisted → frozen, no date stamp
    assert any(k.startswith("eod/TW/2330/") for k in keys)  # listed → daily freshness key
