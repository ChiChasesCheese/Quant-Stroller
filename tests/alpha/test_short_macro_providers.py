"""ShortInterestProvider & MacroProvider — the PIT contract (qs-sr4).

Two more cross-modal data axes as DataProviders, each with the same non-negotiable: **no
lookahead**. US short interest is visible only from its FINRA ``publication_date``; a macro
observation is visible only after its release lag, then broadcast across every ticker. These
tests pin those invariants on injected data — no network.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant.alpha.providers import MacroProvider, ShortInterestProvider, resolve_bundle


def _dates(*days: str) -> pd.DatetimeIndex:
    return pd.to_datetime(list(days)).tz_localize("UTC")


# --------------------------------------------------------------- short interest
def test_short_interest_invisible_before_publication() -> None:
    events = pd.DataFrame(
        {
            "symbol": ["AAA", "AAA"],
            "publication_date": pd.to_datetime(["2024-01-15", "2024-02-15"]).tz_localize("UTC"),
            "short_interest": [1000.0, 1500.0],
        }
    )
    dates = _dates("2024-01-14", "2024-01-15", "2024-02-14", "2024-02-16")
    panel = ShortInterestProvider("us.stock", events=events, dates=dates).panels("us.stock")[
        "short_interest"
    ]
    assert np.isnan(panel.loc["2024-01-14", "AAA"])  # before first publication
    assert panel.loc["2024-01-15", "AAA"] == 1000.0  # visible on publication
    assert panel.loc["2024-02-14", "AAA"] == 1000.0  # still the Jan figure (ffill)
    assert panel.loc["2024-02-16", "AAA"] == 1500.0  # Feb publication supersedes


def test_short_interest_requires_dates_without_injection() -> None:
    with pytest.raises(ValueError, match="dates"):
        ShortInterestProvider("us.stock").panels("us.stock")


def test_short_interest_autoload_via_loader(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Zero call-site inject: finra.load_short_interest supplies events when omitted."""
    events = pd.DataFrame(
        {
            "symbol": ["AAA"],
            "publication_date": pd.to_datetime(["2024-01-15"]).tz_localize("UTC"),
            "short_interest": [1000.0],
        }
    )
    dates = _dates("2024-01-14", "2024-01-15")
    called: dict[str, object] = {}

    def _fake_load(root: object, *, symbols: list[str] | None = None) -> pd.DataFrame:
        called["symbols"] = symbols
        return events

    monkeypatch.setattr("quant.data.shortdata.finra.load_short_interest", _fake_load)
    panel = ShortInterestProvider(
        "us.stock", root=str(tmp_path), dates=dates, codes=["AAA"]
    ).panels("us.stock")["short_interest"]
    assert called["symbols"] == ["AAA"]
    assert np.isnan(panel.loc["2024-01-14", "AAA"])
    assert panel.loc["2024-01-15", "AAA"] == 1000.0


# --------------------------------------------------------------- macro (broadcast + lag)
def _macro_series() -> pd.DataFrame:
    # a value observed monthly; released `lag` business days later
    idx = pd.to_datetime(["2024-01-01", "2024-02-01"]).tz_localize("UTC")
    return pd.DataFrame({"fed_funds": [5.0, 5.25]}, index=idx)


def test_macro_value_invisible_before_release_then_broadcast() -> None:
    dates = _dates("2024-01-01", "2024-01-03", "2024-02-05")
    prov = MacroProvider(
        "us.stock", series=_macro_series(), dates=dates, codes=["AAA", "BBB"], lag_days=2
    )
    panel = prov.panels("us.stock")["macro_fed_funds"]  # keys namespaced to avoid collisions
    # obs dated 01-01 is published 01-01 + 2 BDays = 01-03 → invisible on 01-01
    assert np.isnan(panel.loc["2024-01-01", "AAA"])
    assert panel.loc["2024-01-03", "AAA"] == 5.0
    # broadcast: identical across every ticker on a given date
    assert panel.loc["2024-01-03", "AAA"] == panel.loc["2024-01-03", "BBB"]
    assert panel.loc["2024-02-05", "AAA"] == 5.25  # newer release visible


