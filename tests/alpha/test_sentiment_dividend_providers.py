"""SentimentProvider & DividendProvider — the PIT contract (qs-3w1 / qs-tcl).

Two EODHD-backed cross-modal axes as DataProviders. The non-negotiable is **no lookahead**:
a daily sentiment aggregate for date T is complete only after T closes (visible next day),
and a dividend's trailing-12m sum is visible only after each ex-date and rolls off at 365d.
Pinned on injected data — no network, no archive.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.providers import DividendProvider, SentimentProvider


def _dates(*days: str) -> pd.DatetimeIndex:
    return pd.to_datetime(list(days)).tz_localize("UTC")


# ------------------------------------------------------------------ sentiment
def test_sentiment_same_day_invisible_next_day_visible() -> None:
    sent = pd.DataFrame({"AAA": [0.8]}, index=_dates("2024-01-02"))
    grid = _dates("2024-01-02", "2024-01-03", "2024-01-04")
    panel = SentimentProvider("us.stock", sentiment=sent, dates=grid, window=5).panels("us.stock")[
        "sentiment_norm"
    ]
    assert np.isnan(panel.loc["2024-01-02", "AAA"])  # day-T aggregate not tradeable on T
    assert panel.loc["2024-01-03", "AAA"] == 0.8  # visible next session
    assert panel.loc["2024-01-04", "AAA"] == 0.8  # ffilled within window


def test_sentiment_decays_to_nan_past_window() -> None:
    sent = pd.DataFrame({"AAA": [0.8]}, index=_dates("2024-01-01"))  # visible 2024-01-02
    grid = _dates("2024-01-02", "2024-01-03", "2024-01-04", "2024-01-05")
    panel = SentimentProvider("us.stock", sentiment=sent, dates=grid, window=1).panels("us.stock")[
        "sentiment_norm"
    ]
    assert panel.loc["2024-01-02", "AAA"] == 0.8
    assert panel.loc["2024-01-03", "AAA"] == 0.8  # one ffill step (window=1)
    assert np.isnan(panel.loc["2024-01-04", "AAA"])  # stale beyond window → NaN


def test_sentiment_emits_count_panel_and_requires_input() -> None:
    sent = pd.DataFrame({"AAA": [0.5]}, index=_dates("2024-01-02"))
    cnt = pd.DataFrame({"AAA": [12.0]}, index=_dates("2024-01-02"))
    out = SentimentProvider(
        "us.stock", sentiment=sent, news_count=cnt, dates=_dates("2024-01-03"), window=3
    ).panels("us.stock")
    assert set(out) == {"sentiment_norm", "sentiment_count"}
    assert out["sentiment_count"].loc["2024-01-03", "AAA"] == 12.0
    with pytest.raises(ValueError, match="codes"):
        SentimentProvider("us.stock").panels("us.stock")


# ------------------------------------------------------------------ dividend
def _divs(code: str, pairs: list[tuple[str, float]]) -> pd.DataFrame:
    return pd.DataFrame(
        {"code": code, "ts": _dates(*[d for d, _ in pairs]), "value": [v for _, v in pairs]}
    )


def test_div_ttm_sums_trailing_year_visible_after_ex() -> None:
    divs = _divs(
        "AAA",
        [("2023-02-01", 0.25), ("2023-05-01", 0.25), ("2023-08-01", 0.25), ("2023-11-01", 0.25)],
    )
    grid = _dates("2023-10-31", "2023-11-02")
    panel = DividendProvider("us.stock", dividends=divs, dates=grid).panels("us.stock")["div_ttm"]
    assert panel.loc["2023-10-31", "AAA"] == pytest.approx(0.75)  # only 3 divs known yet
    assert panel.loc["2023-11-02", "AAA"] == pytest.approx(1.0)  # 4th visible day after ex


def test_div_ttm_rolls_off_after_365_days() -> None:
    divs = _divs("AAA", [("2023-01-10", 0.5)])
    grid = _dates("2023-01-11", "2024-02-01")
    panel = DividendProvider("us.stock", dividends=divs, dates=grid).panels("us.stock")["div_ttm"]
    assert panel.loc["2023-01-11", "AAA"] == pytest.approx(0.5)  # visible day after ex
    assert panel.loc["2024-02-01", "AAA"] == pytest.approx(0.0)  # lapsed payer → TTM decays to 0


def test_div_provider_emits_raw_not_yield_and_requires_input() -> None:
    out = DividendProvider(
        "us.stock", dividends=_divs("AAA", [("2023-01-10", 0.5)]), dates=_dates("2023-02-01")
    ).panels("us.stock")
    assert set(out) == {"div_ttm"}  # raw per-share amount; yield = div_ttm/close is cross-modal
    with pytest.raises(ValueError, match="dividends"):
        DividendProvider("us.stock").panels("us.stock")
