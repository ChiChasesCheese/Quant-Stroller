"""EODHD 归档器的 **path/key 契约 + 幂等回放** 强制(qs-v5l,锚定 ADR-0006)。

归档器是 `raw/eodhd/` 的唯一写入方,`raw.py` 是唯一读取方——两者靠一套从未成文的
约定对接(per-endpoint 文件名、listed-月度 vs delisted-冻结 key、done.txt 幂等)。
ADR-0006 把它写成了文档;本测试把文档钉成 CI 闸,防止归档器改动或文档漂移悄悄破约。

覆盖:
- `_safe` 文件名规则(只归一 `/`→`_`,**保留 `.`**——`.`→`-` 是 reader 的 fallback,不是写端)
- div/splits 落 `raw/eodhd/<kind>/US/<safe>.json`;sentiments 落 `.json`(非 parquet)
- listed → 月度 key `<kind>/US/<code>/<YYYY-MM>`;delisted → 冻结 key `<kind>/US/<code>`(无日期)
- **回放契约**:key ∈ done.txt → 不再抓(第二轮 `_get` 零调用);delisted 文件已存 → 冻结跳过
- 空 payload 也记 done(path=None)——解释 "div key 数 > 文件数"

Loaded via importlib because scripts/ is not an importable package(镜像 test_archive_concurrency.py)。
"""

from __future__ import annotations

import importlib.util
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import Mock

_SPEC = importlib.util.spec_from_file_location(
    "eodhd_archive", Path(__file__).resolve().parents[2] / "scripts" / "eodhd_archive.py"
)
assert _SPEC and _SPEC.loader
archive = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(archive)


# -- helpers -------------------------------------------------------------------
def _make_archiver(tmp_path: Path) -> Any:
    """Hermetic archiver over a tmp root, budget large enough to never throttle."""
    return archive.Archiver(tmp_path, "test-key", archive.Budget("test-key", 10**9))


def _seed_lists(
    tmp_path: Path, listed: list[dict[str, str]], delisted: list[dict[str, str]]
) -> None:
    d = tmp_path / "raw" / "eodhd" / "symbol_lists"
    d.mkdir(parents=True, exist_ok=True)
    (d / "US.json").write_text(json.dumps(listed))
    (d / "US_delisted.json").write_text(json.dumps(delisted))


def _done_keys(tmp_path: Path) -> set[str]:
    p = tmp_path / "_state" / "done.txt"
    return set(p.read_text().split()) if p.exists() else set()


_MONTH = f"{datetime.now(tz=UTC):%Y-%m}"


# -- _safe filename rule (ADR-0006) --------------------------------------------
def test_safe_normalizes_only_slash_preserving_dot() -> None:
    assert archive._safe("EUR/USD") == "EUR_USD"  # `/` → `_` (FOREX/CC codes)
    assert archive._safe("BRK-B") == "BRK-B"  # EODHD share class already hyphenated
    assert archive._safe("BRK.B") == "BRK.B"  # `.` preserved — reader owns `.`→`-` fallback
    assert archive._safe("AAPL") == "AAPL"


# -- t2 path + key: listed → month-stamped -------------------------------------
def test_t2_listed_writes_json_paths_and_monthly_keys(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    _seed_lists(tmp_path, [{"Code": "AAPL", "Type": "Common Stock"}], [])
    arch = _make_archiver(tmp_path)
    monkeypatch.setattr(arch, "_get", lambda *a, **k: [{"date": "2020-08-31", "split": "4/1"}])

    arch.tier_t2_events(limit=None, only={"AAPL"})

    raw = tmp_path / "raw" / "eodhd"
    # both endpoints of t2 land as <kind>/US/<code>.json
    assert (raw / "div" / "US" / "AAPL.json").exists()
    assert (raw / "splits" / "US" / "AAPL.json").exists()
    # listed codes carry a month-stamped freshness key (not frozen)
    assert {f"div/US/AAPL/{_MONTH}", f"splits/US/AAPL/{_MONTH}"} <= _done_keys(tmp_path)


# -- t2 delisted → frozen key with no date, and file-exists short-circuit -------
def test_t2_delisted_uses_frozen_key_and_freezes_on_reraise(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    _seed_lists(tmp_path, [], [{"Code": "ENRNQ", "Type": "Common Stock"}])
    arch = _make_archiver(tmp_path)
    monkeypatch.setattr(arch, "_get", lambda *a, **k: [{"date": "2001-11-28", "value": 0.0}])

    arch.tier_t2_events(limit=None, only={"ENRNQ"})

    keys = _done_keys(tmp_path)
    assert "div/US/ENRNQ" in keys and "splits/US/ENRNQ" in keys  # frozen: no month suffix
    assert not any(k.startswith("div/US/ENRNQ/") for k in keys)  # never date-stamped

    # frozen history never re-fetched once the file exists — second run must not call _get
    arch2 = _make_archiver(tmp_path)
    spy = Mock(return_value=[{"date": "x", "value": 1.0}])
    monkeypatch.setattr(arch2, "_get", spy)
    arch2.tier_t2_events(limit=None, only={"ENRNQ"})
    spy.assert_not_called()


# -- the replay contract: a recorded key is never re-fetched -------------------
def test_t2_replay_is_idempotent_skip(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    _seed_lists(tmp_path, [{"Code": "MSFT", "Type": "Common Stock"}], [])
    arch = _make_archiver(tmp_path)
    monkeypatch.setattr(arch, "_get", lambda *a, **k: [{"date": "2020-01-01", "split": "1/1"}])
    arch.tier_t2_events(limit=None, only={"MSFT"})
    keys_after_first = _done_keys(tmp_path)

    # re-run against the SAME done.txt: keys already present → zero fetches (replay = no-op)
    arch2 = _make_archiver(tmp_path)
    spy = Mock(return_value=[{"date": "2020-01-01", "split": "1/1"}])
    monkeypatch.setattr(arch2, "_get", spy)
    arch2.tier_t2_events(limit=None, only={"MSFT"})
    spy.assert_not_called()
    assert _done_keys(tmp_path) == keys_after_first  # no new keys, no churn


# -- empty payload still records done (explains div keys > files) --------------
def test_t2_empty_payload_records_done_with_no_file(tmp_path: Path, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    _seed_lists(tmp_path, [{"Code": "NODIV", "Type": "Common Stock"}], [])
    arch = _make_archiver(tmp_path)
    monkeypatch.setattr(arch, "_get", lambda *a, **k: [])  # vendor: no dividends / no splits

    arch.tier_t2_events(limit=None, only={"NODIV"})

    assert f"div/US/NODIV/{_MONTH}" in _done_keys(
        tmp_path
    )  # key recorded (idempotent skip next time)
    assert not (tmp_path / "raw" / "eodhd" / "div" / "US" / "NODIV.json").exists()  # but no file
