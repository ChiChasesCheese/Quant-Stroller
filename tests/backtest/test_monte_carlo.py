"""Monte Carlo trade-sequence report layer (qs-igq).

Block-bootstrap of a per-trade P&L stream into a drawdown/ruin distribution. A
report layer, not a gate — these tests pin determinism (seed), the block/iid
distinction, the ruin definition, and the degenerate edges.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.trades import monte_carlo_trade_paths, trades_from_weights
from quant.experiment.report import monte_carlo_section


def test_seed_is_deterministic() -> None:
    pnls = [0.01, -0.02, 0.03, -0.01, 0.02, -0.03, 0.015]
    a = monte_carlo_trade_paths(pnls, n_paths=500, seed=7)
    b = monte_carlo_trade_paths(pnls, n_paths=500, seed=7)
    assert a.drawdown_quantiles == b.drawdown_quantiles
    assert a.ruin_prob == b.ruin_prob
    assert a.median_terminal_equity == b.median_terminal_equity


def test_different_seed_changes_paths_not_reference() -> None:
    pnls = [0.01, -0.02, 0.03, -0.01, 0.02, -0.03]
    a = monte_carlo_trade_paths(pnls, n_paths=500, seed=1)
    b = monte_carlo_trade_paths(pnls, n_paths=500, seed=2)
    # the realized-order drawdown is a property of the input, seed-independent
    assert a.observed_max_drawdown == b.observed_max_drawdown
    # but the bootstrap distribution moves with the seed
    assert a.drawdown_quantiles != b.drawdown_quantiles


def test_all_positive_pnl_never_draws_down_or_ruins() -> None:
    mc = monte_carlo_trade_paths([0.01, 0.02, 0.03, 0.04], n_paths=300, seed=0)
    assert mc.observed_max_drawdown == 0.0
    assert all(v == 0.0 for v in mc.drawdown_quantiles.values())
    assert mc.ruin_prob == 0.0
    assert mc.median_terminal_equity > 1.0


def test_ruin_probability_triggers_when_equity_can_go_negative() -> None:
    # A catastrophic loss trade: any resampled path that draws the -1.5 at least once
    # crosses zero (equity peaks at 1.3 before a -1.5 hit). With replacement over n=4,
    # P(draw -1.5 at least once) = 1 - (3/4)^4 ~= 0.68 — NOT 1.0 (bootstrap resamples,
    # it does not permute), so a minority of paths dodge the blowup entirely.
    mc = monte_carlo_trade_paths([-1.5, 0.1, 0.1, 0.1], n_paths=1000, seed=0, ruin_equity=0.0)
    assert 0.6 < mc.ruin_prob < 0.75
    # quantiles are monotone non-decreasing in probability
    q = mc.drawdown_quantiles
    assert q[0.5] <= q[0.9] <= q[0.95] <= q[0.99]


def test_block_one_is_iid_and_block_preserves_length() -> None:
    pnls = list(np.linspace(-0.05, 0.05, 20))
    iid = monte_carlo_trade_paths(pnls, n_paths=200, block=1, seed=3)
    blk = monte_carlo_trade_paths(pnls, n_paths=200, block=5, seed=3)
    assert iid.n_trades == blk.n_trades == 20
    assert iid.block == 1 and blk.block == 5
    # block bootstrap keeps streaks intact => generally a different drawdown profile
    assert iid.drawdown_quantiles != blk.drawdown_quantiles


def test_block_capped_at_n_trades() -> None:
    mc = monte_carlo_trade_paths([0.01, -0.02, 0.03], n_paths=50, block=99, seed=0)
    assert mc.block == 3  # capped to n; still runs


def test_empty_sequence_is_degenerate_not_a_crash() -> None:
    mc = monte_carlo_trade_paths([], n_paths=100, seed=0)
    assert mc.n_trades == 0
    assert mc.ruin_prob == 0.0
    assert mc.median_terminal_equity == 1.0


def test_accepts_trades_dataframe_pnl_column() -> None:
    idx = pd.date_range("2020-01-01", periods=6, freq="B", tz="UTC")
    weights = pd.DataFrame({"A": [0.0, 0.5, 0.5, 0.0, -0.5, -0.5]}, index=idx)
    returns = pd.DataFrame({"A": [0.0, 0.02, -0.05, 0.0, 0.03, -0.06]}, index=idx)
    trades = trades_from_weights(weights, returns)
    mc = monte_carlo_trade_paths(trades["pnl"], n_paths=100, seed=0)
    assert mc.n_trades == len(trades)


def test_section_renders_markdown_with_reproducibility_footer() -> None:
    pnls = [0.02, -0.05, 0.03, -0.01, 0.04, -0.06]
    md = monte_carlo_section(pnls, n_paths=300, block=2, seed=11)
    assert "Monte Carlo" in md
    assert "block=2" in md and "seed=11" in md
    assert "破产概率" in md
    assert "| p95 |" in md


def test_section_handles_empty_trades() -> None:
    md = monte_carlo_section(pd.DataFrame(columns=["pnl"]), n_paths=100)
    assert "无交易" in md
