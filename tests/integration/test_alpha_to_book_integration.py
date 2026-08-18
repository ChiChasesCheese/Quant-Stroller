"""End-to-end composition test for the session's research-discipline + sizing additions.

Proves the new pieces chain into one honest pipeline, each consuming the previous one's
output:

    forecast skill (information_coefficient)
      -> achievable IR (fundamental_law, discounted by the transfer_coefficient)
      -> growth-optimal sizing (kelly_weights / kelly_growth_rate) as the *ideal* book
      -> real-world constraints cost alpha (transfer_coefficient: ideal vs long-only book)
      -> diversification accounting (risk_contributions / ENB / diversification_ratio, HRP)
      -> validation as a distribution, not a point (combinatorial_purged_split / n_backtest_paths)
      -> the multiple-testing reality checks (minimum_backtest_length, haircut_sharpe)

Deterministic (seeded), network-free; runs in the normal suite as a robustness proof that
the modules added this session actually interoperate.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from quant.experiment.splits import combinatorial_purged_split, n_backtest_paths
from quant.experiment.stats import haircut_sharpe, minimum_backtest_length
from quant.portfolio.construction import (
    diversification_ratio,
    effective_number_of_bets,
    hierarchical_risk_parity,
    risk_contributions,
    risk_parity,
)
from quant.portfolio.covariance import sample_cov
from quant.portfolio.kelly import kelly_growth_rate, kelly_weights
from research.grinold_breadth import (
    fundamental_law,
    information_coefficient,
    transfer_coefficient,
)


def _skillful_panel() -> tuple[pd.DataFrame, pd.DataFrame]:
    """A forecast with genuine cross-sectional skill: realized return = signal + noise."""
    rng = np.random.default_rng(11)
    n_days, n_assets = 1200, 8
    names = [f"s{i}" for i in range(n_assets)]
    idx = pd.date_range("2015-01-01", periods=n_days, freq="B", tz="UTC")
    signal = rng.normal(0.0, 1.0, (n_days, n_assets))
    noise = rng.normal(0.0, 0.012, (n_days, n_assets))
    realized = 0.0015 * signal + noise  # the forecast (signal) really does move returns
    return (
        pd.DataFrame(signal, index=idx, columns=names),
        pd.DataFrame(realized, index=idx, columns=names),
    )


def test_alpha_to_book_pipeline_composes() -> None:
    forecasts, realized = _skillful_panel()
    names = list(realized.columns)

    # 1) forecasting skill: a positive IC, because the signal genuinely drives returns
    ic = information_coefficient(forecasts, realized)
    assert ic > 0.02
    assert information_coefficient(forecasts, realized, method="spearman") > 0.02

    # 2) covariance of the asset returns feeds every sizing/diagnostic below
    cov = sample_cov(realized)
    mean = realized.mean()

    # 3) growth-optimal (ideal, unconstrained) book + its achievable log-growth
    ideal = kelly_weights(mean, cov)
    assert np.isfinite(ideal.to_numpy()).all()
    g_full = kelly_growth_rate(mean, cov, fraction=1.0)
    g_half = kelly_growth_rate(mean, cov, fraction=0.5)
    assert g_full > 0.0 and abs(g_half / g_full - 0.75) < 1e-9  # the half-Kelly law holds here

    # 4) real-world constraints cost alpha. A sign-preserving magnitude cap (a position limit)
    # is a mild drag: it stays aligned with the ideal, so 0 < TC < 1. Zeroing the short legs of
    # a market-neutral ideal is far more violent — TC can even go negative, the transfer
    # coefficient correctly flagging that a long-only book barely (or anti-) tracks the ideal.
    capped = ideal.clip(lower=-0.25, upper=0.25)  # position limit, sign preserved
    long_only = ideal.clip(lower=0.0)  # drop every short — a severe constraint
    tc_capped = transfer_coefficient(capped, ideal, cov)
    tc_longonly = transfer_coefficient(long_only, ideal, cov)
    assert 0.0 < tc_capped < 1.0
    assert tc_longonly < tc_capped  # the harsher constraint transfers less of the alpha

    # 5) the Fundamental Law: skill x breadth, then discounted by the transfer coefficient
    breadth = float(len(names))
    ir_ideal = fundamental_law(ic, breadth)
    ir_net = fundamental_law(ic, breadth, transfer_coefficient=tc_capped)
    assert ir_ideal > 0.0
    assert 0.0 < ir_net < ir_ideal  # the position limit only lowers the achievable IR

    # 6) diversification accounting on a risk-parity book of the same assets
    rp = risk_parity(cov)
    rc = risk_contributions(rp, cov)
    assert abs(rc.sum() - 1.0) < 1e-9  # contributions are a partition of book risk
    enb = effective_number_of_bets(rp, cov)
    assert 1.0 < enb <= len(names) + 1e-6  # risk parity spreads risk across many bets
    assert diversification_ratio(rp, cov) > 1.0  # a diversified book beats its weighted-avg vol

    # 7) HRP is a drop-in alternative construction on the same covariance
    hrp = hierarchical_risk_parity(cov)
    assert abs(hrp.sum() - 1.0) < 1e-9 and (hrp >= -1e-9).all()

    # 8) validate as a distribution of paths, not one fragile number (CPCV)
    splits = combinatorial_purged_split(realized.index, n_groups=6, n_test_groups=2, embargo=5)
    assert len(splits) == math.comb(6, 2)
    assert n_backtest_paths(6, 2) == math.comb(5, 1)
    for s in splits:  # the split contract the rest of the pipeline relies on
        assert set(s.train).isdisjoint(set(s.test))

    # 9) the multiple-testing reality checks on the realized book Sharpe
    firm = (rp.reindex(realized.columns).fillna(0.0) * realized).sum(axis=1)
    ann_sharpe = float(firm.mean() / firm.std() * math.sqrt(252))
    n_trials = 50
    if ann_sharpe > 0.0:
        min_years = minimum_backtest_length(n_trials, ann_sharpe)
        assert math.isfinite(min_years) and min_years > 0.0
    hc = haircut_sharpe(ann_sharpe, n_obs=len(firm), n_tests=n_trials)
    assert hc.haircut_sharpe <= max(ann_sharpe, 0.0) + 1e-9  # a haircut never raises the Sharpe
    assert 0.0 <= hc.haircut_ratio <= 1.0
