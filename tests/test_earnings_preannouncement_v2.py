"""quant.alpha.earnings_preannouncement_v2 — beta-neutralization + big-surprise gate (no network).

Pins the three things v2 adds on top of the v1 event construction: (1) the surprise is still the
strictly-PIT midpoint of the announced YoY range (re-derived here, so its behaviour must match v1);
(2) the neutralization is correct — the beta residual is orthogonal to beta per bar, and the rolling
beta is strictly point-in-time (a future close cannot change an earlier bar's beta); (3) the
cross-sectional weights are long-only-sum-1 or dollar-neutral-sum-0 as declared. The lookahead
counterexamples (truncating the calendar before an event, and perturbing a future close) prove no
value leaks backwards. Everything is in-memory — no network.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.earnings_preannouncement_v2 import (
    beta_residual_surprise,
    big_surprise_panel,
    cross_sectional_z,
    preannounce_panel,
    preannounce_surprise,
    rolling_beta_panel,
    xs_weights,
)


def _forecast(rows: list[dict[str, object]]) -> pd.DataFrame:
    base = {
        "code": "000001.XSHE",
        "pub_date": "2020-06-01",
        "profit_ratio_min": np.nan,
        "profit_ratio_max": np.nan,
    }
    return pd.DataFrame([{**base, **r} for r in rows])


# --------------------------------------------------------------------- surprise construction (v1 parity)
def test_surprise_is_midpoint_and_pit() -> None:
    fc = _forecast([{"code": "AAA.XSHE", "profit_ratio_min": 30.0, "profit_ratio_max": 70.0}])
    ev = preannounce_surprise(fc)
    assert list(ev.columns) == ["code", "pub_date", "surprise"]
    assert ev["surprise"].iloc[0] == 50.0
    assert ev["pub_date"].dt.tz is not None


def test_one_sided_bound_and_nan_and_winsorize() -> None:
    assert (
        preannounce_surprise(_forecast([{"code": "A.XSHE", "profit_ratio_min": 40.0}]))[
            "surprise"
        ].iloc[0]
        == 40.0
    )
    assert preannounce_surprise(_forecast([{"code": "A.XSHE"}])).empty  # both bounds NaN -> dropped
    ev = preannounce_surprise(
        _forecast([{"code": "A.XSHE", "profit_ratio_min": 50_000.0, "profit_ratio_max": 90_000.0}]),
        clip_pct=1000.0,
    )
    assert ev["surprise"].iloc[0] == 1000.0  # winsorized


def test_same_day_revision_keeps_last() -> None:
    fc = _forecast(
        [
            {"code": "A.XSHE", "profit_ratio_min": 10.0, "profit_ratio_max": 20.0},
            {"code": "A.XSHE", "profit_ratio_min": 30.0, "profit_ratio_max": 40.0},
        ]
    )
    ev = preannounce_surprise(fc)
    assert ev.shape[0] == 1 and ev["surprise"].iloc[0] == 35.0


# --------------------------------------------------------------------------------- PIT panel + lookahead
def test_panel_visible_from_pub_date_never_before() -> None:
    dates = pd.bdate_range("2020-01-01", periods=40, tz="UTC")
    pub = dates[20]
    ev = pd.DataFrame({"code": ["ZZ.XSHE"], "pub_date": [pub], "surprise": [55.0]})
    panel = preannounce_panel(ev, dates, stale_days=1000)
    assert np.isnan(panel.loc[dates[19], "ZZ.XSHE"])
    assert panel.loc[pub, "ZZ.XSHE"] == 55.0
    assert panel.loc[dates[21], "ZZ.XSHE"] == 55.0


def test_truncating_calendar_before_pub_date_removes_the_signal() -> None:
    """Lookahead reductio: a surprise on day d must be UNKNOWABLE on a calendar ending at d-1."""
    dates = pd.bdate_range("2020-01-01", periods=40, tz="UTC")
    pub = dates[20]
    ev = pd.DataFrame({"code": ["ZZ.XSHE"], "pub_date": [pub], "surprise": [7.0]})
    full = preannounce_panel(ev, dates, stale_days=1000)
    truncated = preannounce_panel(ev, dates[:20], stale_days=1000)
    assert truncated.reindex(columns=full.columns).isna().all().all()
    assert full.loc[dates[:20]].isna().all().all()


# ------------------------------------------------------------------------------- beta neutralization
def test_rolling_beta_is_strictly_pit() -> None:
    """A future close cannot change an earlier bar's beta (shift(1) trailing estimate)."""
    rng = np.random.default_rng(0)
    dates = pd.bdate_range("2020-01-01", periods=200, tz="UTC")
    cols = [f"S{i}" for i in range(6)]
    close = pd.DataFrame(
        100 * np.exp(np.cumsum(rng.normal(0, 0.01, (len(dates), len(cols))), axis=0)),
        index=dates,
        columns=cols,
    )
    beta = rolling_beta_panel(close, window=60, min_periods=30)
    perturbed = close.copy()
    perturbed.iloc[-1] *= 1.5  # blow up the LAST bar only
    beta_p = rolling_beta_panel(perturbed, window=60, min_periods=30)
    # every existing bar's beta is unchanged — the future perturbation did not leak backwards.
    pd.testing.assert_frame_equal(beta, beta_p)


