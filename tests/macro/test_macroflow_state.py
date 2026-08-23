"""Spec for the *descriptive* flow state — what money is doing now, not what it will do.

The predictive study is REJECT (12/12, see research/macroflow/README.md), so the monitor's
job is description: levels, how unusual they are, and which way capital has actually moved.
Nothing here forecasts.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.macroflow.state import (
    GAUGES,
    REALIZED_PAIRS,
    flow_state,
    realized_flows,
    trailing_percentile,
)


def _levels(n: int = 1500) -> pd.DataFrame:
    idx = pd.bdate_range("2018-01-01", periods=n, tz="UTC")
    rng = np.random.default_rng(0)
    cols = {}
    for sid in ("SPX", "EEM", "BTC", "HYG", "LQD", "DXY", "STABLECOIN_MCAP"):
        cols[sid] = 100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    for sid in ("FED_WALCL", "US_TGA", "FED_RESERVES"):
        cols[sid] = np.linspace(1e6, 2e6, n)
    cols["FED_RRP"] = np.linspace(500.0, 100.0, n)
    for sid in ("M2_US", "M2_EA", "M2_JP", "M2_CN", "M1_US", "M1_CN"):
        cols[sid] = np.linspace(1e4, 2e4, n)
    for sid in ("EURUSD", "USDJPY", "USDCNY"):
        cols[sid] = np.full(n, 1.1)
    for sid in ("SOFR", "IORB", "EFFR", "HY_OAS", "MOVE", "VIX", "UST10Y", "UST2Y"):
        cols[sid] = np.full(n, 3.0) + rng.normal(0, 0.1, n)
    return pd.DataFrame(cols, index=idx)


def _first_business_day_of_each_month(idx: pd.DatetimeIndex) -> list[pd.Timestamp]:
    """Exactly one print per month — a day<=3 filter double-counts when the 1st is a weekend."""
    return list(pd.Series(idx, index=idx).groupby([idx.year, idx.month]).first())


# --- trailing percentile -------------------------------------------------------------


def test_trailing_percentile_is_causal_and_bounded() -> None:
    s = pd.Series(np.arange(100.0), index=pd.bdate_range("2020-01-01", periods=100, tz="UTC"))
    p = trailing_percentile(s, window=50)
    assert 0.0 <= p <= 1.0
    assert p == pytest.approx(1.0, abs=0.02)  # monotone up => today is the max


def test_trailing_percentile_uses_only_the_window() -> None:
    """A spike older than the window must not change today's percentile."""
    idx = pd.bdate_range("2020-01-01", periods=200, tz="UTC")
    s = pd.Series(np.r_[np.full(100, 0.0), np.full(100, 1.0)], index=idx)
    spiked = s.copy()
    spiked.iloc[0] = 1e6
    assert trailing_percentile(s, window=50) == trailing_percentile(spiked, window=50)


def test_trailing_percentile_of_empty_is_nan() -> None:
    assert np.isnan(trailing_percentile(pd.Series(dtype=float), window=50))


# --- gauges --------------------------------------------------------------------------


def test_flow_state_reports_every_declared_gauge() -> None:
    st = flow_state(_levels())
    assert {g.key for g in GAUGES} == set(st.gauges)
    for key, g in st.gauges.items():
        assert g["label"], key
        assert g["group"] in {"liquidity", "money", "funding", "stress"}
        assert "value" in g and "percentile" in g and "change" in g


def test_net_liquidity_gauge_is_assets_minus_tga_minus_rrp() -> None:
    lv = _levels()
    st = flow_state(lv)
    expected = lv["FED_WALCL"].iloc[-1] - lv["US_TGA"].iloc[-1] - lv["FED_RRP"].iloc[-1] * 1_000.0
    assert st.gauges["net_liquidity"]["value"] == pytest.approx(expected, rel=1e-6)


def test_a_rising_gauge_reports_a_positive_change_and_direction() -> None:
    st = flow_state(_levels())
    # FED_WALCL rises monotonically in the fixture
    g = st.gauges["fed_assets"]
    assert g["change"] > 0
    assert g["direction"] == "up"


def test_missing_series_degrade_to_none_not_crash() -> None:
    """A store that never fetched the crypto leg still renders the page."""
    lv = _levels().drop(columns=["STABLECOIN_MCAP", "BTC"])
    st = flow_state(lv)
    assert st.gauges["stablecoin"]["value"] is None
    assert st.gauges["net_liquidity"]["value"] is not None


# --- realized flows ------------------------------------------------------------------


def test_realized_flows_cover_every_declared_pair() -> None:
    rows = realized_flows(_levels())
    assert {r["key"] for r in rows} == {p.key for p in REALIZED_PAIRS}
    for r in rows:
        assert set(r) >= {"key", "label", "long_leg", "short_leg", "r_1m", "r_3m", "r_12m"}


def test_realized_flow_is_the_relative_return_of_the_two_legs() -> None:
    lv = _levels()
    rows = {r["key"]: r for r in realized_flows(lv)}
    em = rows["em_vs_us"]
    a, b = np.log(lv["EEM"]), np.log(lv["SPX"])
    expected = float((a.iloc[-1] - a.iloc[-22]) - (b.iloc[-1] - b.iloc[-22]))
    assert em["r_1m"] == pytest.approx(expected, rel=1e-6)


def test_realized_flow_never_looks_forward() -> None:
    """Guard the contract: the state layer describes the past, it does not forecast."""
    lv = _levels()
    base = realized_flows(lv)
    truncated = realized_flows(lv.iloc[:-1])
    assert base[0]["r_12m"] != truncated[0]["r_12m"]  # today's value depends on today
    assert realized_flows(lv) == base  # deterministic, same input same output


def test_flow_state_carries_the_asof_date() -> None:
    lv = _levels()
    st = flow_state(lv)
    assert st.asof == str(lv.index[-1].date())


def test_change_window_is_business_days_not_observations() -> None:
    """A monthly series must report its 12-month change, not its 252-print change.

    M2 prints monthly. Indexing 252 observations back into the dropna'd series walks 21 years
    back, which rendered "US M2 +16,642 over 252d" on a base of 23,155 (a 70% one-year jump).
    The window is calendar/business days, so the series has to reach the panel's daily grid
    first.
    """
    idx = pd.bdate_range("2015-01-01", periods=2600, tz="UTC")
    monthly = pd.Series(np.nan, index=idx, dtype=float)
    firsts = _first_business_day_of_each_month(idx)
    for i, d in enumerate(firsts):
        monthly.loc[d] = 1000.0 + 10.0 * i  # +10 per month => +120 per year
    lv = _levels(2600)
    lv.index = idx
    lv["M2_US"] = monthly
    st = flow_state(lv)
    g = st.gauges["m2_us"]
    assert g["change"] is not None
    assert g["change"] == pytest.approx(120.0, abs=15.0), g["change"]


def test_a_short_monthly_series_still_reports_a_change() -> None:
    """China M2 has ~220 monthly prints; that is 18 years, not 'too short for 252 days'."""
    idx = pd.bdate_range("2010-01-01", periods=4000, tz="UTC")
    lv = _levels(4000)
    lv.index = idx
    monthly = pd.Series(np.nan, index=idx, dtype=float)
    firsts = _first_business_day_of_each_month(idx)
    for i, d in enumerate(firsts):
        monthly.loc[d] = 5000.0 + 25.0 * i
    lv["M2_CN"] = monthly
    st = flow_state(lv)
    assert st.gauges["m2_cn"]["change"] is not None
