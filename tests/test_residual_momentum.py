"""Contract, causality and math tests for the residual-momentum stack.

Layers:
    - ``compute_beta``:                  rolling univariate OLS beta, math check
                                         against a synthetic pure-beta return
                                         panel; NaN / short-history handling.
    - ``residual_momentum_score``:       causal truncation invariance (no future
                                         data leaks into any past value); shape
                                         and NaN semantics; monotonic ordering
                                         against a known idiosyncratic signal.
    - ``ResidualMomentumFactor``:        single-stock Factor ABC contract.
    - ``ResidualMomentumStrategy``:      weight panel row-sum, monthly cadence,
                                         parameter validation.
    - ``residual_momentum_ls_weights``:  dollar-neutral gross / net properties.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.residual_momentum import (
    ResidualMomentumFactor,
    compute_beta,
    residual_momentum_score,
    residual_returns,
)
from quant.strategy.residual_momentum import (
    ResidualMomentumStrategy,
    residual_momentum_long_weights,
    residual_momentum_ls_weights,
)

# ------------------------------------------------------------------- helpers


def _seeded_panel(
    n: int = 400,
    n_stocks: int = 6,
    betas: np.ndarray | None = None,
    idio_means: np.ndarray | None = None,
    *,
    seed: int = 0,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    """Build a synthetic panel where each stock has a *known* beta and idio drift.

    Returns ``(stock_returns, close, market_returns)`` on a business-day index.
    """
    rng = np.random.default_rng(seed)
    if betas is None:
        betas = np.linspace(0.5, 1.75, n_stocks)
    if idio_means is None:
        idio_means = np.linspace(-0.0006, 0.0006, n_stocks)
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    mkt = pd.Series(rng.normal(0.0004, 0.010, n), index=idx)
    idio = rng.normal(0.0, 0.012, size=(n, n_stocks)) + idio_means[None, :]
    stock_rets = pd.DataFrame(
        betas[None, :] * mkt.to_numpy()[:, None] + idio,
        index=idx,
        columns=[f"s{i}" for i in range(n_stocks)],
    )
    close = (1.0 + stock_rets).cumprod() * 100.0
    return stock_rets, close, mkt


# ------------------------------------------------------------------- beta


def test_compute_beta_recovers_true_beta() -> None:
    """With ~1y of clean data, rolling beta should be within a few percent of truth."""
    true_betas = np.array([0.5, 1.0, 1.5])
    rets, _close, mkt = _seeded_panel(n=500, n_stocks=3, betas=true_betas, seed=42)
    beta = compute_beta(rets, mkt, lookback=252)
    fitted = beta.dropna().mean().to_numpy()
    for i, b in enumerate(true_betas):
        # Rolling estimator noise + 12mo idio drift gives ~0.05-0.08 average error.
        assert abs(fitted[i] - b) < 0.10, f"stock {i}: fitted {fitted[i]:.3f} vs true {b}"


def test_compute_beta_nan_before_lookback() -> None:
    rets, _close, mkt = _seeded_panel(n=200)
    beta = compute_beta(rets, mkt, lookback=60)
    # First (lookback - 1) rows are NaN by construction
    assert beta.iloc[:59].isna().all().all()
    assert beta.iloc[60:].notna().any().any()


def test_compute_beta_rejects_short_lookback() -> None:
    rets, _close, mkt = _seeded_panel(n=100)
    with pytest.raises(ValueError):
        compute_beta(rets, mkt, lookback=3)


# ------------------------------------------------------------------- residuals


def test_residual_returns_orthogonal_to_market_on_average() -> None:
    """After residualisation, the residual series should have ~0 covariance with
    the market on average — this is what makes the strategy market-neutral."""
    rets, _close, mkt = _seeded_panel(n=800, n_stocks=4, seed=1)
    eps = residual_returns(rets, mkt, beta_lookback=252)
    # Drop NaNs (first ~year), then measure residual/market correlation
    eps = eps.dropna(how="any")
    m = mkt.reindex(eps.index)
    for col in eps.columns:
        # Sample correlation should be tiny (idiosyncratic + estimation noise)
        corr = np.corrcoef(eps[col], m)[0, 1]
        assert abs(corr) < 0.20, f"{col}: residual-to-market corr {corr:.3f}"


# ------------------------------------------------------------------- score


def test_score_shape_and_nan_semantics() -> None:
    rets, _close, mkt = _seeded_panel(n=400, n_stocks=5)
    score = residual_momentum_score(rets, mkt, form=252, gap=21, beta_lookback=252)
    assert score.shape == rets.shape
    # The first year should be NaN (no full lookback yet).
    assert score.iloc[:200].isna().all().all()
    # Tail should be populated for all names.
    assert score.iloc[-1].notna().all()


def test_score_orders_by_idiosyncratic_drift() -> None:
    """Stocks with higher pure-idio drift should rank higher on residual momentum.

    Construction: all stocks share the same beta=1 to remove the beta channel; only
    the idio mean differs. On average (across time), the residual momentum score
    is monotone in idio drift — a single day's score is too noisy so we average
    over the fully populated tail.
    """
    n_stocks = 5
    idio = np.linspace(-0.0020, 0.0020, n_stocks)
    rets, _close, mkt = _seeded_panel(
        n=1500,
        n_stocks=n_stocks,
        betas=np.ones(n_stocks),
        idio_means=idio,
        seed=7,
    )
    score = residual_momentum_score(rets, mkt, form=252, gap=21, beta_lookback=252)
    avg = score.dropna().mean().to_numpy()
    assert np.all(np.diff(avg) > 0), (
        f"expected monotone-increasing avg score by idio drift, got {avg.round(3).tolist()}"
    )


def test_score_truncation_invariance() -> None:
    """Values at s ≤ T' must NOT change when the right edge is truncated.

    This is exactly what ``truncation_invariance_gate`` verifies globally; the
    unit test locks it in at the primitive layer so a future change in the
    rolling implementation is caught before ever hitting the harness.
    """
    rets, _close, mkt = _seeded_panel(n=500, n_stocks=4, seed=11)
    full = residual_momentum_score(rets, mkt, form=252, gap=21, beta_lookback=252)
    cut = 400
    truncated = residual_momentum_score(
        rets.iloc[:cut], mkt.iloc[:cut], form=252, gap=21, beta_lookback=252
    )
    lhs = full.iloc[:cut].dropna(how="all")
    rhs = truncated.reindex_like(lhs)
    # Bit-for-bit identical on the overlap
    pd.testing.assert_frame_equal(lhs, rhs, check_dtype=False)


def test_score_handles_missing_data() -> None:
    """A stock listed late (leading NaNs) should still produce a valid score
    once it has enough history — earlier entries stay NaN."""
    rets, _close, mkt = _seeded_panel(n=1200, n_stocks=3, seed=3)
    rets = rets.copy()
    rets.iloc[:250, 0] = np.nan  # first 250 rows NaN for s0
    score = residual_momentum_score(rets, mkt, form=252, gap=21, beta_lookback=252)
    # Before it had any data + full window, s0 must be NaN
    assert score.iloc[:250, 0].isna().all()
    # Once we have ample post-listing history (past both windows), s0 populates.
    assert score["s0"].iloc[-100:].notna().any()


def test_score_form_gap_validation() -> None:
    rets, _close, mkt = _seeded_panel(n=100)
    with pytest.raises(ValueError):
        residual_momentum_score(rets, mkt, form=21, gap=21)


# ------------------------------------------------------------------- Factor


def test_factor_conforms_to_abc_and_shape() -> None:
    """Single-stock Factor: pass a bars DataFrame, get a Series aligned to it."""
    _rets, close, mkt = _seeded_panel(n=400, n_stocks=1, betas=np.array([1.0]))
    bars = pd.DataFrame(
        {
            "ts": close.index,
            "open": close["s0"].values,
            "high": close["s0"].values,
            "low": close["s0"].values,
            "close": close["s0"].values,
            "volume": 1.0,
        }
    ).reset_index(drop=True)
    factor = ResidualMomentumFactor(mkt, form=252, gap=21, beta_lookback=252)
    out = factor(bars)
    assert isinstance(out, pd.Series)
    assert len(out) == len(bars)
    assert out.name == "residual_mom_252_21"
    # Early rows are NaN, tail populated
    assert out.iloc[:250].isna().all()
    assert out.dropna().shape[0] > 0


# ------------------------------------------------------------------- Strategy


def test_strategy_long_only_rows_sum_to_one_or_zero() -> None:
    _rets, close, mkt = _seeded_panel(n=500, n_stocks=6, seed=5)
    s = ResidualMomentumStrategy(mkt, form=252, gap=21, beta_lookback=252, frac=1 / 3)
    w = s.target_weights(close)
    row_sum = w.sum(axis=1)
    nonzero = row_sum[row_sum > 0]
    assert not nonzero.empty
    assert np.allclose(nonzero.to_numpy(), 1.0)
    assert (w >= 0).all().all()


def test_strategy_holds_only_rebalance_months() -> None:
    """Weights should change only at month starts (or be forward-filled)."""
    _rets, close, mkt = _seeded_panel(n=500, n_stocks=6, seed=6)
    s = ResidualMomentumStrategy(mkt, form=252, gap=21, beta_lookback=252, frac=1 / 3)
    w = s.target_weights(close)
    changed = (w.diff().abs().sum(axis=1) > 1e-9).astype(int)
    # A month has ~21 business days — changes should be at most about
    # one per ~21 rows on average once weights are populated.
    populated = w.loc[w.sum(axis=1) > 0]
    if len(populated) > 60:
        avg_gap = len(populated) / max(1, int(changed.loc[populated.index].sum()))
        assert avg_gap > 15.0, f"weights changing every ~{avg_gap:.1f} bars, expected ~21"


def test_strategy_parameter_validation() -> None:
    _rets, _close, mkt = _seeded_panel(n=100)
    with pytest.raises(ValueError):
        ResidualMomentumStrategy(mkt, form=21, gap=21)
    with pytest.raises(ValueError):
        ResidualMomentumStrategy(mkt, beta_lookback=2)
    with pytest.raises(ValueError):
        ResidualMomentumStrategy(mkt, frac=0.0)
    with pytest.raises(ValueError):
        ResidualMomentumStrategy(mkt, frac=1.1)


def test_ls_weights_are_dollar_neutral_on_rebalance() -> None:
    _rets, close, mkt = _seeded_panel(n=500, n_stocks=8, seed=8)
    ls = residual_momentum_ls_weights(close, mkt, form=252, gap=21, beta_lookback=252, frac=0.25)
    gross = ls.abs().sum(axis=1)
    net = ls.sum(axis=1)
    active = gross[gross > 0]
    assert not active.empty
    assert np.allclose(active.to_numpy(), 1.0, atol=1e-9)
    active_net = net.loc[active.index]
    assert np.allclose(active_net.to_numpy(), 0.0, atol=1e-9)


def test_long_weights_causal_truncation() -> None:
    """Truncating the panel on the right must not change past weights."""
    _rets, close, mkt = _seeded_panel(n=500, n_stocks=6, seed=13)
    full = residual_momentum_long_weights(close, mkt, form=252, gap=21, beta_lookback=252, frac=0.5)
    cut = 380
    cut_res = residual_momentum_long_weights(
        close.iloc[:cut], mkt.iloc[:cut], form=252, gap=21, beta_lookback=252, frac=0.5
    )
    pd.testing.assert_frame_equal(full.iloc[:cut], cut_res, check_dtype=False)


def test_empty_input_returns_empty_frame() -> None:
    idx = pd.DatetimeIndex([])
    empty_close = pd.DataFrame(index=idx, columns=["s0", "s1"], dtype=float)
    mkt = pd.Series(dtype=float, index=idx)
    w = residual_momentum_long_weights(
        empty_close, mkt, form=252, gap=21, beta_lookback=252, frac=0.5
    )
    assert w.empty
