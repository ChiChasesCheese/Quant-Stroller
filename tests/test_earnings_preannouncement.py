"""quant.alpha.earnings_preannouncement — surprise construction + strict-PIT panel (no network).

The two things pinned here: (1) the surprise is the midpoint of the announced YoY net-profit range,
robust to NaN / one-sided / turnaround extremes; (2) the daily panel and the single-name Factor are
strictly point-in-time — a surprise is visible from its ``pub_date`` and NEVER one bar before, so a
truncation of the calendar that drops the announcement day cannot leak the value backwards.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.earnings_preannouncement import (
    PreannounceSurpriseFactor,
    preannounce_panel,
    preannounce_surprise,
    xs_preannounce_weights,
)


def _forecast(rows: list[dict[str, object]]) -> pd.DataFrame:
    """A fin_forecast-schema frame from partial rows (missing bounds default to NaN)."""
    base = {
        "code": "000001.XSHE",
        "pub_date": "2020-06-01",
        "profit_ratio_min": np.nan,
        "profit_ratio_max": np.nan,
    }
    return pd.DataFrame([{**base, **r} for r in rows])


# --------------------------------------------------------------------------- surprise construction


def test_surprise_is_midpoint_of_yoy_range() -> None:
    fc = _forecast([{"code": "AAA.XSHE", "profit_ratio_min": 30.0, "profit_ratio_max": 70.0}])
    ev = preannounce_surprise(fc)
    assert list(ev.columns) == ["code", "pub_date", "surprise"]
    assert ev.shape[0] == 1
    assert ev["surprise"].iloc[0] == 50.0
    assert ev["pub_date"].dt.tz is not None  # tz-aware (UTC)


def test_one_sided_bound_still_yields_a_surprise() -> None:
    # only a lower bound announced ("净利润同比增长不低于 40%") — still information, not dropped.
    fc = _forecast([{"code": "AAA.XSHE", "profit_ratio_min": 40.0}])
    ev = preannounce_surprise(fc)
    assert ev.shape[0] == 1
    assert ev["surprise"].iloc[0] == 40.0


def test_both_bounds_nan_is_dropped() -> None:
    fc = _forecast([{"code": "AAA.XSHE"}])  # a 扭亏 row with no usable ratio
    ev = preannounce_surprise(fc)
    assert ev.empty
    assert list(ev.columns) == ["code", "pub_date", "surprise"]


def test_extreme_turnaround_is_winsorized() -> None:
    fc = _forecast(
        [{"code": "AAA.XSHE", "profit_ratio_min": 50_000.0, "profit_ratio_max": 90_000.0}]
    )
    ev = preannounce_surprise(fc, clip_pct=1000.0)
    assert ev["surprise"].iloc[0] == 1000.0  # clipped, not 70000
    ev_raw = preannounce_surprise(fc, clip_pct=None)
    assert ev_raw["surprise"].iloc[0] == 70_000.0


def test_same_day_revision_keeps_last() -> None:
    fc = _forecast(
        [
            {
                "code": "AAA.XSHE",
                "pub_date": "2020-06-01",
                "profit_ratio_min": 10.0,
                "profit_ratio_max": 20.0,
            },
            {
                "code": "AAA.XSHE",
                "pub_date": "2020-06-01",
                "profit_ratio_min": 30.0,
                "profit_ratio_max": 40.0,
            },
        ]
    )
    ev = preannounce_surprise(fc)
    assert ev.shape[0] == 1
    assert ev["surprise"].iloc[0] == 35.0  # the last row for that (code, pub_date)


def test_empty_forecast_yields_empty_events() -> None:
    empty = pd.DataFrame(columns=["code", "pub_date", "profit_ratio_min", "profit_ratio_max"])
    ev = preannounce_surprise(empty)
    assert ev.empty and list(ev.columns) == ["code", "pub_date", "surprise"]


# ----------------------------------------------------------------------------------- PIT panel


def test_panel_value_visible_from_pub_date_never_before() -> None:
    dates = pd.bdate_range("2020-01-01", periods=40, tz="UTC")
    pub = dates[20]
    ev = pd.DataFrame({"code": ["ZZ.XSHE"], "pub_date": [pub], "surprise": [55.0]})
    panel = preannounce_panel(ev, dates, stale_days=1000)
    assert np.isnan(panel.loc[dates[19], "ZZ.XSHE"])  # strictly before the announcement -> NaN
    assert panel.loc[pub, "ZZ.XSHE"] == 55.0  # visible from pub_date
    assert panel.loc[dates[21], "ZZ.XSHE"] == 55.0  # held forward while fresh


def test_panel_expires_after_stale_days() -> None:
    dates = pd.bdate_range("2020-01-01", periods=120, tz="UTC")
    pub = dates[0]
    ev = pd.DataFrame({"code": ["ZZ.XSHE"], "pub_date": [pub], "surprise": [12.0]})
    panel = preannounce_panel(ev, dates, stale_days=30)
    assert panel.loc[dates[(dates - pub).days <= 30], "ZZ.XSHE"].notna().all()
    assert panel.loc[dates[(dates - pub).days > 30], "ZZ.XSHE"].isna().all()


def test_empty_events_yield_empty_panel() -> None:
    dates = pd.bdate_range("2020-01-01", periods=5, tz="UTC")
    panel = preannounce_panel(preannounce_surprise(_forecast([{}])), dates)
    assert panel.empty or panel.isna().all().all()


# ------------------------------------------------------- lookahead counterexample (truncation)


def test_truncating_calendar_before_pub_date_removes_the_signal() -> None:
    """The lookahead reductio: a surprise announced on day d must be UNKNOWABLE on any calendar
    that ends before d. If the value leaked backwards, truncating the dates to end at d-1 would
    still show it — it must not."""
    dates = pd.bdate_range("2020-01-01", periods=40, tz="UTC")
    pub = dates[20]
    ev = pd.DataFrame({"code": ["ZZ.XSHE"], "pub_date": [pub], "surprise": [7.0]})
    full = preannounce_panel(ev, dates, stale_days=1000)
    truncated = preannounce_panel(ev, dates[:20], stale_days=1000)  # calendar ends at d-1
    # on the overlapping (pre-announcement) dates the two panels are identical AND all-NaN:
    # no future announcement bled into the past.
    assert truncated.reindex(columns=full.columns).isna().all().all()
    assert full.loc[dates[:20]].isna().all().all()


def test_factor_is_pit_and_matches_panel() -> None:
    dates = pd.bdate_range("2020-01-01", periods=40, tz="UTC")
    bars = pd.DataFrame(
        {"ts": dates, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}
    )
    pub = dates[20]
    fc = _forecast(
        [
            {
                "code": "AAA.XSHE",
                "pub_date": str(pub.date()),
                "profit_ratio_min": 20.0,
                "profit_ratio_max": 60.0,
            }
        ]
    )
    factor = PreannounceSurpriseFactor(fc, "AAA.XSHE", stale_days=1000)
    out = factor(bars)
    assert out.name == "preannounce_surprise"
    assert len(out) == len(bars)
    assert out.iloc[19] != out.iloc[19] or np.isnan(out.iloc[19])  # NaN strictly before pub_date
    assert out.iloc[20] == 40.0  # midpoint visible from pub_date

    # truncation invariance on the Factor itself: scoring only the pre-announcement bars must
    # produce all-NaN — the future surprise cannot appear early.
    early = factor(bars.iloc[:20].reset_index(drop=True))
    assert early.isna().all()


def test_factor_unknown_code_is_all_nan() -> None:
    dates = pd.bdate_range("2020-01-01", periods=10, tz="UTC")
    bars = pd.DataFrame(
        {"ts": dates, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}
    )
    fc = _forecast([{"code": "AAA.XSHE", "profit_ratio_min": 10.0, "profit_ratio_max": 20.0}])
    out = PreannounceSurpriseFactor(fc, "ZZZ.XSHE").compute(bars)
    assert out.isna().all() and len(out) == len(bars)


# ------------------------------------------------------------------- cross-sectional weights


def test_xs_weights_are_long_only_and_sum_to_one() -> None:
    dates = pd.bdate_range("2020-01-01", periods=5, tz="UTC")
    cols = ["A.XSHE", "B.XSHE", "C.XSHE", "D.XSHE"]
    close = pd.DataFrame(1.0, index=dates, columns=cols)
    surprise = pd.DataFrame([[80.0, 40.0, 10.0, 5.0]] * len(dates), index=dates, columns=cols)
    w = xs_preannounce_weights({"close": close, "surprise": surprise}, frac=0.5)
    assert (w >= 0).all().all()  # long-only
    row = w.iloc[0]
    assert abs(row.sum() - 1.0) < 1e-9
    # top 50% of 4 positive-eligible names -> the 2 highest surprises (A, B), 0.5 each
    assert row["A.XSHE"] == 0.5 and row["B.XSHE"] == 0.5
    assert row["C.XSHE"] == 0 and row["D.XSHE"] == 0


def test_xs_weights_positive_only_excludes_negative_surprises() -> None:
    dates = pd.bdate_range("2020-01-01", periods=3, tz="UTC")
    cols = ["A.XSHE", "B.XSHE"]
    close = pd.DataFrame(1.0, index=dates, columns=cols)
    surprise = pd.DataFrame([[-5.0, -9.0]] * len(dates), index=dates, columns=cols)
    w = xs_preannounce_weights({"close": close, "surprise": surprise}, frac=0.5)
    assert (w == 0).all().all()  # nothing positive -> no book


def test_xs_weights_skip_names_without_price() -> None:
    dates = pd.bdate_range("2020-01-01", periods=2, tz="UTC")
    close = pd.DataFrame({"A.XSHE": [np.nan, np.nan], "B.XSHE": [1.0, 1.0]}, index=dates)
    surprise = pd.DataFrame({"A.XSHE": [99.0, 99.0], "B.XSHE": [5.0, 5.0]}, index=dates)
    w = xs_preannounce_weights({"close": close, "surprise": surprise}, frac=1.0)
    assert (w["A.XSHE"] == 0).all()  # no price -> untradable despite highest surprise
    assert (w["B.XSHE"] == 1.0).all()
