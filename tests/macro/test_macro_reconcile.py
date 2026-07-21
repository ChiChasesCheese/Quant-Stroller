"""Macro level reconciliation + OpenBB catalog second-source path (zero network)."""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd

from quant.data.macro.base import MACRO_COLS, MacroSource, empty_series
from quant.data.macro.catalog import fred_backed_ids
from quant.data.macro.reconcile import levels_from_macro, reconcile_macro_levels
from quant.data.openbb.macro_recon import reconcile_catalog_openbb
from quant.data.openbb.macro_src import OpenBBMacroSource


def test_fred_backed_ids_covers_ticket_universe() -> None:
    ids = fred_backed_ids()
    # Ticket qs-c3s: DGS10/VIXCLS/DTB3/DGS2/UNRATE already mapped via fred=
    assert "UST10Y" in ids and "VIX" in ids and "UST3M" in ids
    assert "UST2Y" in ids and "UNRATE" in ids
    assert ids == sorted(ids)


def _macro_frame(series_id: str, dates: list[str], values: list[float]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "series_id": series_id,
            "date": pd.to_datetime(dates, utc=True),
            "value": values,
        }
    )[MACRO_COLS]


def test_levels_from_macro_indexes_by_date() -> None:
    df = _macro_frame("UST10Y", ["2024-01-02", "2024-01-03"], [4.1, 4.2])
    s = levels_from_macro(df, "UST10Y")
    assert list(s.index) == [pd.Timestamp("2024-01-02").date(), pd.Timestamp("2024-01-03").date()]
    assert s.tolist() == [4.1, 4.2]


def test_reconcile_macro_levels_agree() -> None:
    dates = pd.date_range("2024-01-01", periods=30, freq="B")
    a = pd.Series(range(30), index=dates.date, dtype=float) + 4.0
    b = a.copy()
    out = reconcile_macro_levels("UST10Y", a, b, corroborator_name="openbb_fred")
    assert out["verdict"] == "ok"
    assert out["symbol"] == "UST10Y"
    assert out["corroborator"] == "openbb_fred"
    assert out["n_overlap"] == 30
    assert out["n_divergent"] == 0
    assert out["correlation"] is not None and out["correlation"] >= 0.999


def test_reconcile_macro_levels_flags_scale_break() -> None:
    # ^TNX-class: levels differ by ~10x but move together → scale_ratio fails
    dates = pd.date_range("2024-01-01", periods=30, freq="B")
    a = pd.Series(range(30), index=dates.date, dtype=float) + 4.0
    b = a * 10.0
    out = reconcile_macro_levels("UST10Y", a, b)
    assert out["verdict"] == "fail"
    assert out["scale_ratio"] is not None and out["scale_ratio"] < 0.2


class _StubMacro(MacroSource):
    name = "stub"

    def __init__(self, frames: dict[str, pd.DataFrame]) -> None:
        self._frames = frames

    def fetch(self, series_ids: list[str], start: datetime, end: datetime) -> pd.DataFrame:
        parts = [self._frames[s] for s in series_ids if s in self._frames]
        return pd.concat(parts, ignore_index=True) if parts else empty_series()


def test_reconcile_catalog_openbb_uses_fred_backed_default_universe() -> None:
    dates = [d.strftime("%Y-%m-%d") for d in pd.date_range("2024-01-01", periods=25, freq="B")]
    vals = [4.0 + i * 0.01 for i in range(25)]
    canon = _StubMacro({"UST10Y": _macro_frame("UST10Y", dates, vals)})

    def fetch_fn(*, symbol: str, **_kw: object) -> pd.DataFrame:
        assert symbol == "DGS10"
        return pd.DataFrame({"date": dates, "value": vals})

    openbb = OpenBBMacroSource(provider="fred", fetch_fn=fetch_fn)
    report = reconcile_catalog_openbb(
        canonical=canon,
        openbb=openbb,
        series_ids=["UST10Y"],
        start=datetime(2024, 1, 1, tzinfo=UTC),
        end=datetime(2024, 2, 15, tzinfo=UTC),
    )
    assert report["domain"] == "macro"
    assert report["canonical"] == "stub"
    assert report["corroborators"] == ["openbb_macro"]
    assert report["pit"] is False
    assert report["n_pairs"] == 1
    assert report["pairs"][0]["verdict"] == "ok"
    assert report["n_flagged"] == 0


def test_reconcile_catalog_openbb_skips_empty_and_flags_divergence() -> None:
    dates = [d.strftime("%Y-%m-%d") for d in pd.date_range("2024-01-01", periods=25, freq="B")]
    good = [4.0 + i * 0.01 for i in range(25)]
    bad = [v + 1.0 for v in good]  # large level shift → relative divergence
    canon = _StubMacro(
        {
            "UST10Y": _macro_frame("UST10Y", dates, good),
            "VIX": _macro_frame("VIX", dates, good),
        }
    )

    def fetch_fn(*, symbol: str, **_kw: object) -> pd.DataFrame:
        if symbol == "DGS10":
            return pd.DataFrame({"date": dates, "value": bad})
        if symbol == "VIXCLS":
            return pd.DataFrame({"date": dates, "value": good})
        return pd.DataFrame()

    openbb = OpenBBMacroSource(provider="fred", fetch_fn=fetch_fn)
    report = reconcile_catalog_openbb(
        canonical=canon,
        openbb=openbb,
        series_ids=["UST10Y", "VIX", "UNRATE"],  # UNRATE missing on both → skip
        start=datetime(2024, 1, 1, tzinfo=UTC),
        end=datetime(2024, 2, 15, tzinfo=UTC),
    )
    assert report["n_pairs"] == 2
    by_sym = {p["symbol"]: p for p in report["pairs"]}
    assert by_sym["UST10Y"]["verdict"] == "fail"
    assert by_sym["VIX"]["verdict"] == "ok"
    assert report["flagged_symbols"] == ["UST10Y"]
