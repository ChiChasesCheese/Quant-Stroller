"""The baseline cron loses all progress on a transport-layer error (qs-qvr1).

## The defect (as filed)

On 2026-09-14 baseline.yml was dispatched manually: when provision reached roughly name #48,
`ssl.SSLEOFError` -> urllib3 `MaxRetryError` -> `requests.ConnectionError`, both attempts died
at the same spot and the job went red. The ticket gives two structural causes: (1)
`ensure_remote_baseline` does not retry on transport errors; (2) the workflow's
`actions/cache@v4` does not save when the job fails, so the next run pulls from 0 again.

## Correction after reading the code (honest record)

The ticket's claim of "no per-name checkpoint" **does not hold at the code level**:
`ensure_remote_baseline` goes through `load_bars` name by name, and each name is persisted with
`write_bars` + `record_fetch` as soon as it is pulled, so when name N throws, the first N-1
names are already in the cache directory, and a second call only fills in name N onwards (the
guard test below pins this fact, and it is green today). Only two things are really red:

1. Within a single call there is no retry for a **transient** transport error -- one EOF aborts
   the whole provision;
2. The workflow's cache has only the single step `actions/cache@v4` (the post step saves only
   when the job succeeds) and no explicit save under `if: always()`, so the partial progress
   at the code level never reaches the next attempt.

## Boundary

Zero network: the vendor is a stub, and the transport error is built in the shape requests
actually hands to provision (`requests.ConnectionError`, with `__cause__` being
`ssl.SSLEOFError`). The workflow is read only as text/structure.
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
_N = 3  # the 3rd name (CCC) is the one that fails
_END = datetime(2024, 3, 1, tzinfo=UTC)
_UNIVERSE = [{"code": c, "start": "2024-01-01"} for c in _CODES]


@pytest.fixture(autouse=True)
def _clear_settings_cache() -> Iterator[None]:
    settings.cache_clear()
    yield
    settings.cache_clear()


def _eof() -> requests.ConnectionError:
    """The shape the EODHD adapter actually raises: ConnectionError, root cause SSLEOFError."""
    err = requests.ConnectionError("HTTPSConnectionPool: Max retries exceeded")
    err.__cause__ = ssl.SSLEOFError(8, "EOF occurred in violation of protocol")
    return err


class _FlakySource:
    """The `_N`th name raises a transport error on its first `fail_times` fetches (None = always
    raises)."""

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
    """Guard (green today): the ticket's "no checkpoint" does not hold at the code level; do not
    let it regress."""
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
