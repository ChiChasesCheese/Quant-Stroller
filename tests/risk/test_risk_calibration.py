"""Tests for quant.risk.calibration: predicted-vs-realized risk-model calibration (backlog P7)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.risk.calibration import calibration_summary, predicted_vs_realized
from quant.risk.factor_model import FactorModel


def _synthetic_panel(
    n_days: int,
    n_names: int,
    n_factors: int,
    *,
    factor_vol: float,
    specific_vol: float,
    seed: int,
    shift_at: int | None = None,
    shift_scale: float = 1.0,
) -> tuple[pd.DataFrame, dict[str, pd.DataFrame], pd.DataFrame]:
    """A pure ``r = B f + e`` DGP with fixed (time-invariant) loadings ``B``.

    If ``shift_at`` is given, both the factor and specific noise scale by ``shift_scale`` from
    that row index onward — a regime break used to deliberately de-calibrate the risk model
    (fit causally, so it only "learns" the new regime slowly).
    """
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2015-01-01", periods=n_days, name="date")
    names = [f"N{i:02d}" for i in range(n_names)]
    loadings = rng.uniform(-1.0, 1.0, size=(n_names, n_factors))

    factor_ret = rng.normal(scale=factor_vol, size=(n_days, n_factors))
    specific = rng.normal(scale=specific_vol, size=(n_days, n_names))
    if shift_at is not None:
        factor_ret[shift_at:] *= shift_scale
        specific[shift_at:] *= shift_scale

    r = factor_ret @ loadings.T + specific
    returns = pd.DataFrame(r, index=dates, columns=names)

    exposures = {
        f"f{k}": pd.DataFrame(np.tile(loadings[:, k], (n_days, 1)), index=dates, columns=names)
        for k in range(n_factors)
    }
    weights = pd.DataFrame(1.0 / n_names, index=dates, columns=names)
    return returns, exposures, weights


class TestWellCalibrated:
    def test_ratio_hovers_around_one(self) -> None:
        returns, exposures, weights = _synthetic_panel(
            n_days=1500, n_names=20, n_factors=3, factor_vol=0.01, specific_vol=0.02, seed=0
        )
        table = predicted_vs_realized(returns, exposures, weights, window=21, min_train=252)

        assert not table.empty
        assert list(table.columns) == ["predicted_vol", "realized_vol", "ratio", "n_realized"]
        assert (table["predicted_vol"] > 0).all()
        assert (table["realized_vol"] > 0).all()

        summary = calibration_summary(table)
        assert summary["n_periods"] == len(table)
        # Same DGP feeds training and realized legs throughout -> should land close to 1,
        # allowing headroom for finite-sample noise (21-day realized-vol windows are noisy).
        assert 0.75 < summary["median_ratio"] < 1.35
        # A well-calibrated model should keep most periods inside a generous band.
        assert summary["frac_outside_band"] < 0.35


class TestMiscalibrated:
    def test_regime_shift_inflates_ratio_and_is_flagged(self) -> None:
        # Vol quadruples partway through; causal (expanding-window) fits lag behind the new
        # regime for a long stretch, so realized > predicted systematically post-shift.
        returns, exposures, weights = _synthetic_panel(
            n_days=600,
            n_names=20,
            n_factors=3,
            factor_vol=0.01,
            specific_vol=0.02,
            seed=1,
            shift_at=300,
            shift_scale=4.0,
        )
        table = predicted_vs_realized(returns, exposures, weights, window=21, min_train=250)
        summary = calibration_summary(table)

        assert summary["n_periods"] > 0
        # Deliberately mismatched: the ratio should be clearly away from 1, and on the "model
        # understates risk" side (realized >> predicted) since training lags the vol jump.
        assert summary["median_ratio"] > 1.3
        assert summary["n_outside_band"] > 0
        assert summary["frac_outside_band"] > 0.3

    def test_well_calibrated_summary_differs_from_miscalibrated(self) -> None:
        calm_returns, calm_exposures, calm_weights = _synthetic_panel(
            n_days=600, n_names=20, n_factors=3, factor_vol=0.01, specific_vol=0.02, seed=2
        )
        shock_returns, shock_exposures, shock_weights = _synthetic_panel(
            n_days=600,
            n_names=20,
            n_factors=3,
            factor_vol=0.01,
            specific_vol=0.02,
            seed=2,
            shift_at=300,
            shift_scale=4.0,
        )
        calm_table = predicted_vs_realized(
            calm_returns, calm_exposures, calm_weights, window=21, min_train=250
        )
        shock_table = predicted_vs_realized(
            shock_returns, shock_exposures, shock_weights, window=21, min_train=250
        )
        calm_summary = calibration_summary(calm_table)
        shock_summary = calibration_summary(shock_table)
        assert shock_summary["median_ratio"] > calm_summary["median_ratio"]


class TestCausality:
    def test_predicted_vol_matches_manual_causal_fit(self) -> None:
        """Predicted vol at step date t must equal a from-scratch fit on data truncated at t —
        i.e. it cannot have used anything beyond t (in particular not the realized window)."""
        returns, exposures, weights = _synthetic_panel(
            n_days=800, n_names=15, n_factors=2, factor_vol=0.01, specific_vol=0.015, seed=3
        )
        table = predicted_vs_realized(returns, exposures, weights, window=21, min_train=252)
        assert not table.empty

        t = table.index[3]  # an arbitrary interior step date
        pos = returns.index.get_loc(t)
        manual_fm = FactorModel.fit(
            returns.iloc[: pos + 1],
            {f: e.iloc[: pos + 1] for f, e in exposures.items()},
            method="ols",
        )
        manual_pred = manual_fm.risk(weights.loc[t].fillna(0.0), date=t)

        assert table.loc[t, "predicted_vol"] == pytest.approx(manual_pred, rel=1e-9)

    def test_perturbing_future_returns_does_not_change_past_prediction(self) -> None:
        """Corrupting returns strictly after a step date must not move that date's prediction."""
        returns, exposures, weights = _synthetic_panel(
            n_days=800, n_names=15, n_factors=2, factor_vol=0.01, specific_vol=0.015, seed=4
        )
        table_a = predicted_vs_realized(returns, exposures, weights, window=21, min_train=252)
        t = table_a.index[2]
        pos = returns.index.get_loc(t)

        corrupted = returns.copy()
        # Blow up every return strictly after t; if the fit at t leaked this, its prediction
        # for t would change.
        corrupted.iloc[pos + 1 :] *= 50.0
        table_b = predicted_vs_realized(corrupted, exposures, weights, window=21, min_train=252)

        assert table_b.loc[t, "predicted_vol"] == pytest.approx(
            table_a.loc[t, "predicted_vol"], rel=1e-9
        )


