"""Bars-baseline provisioning — the remote vendor is the only source of research bars.

The baseline root is always the gitignored local cache (`QUANT_DATA_CACHE`), filled
incrementally from the remote vendor (EODHDEODSource, key from `EODHD_API_KEY`) over
the `config/baseline_universe.yaml` manifest. Hermetic: the vendor is faked; no network.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
import requests

from quant.config import settings
from quant.core.symbols import Symbol
from quant.data.provision import (
    BaselineAuthError,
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
        # basket definition lives in config, not in the data files.
        uni = baseline_universe()
        codes = [u["code"] for u in uni]
        assert "AAPL" in codes and "MSFT" in codes and len(codes) >= 80
        aapl = next(u for u in uni if u["code"] == "AAPL")
        assert str(aapl["start"]) <= "2005-01-01"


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


class _RejectingSource(_FakeSource):
    """A vendor that answers every request with an HTTP error carrying a credential URL."""

    def __init__(self, status: int) -> None:
        super().__init__()
        self.status = status

    def fetch_bars(
        self, symbol: Symbol, start: datetime, end: datetime, timeframe: str = "1d"
    ) -> pd.DataFrame:
        resp = requests.Response()
        resp.status_code = self.status
        resp.url = f"https://eodhd.com/api/eod/{symbol.code}.US?api_token=k3y-abc&fmt=json"
        resp.reason = "Unauthorized" if self.status == 401 else "Internal Server Error"
        resp.raise_for_status()
        raise AssertionError("unreachable")


_ONE_NAME: list[dict[str, Any]] = [{"code": "AAA", "start": "2024-01-01"}]


class TestVendorFailuresAreClassified:
    """A rejected credential is an *environment* problem; everything else is a data problem.

    Only the type separates them at the call site, and the ``baseline_data`` gate acts on
    that split: auth -> skip, anything else -> fail loudly (qs-wm55).
    """

    @pytest.mark.parametrize("status", [401, 403])
    def test_a_rejected_credential_becomes_baseline_auth_error(
        self, tmp_path: Path, status: int
    ) -> None:
        with pytest.raises(BaselineAuthError) as excinfo:
            ensure_remote_baseline(tmp_path, universe=_ONE_NAME, source=_RejectingSource(status))

        assert excinfo.value.status == status
        assert "EODHD_API_KEY" in str(excinfo.value)  # says what to do, not just what broke

    def test_a_transport_failure_is_not_auth_and_is_still_redacted(self, tmp_path: Path) -> None:
        """A connection failure carries the same query string but no status — so it must
        stay an unconverted ``ConnectionError`` (an offline box must not skip the suite
        away) while still losing the credential, which here is a LIVE one."""

        class _Unreachable(_FakeSource):
            def fetch_bars(
                self, symbol: Symbol, start: datetime, end: datetime, timeframe: str = "1d"
            ) -> pd.DataFrame:
                from urllib3.exceptions import MaxRetryError

                raise requests.ConnectionError(
                    MaxRetryError(
                        "HTTPSConnectionPool(host='eodhd.com', port=443)",
                        f"/api/eod/{symbol.code}.US?api_token=k3y-abc&fmt=json",
                        "connection refused",
                    )
                )

        with pytest.raises(requests.ConnectionError) as excinfo:
            ensure_remote_baseline(tmp_path, universe=_ONE_NAME, source=_Unreachable())

        assert not isinstance(excinfo.value, BaselineAuthError)
        assert "k3y-abc" not in str(excinfo.value), str(excinfo.value)

    def test_a_non_auth_failure_still_propagates_unconverted(self, tmp_path: Path) -> None:
        # a corrupt or unreachable vendor must never be skippable — see the gate in
        # tests/conftest.py, which only converts BaselineAuthError
        with pytest.raises(requests.HTTPError):
            ensure_remote_baseline(tmp_path, universe=_ONE_NAME, source=_RejectingSource(500))

    def test_the_credential_is_redacted_out_of_every_escaping_message(self, tmp_path: Path) -> None:
        with pytest.raises(requests.HTTPError) as excinfo:
            ensure_remote_baseline(tmp_path, universe=_ONE_NAME, source=_RejectingSource(500))

        # walk the chain: suppressing a context only hides it from the default printer
        seen: list[str] = []
        cur: BaseException | None = excinfo.value
        while cur is not None and len(seen) < 10:
            seen.append(str(cur))
            cur = cur.__cause__ or cur.__context__
        text = "\n".join(seen)
        assert "k3y-abc" not in text, text
        assert "api_token=***" in text
