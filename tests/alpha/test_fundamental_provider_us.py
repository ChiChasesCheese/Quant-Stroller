"""FundamentalProvider (US / EDGAR) — the PIT contract (qs-sr3).

EDGAR company-facts carry only *raw* financials (a filing's net income, equity, …), never
price, and each value is anchored to its filing date. This provider turns those records into
named ``(date x ticker)`` panels through ``pit.as_of_panel``. The load-bearing property — and
what these tests pin — is **no lookahead**: a value is visible only on/after its ``filed_date``,
the *first* print of a period is used (restatements dropped), and the derived ``roe`` divides
two panels that are each already PIT-masked to the same grid. Injected records — no network.

Price-relative ratios (earnings yield etc.) are deliberately NOT provided here; a cross-modal
formula forms them by combining these panels with the ``ohlcv`` close panel.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.providers import FundamentalProvider


def _rec(ticker: str, concept: str, end: str, filed: str, val: float) -> dict:
    return {
        "ticker": ticker,
        "cik": "1",
        "concept": concept,
        "period_start": pd.NaT,
        "period_end": pd.Timestamp(end, tz="UTC"),
        "filed_date": pd.Timestamp(filed, tz="UTC"),
        "value": float(val),
        "form": "10-Q",
        "unit": "USD",
    }


def _dates(*days: str) -> pd.DatetimeIndex:
    return pd.to_datetime(list(days)).tz_localize("UTC")


def test_us_value_invisible_before_filed_then_forward_filled() -> None:
    records = pd.DataFrame([_rec("AAA", "NetIncomeLoss", "2024-03-31", "2024-05-01", 42.0)])
    dates = _dates("2024-04-30", "2024-05-01", "2024-06-03")
    prov = FundamentalProvider("us.stock", records=records, dates=dates)
    ni = prov.panels("us.stock")["net_income"]
    assert np.isnan(ni.loc["2024-04-30", "AAA"])  # filed 05-01 → invisible on 04-30
    assert ni.loc["2024-05-01", "AAA"] == 42.0
    assert ni.loc["2024-06-03", "AAA"] == 42.0  # forward-filled until the next filing


def test_us_roe_divides_pit_aligned_income_and_equity() -> None:
    records = pd.DataFrame(
        [
            _rec("AAA", "NetIncomeLoss", "2024-03-31", "2024-05-01", 20.0),
            _rec("AAA", "StockholdersEquity", "2024-03-31", "2024-05-01", 100.0),
        ]
    )
    dates = _dates("2024-04-30", "2024-05-02")
    out = FundamentalProvider("us.stock", records=records, dates=dates).panels("us.stock")
    assert np.isnan(out["roe"].loc["2024-04-30", "AAA"])  # neither input visible yet
    assert out["roe"].loc["2024-05-02", "AAA"] == pytest.approx(0.2)  # 20 / 100, both PIT


def test_us_uses_first_print_not_restatement() -> None:
    """A later 10-K restatement of the same period must not overwrite the first 10-Q print —
    the number a strategy could act on is the one first disclosed."""
    records = pd.DataFrame(
        [
            _rec("AAA", "NetIncomeLoss", "2024-03-31", "2024-05-01", 20.0),  # first print
            _rec("AAA", "NetIncomeLoss", "2024-03-31", "2024-10-31", 25.0),  # restatement → drop
        ]
    )
    dates = _dates("2024-06-01", "2024-11-30")
    ni = FundamentalProvider("us.stock", records=records, dates=dates).panels("us.stock")[
        "net_income"
    ]
    assert ni.loc["2024-06-01", "AAA"] == 20.0
    assert ni.loc["2024-11-30", "AAA"] == 20.0  # restatement ignored, still the first print


def test_us_requires_dates_and_codes_without_injection() -> None:
    """Autoload still needs a trading axis + tickers (from inject or resolve_bundle)."""
    with pytest.raises(ValueError, match=r"dates|codes"):
        FundamentalProvider("us.stock").panels("us.stock")


def test_us_autoload_via_injected_source() -> None:
    """Zero call-site inject: source.fetch supplies records when ``records=`` omitted."""
    records = pd.DataFrame([_rec("AAA", "NetIncomeLoss", "2024-03-31", "2024-05-01", 42.0)])
    dates = _dates("2024-04-30", "2024-05-01")

    class _StubSrc:
        def fetch(self, tickers: list[str], concepts: list[str], **_: object) -> pd.DataFrame:
            assert tickers == ["AAA"]
            assert "NetIncomeLoss" in concepts
            return records

    ni = FundamentalProvider("us.stock", source=_StubSrc(), dates=dates, codes=["AAA"]).panels(
        "us.stock"
    )["net_income"]
    assert np.isnan(ni.loc["2024-04-30", "AAA"])
    assert ni.loc["2024-05-01", "AAA"] == 42.0


def test_us_autoload_accepts_dates_codes_from_panels_kwargs() -> None:
    """resolve_bundle passes the ohlcv axis as kwargs — provider must honour them."""
    records = pd.DataFrame([_rec("AAA", "NetIncomeLoss", "2024-03-31", "2024-05-01", 42.0)])

    class _StubSrc:
        def fetch(self, tickers: list[str], concepts: list[str], **_: object) -> pd.DataFrame:
            return records

    dates = _dates("2024-05-01")
    ni = FundamentalProvider("us.stock", source=_StubSrc()).panels(
        "us.stock", dates=dates, codes=["AAA"]
    )["net_income"]
    assert ni.loc["2024-05-01", "AAA"] == 42.0
