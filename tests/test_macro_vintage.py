"""ALFRED vintage macro — true point-in-time series through the macro stack.

Spec pinned here:

* ``vintage=`` is **opt-in everywhere**: with it omitted, ``MacroStore`` and
  ``load_macro`` behave byte-identically to before (zero breakage).
* A vintage is a snapshot of a series *as published on that date* — stored in
  its own ``<id>@<vintage>.csv`` sidecar, never mixed with the latest-revised
  default file.
* ``AlfredVintageSource`` reads ALFRED's keyless ``alfredgraph.csv`` endpoint
  (``?id=<fred_id>&vintage_date=<vintage>``); the canonical-id -> FRED-id map
  lives in the catalog (``fred=`` field). Series without a FRED id are skipped
  without a network call (composite-source convention).

Zero network: the HTTP layer is monkeypatched.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock, patch

import pandas as pd

from quant.data.contract import load_contract
from quant.data.macro.base import MACRO_COLS, MacroSource, empty_series
from quant.data.macro.catalog import SERIES
from quant.data.macro.ingest import load_macro
from quant.data.macro.sources.alfred_src import AlfredVintageSource
from quant.data.macro.store import MacroStore

_S = datetime(2008, 1, 1, tzinfo=UTC)
_E = datetime(2008, 9, 1, tzinfo=UTC)


def _frame(series_id: str, values: list[float], start: str = "2008-01-01") -> pd.DataFrame:
    dates = pd.date_range(start, periods=len(values), freq="MS", tz="UTC")
    return pd.DataFrame({"series_id": series_id, "date": dates, "value": values})


# ------------------------------------------------------------------ MacroStore


def test_store_vintage_write_read_isolated_from_default(tmp_path: Any) -> None:
    store = MacroStore(root=tmp_path)
    store.write(_frame("UNRATE", [5.0, 5.1]))  # latest-revised default
    store.write(_frame("UNRATE", [4.8, 4.9]), vintage="2008-09-05")

    default = store.read(["UNRATE"])
    vintage = store.read(["UNRATE"], vintage="2008-09-05")
    assert list(default["value"]) == [5.0, 5.1]
    assert list(vintage["value"]) == [4.8, 4.9]
    assert (tmp_path / "UNRATE@2008-09-05.csv").exists()
    assert (tmp_path / "UNRATE.csv").exists()


def test_store_vintage_envelope_is_per_vintage(tmp_path: Any) -> None:
    store = MacroStore(root=tmp_path)
    store.record_fetch("UNRATE", pd.Timestamp(_S), pd.Timestamp(_E), vintage="2008-09-05")
    assert store.fetched_envelope("UNRATE") == (None, None)  # default untouched
    lo, hi = store.fetched_envelope("UNRATE", vintage="2008-09-05")
    assert lo == pd.Timestamp(_S) and hi == pd.Timestamp(_E)


def test_store_missing_vintage_reads_empty(tmp_path: Any) -> None:
    store = MacroStore(root=tmp_path)
    store.write(_frame("UNRATE", [5.0]))
    assert store.read(["UNRATE"], vintage="1999-01-01").empty


# ------------------------------------------------------------------ load_macro


class _CountingSource(MacroSource):
    def __init__(self) -> None:
        self.name = "counting"
        self.calls = 0

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        self.calls += 1
        dates = pd.date_range(start, end, freq="MS", tz="UTC")
        frames = [
            pd.DataFrame({"series_id": sid, "date": dates, "value": 1.0}) for sid in series_ids
        ]
        return pd.concat(frames).reset_index(drop=True) if frames else empty_series()


def test_load_macro_vintage_caches_separately_from_default(tmp_path: Any) -> None:
    store = MacroStore(root=tmp_path)
    src = _CountingSource()
    load_macro(["UNRATE"], _S, _E, source=src, store=store)  # warms the DEFAULT envelope
    df = load_macro(["UNRATE"], _S, _E, source=src, store=store, vintage="2008-09-05")
    assert src.calls == 2  # vintage window is its own cache, not served by the default
    assert not df.empty
    # and the vintage cache itself is warm now
    load_macro(["UNRATE"], _S, _E, source=src, store=store, vintage="2008-09-05")
    assert src.calls == 2


def test_load_macro_default_behavior_unchanged(tmp_path: Any) -> None:
    store = MacroStore(root=tmp_path)
    src = _CountingSource()
    load_macro(["UNRATE"], _S, _E, source=src, store=store)
    load_macro(["UNRATE"], _S, _E, source=src, store=store)
    assert src.calls == 1


def test_load_macro_vintage_defaults_to_alfred_source(tmp_path: Any) -> None:
    """vintage= with no explicit source routes to ALFRED, not the live vendor chain."""
    with patch.object(AlfredVintageSource, "fetch", return_value=empty_series()) as fetch:
        load_macro(["UNRATE"], _S, _E, store=MacroStore(root=tmp_path), vintage="2008-09-05")
    assert fetch.called


# ---------------------------------------------------------- AlfredVintageSource

_CSV = "observation_date,UNRATE_20080905\n2008-01-01,4.9\n2008-02-01,4.8\n2008-03-01,.\n"


def _resp(text: str, status: int = 200) -> MagicMock:
    m = MagicMock()
    m.status_code = status
    m.text = text
    return m


def test_alfred_source_parses_vintage_csv() -> None:
    src = AlfredVintageSource(vintage="2008-09-05")
    with patch("quant.data.macro.sources.alfred_src.requests.get", return_value=_resp(_CSV)) as g:
        df = src.fetch(["UNRATE"], _S, _E)
    assert list(df.columns) == MACRO_COLS
    assert list(df["value"]) == [4.9, 4.8]  # "." (missing) dropped
    assert df["date"].dt.tz is not None
    params = g.call_args.kwargs["params"]
    assert params == {"id": "UNRATE", "vintage_date": "2008-09-05"}


def test_alfred_source_maps_canonical_id_to_fred_id() -> None:
    csv = "observation_date,DGS10_20080905\n2008-01-02,3.91\n"
    src = AlfredVintageSource(vintage="2008-09-05")
    with patch("quant.data.macro.sources.alfred_src.requests.get", return_value=_resp(csv)) as g:
        df = src.fetch(["UST10Y"], _S, _E)
    assert g.call_args.kwargs["params"]["id"] == "DGS10"
    assert set(df["series_id"]) == {"UST10Y"}  # canonical id on the way out


def test_alfred_source_skips_series_without_fred_id() -> None:
    src = AlfredVintageSource(vintage="2008-09-05")
    with patch("quant.data.macro.sources.alfred_src.requests.get") as g:
        df = src.fetch(["DVOL_BTC"], _S, _E)  # no FRED id in the catalog
    assert df.empty
    assert not g.called


def test_alfred_source_window_filter_and_error_degrade() -> None:
    src = AlfredVintageSource(vintage="2008-09-05")
    with patch(
        "quant.data.macro.sources.alfred_src.requests.get", return_value=_resp("", status=500)
    ):
        assert src.fetch(["UNRATE"], _S, _E).empty  # degrade to empty, never raise
    with patch("quant.data.macro.sources.alfred_src.requests.get", return_value=_resp(_CSV)):
        df = src.fetch(["UNRATE"], datetime(2008, 2, 1, tzinfo=UTC), _E)
    assert list(df["value"]) == [4.8]  # January filtered out


def test_catalog_declares_fred_ids_for_risk_state_inputs() -> None:
    """The macro_risk_state inputs (term-spread legs) + UNRATE are vintage-addressable."""
    assert SERIES["UST10Y"].fred == "DGS10"
    assert SERIES["UST3M"].fred == "DTB3"
    assert SERIES["UNRATE"].fred == "UNRATE"


# -------------------------------------------------------------------- contract


def test_macro_vintage_contract_loads() -> None:
    contract = load_contract("config/data_contracts/macro_vintage.yaml")
    assert contract.pit is True
    assert "vintage" in contract.grain
