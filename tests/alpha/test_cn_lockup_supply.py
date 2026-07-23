"""Contract tests for the CN lockup-expiry supply screen (pod I). No network, no fornax."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.cn_lockup_supply import (
    annualized_turnover,
    avoid_screen_weights,
    avoid_spread_weights,
    dose_response,
    ew_weights,
    limit_aware_construct,
    lockup_events,
    post_expiry_weights,
    rate_column_diagnostics,
    ratio_scale,
    rebalance_flags,
    top_pressure_screen_weights,
    unlock_matrix,
    window_pressure,
)

DATES = pd.date_range("2020-01-01", periods=60, freq="B", tz="UTC")
CODES = ["000001.XSHE", "000002.XSHE", "600000.XSHG", "600001.XSHG"]


def _close(n_days: int = 60) -> pd.DataFrame:
    idx = DATES[:n_days]
    return pd.DataFrame(
        {c: np.linspace(10.0, 12.0, len(idx)) + i for i, c in enumerate(CODES)}, index=idx
    )


def _locked() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "day": [DATES[10], DATES[10], DATES[30], DATES[40], DATES[50]],
            "code": [CODES[0], CODES[0], CODES[1], CODES[2], CODES[3]],
            # percent-scaled, as jqdata ships them; the last row has no rates at all (early era)
            "num": [1e8, 2e8, 3e8, 4e8, 5e8],
            "rate1": [1.0, 2.0, 3.0, 6.0, np.nan],
            "rate2": [2.0, 4.0, 6.0, 12.0, np.nan],
        }
    )


# ------------------------------------------------------------------ rate semantics / ingestion ---
def test_ratio_scale_detects_percent_vs_fraction() -> None:
    assert ratio_scale(pd.Series([1.0, 5.0, 12.0])) == 100.0
    assert ratio_scale(pd.Series([0.01, 0.05, 0.12])) == 1.0
    assert ratio_scale(pd.Series([np.nan, np.nan])) == 1.0


def test_rate_diagnostics_pins_rate2_as_the_float_share() -> None:
    diag = rate_column_diagnostics(_locked())
    assert diag["n_rows"] == 5
    # rate2 = 2 x rate1 in the fixture => rate2 has the smaller denominator (float shares)
    assert diag["median_rate2_over_rate1"] == pytest.approx(2.0)
    assert "FLOAT" in diag["interpretation"]
    assert diag["rate2_scale_divisor"] == 100.0
    # the NaN row is visible as reduced coverage in its year, not silently filled
    assert min(diag["nonnull_share_by_year"]["rate2"].values()) < 1.0


def test_lockup_events_scales_to_fraction_sums_same_day_and_drops_missing_rates() -> None:
    ev = lockup_events(_locked(), prefer="rate2")
    assert list(ev.columns) == ["code", "day", "ratio", "num"]
    assert len(ev) == 3  # two same-day tranches merged, the NaN-rate row dropped
    row = ev[(ev["code"] == CODES[0])].iloc[0]
    assert row["ratio"] == pytest.approx(0.06)  # (2% + 4%) as a FRACTION
    assert CODES[3] not in set(ev["code"])  # never back-filled from another year


def test_lockup_events_auto_prefers_rate2_then_rate1() -> None:
    frame = _locked()
    frame.loc[0, "rate2"] = np.nan
    ev = lockup_events(frame, prefer="auto")
    merged = ev[ev["code"] == CODES[0]].iloc[0]
    assert merged["ratio"] == pytest.approx(0.01 + 0.04)  # rate1 fallback + rate2


def test_lockup_events_requires_the_jqdata_schema() -> None:
    with pytest.raises(KeyError):
        lockup_events(pd.DataFrame({"code": ["x"], "num": [1.0]}))


# ------------------------------------------------------------------------------ pressure panels ---
def test_unlock_matrix_snaps_events_forward_to_the_next_session() -> None:
    events = pd.DataFrame(
        {"code": [CODES[0]], "day": [DATES[10] + pd.Timedelta(hours=13)], "ratio": [0.05]}
    )
    mat = unlock_matrix(events, DATES, CODES)
    assert mat.iloc[10][CODES[0]] == 0.0  # 13:00 on bar 10 is after that session
    assert mat.iloc[11][CODES[0]] == pytest.approx(0.05)


def test_window_pressure_ahead_is_strictly_future_and_behind_strictly_past() -> None:
    mat = unlock_matrix(
        pd.DataFrame({"code": [CODES[0]], "day": [DATES[10]], "ratio": [0.05]}), DATES, CODES
    )
    ahead = window_pressure(mat, window=5, direction="ahead")[CODES[0]]
    behind = window_pressure(mat, window=5, direction="behind")[CODES[0]]
    assert ahead.iloc[5] == pytest.approx(0.05)  # (5, 10] contains the event
    assert ahead.iloc[10] == 0.0  # the event day itself is no longer "ahead"
    assert behind.iloc[9] == 0.0  # not yet happened
    assert behind.iloc[10] == pytest.approx(0.05)  # [6, 10] contains it
    assert behind.iloc[15] == 0.0  # fallen out of the window


def test_window_pressure_behind_is_truncation_invariant() -> None:
    """The backward window must not change when future bars are removed (the causal half)."""
    mat = unlock_matrix(
        pd.DataFrame({"code": [CODES[0]], "day": [DATES[10]], "ratio": [0.05]}), DATES, CODES
    )
    full = window_pressure(mat, window=5, direction="behind")
    trunc = window_pressure(mat.iloc[:-20], window=5, direction="behind")
    pd.testing.assert_frame_equal(full.loc[trunc.index], trunc)


def test_window_pressure_rejects_bad_window() -> None:
    with pytest.raises(ValueError, match="window"):
        window_pressure(pd.DataFrame({"a": [0.0]}), window=0)


# ------------------------------------------------------------------------ portfolio construction --
def test_rebalance_flags_fire_on_the_first_session_of_each_month() -> None:
    flags = rebalance_flags(pd.DatetimeIndex(DATES))
    assert flags[0]
    months = pd.PeriodIndex(DATES, freq="M")
    assert int(flags.sum()) == len(set(months))
    assert rebalance_flags(pd.DatetimeIndex(DATES), monthly=False).all()


def _bundle(pressure_on: str | None = CODES[0]) -> dict[str, pd.DataFrame]:
    close = _close()
    pressure = pd.DataFrame(0.0, index=close.index, columns=close.columns)
    if pressure_on is not None:
        pressure[pressure_on] = 0.05
    return {"close": close, "pressure_ahead": pressure, "pressure_behind": pressure}


def test_avoid_screen_drops_the_pressured_name_and_stays_fully_invested() -> None:
    w = avoid_screen_weights(_bundle(), threshold=0.01)
    assert (w[CODES[0]] == 0.0).all()
    assert w.sum(axis=1).round(9).eq(1.0).all()
    assert w[CODES[1]].iloc[-1] == pytest.approx(1 / 3)


def test_avoid_screen_falls_back_to_the_full_basket_instead_of_going_to_cash() -> None:
    b = _bundle()
    b["pressure_ahead"] = pd.DataFrame(
        0.05, index=b["close"].index, columns=b["close"].columns
    )  # everything is under pressure
    w = avoid_screen_weights(b, threshold=0.01)
    assert w.sum(axis=1).round(9).eq(1.0).all()  # never a timing bet


def test_ew_weights_equal_weight_every_live_name() -> None:
    w = ew_weights(_bundle())
    assert w.iloc[-1].round(9).eq(round(1 / 4, 9)).all()


def test_held_names_that_stop_pricing_are_liquidated_and_the_book_renormalizes() -> None:
    b = _bundle(pressure_on=None)
    b["close"] = b["close"].copy()
    b["close"].iloc[40:, 0] = np.nan  # a delisting mid-hold
    w = ew_weights(b)
    assert w.iloc[-1, 0] == 0.0
    assert w.iloc[-1].sum() == pytest.approx(1.0)


def test_top_pressure_screen_only_drops_the_largest_dose() -> None:
    b = _bundle(pressure_on=None)
    p = b["pressure_ahead"].copy()
    p[CODES[0]] = 0.20
    p[CODES[1]] = 0.02
    p[CODES[2]] = 0.01
    b["pressure_ahead"] = p
    w = top_pressure_screen_weights(b, frac=0.34)  # 3 event names -> drop the top 1
    assert w[CODES[0]].iloc[-1] == 0.0
    assert w[CODES[1]].iloc[-1] > 0.0
    assert w[CODES[2]].iloc[-1] > 0.0


def test_post_expiry_book_holds_only_names_whose_unlock_already_happened() -> None:
    w = post_expiry_weights(_bundle(), threshold=0.01)
    assert w[CODES[0]].iloc[-1] == pytest.approx(1.0)
    assert w[CODES[1]].iloc[-1] == 0.0


def test_ls_diagnostic_is_dollar_neutral_and_shorts_the_unlock() -> None:
    w = avoid_spread_weights(_bundle(), frac=0.5)
    last = w.iloc[-1]
    assert last[CODES[0]] < 0  # the unlock name is the short leg
    assert last.sum() == pytest.approx(0.0, abs=1e-9)
    assert last.abs().sum() == pytest.approx(1.0)


def test_signals_are_invariant_to_truncating_future_bars() -> None:
    """Every weight function must reproduce shared dates on a future-truncated bundle."""
    b = _bundle()
    trunc = {k: v.iloc[:-15] for k, v in b.items()}
    for fn in (
        lambda x: avoid_screen_weights(x, threshold=0.01),
        lambda x: post_expiry_weights(x, threshold=0.01),
        lambda x: top_pressure_screen_weights(x, frac=0.5),
        lambda x: avoid_spread_weights(x, frac=0.5),
        ew_weights,
    ):
        full, cut = fn(b), fn(trunc)
        pd.testing.assert_frame_equal(full.loc[cut.index], cut)


def test_monthly_cadence_keeps_turnover_low() -> None:
    b = _bundle()
    monthly = annualized_turnover(avoid_screen_weights(b, threshold=0.01), 243)
    daily = annualized_turnover(avoid_screen_weights(b, threshold=0.01, monthly=False), 243)
    assert monthly <= daily
    assert np.isfinite(monthly)


# ----------------------------------------------------------------------------- market structure ---
def test_limit_aware_construct_clips_shorts_and_freezes_limit_bars() -> None:
    close = _close()
    at_limit = pd.DataFrame(False, index=close.index, columns=close.columns)
    at_limit.iloc[5:8, 0] = True
    w = pd.DataFrame(0.25, index=close.index, columns=close.columns)
    w.iloc[:, 1] = -0.25
    out = limit_aware_construct("cn.stock")(w, {"close": close, "at_limit": at_limit})
    assert (out.iloc[:, 1] >= 0).all()  # no single-name shorts in A-shares
    # the limit bars carry the previous decision forward rather than filling
    assert out.iloc[5, 0] == pytest.approx(out.iloc[4, 0])


def test_limit_aware_construct_works_without_a_limit_panel() -> None:
    close = _close()
    w = pd.DataFrame(0.25, index=close.index, columns=close.columns)
    out = limit_aware_construct("cn.stock")(w, {"close": close})
    assert out.shape == w.shape


# --------------------------------------------------------------------------------- dose-response --
def test_dose_response_recovers_a_planted_monotone_supply_drag() -> None:
    rng = np.random.default_rng(0)
    idx = pd.date_range("2018-01-01", periods=600, freq="B", tz="UTC")
    codes = [f"{600000 + i}.XSHG" for i in range(40)]
    doses = np.linspace(0.001, 0.2, len(codes))
    close = pd.DataFrame(index=idx, columns=codes, dtype=float)
    pressure = pd.DataFrame(0.0, index=idx, columns=codes)
    for j, c in enumerate(codes):
        drift = -0.004 * doses[j]  # bigger unlock -> worse forward return
        close[c] = 10.0 * np.exp(np.cumsum(rng.normal(drift, 0.001, len(idx))))
        pressure[c] = doses[j]
    res = dose_response(pressure, close, horizon=20, n_bins=5, step=5, min_names=10)
    assert res["n_obs_total"] > 0
    assert res["spearman_bin_vs_excess"] == pytest.approx(-1.0)
    assert res["top_minus_bottom_excess"] < 0
    assert res["monotone_as_expected"] is True


def test_dose_response_reports_nothing_when_no_name_has_an_unlock() -> None:
    close = _close()
    flat = pd.DataFrame(0.0, index=close.index, columns=close.columns)
    res = dose_response(flat, close, horizon=5, n_bins=5, step=5, min_names=10)
    assert res["n_obs_total"] == 0
    assert np.isnan(res["spearman_bin_vs_excess"])
    assert res["monotone_as_expected"] is False