def test_macro_namespaces_keys_to_avoid_collision() -> None:
    # a FRED id that would otherwise clobber an OHLCV/fundamental key is prefixed
    series = pd.DataFrame({"close": [1.0]}, index=pd.to_datetime(["2024-01-01"]).tz_localize("UTC"))
    out = MacroProvider(
        "us.stock", series=series, dates=_dates("2024-01-03"), codes=["AAA"]
    ).panels("us.stock")
    assert set(out) == {"macro_close"}  # not "close" — no collision with the price panel


def test_macro_survives_weekend_observations_colliding_on_one_business_day() -> None:
    # Fri + Sat + Sun obs all shift to the same Monday under BDay — must not crash (was a bug)
    series = pd.DataFrame(
        {"vix": [10.0, 11.0, 12.0]},
        index=pd.to_datetime(["2024-01-05", "2024-01-06", "2024-01-07"]).tz_localize("UTC"),
    )
    panel = MacroProvider(
        "us.stock", series=series, dates=_dates("2024-01-08"), codes=["AAA"], lag_days=1
    ).panels("us.stock")["macro_vix"]
    assert panel.loc["2024-01-08", "AAA"] == 12.0  # last of the collapsed obs wins, no crash


def test_macro_normalizes_tz_naive_series_against_utc_grid() -> None:
    # FRED delivers tz-naive dates; the grid is UTC-aware — must align, not silently return NaN
    series = pd.DataFrame({"dgs10": [4.0]}, index=pd.to_datetime(["2024-01-01"]))  # tz-naive
    panel = MacroProvider(
        "us.stock", series=series, dates=_dates("2024-01-03"), codes=["AAA"], lag_days=1
    ).panels("us.stock")["macro_dgs10"]
    assert panel.loc["2024-01-03", "AAA"] == 4.0  # not NaN


def test_macro_requires_dates_codes_or_series_ids() -> None:
    with pytest.raises(ValueError, match=r"series|dates|codes|series_ids"):
        MacroProvider("us.stock").panels("us.stock")


def test_macro_autoload_via_macro_panel(monkeypatch: pytest.MonkeyPatch) -> None:
    """Zero call-site inject: macro_panel supplies the wide series when omitted."""
    dates = _dates("2024-01-01", "2024-01-03")
    wide = _macro_series()
    called: dict[str, object] = {}

    def _fake_panel(
        series_ids: list[str], start: object, end: object = None, **_: object
    ) -> pd.DataFrame:
        called["series_ids"] = list(series_ids)
        return wide

    monkeypatch.setattr("quant.data.macro.ingest.macro_panel", _fake_panel)
    panel = MacroProvider(
        "us.stock", series_ids=["fed_funds"], dates=dates, codes=["AAA", "BBB"], lag_days=2
    ).panels("us.stock")["macro_fed_funds"]
    assert called["series_ids"] == ["fed_funds"]
    assert np.isnan(panel.loc["2024-01-01", "AAA"])
    assert panel.loc["2024-01-03", "AAA"] == 5.0
    assert panel.loc["2024-01-03", "AAA"] == panel.loc["2024-01-03", "BBB"]


def test_resolve_bundle_derives_dates_codes_from_ohlcv() -> None:
    """US zero-change promise: ohlcv axis is forwarded so providers need no dates/codes inject."""
    close = pd.DataFrame({"AAA": [1.0, 1.1]}, index=_dates("2024-01-14", "2024-01-15"))
    events = pd.DataFrame(
        {
            "symbol": ["AAA"],
            "publication_date": pd.to_datetime(["2024-01-15"]).tz_localize("UTC"),
            "short_interest": [1000.0],
        }
    )

    class _OHLCV:
        provides = ("ohlcv",)

        def panels(self, market: str, **_: object) -> dict[str, pd.DataFrame]:
            return {"close": close, "open_": close, "high": close, "low": close, "volume": close}

    # fundamental-before-ohlcv order must still work (ohlcv resolved first for the axis)
    panel = resolve_bundle(
        ("short", "ohlcv"),
        "us.stock",
        [_OHLCV(), ShortInterestProvider("us.stock", events=events)],
    )["short_interest"]
    assert panel.loc["2024-01-15", "AAA"] == 1000.0
    assert np.isnan(panel.loc["2024-01-14", "AAA"])