class TestEdgeCases:
    def test_window_too_small_raises(self) -> None:
        returns, exposures, weights = _synthetic_panel(
            n_days=100, n_names=10, n_factors=2, factor_vol=0.01, specific_vol=0.02, seed=5
        )
        with pytest.raises(ValueError, match="window"):
            predicted_vs_realized(returns, exposures, weights, window=1, min_train=50)

    def test_min_train_invalid_raises(self) -> None:
        returns, exposures, weights = _synthetic_panel(
            n_days=100, n_names=10, n_factors=2, factor_vol=0.01, specific_vol=0.02, seed=5
        )
        with pytest.raises(ValueError, match="min_train"):
            predicted_vs_realized(returns, exposures, weights, window=5, min_train=0)

    def test_insufficient_history_returns_empty_table(self) -> None:
        returns, exposures, weights = _synthetic_panel(
            n_days=50, n_names=10, n_factors=2, factor_vol=0.01, specific_vol=0.02, seed=6
        )
        table = predicted_vs_realized(returns, exposures, weights, window=21, min_train=252)
        assert table.empty
        assert list(table.columns) == ["predicted_vol", "realized_vol", "ratio", "n_realized"]

    def test_empty_table_summary_is_all_nan(self) -> None:
        returns, exposures, weights = _synthetic_panel(
            n_days=50, n_names=10, n_factors=2, factor_vol=0.01, specific_vol=0.02, seed=6
        )
        table = predicted_vs_realized(returns, exposures, weights, window=21, min_train=252)
        summary = calibration_summary(table)
        assert summary["n_periods"] == 0
        assert np.isnan(summary["median_ratio"])
        assert np.isnan(summary["frac_outside_band"])

    def test_all_nan_weights_are_skipped_not_erroring(self) -> None:
        returns, exposures, weights = _synthetic_panel(
            n_days=400, n_names=10, n_factors=2, factor_vol=0.01, specific_vol=0.02, seed=7
        )
        weights = weights.copy()
        weights.iloc[:, :] = np.nan
        table = predicted_vs_realized(returns, exposures, weights, window=21, min_train=252)
        assert table.empty

    def test_fit_value_error_skips_step_not_raising(self) -> None:
        # invalid method makes every FactorModel.fit raise ValueError; the walk must skip
        # those steps (continue) rather than abort the calibration table.
        returns, exposures, weights = _synthetic_panel(
            n_days=400, n_names=10, n_factors=2, factor_vol=0.01, specific_vol=0.02, seed=8
        )
        table = predicted_vs_realized(
            returns, exposures, weights, window=21, min_train=252, method="not_a_method"
        )
        assert table.empty
        assert list(table.columns) == ["predicted_vol", "realized_vol", "ratio", "n_realized"]
