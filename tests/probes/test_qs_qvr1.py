"""baseline cron 在传输层错误上丢全部进度(qs-qvr1)。

## 缺陷(票面)

2026-09-14 手动 dispatch baseline.yml:provision 拉到第 ~48 名时 `ssl.SSLEOFError` ->
urllib3 `MaxRetryError` -> `requests.ConnectionError`,两次 attempt 都死在同一处,
job 红。票面给出两个结构性原因:(1) `ensure_remote_baseline` 对传输错误不重试;
(2) workflow 的 `actions/cache@v4` 在 job 失败时不保存,下次又从 0 拉。

## 读码后的修正(诚实记录)

票面写的「不按名字 checkpoint」**在代码层不成立**:`ensure_remote_baseline` 逐名走
`load_bars`,每名拉完即 `write_bars` + `record_fetch` 落盘,所以第 N 名抛错时前 N-1 名
已在 cache 目录里,二次调用也只补第 N 名及之后(下面的 guard 测试钉住这一事实,它今天
就是绿的)。真正红的只有两件:

1. 单次调用内对**瞬时**传输错误没有重试 —— 一次 EOF 就中止整个 provision;
2. workflow 里 cache 只有一步 `actions/cache@v4`(post 步仅在 job 成功时保存),
   没有 `if: always()` 的显式 save,所以代码层的部分进度到不了下一次 attempt。

## 边界

零网络:vendor 用桩,传输错误按 requests 实际交给 provision 的形状构造
(`requests.ConnectionError`,`__cause__` 为 `ssl.SSLEOFError`)。workflow 只读文本/结构。
"""

from __future__ import annotations

import ssl
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import requests
import yaml

from quant.config import settings
from quant.core.symbols import Symbol
from quant.data.provision import ensure_remote_baseline
from quant.data.storage.csv_store import CsvBarStore

_ROOT = Path(__file__).resolve().parents[2]
_WORKFLOW = _ROOT / ".github" / "workflows" / "baseline.yml"
_CODES = ["AAA", "BBB", "CCC", "DDD", "EEE"]
_N = 3  # 第 3 名(CCC)是出事的那个
_END = datetime(2024, 3, 1, tzinfo=UTC)
_UNIVERSE = [{"code": c, "start": "2024-01-01"} for c in _CODES]


@pytest.fixture(autouse=True)
def _clear_settings_cache() -> Iterator[None]:
    settings.cache_clear()
    yield
    settings.cache_clear()


def _eof() -> requests.ConnectionError:
    """EODHD 适配器实际抛出的形状:ConnectionError,根因 SSLEOFError。"""
    err = requests.ConnectionError("HTTPSConnectionPool: Max retries exceeded")
    err.__cause__ = ssl.SSLEOFError(8, "EOF occurred in violation of protocol")
    return err


class _FlakySource:
    """第 `_N` 名在前 `fail_times` 次取数时抛传输错误(None = 永远抛)。"""

    name = "fake_remote"
    supported_markets = ("us.stock",)

    def __init__(self, fail_times: int | None) -> None:
        self.fail_times = fail_times
        self.calls: list[str] = []
        self._failed = 0

    def fetch_bars(
        self, symbol: Symbol, start: datetime, end: datetime, timeframe: str = "1d"
    ) -> pd.DataFrame:
        self.calls.append(symbol.code)
        if symbol.code == _CODES[_N - 1] and (
            self.fail_times is None or self._failed < self.fail_times
        ):
            self._failed += 1
            raise _eof()
        idx = pd.date_range(start, end, freq="B", tz="UTC")
        px = 100.0 + np.arange(len(idx), dtype=float)
        return pd.DataFrame(
            {"ts": idx, "open": px, "high": px + 1, "low": px - 1, "close": px, "volume": 1e6}
        )


def _persisted(root: Path) -> list[str]:
    store = CsvBarStore(root=root)
    return [c for c in _CODES if len(store.read_bars(Symbol.parse(f"us.stock.{c}"), "1d")) > 0]


@pytest.mark.xfail(
    strict=True,
    reason="qs-qvr1: one transient SSLEOFError aborts the whole provision (no transport retry)",
)
def test_a_transient_transport_error_does_not_abort_the_provision(tmp_path: Path) -> None:
    src = _FlakySource(fail_times=1)
    ensure_remote_baseline(tmp_path, universe=_UNIVERSE, end=_END, source=src)
    assert _persisted(tmp_path) == _CODES


@pytest.mark.xfail(
    strict=True,
    reason="qs-qvr1: baseline.yml has no cache save that runs when the job fails",
)
def test_workflow_saves_the_cache_even_when_the_job_fails() -> None:
    doc = yaml.safe_load(_WORKFLOW.read_text())
    steps = doc["jobs"]["baseline-remote"]["steps"]
    saves = [
        s
        for s in steps
        if str(s.get("uses", "")).startswith("actions/cache/save")
        and "always()" in str(s.get("if", ""))
    ]
    assert saves, "no `actions/cache/save` step guarded by `if: always()`"


def test_names_before_the_failure_are_checkpointed_and_not_refetched(tmp_path: Path) -> None:
    """Guard(今天就绿):票面的「不 checkpoint」在代码层不成立,别让它回退。"""
    src = _FlakySource(fail_times=None)
    with pytest.raises(requests.ConnectionError):
        ensure_remote_baseline(tmp_path, universe=_UNIVERSE, end=_END, source=src)
    assert _persisted(tmp_path) == _CODES[: _N - 1]
    healthy = _FlakySource(fail_times=0)
    ensure_remote_baseline(tmp_path, universe=_UNIVERSE, end=_END, source=healthy)
    assert healthy.calls == _CODES[_N - 1 :]


def test_provision_happy_path_persists_every_name_positive_control(tmp_path: Path) -> None:
    src = _FlakySource(fail_times=0)
    ensure_remote_baseline(tmp_path, universe=_UNIVERSE, end=_END, source=src)
    assert _persisted(tmp_path) == _CODES
    assert src.calls == _CODES
