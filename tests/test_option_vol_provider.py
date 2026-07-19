"""Contract tests for OptionVolProvider + the VRP/skew overlay signals.

Hermetic: all frames are synthetic (no fornax, no network). Option closes are priced with
Black-Scholes at a *known* sigma so the inversion is checked against ground truth, and the
causal signals are checked for truncation invariance (the lookahead counter-example)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest
from scipy.stats import norm

from quant.data.options.provider import (
    OptionVolProvider,
    bs_implied_vol,
    option_vol_panels,
)
from quant.data.options.signals import (
    VrpRegimeOverlay,
    putcall_skew,
    vrp_from_iv,
    vrp_risk_off_score,
)


def _bs_price(s: float, k: float, t: float, sigma: float, r: float, is_call: bool) -> float:
    d1 = (np.log(s / k) + (r + sigma**2 / 2) * t) / (sigma * np.sqrt(t))
    d2 = d1 - sigma * np.sqrt(t)
    if is_call:
        return float(s * norm.cdf(d1) - k * np.exp(-r * t) * norm.cdf(d2))
    return float(k * np.exp(-r * t) * norm.cdf(-d2) - s * norm.cdf(-d1))


def _synthetic_frames(
    *,
    n_dates: int = 40,
    call_sigma: float = 0.22,
    put_sigma: float = 0.28,
    r: float = 0.02,
    with_underlying: bool = True,
    with_cp_col: bool = True,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Two underlyings x {call, put}, each an ATM contract priced at a known sigma."""
    dates = pd.date_range("2022-01-03", periods=n_dates, freq="B", tz="UTC")
    unders = {"510050": "SSE", "510300": "SSE"}
    strike = 3.0
    expiry = dates[-1] + pd.Timedelta(days=30)
    daily_rows, greek_rows, info_rows = [], [], []
    for u, exch in unders.items():
        for cp, sig, delta in (("C", call_sigma, 0.5), ("P", put_sigma, -0.5)):
            code = f"{u}{cp}2203M0{strike:.0f}"
            t = (expiry - dates[0]).days / 365.0
            price = _bs_price(strike, strike, t, sig, r, cp == "C")
            for d in dates:
                daily_rows.append({"code": code, "date": d, "close": price, "exchange_code": exch})
                greek_rows.append({"code": code, "date": d, "delta": delta})
            info_row: dict[str, object] = {
                "code": code,
                "strike_price": strike,
                "expire_date": expiry,
            }
            if with_cp_col:
                info_row["contract_type"] = "CO" if cp == "C" else "PO"
            if with_underlying:
                info_row["underlying_symbol"] = u
            info_rows.append(info_row)
    return (
        pd.DataFrame(daily_rows),
        pd.DataFrame(greek_rows),
        pd.DataFrame(info_rows),
    )


# --------------------------------------------------------------------------- IV inversion


def test_bs_iv_recovers_known_sigma() -> None:
    """Round-trip: price at sigma, invert, recover it (the math oracle)."""
    strike, t, sig, r = 3.0, 0.1, 0.25, 0.02
    for is_call in (True, False):
        price = _bs_price(strike, strike, t, sig, r, is_call)
        got = bs_implied_vol(
            np.array([strike]), np.array([t]), np.array([price]), np.array([is_call]), r=r
        )
        assert got[0] == pytest.approx(sig, abs=1e-3)


# --------------------------------------------------------------------------- provider build


def test_build_shape_dtype_and_skew() -> None:
    panel = option_vol_panels(*_synthetic_frames())
    assert not panel.empty
    assert list(panel.atm_iv.columns) == ["510050", "510300"]
    assert panel.underlying_key == "underlying_symbol"
    # inverted IV matches the sigma each leg was priced at
    assert panel.call_iv["510050"].dropna().iloc[0] == pytest.approx(0.22, abs=2e-3)
    assert panel.put_iv["510050"].dropna().iloc[0] == pytest.approx(0.28, abs=2e-3)
    # put priced richer than call -> positive put-call skew
    assert (panel.skew["510050"].dropna() > 0).all()
    assert panel.atm_iv.index.tz is not None
    assert panel.atm_iv.to_numpy().dtype.kind == "f"


def test_single_bar_shape() -> None:
    daily, greeks, info = _synthetic_frames(n_dates=1)
    panel = option_vol_panels(daily, greeks, info)
    assert panel.atm_iv.shape == (1, 2)


def test_empty_input_returns_empty_panel() -> None:
    empty = pd.DataFrame()
    panel = option_vol_panels(empty, empty, empty)
    assert panel.empty
    assert panel.underlying_key == ""


