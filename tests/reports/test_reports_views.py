"""Spec for the UI-agnostic reporting layer (quant.reports).

``quant.web`` must be a THIN rendering shell: every number/series it shows comes from these
pure functions, so correctness is testable without a browser (the legacy Streamlit dashboard
that used to make the same claim was retired in qs-6yyk.6 — web is the only console now).
``factor_lab`` packages the F1/F3/F4/F5 story (risk model -> neutralized book -> attribution ->
deployability -> transient); ``ensemble_lab`` packages F2 + the constrained optimizer
(signals -> blended book -> equity curves -> target weights).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.reports import ensemble_lab, factor_lab, sma_backtest


def _bars(prices: np.ndarray) -> pd.DataFrame:
    idx = pd.date_range("2020-01-01", periods=len(prices), freq="B", tz="UTC")
    return pd.DataFrame(
        {
            "ts": idx,
            "open": prices,
            "high": prices * 1.001,
            "low": prices * 0.999,
            "close": prices,
            "volume": 1e6,
        }
    )


def test_sma_backtest_rides_a_clean_uptrend() -> None:
    # steadily rising price -> fast SMA stays above slow after warmup -> long throughout ->
    # equity ends well above 1 and the position is 1 on the last bar.
    bars = _bars(np.linspace(100.0, 200.0, 400))
    out = sma_backtest(bars, fast=10, slow=30)
    assert float(out["equity"].iloc[-1]) > 1.3
    assert float(out["position"].iloc[-1]) == 1.0
    assert {"sharpe", "max_drawdown", "total_return"} <= set(out["summary"])


def test_sma_backtest_flat_price_flat_equity() -> None:
    # constant price -> zero returns -> equity pinned at 1 regardless of position.
    bars = _bars(np.full(300, 100.0))
    out = sma_backtest(bars, fast=10, slow=30)
    assert np.allclose(out["equity"].to_numpy(), 1.0)


def test_sma_backtest_positions_are_lagged() -> None:
    # the position earning bar t's return must be decided at t-1 (no lookahead): on the exact
    # bar where fast first crosses above slow, that bar's return is NOT earned.
    prices = np.concatenate([np.linspace(100, 80, 60), np.linspace(80, 140, 120)])
    bars = _bars(prices)
    out = sma_backtest(bars, fast=5, slow=20)
    pos = out["position"]
    cross = pos.diff().eq(1.0)
    ret = pd.Series(prices, index=pos.index).pct_change()
    strat = out["strategy_returns"]
    # on every 0->1 crossing bar the strategy return is 0 (position entered for the NEXT bar).
    assert np.allclose(strat[cross].to_numpy(), 0.0)
    # and on the bar AFTER a crossing, the strategy earns that bar's underlying return.
    after = cross.shift(1, fill_value=False) & pos.shift(1).eq(1.0)
    assert np.allclose(strat[after].to_numpy(), ret[after].to_numpy())


def _panels(seed: int = 0, n_names: int = 20, n_dates: int = 600):
    rng = np.random.default_rng(seed)
    names = [f"S{i:02d}" for i in range(n_names)]
    dates = pd.date_range("2018-01-01", periods=n_dates, freq="B", tz="UTC")
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (n_dates, n_names)), axis=0),
        index=dates,
        columns=names,
    )
    volume = pd.DataFrame(rng.uniform(1e5, 1e6, (n_dates, n_names)), index=dates, columns=names)
    return close, volume


def test_factor_lab_bundles_the_f1_f3_f4_f5_story() -> None:
    close, volume = _panels()
    out = factor_lab(close, volume=volume, lookback=120)

    assert out["factor_names"] == ["momentum", "short_reversal", "volatility", "beta", "liquidity"]
    # attribution: cumulative series over the panel dates, factor+specific==total at the end.
    cum = out["attribution_cum"]  # DataFrame with total/factor/specific columns
    assert list(cum.columns) == ["total", "factor", "specific"]
    assert len(cum) == len(close)
    last = cum.iloc[-1]
    assert last["factor"] + last["specific"] == pytest.approx(last["total"], rel=1e-6, abs=1e-12)
    # the neutralized book carries ~no factor PnL.
    assert abs(out["summary"]["factor_share"]) < 0.2
    # deployability numbers present.
    dep = out["deployability"]
    assert dep["annual_turnover"] > 0
    assert dep["capacity_usd"] > 0
    assert "is_decaying" in dep["decay"]
    assert out["decay_gate"] in {"ok", "warn", "fail"}
    # factor covariance is (K x K) for the heatmap.
    assert out["factor_cov"].shape == (5, 5)
    # transient slot exists (None or a dict with oos_explained).
    assert "transient" in out


def test_factor_lab_includes_correlation_and_raw_attribution() -> None:
    # retired backlog/risk.md P2 ticket (now in bd): heatmap toggle (corr default, cov optional) +
    # neutralization on/off toggle on the attribution tab.
    close, volume = _panels()
    out = factor_lab(close, volume=volume, lookback=120)

    # correlation matrix: same shape as factor_cov, diagonal exactly 1, values in [-1, 1].
    corr = out["factor_corr"]
    assert corr.shape == out["factor_cov"].shape
    assert list(corr.columns) == list(out["factor_cov"].columns)
    assert np.allclose(np.diag(corr.to_numpy()), 1.0)
    assert corr.to_numpy().min() >= -1.0 - 1e-9
    assert corr.to_numpy().max() <= 1.0 + 1e-9

    # raw (non-neutralized) attribution: same shape/columns as the neutral series, total ==
    # factor + specific still holds — this is what the toggle shows when neutralization is off.
    cum_raw = out["attribution_cum_raw"]
    assert list(cum_raw.columns) == ["total", "factor", "specific"]
    assert len(cum_raw) == len(close)
    last_raw = cum_raw.iloc[-1]
    assert last_raw["factor"] + last_raw["specific"] == pytest.approx(
        last_raw["total"], rel=1e-6, abs=1e-12
    )
    by_factor_raw = out["by_factor_raw"]
    assert list(by_factor_raw.columns) == list(out["by_factor"].columns)
    assert len(by_factor_raw) == len(close)


def test_factor_lab_without_volume_omits_capacity_and_liquidity() -> None:
    close, _ = _panels(seed=1)
    out = factor_lab(close, volume=None, lookback=120)
    assert "liquidity" not in out["factor_names"]
    assert "capacity_usd" not in out["deployability"]


def test_ensemble_lab_blends_and_optimizes() -> None:
    close, volume = _panels(seed=2)
    out = ensemble_lab(close, volume=volume, lookback=120, window=120)

    # equity curves: one per signal + the combo, same index as the panel.
    eq = out["equity"]
    assert set(eq.columns) == {"mom_12_1", "reversal_1m", "combo"}
    assert len(eq) == len(close)
    assert np.isfinite(eq.iloc[-1].to_numpy()).all()
    # the blended book is a (dates x names) weight panel.
    assert out["book"].shape == close.shape
    # optimizer target weights: dollar-neutral to tolerance, respects the cap.
    w = out["target_weights"]
    assert abs(float(w.sum())) < 1e-2
    assert float(w.abs().max()) <= out["max_position"] + 1e-9
    # blend weights time series for the chart (columns = signal names).
    assert set(out["blend_weights"].columns) == {"mom_12_1", "reversal_1m"}
