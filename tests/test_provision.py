"""Bars-baseline provisioning — the remote vendor is the only source of research bars.

The baseline root is always the gitignored local cache (`QUANT_DATA_CACHE`), filled
incrementally from the remote vendor (EODHDEODSource, key from `EODHD_API_KEY`) over
the `config/baseline_universe.yaml` manifest. Hermetic: the vendor is faked; no network.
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
    def test_resolves_to_the_cache_root(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        monkeypatch.setenv("QUANT_DATA_CACHE", str(tmp_path / "cache"))
        settings.cache_clear()
        assert resolve_baseline_root() == tmp_path / "cache"

    def test_default_is_the_gitignored_baseline_cache(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("QUANT_DATA_CACHE", raising=False)
        settings.cache_clear()
        from quant.config import PROJECT_ROOT

        # reading the root never needs a key; only provisioning does
        assert resolve_baseline_root() == PROJECT_ROOT / ".baseline_cache"

    def test_csv_bar_store_default_root_is_the_cache(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        # every keyless-default consumer (web, dashboard, research scripts) writes to
        # the gitignored cache, never into a git-tracked path
        monkeypatch.setenv("QUANT_DATA_CACHE", str(tmp_path / "cache"))
        settings.cache_clear()
        assert CsvBarStore().root == tmp_path / "cache"


class TestBaselineUniverse:
    def test_manifest_lists_the_baseline_names(self) -> None:
        # config/baseline_universe.yaml freezes the ticker list + start dates — the
        # basket definition lives in config, not in the data files. It is the full
        # survivorship-free S&P 500 PIT membership (~1200 names incl. delisted), so a
        # cross-sectional factor has real breadth and no survivorship bias.
        uni = baseline_universe()
        codes = [u["code"] for u in uni]
        assert "AAPL" in codes and "MSFT" in codes and len(codes) >= 1000
        # includes delisted names (the losers), not just today's index
        assert "AABA" in codes  # Altaba (ex-Yahoo), delisted 2019
        aapl = next(u for u in uni if u["code"] == "AAPL")
        assert str(aapl["start"]) <= "2005-01-01"
        # YAML 1.1 coerces bareword ON/NO/YES/OFF/TRUE/FALSE to booleans — the codes
        # must be quoted so ON Semiconductor stays the string "ON", not True.
        assert "ON" in codes
        assert all(isinstance(c, str) for c in codes)
        assert len(codes) == len(set(codes))  # no duplicate tickers (GLD deduped)


class TestPanelsReadTheCache:
    def test_load_us_stock_panels_reads_the_provisioned_cache(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        cache = tmp_path / "cache"
        ensure_remote_baseline(
            cache,
            universe=[{"code": "ZZZ", "start": "2024-01-01"}],
            end=datetime(2024, 3, 1, tzinfo=UTC),
            source=_FakeSource(),
        )
        monkeypatch.setenv("QUANT_DATA_CACHE", str(cache))
        settings.cache_clear()
        from quant.data.baseline import load_us_stock_panels

        panels = load_us_stock_panels()
        assert list(panels["close"].columns) == ["ZZZ"]


class TestWeeklySnap:
    def test_midweek_snaps_back_to_monday_utc(self) -> None:
        from quant.data.provision import weekly_snap

        # Wednesday 2026-07-08 15:30 UTC -> Monday 2026-07-06 00:00 UTC
        got = weekly_snap(datetime(2026, 7, 8, 15, 30, tzinfo=UTC))
        assert got == datetime(2026, 7, 6, tzinfo=UTC)

    def test_monday_is_a_fixed_point(self) -> None:
        from quant.data.provision import weekly_snap

        assert weekly_snap(datetime(2026, 7, 6, 9, 0, tzinfo=UTC)) == datetime(
            2026, 7, 6, tzinfo=UTC
        )

    def test_default_end_makes_same_week_reruns_fetch_nothing(self, tmp_path: Path) -> None:
        # end=None snaps to the week boundary, so a second run in the same week is a
        # pure envelope hit — the CI-traffic bypass (near-zero vendor requests).
        src = _FakeSource()
        universe = [{"code": "AAA", "start": "2026-06-01"}]
        ensure_remote_baseline(tmp_path, universe=universe, source=src)
        n_first = len(src.calls)
        assert n_first >= 1
        ensure_remote_baseline(tmp_path, universe=universe, source=src)
        assert len(src.calls) == n_first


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

    def test_without_key_raises_naming_the_env_var(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        # empty env var, not delenv: the env layer outranks any developer .env,
        # so the test stays hermetic on machines with a real key in .env
        monkeypatch.setenv("EODHD_API_KEY", "")
        settings.cache_clear()
        with pytest.raises(RuntimeError, match="EODHD_API_KEY"):
            ensure_remote_baseline(tmp_path, universe=[{"code": "A", "start": "2024-01-01"}])

    def test_one_failing_name_does_not_abort_the_run(self, tmp_path: Path) -> None:
        # a ~1200-name S&P500 PIT universe has delisted tickers that 404 (handled as
        # empty by the source) but also transient network/rate errors that raise; a
        # single raising name must NOT nuke the other 1201's provisioning.
        class _FlakySource(_FakeSource):
            def fetch_bars(
                self, symbol: Symbol, start: datetime, end: datetime, timeframe: str = "1d"
            ) -> pd.DataFrame:
                if symbol.code == "BOOM":
                    raise RuntimeError("simulated 429/network error")
                return super().fetch_bars(symbol, start, end, timeframe)

        src = _FlakySource()
        universe = [
            {"code": "AAA", "start": "2024-01-01"},
            {"code": "BOOM", "start": "2024-01-01"},
            {"code": "BBB", "start": "2024-01-01"},
        ]
        end = datetime(2024, 3, 1, tzinfo=UTC)
        failed = ensure_remote_baseline(tmp_path, universe=universe, end=end, source=src)
        store = CsvBarStore(root=tmp_path)
        assert len(store.read_bars(Symbol.parse("us.stock.AAA"), "1d")) > 30
        assert len(store.read_bars(Symbol.parse("us.stock.BBB"), "1d")) > 30
        assert store.read_bars(Symbol.parse("us.stock.BOOM"), "1d").empty
        # the run reports which names it couldn't provision (self-heals next run)
        assert failed == ["BOOM"]