def test_missing_required_columns_returns_empty() -> None:
    daily, greeks, info = _synthetic_frames()
    info_no_strike = info.drop(columns=["strike_price"])
    assert option_vol_panels(daily, greeks, info_no_strike).empty


def test_nan_close_and_delta_are_dropped() -> None:
    daily, greeks, info = _synthetic_frames()
    daily.loc[daily.index[:5], "close"] = np.nan
    greeks.loc[greeks.index[5:10], "delta"] = np.nan
    panel = option_vol_panels(daily, greeks, info)
    # survives NaNs without raising and still produces finite IV somewhere
    assert not panel.empty
    assert np.isfinite(panel.atm_iv.to_numpy()).any()


def test_underlying_fallback_to_exchange_code() -> None:
    daily, greeks, info = _synthetic_frames(with_underlying=False)
    panel = option_vol_panels(daily, greeks, info)
    assert panel.underlying_key == "exchange_code"
    assert list(panel.atm_iv.columns) == ["SSE"]


def test_callput_fallback_to_delta_sign() -> None:
    """No explicit call/put column -> split by the sign of delta."""
    daily, greeks, info = _synthetic_frames(with_cp_col=False)
    panel = option_vol_panels(daily, greeks, info)
    assert not panel.call_iv.dropna(how="all").empty
    assert not panel.put_iv.dropna(how="all").empty


def test_provider_off_host_is_empty(tmp_path: object) -> None:
    prov = OptionVolProvider(root=str(tmp_path))  # type: ignore[arg-type]
    assert prov.available() is False
    assert prov.build().empty


# --------------------------------------------------------------------------- signals


def test_vrp_from_iv_and_skew() -> None:
    iv = pd.Series([0.30, 0.25], index=pd.date_range("2022-01-03", periods=2, tz="UTC"))
    rv = pd.Series([0.20, 0.20], index=iv.index)
    assert list(vrp_from_iv(iv, rv)) == pytest.approx([0.10, 0.05])
    call = pd.Series([0.20, 0.22])
    put = pd.Series([0.28, 0.25])
    assert list(putcall_skew(call, put)) == pytest.approx([0.08, 0.03])


def test_vrp_risk_off_score_range_and_warmup() -> None:
    idx = pd.date_range("2020-01-01", periods=400, freq="B", tz="UTC")
    rng = np.random.default_rng(0)
    vrp = pd.Series(rng.normal(0.05, 0.02, len(idx)), index=idx)
    score = vrp_risk_off_score(vrp, vrp_window=60)
    assert score.dropna().between(0.0, 1.0).all()
    assert score.iloc[:20].isna().all()  # leading window not warmed up


def test_vrp_risk_off_score_truncation_invariant() -> None:
    """Lookahead counter-example: the causal score up to t must not depend on future rows."""
    idx = pd.date_range("2020-01-01", periods=300, freq="B", tz="UTC")
    rng = np.random.default_rng(1)
    vrp = pd.Series(rng.normal(0.04, 0.03, len(idx)), index=idx)
    skew = pd.Series(rng.normal(0.02, 0.01, len(idx)), index=idx)
    cut = idx[200]
    full = vrp_risk_off_score(vrp, skew, vrp_window=60, skew_window=60).loc[:cut]
    trunc = vrp_risk_off_score(vrp.loc[:cut], skew.loc[:cut], vrp_window=60, skew_window=60)
    pd.testing.assert_series_equal(full, trunc)


def test_overlay_scale_gates_in_stress() -> None:
    idx = pd.date_range("2020-01-01", periods=400, freq="B", tz="UTC")
    # VRP collapses in the back half -> risk-off there
    vrp = pd.Series(np.concatenate([np.full(200, 0.08), np.full(200, -0.05)]), index=idx)
    overlay = VrpRegimeOverlay.from_vrp(vrp, vrp_window=60, risk_off_scale=0.0)
    scale = overlay.scale(idx)
    assert (scale <= 1.0).all() and (scale >= 0.0).all()
    # the calm first stretch stays fully invested; stress stretch de-risks at least once
    assert scale.iloc[60:190].mean() > scale.iloc[260:].mean()


def test_overlay_apply_multiplies_weights() -> None:
    idx = pd.date_range("2020-01-01", periods=400, freq="B", tz="UTC")
    vrp = pd.Series(np.concatenate([np.full(200, 0.08), np.full(200, -0.05)]), index=idx)
    overlay = VrpRegimeOverlay.from_vrp(vrp, vrp_window=60, risk_off_scale=0.0)
    weights = pd.DataFrame({"510300": 1.0}, index=idx)
    gated = overlay.apply(weights)
    assert gated.shape == weights.shape
    assert (gated["510300"] <= weights["510300"]).all()
