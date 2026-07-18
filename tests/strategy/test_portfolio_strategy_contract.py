"""Conformance test for the PortfolioStrategy seam.

Rather than a bespoke test per strategy, every concrete ``PortfolioStrategy`` is driven
through the *contract* its base class promises: ``target_weights(close)`` returns a panel
aligned to the input, long-only, finite, with bounded leverage — and, above all, **causal**
(no look-ahead). Causality is checked by truncation invariance: weights at date t must not
change when data after t is deleted. A new strategy is covered the moment it is added to
``STRATEGIES``; a look-ahead bug in any of them fails here.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.dual_momentum import DualMomentumRotation
from quant.strategy.dual_momentum_v2 import DualMomentumV2
from quant.strategy.momentum_tilted_rp import MomentumTiltedRP
from quant.strategy.portfolio_base import PortfolioStrategy
from quant.strategy.regime import HedgedStrategy
from quant.strategy.relief_gated_rotation import ReliefGatedRotation
from quant.strategy.risk_parity import RiskParity
from quant.strategy.topk_momentum_rp import TopKMomentumRP
from quant.strategy.trend_following import TrendFollowing
from quant.strategy.universal_rp import UniversalRP

_ASSETS = ["IEF", "SPY", "GLD", "QQQ", "DIA", "BTC/USDT", "AAA", "BBB", "CCC", "DDD"]


def _panel(n: int = 420) -> pd.DataFrame:
    """Deterministic positive random-walk close panel long enough to clear every warmup."""
    rng = np.random.default_rng(0)
    idx = pd.date_range("2020-01-01", periods=n, freq="B", tz="UTC")
    steps = rng.normal(0.0005, 0.02, size=(n, len(_ASSETS)))
    prices = 100.0 * np.exp(np.cumsum(steps, axis=0))
    return pd.DataFrame(prices, index=idx, columns=_ASSETS)


def _strategies() -> list[tuple[str, PortfolioStrategy]]:
    return [
        ("risk_parity", RiskParity()),
        ("universal_rp", UniversalRP()),
        ("cs_momentum", CSMomentum(lookback=20, min_valid_history=20)),
        ("trend_following", TrendFollowing()),
        ("topk_momentum_rp", TopKMomentumRP()),
        ("momentum_tilted_rp", MomentumTiltedRP()),
        ("dual_momentum", DualMomentumRotation()),
        ("dual_momentum_v2", DualMomentumV2()),
        (
            "hedged_regime",
            HedgedStrategy(
                crypto_strategy=RiskParity(assets=["BTC/USDT", "AAA", "BBB"]),
                crypto_assets=["BTC/USDT", "AAA", "BBB"],
            ),
        ),
        (
            "relief_gated_rotation",
            ReliefGatedRotation(
                None,
                growth_col="QQQ",
                defensive_col="DIA",
                lookback=20,
                z_window=60,
                gate_weight=0.5,
                holding=5,
            ),
        ),
    ]


IDS = [name for name, _ in _strategies()]


@pytest.mark.parametrize("strat", [s for _, s in _strategies()], ids=IDS)
def test_target_weights_honors_the_contract(strat: PortfolioStrategy) -> None:
    close = _panel()
    w = strat.target_weights(close)

    # aligned: same dates, columns a subset of the universe
    assert w.index.equals(close.index)
    assert set(w.columns) <= set(close.columns)

    filled = w.reindex(columns=close.columns).fillna(0.0).to_numpy()
    assert np.isfinite(filled).all(), "weights must be finite"
    assert (filled >= -1e-9).all(), "long-only: no negative weights"
    # bounded leverage — generous cap catches runaway sizing without pinning each strategy's max
    assert filled.sum(axis=1).max() <= 3.0 + 1e-6


@pytest.mark.parametrize("strat", [s for _, s in _strategies()], ids=IDS)
def test_target_weights_is_causal(strat: PortfolioStrategy) -> None:
    """Truncation invariance: deleting data after date t leaves weights up to t unchanged."""
    close = _panel()
    k = len(close) - 40
    full = strat.target_weights(close).reindex(columns=close.columns).fillna(0.0)
    trunc = strat.target_weights(close.iloc[:k]).reindex(columns=close.columns).fillna(0.0)
    np.testing.assert_allclose(
        full.iloc[:k].to_numpy(), trunc.to_numpy(), atol=1e-8, err_msg="look-ahead detected"
    )
