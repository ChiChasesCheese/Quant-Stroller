"""UniversePanel — the market-agnostic cross-sectional research contract (US sp500 + CN both fit)."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.base import DataSource
from quant.data.panel import Panel, UniversePanel, sp500_panel
from quant.data.storage.csv_store import CsvBarStore
from quant.data.universe import SP500Universe


def _frame(vals: list[list[float | bool]], cols: tuple[str, ...] = ("A", "B")) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=len(vals), freq="D", tz="UTC")
    return pd.DataFrame(vals, index=idx, columns=list(cols))


def test_panel_satisfies_universe_panel() -> None:
    close = _frame([[10.0, 20.0], [11.0, 19.0]])
    members = _frame([[True, True], [True, False]]).astype(bool)
    p = Panel(close=close, members=members)
    assert isinstance(p, UniversePanel)  # structural / runtime-checkable conformance
    assert p.close.equals(close)
    assert p.members.equals(members)


_CSV = "ticker,start_date,end_date\nAAA,2020-01-01,2020-06-30\nBBB,2020-03-01,\n"


class _StubSource(DataSource):
    name = "stub"
    supported_markets = ("us.stock",)

    def fetch_bars(
        self, symbol: Symbol, start: datetime, end: datetime, timeframe: str = "1d"
    ) -> pd.DataFrame:
        idx = pd.date_range(start, end, freq="MS", tz="UTC")
        return pd.DataFrame(
            {"ts": idx, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}
        )


def test_sp500_panel_is_a_universe_panel(tmp_path) -> None:  # type: ignore[no-untyped-def]
    csv = tmp_path / "constituents.csv"
    csv.write_text(_CSV)
    p = sp500_panel(
        datetime(2020, 1, 1, tzinfo=UTC),
        datetime(2020, 12, 31, tzinfo=UTC),
        store=CsvBarStore(root=tmp_path / "cache"),
        source=_StubSource(),
        universe=SP500Universe(path=csv),
    )
    assert isinstance(p, UniversePanel)  # the US data layer fits the same contract as CN
    assert set(p.close.columns) == {"AAA", "BBB"}
    assert pd.isna(p.close.loc["2020-07-01", "AAA"])  # PIT-masked: AAA dropped 2020-06-30
    assert bool(p.members.loc["2020-01-01", "AAA"])
    assert not bool(p.members.loc["2020-01-01", "BBB"])  # BBB joins 2020-03-01
