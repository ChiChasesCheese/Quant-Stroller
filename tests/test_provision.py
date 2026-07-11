"""Baseline provisioning seam — committed market_data/ vs the remote source of truth.

`QUANT_DATA_MODE=committed` (default) keeps every existing behavior byte-identical:
the baseline root is the committed `market_data/`. `QUANT_DATA_MODE=remote` resolves
to a gitignored local cache that is (re)filled incrementally from the remote vendor
(EODHDEODSource, key from `EODHD_API_KEY`) — the prep for retiring git-committed
test data. Hermetic: the vendor is faked; no network.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant.config import settings
from quant.core.symbols import Symbol
from quant.data.provision import (
    baseline_universe,
    ensure_remote_baseline,
    resolve_baseline_root,
)
from quant.data.storage.csv_store import CsvBarStore


@pytest.fixture(autouse=True)
def _clear_settings_cache() -> None:
    settings.cache_clear()
    yield
    settings.cache_clear()


class _FakeSource:
    """DataSource-shaped stub: serves a deterministic ramp, counts fetches."""

    name = "fake_remote"
    supported_markets = ("us.stock",)

    def __init__(self) -> None:
        self.calls: list[tuple[str, datetime, datetime]] = []

    def fetch_bars(
        self, symbol: Symbol, start: datetime, end: datetime, timeframe: str = "1d"
    ) -> pd.DataFrame:
        self.calls.append((symbol.code, start, end))
        idx = pd.date_range(start, end, freq="B", tz="UTC")
        px = 100.0 + np.arange(len(idx), dtype=float)
        return pd.DataFrame(
            {"ts": idx, "open": px, "high": px + 1, "low": px - 1, "close": px, "volume": 1e6}
        )


class TestResolveBaselineRoot:
    def test_default_mode_is_the_committed_root(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("QUANT_DATA_MODE", raising=False)
        settings.cache_clear()
        from quant.config import PROJECT_ROOT

        assert resolve_baseline_root() == PROJECT_ROOT / "market_data"

    def test_remote_mode_resolves_to_the_cache_root(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("QUANT_DATA_MODE", "remote")
        monkeypatch.setenv("QUANT_DATA_CACHE", str(tmp_path / "cache"))
        monkeypatch.setenv("EODHD_API_KEY", "k")
        settings.cache_clear()
        assert resolve_baseline_root() == tmp_path / "cache"

    def test_remote_mode_without_key_raises_naming_the_env_var(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("QUANT_DATA_MODE", "remote")
        monkeypatch.delenv("EODHD_API_KEY", raising=False)
        settings.cache_clear()
        with pytest.raises(RuntimeError, match="EODHD_API_KEY"):
            resolve_baseline_root()

    def test_unknown_mode_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("QUANT_DATA_MODE", "bogus")
        settings.cache_clear()
        with pytest.raises(ValueError, match="QUANT_DATA_MODE"):
            resolve_baseline_root()


class TestBaselineUniverse:
    def test_manifest_lists_the_committed_names(self) -> None:
        # config/baseline_universe.yaml freezes the ticker list + start dates so the
        # universe definition no longer lives in the committed CSVs themselves.
        uni = baseline_universe()
        codes = [u["code"] for u in uni]
        assert "AAPL" in codes and "MSFT" in codes and len(codes) >= 80
        aapl = next(u for u in uni if u["code"] == "AAPL")
        assert str(aapl["start"]) <= "2005-01-01"


class TestPanelsFollowTheMode:
    def test_load_us_stock_panels_reads_the_remote_cache_in_remote_mode(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        # the whole stack (CLI/web/dashboard default root) migrates with one env flip
        cache = tmp_path / "cache"
        ensure_remote_baseline(
            cache,
            universe=[{"code": "ZZZ", "start": "2024-01-01"}],
            end=datetime(2024, 3, 1, tzinfo=UTC),
            source=_FakeSource(),
        )
        monkeypatch.setenv("QUANT_DATA_MODE", "remote")
        monkeypatch.setenv("QUANT_DATA_CACHE", str(cache))
        monkeypatch.setenv("EODHD_API_KEY", "k")
        settings.cache_clear()
        from quant.data.baseline import load_us_stock_panels

        panels = load_us_stock_panels()
        assert list(panels["close"].columns) == ["ZZZ"]


class TestEnsureRemoteBaseline:
    def test_fetches_universe_into_cache_and_is_incremental(self, tmp_path: Path) -> None:
        src = _FakeSource()
        universe = [
            {"code": "AAA", "start": "2024-01-01"},
            {"code": "BBB", "start": "2024-01-01"},
        ]
        end = datetime(2024, 3, 1, tzinfo=UTC)
        ensure_remote_baseline(tmp_path, universe=universe, end=end, source=src)
        store = CsvBarStore(root=tmp_path)
        bars = store.read_bars(Symbol.parse("us.stock.AAA"), "1d")
        assert len(bars) > 30
        n_first = len(src.calls)
        assert n_first == 2  # one fetch per name
        # second call: fully covered -> zero fetches (cache-first via load_bars)
        ensure_remote_baseline(tmp_path, universe=universe, end=end, source=src)
        assert len(src.calls) == n_first