def test_beta_residual_is_orthogonal_to_beta_per_bar() -> None:
    """The residual surprise is uncorrelated with beta across the cross-section on each bar."""
    dates = pd.bdate_range("2020-01-01", periods=1, tz="UTC")
    cols = ["A", "B", "C", "D", "E"]
    # surprise strongly correlated with beta by construction: surprise = 3*beta + small noise.
    beta_vals = np.array([0.5, 0.8, 1.0, 1.3, 1.6])
    surprise_vals = 3.0 * beta_vals + np.array([0.1, -0.2, 0.05, 0.2, -0.1])
    surprise = pd.DataFrame([surprise_vals], index=dates, columns=cols)
    beta = pd.DataFrame([beta_vals], index=dates, columns=cols)
    resid = beta_residual_surprise(surprise, beta)
    row = resid.iloc[0].to_numpy()
    # residual orthogonal to beta: correlation across names ~ 0, and it is NOT just the raw surprise.
    assert abs(np.corrcoef(row, beta_vals)[0, 1]) < 1e-9
    assert not np.allclose(row, surprise_vals)


def test_beta_residual_falls_back_when_too_few_names() -> None:
    dates = pd.bdate_range("2020-01-01", periods=1, tz="UTC")
    surprise = pd.DataFrame([[10.0, 20.0, np.nan]], index=dates, columns=["A", "B", "C"])
    beta = pd.DataFrame([[1.0, 1.2, 0.9]], index=dates, columns=["A", "B", "C"])
    resid = beta_residual_surprise(surprise, beta)  # only 2 joint-valid -> fall back to raw
    assert resid.iloc[0]["A"] == 10.0 and resid.iloc[0]["B"] == 20.0
    assert np.isnan(resid.iloc[0]["C"])


# --------------------------------------------------------------------------------- big-surprise gate
def test_big_surprise_gate_keeps_only_extremes() -> None:
    dates = pd.bdate_range("2020-01-01", periods=1, tz="UTC")
    cols = ["A", "B", "C", "D", "E"]
    surprise = pd.DataFrame([[100.0, 0.0, 1.0, -1.0, 2.0]], index=dates, columns=cols)
    z = cross_sectional_z(surprise).iloc[0]
    assert abs(z["A"]) >= 1.5  # the outlier
    gated = big_surprise_panel(surprise, z_min=1.5)
    assert gated.iloc[0]["A"] == 100.0  # kept, original value (not the z-score)
    assert gated.iloc[0][["B", "C", "D", "E"]].isna().all()  # the pack is dropped


# --------------------------------------------------------------------------- cross-sectional weights
def test_long_only_weights_sum_to_one_positive_only() -> None:
    dates = pd.bdate_range("2020-01-01", periods=2, tz="UTC")
    cols = ["A", "B", "C", "D"]
    close = pd.DataFrame(1.0, index=dates, columns=cols)
    # A,B,D positive, C negative (excluded by positive_only) -> 3 live; frac=2/3 -> top 2 = A,B.
    surprise = pd.DataFrame([[80.0, 40.0, -5.0, 10.0]] * 2, index=dates, columns=cols)
    w = xs_weights({"close": close, "surprise": surprise}, frac=2 / 3, mode="long_only")
    row = w.iloc[0]
    assert (w >= 0).all().all() and abs(row.sum() - 1.0) < 1e-9
    assert row["A"] == 0.5 and row["B"] == 0.5 and row["C"] == 0.0 and row["D"] == 0.0


def test_dollar_neutral_weights_net_zero_gross_one() -> None:
    dates = pd.bdate_range("2020-01-01", periods=2, tz="UTC")
    cols = ["A", "B", "C", "D", "E", "F"]
    surprise = pd.DataFrame(
        [[90.0, 70.0, 10.0, -10.0, -40.0, -80.0]] * 2, index=dates, columns=cols
    )
    close = pd.DataFrame(1.0, index=dates, columns=cols)
    w = xs_weights({"close": close, "surprise": surprise}, frac=1 / 3, mode="dollar_neutral")
    row = w.iloc[0]
    assert abs(row.sum()) < 1e-9  # dollar-neutral
    assert abs(row.abs().sum() - 1.0) < 1e-9  # gross 1
    assert row["A"] > 0 and row["B"] > 0  # top surprises long
    assert row["E"] < 0 and row["F"] < 0  # bottom surprises short


def test_weights_skip_names_without_price() -> None:
    dates = pd.bdate_range("2020-01-01", periods=1, tz="UTC")
    close = pd.DataFrame({"A": [np.nan], "B": [1.0]}, index=dates)
    surprise = pd.DataFrame({"A": [99.0], "B": [5.0]}, index=dates)
    w = xs_weights({"close": close, "surprise": surprise}, frac=1.0, mode="long_only")
    assert w.iloc[0]["A"] == 0.0 and w.iloc[0]["B"] == 1.0
