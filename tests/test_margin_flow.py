"""Pod D — CN margin-financing flow factor. Contract tests (tests-as-spec, no network).

Covers: construction / shape / dtype, empty + NaN handling, the residual-vs-naked distinction
(residualizing a pure-momentum flow collapses it), and the causality guarantee via a
truncation-invariance check *with a leaky counterexample* proving the check has teeth.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.margin_flow import (
    align_grids,
    margin_flow_score,
    marginable_mask,
    net_margin_flow_score,
    residual_margin_flow_score,
    short_pressure_score,
)


def _fin_panel(n: int = 80, seed: int = 0) -> pd.DataFrame:
    idx = pd.date_range("2023-01-02", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    # positive financing balances (yuan) that drift — pct_change must stay finite
    base = rng.uniform(1e7, 5e7, size=4)
    steps = rng.normal(0.0, 0.02, size=(n, 4))
    fin = pd.DataFrame(base * np.exp(np.cumsum(steps, axis=0)), index=idx, columns=list("ABCD"))
    return fin


def _close_panel(fin: pd.DataFrame, seed: int = 1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    steps = rng.normal(0.0003, 0.015, size=fin.shape)
    return pd.DataFrame(
        100 * np.exp(np.cumsum(steps, axis=0)), index=fin.index, columns=fin.columns
    )


# ------------------------------------------------------------------ construction / shape / dtype --
def test_net_flow_shape_and_dtype_match_input() -> None:
    fin = _fin_panel()
    s = net_margin_flow_score(fin, lookback=5)
    assert s.shape == fin.shape
    assert list(s.columns) == list(fin.columns)
    assert s.index.equals(fin.index)
    assert s.to_numpy().dtype.kind == "f"
    # the first `lookback` rows have no prior balance to diff against -> NaN warmup
    assert s.iloc[:5].isna().all().all()
    assert s.iloc[5:].notna().any().any()


def test_net_flow_signs_track_balance_growth() -> None:
    idx = pd.date_range("2023-01-02", periods=6, freq="B", tz="UTC")
    fin = pd.DataFrame(
        {"UP": [10.0, 11, 12, 13, 14, 15], "DN": [15.0, 14, 13, 12, 11, 10]}, index=idx
    )
    s = net_margin_flow_score(fin, lookback=1)
    assert s.iloc[-1]["UP"] > 0 > s.iloc[-1]["DN"]  # rising balance +, falling -


def test_residual_is_orthogonal_to_the_return_exposures() -> None:
    fin = _fin_panel()
    close = _close_panel(fin)
    resid = residual_margin_flow_score(fin, close, lookback=5, ret_windows=(20, 60))
    assert resid.shape == fin.shape
    # on a fully-populated date the residual is (by construction) uncorrelated with the exposure
    r20 = close.pct_change(20, fill_method=None)
    ts = resid.index[-1]
    a, b = resid.loc[ts], r20.loc[ts]
    m = a.notna() & b.notna()
    if int(m.sum()) >= 3:
        # residual of an OLS fit is orthogonal to each regressor -> ~zero cross-sectional corr
        assert abs(float(np.corrcoef(a[m], b[m])[0, 1])) < 1e-6


def test_residual_collapses_a_pure_momentum_flow() -> None:
    """If financing flow is a deterministic function of trailing return (disguised momentum), the
    residual after stripping that return must collapse toward zero — the naked score does not."""
    idx = pd.date_range("2022-01-03", periods=200, freq="B", tz="UTC")
    rng = np.random.default_rng(3)
    close = pd.DataFrame(
        100 * np.exp(np.cumsum(rng.normal(0.0005, 0.02, size=(200, 6)), axis=0)),
        index=idx,
        columns=list("ABCDEF"),
    )
    r20 = close.pct_change(20, fill_method=None)
    # financing balance moves 1:1 with 20d return -> flow is momentum in disguise
    fin = (1.0 + r20.fillna(0.0)).cumprod() * 1e7
    naked = net_margin_flow_score(fin, lookback=5)
    resid = residual_margin_flow_score(fin, close, lookback=5, ret_windows=(20,))
    tail = slice(80, None)  # past warmup
    naked_disp = float(np.nanstd(naked.iloc[tail].to_numpy()))
    resid_disp = float(np.nanstd(resid.iloc[tail].to_numpy()))
    assert resid_disp < 0.5 * naked_disp  # residual materially smaller than the naked flow


def test_dispatch_matches_the_two_arms() -> None:
    fin = _fin_panel()
    close = _close_panel(fin)
    naked = margin_flow_score(fin, residualize=False, lookback=5)
    pd.testing.assert_frame_equal(naked, net_margin_flow_score(fin, lookback=5))
    resid = margin_flow_score(fin, close, residualize=True, lookback=5, ret_windows=(20, 60))
    pd.testing.assert_frame_equal(
        resid, residual_margin_flow_score(fin, close, lookback=5, ret_windows=(20, 60))
    )
    with pytest.raises(ValueError):
        margin_flow_score(fin, None, residualize=True)  # residual needs close


# --------------------------------------------------------------------------- empty / NaN inputs ---
def test_empty_input_returns_empty() -> None:
    empty = pd.DataFrame()
    assert net_margin_flow_score(empty).empty
    assert short_pressure_score(empty).empty


def test_nan_balances_propagate_not_contaminate() -> None:
    fin = _fin_panel()
    fin.iloc[10:, 1] = np.nan  # name B delists / drops off the marginable list mid-sample
    s = net_margin_flow_score(fin, lookback=5)
    assert s.iloc[20:, 1].isna().all()  # gone name stays NaN
    assert s.iloc[20:, 0].notna().any()  # other names unaffected


def test_residual_all_nan_when_too_few_names() -> None:
    fin = _fin_panel().iloc[:, :1]  # single name — cannot fit a cross-sectional line
    close = _close_panel(fin)
    resid = residual_margin_flow_score(fin, close, lookback=5, ret_windows=(20,))
    assert resid.isna().all().all()


# ---------------------------------------------------------------- causality / truncation ---------
def test_truncation_invariance_holds_for_causal_score() -> None:
    """Chopping off future bars must not change any past score — the lookahead guarantee."""
    fin = _fin_panel()
    close = _close_panel(fin)
    cut = 60
    full = residual_margin_flow_score(fin, close, lookback=5, ret_windows=(20,))
    trunc = residual_margin_flow_score(
        fin.iloc[:cut], close.iloc[:cut], lookback=5, ret_windows=(20,)
    )
    overlap = full.iloc[:cut]
    # equal where both defined (NaN in the same cells)
    pd.testing.assert_frame_equal(trunc, overlap, check_exact=False, atol=1e-9)


def test_truncation_invariance_catches_a_leaky_counterexample() -> None:
    """A deliberately future-peeking transform must FAIL the same invariance check — proving the
    check above has teeth (it is not vacuously satisfied by any transform)."""

    def leaky_score(fin: pd.DataFrame) -> pd.DataFrame:
        # centers each name by its FULL-SAMPLE mean -> a past row depends on future rows
        return fin.sub(fin.mean(axis=0), axis=1)

    fin = _fin_panel()
    cut = 60
    full = leaky_score(fin).iloc[:cut]
    trunc = leaky_score(fin.iloc[:cut])
    with pytest.raises(AssertionError):
        pd.testing.assert_frame_equal(trunc, full, check_exact=False, atol=1e-9)


# ------------------------------------------------------------------------- helpers ---------------
def test_align_grids_co_registers_panels_without_ffill() -> None:
    a = _fin_panel(n=30)
    b = _close_panel(a).iloc[5:, :3]  # different rows & columns
    aa, bb = align_grids(a, b)
    assert aa.index.equals(bb.index)
    assert list(aa.columns) == list(bb.columns)
    # union grid; a cell absent from `b` is NaN (never forward-filled into an invented balance)
    assert bb.iloc[0].isna().any()


def test_marginable_mask_ands_membership_and_marginable() -> None:
    idx = pd.date_range("2023-01-02", periods=10, freq="B", tz="UTC")
    cols = list("ABCD")
    member = pd.DataFrame(True, index=idx, columns=cols)
    member["D"] = False  # D not an index member
    marg = pd.DataFrame(True, index=idx, columns=cols)
    marg["C"] = False  # C not marginable
    mask = marginable_mask({"member": member, "marg": marg}, idx, pd.Index(cols))
    assert mask.iloc[-1]["A"] and mask.iloc[-1]["B"]
    assert not mask.iloc[-1]["C"] and not mask.iloc[-1]["D"]
