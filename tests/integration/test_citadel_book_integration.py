"""End-to-end composition test for the Citadel-style pod book.

Proves the layers compose into one pipeline: factor-neutralize each sleeve -> allocate
into a book (two-tier risk + dynamic capital + de-correlation) -> gate the book ->
reconcile a live version against the paper book. Deterministic (seeded) and network-free,
so it runs in the normal suite as a robustness proof for the whole framework slice.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.experiment.book import gate_book
from quant.experiment.reconcile import reconcile
from quant.portfolio.allocation import PodRiskLimits, allocate
from quant.portfolio.factor_risk import beta_hedge

# non-triggering stop-outs so the composition is exercised end to end (the permanent kill
# latch is unit-tested separately; here we want every sleeve live through the sample)
_NO_KILL = PodRiskLimits(derisk_drawdown=0.5, kill_drawdown=0.9)


def _market_and_sleeves() -> tuple[pd.Series, dict[str, pd.Series]]:
    rng = np.random.default_rng(7)
    n = 2520
    idx = pd.date_range("2012-01-01", periods=n, freq="B", tz="UTC")
    market = pd.Series(rng.normal(0.0003, 0.01, n), index=idx)

    def sleeve(beta: float, seed: int) -> pd.Series:
        idio = pd.Series(np.random.default_rng(seed).normal(0.0008, 0.006, n), index=idx)
        return beta * market + idio  # market exposure + an idiosyncratic edge

    sleeves = {"mom": sleeve(0.6, 1), "value": sleeve(0.4, 2), "carry": sleeve(0.2, 3)}
    return market, sleeves


def _full_sample_beta(returns: pd.Series, factor: pd.Series) -> float:
    aligned = pd.concat([returns, factor], axis=1).dropna()
    return float(aligned.cov().iloc[0, 1] / aligned.iloc[:, 1].var())


def test_full_pod_book_pipeline_composes() -> None:
    market, raw = _market_and_sleeves()

    # 1) factor-neutralize each sleeve against the market (keep the idiosyncratic edge)
    hedged = {k: beta_hedge(v, market, window=252) for k, v in raw.items()}
    assert abs(_full_sample_beta(raw["mom"], market)) > 0.4  # raw sleeve is market-exposed
    assert abs(_full_sample_beta(hedged["mom"], market)) < 0.2  # hedge neutralized it

    # 2) allocate the hedged sleeves into a book (two-tier risk + dynamic + de-correlation)
    book = allocate(hedged, window=252, limits=_NO_KILL, decorrelate=True)
    firm = book.firm_return.dropna()
    assert len(firm) > 1000
    assert set(book.weights.columns) == {"mom", "value", "carry"}
    # the book inherits the neutrality of its sleeves -> near-zero net market beta
    assert abs(_full_sample_beta(firm, market)) < 0.2

    # 3) gate the book — a real, market-neutral, diversified book of edges should pass
    res = gate_book(hedged, n_trials=3, window=252, limits=_NO_KILL)
    assert res.verdict == "PASS"
    assert res.sharpe > 0.0

    # 4) reconcile a live version (a small cost drag) against the paper book
    live = firm - 0.0001
    rec = reconcile(live, firm)
    assert rec.mean_drift < 0.0  # the unmodeled cost shows up as negative drift
    assert rec.sharpe_decay < 0.0  # and a Sharpe decay
    assert rec.correlation > 0.999  # while the streams still track (only a level shift)
