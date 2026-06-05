"""Unit tests for PairsStatArb (Engle-Granger pair trade).

Per CLAUDE.md, tests are the spec. We verify:
  - constructor argument validation
  - shape / dtype / UTC discipline
  - tolerant of leading NaN, all-NaN, single-row, constant-price inputs
  - hedge ratio matches the closed-form OLS on a known series
  - z-score reproduces the textbook formula
  - state machine respects entry / exit / stop priority and ffill semantics
  - causality (truncation invariance): w_t computed on bars[:t+1] is unchanged
    by appending future bars — the no-look-ahead spec
  - on a synthetic cointegrated pair, entries fire on the correct side of
    the spread and dollar-neutrality holds
  - end-to-end through PortfolioEngine: negative weights are accepted and
    market-neutral exposure produces a non-trivial equity curve
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.strategy.pairs_stat_arb import PairsStatArb

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _idx(n: int) -> pd.DatetimeIndex:
    return pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")


def _two_col(close_a: np.ndarray, close_b: np.ndarray) -> pd.DataFrame:
    n = len(close_a)
    assert len(close_b) == n
    return pd.DataFrame(
        {"A": close_a.astype(float), "B": close_b.astype(float)},
        index=_idx(n),
    )


# ---------------------------------------------------------------------------
# Constructor validation
# ---------------------------------------------------------------------------


def test_pairs_rejects_bad_args() -> None:
    with pytest.raises(ValueError):
        PairsStatArb(hedge_window=3)
    with pytest.raises(ValueError):
        PairsStatArb(z_window=1)
    with pytest.raises(ValueError):
        PairsStatArb(z_window=200, hedge_window=60)  # z > hedge
    with pytest.raises(ValueError):
        PairsStatArb(entry_z=0.0)
    with pytest.raises(ValueError):
        PairsStatArb(exit_z=-0.1)
    with pytest.raises(ValueError):
        PairsStatArb(entry_z=2.0, exit_z=2.0)  # exit must be < entry
    with pytest.raises(ValueError):
        PairsStatArb(entry_z=2.0, stop_z=2.0)  # stop must be > entry
    with pytest.raises(ValueError):
        PairsStatArb(gross_target=0.0)
    with pytest.raises(ValueError):
        PairsStatArb(beta_max=-1.0)
    with pytest.raises(ValueError):
        PairsStatArb(hedge_window=60, min_history=10)


# ---------------------------------------------------------------------------
# Shape & dtype discipline
# ---------------------------------------------------------------------------


def test_pairs_requires_two_columns() -> None:
    s = PairsStatArb()
    bad = pd.DataFrame({"A": [1.0, 2.0, 3.0]}, index=_idx(3))
    with pytest.raises(ValueError):
        s.target_weights(bad)
    bad3 = pd.DataFrame({"A": [1.0], "B": [1.0], "C": [1.0]}, index=_idx(1))
    with pytest.raises(ValueError):
        s.target_weights(bad3)


def test_pairs_output_shape_and_index() -> None:
    n = 200
    rng = np.random.default_rng(0)
    a = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    b = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    close = _two_col(a, b)
    w = PairsStatArb(hedge_window=60, z_window=20).target_weights(close)
    assert w.shape == close.shape
    assert w.index.equals(close.index)
    assert list(w.columns) == list(close.columns)
    # dtype is float and finite (zeros where flat).
    assert w.dtypes.eq(float).all()
    assert np.isfinite(w.to_numpy()).all()


# ---------------------------------------------------------------------------
# Empty / degenerate / short inputs
# ---------------------------------------------------------------------------


def test_pairs_empty_does_not_crash() -> None:
    empty = pd.DataFrame({"A": pd.Series(dtype=float), "B": pd.Series(dtype=float)})
    w = PairsStatArb().target_weights(empty)
    assert w.empty
    assert list(w.columns) == ["A", "B"]


def test_pairs_constant_prices_produce_no_signal() -> None:
    """Zero variance → beta undefined → no z, no trades. Weights stay zero."""
    n = 200
    a = np.full(n, 100.0)
    b = np.full(n, 50.0)
    w = PairsStatArb(hedge_window=30, z_window=10).target_weights(_two_col(a, b))
    assert (w.to_numpy() == 0.0).all()


def test_pairs_short_history_produces_no_signal() -> None:
    """Series shorter than hedge_window → zero weights throughout."""
    n = 20
    rng = np.random.default_rng(1)
    a = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    b = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    w = PairsStatArb(hedge_window=60, z_window=20).target_weights(_two_col(a, b))
    assert (w.to_numpy() == 0.0).all()


def test_pairs_leading_nan_handled() -> None:
    """Asset B listed late — strategy must not crash, and produces zero
    weight on the all-NaN prefix.
    """
    n = 200
    rng = np.random.default_rng(2)
    a = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    b = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    b[:50] = np.nan
    w = PairsStatArb(hedge_window=60, z_window=20).target_weights(_two_col(a, b))
    # First 50 bars must be exactly zero in both legs.
    assert (w.iloc[:50].to_numpy() == 0.0).all()


# ---------------------------------------------------------------------------
# Closed-form maths: hedge ratio + z-score
# ---------------------------------------------------------------------------


def test_hedge_ratio_matches_ols() -> None:
    """For a perfectly cointegrated synthetic pair log_A = alpha + beta log_B + small_noise,
    the rolling estimate should converge near beta over a window long enough."""
    n = 500
    rng = np.random.default_rng(3)
    b_path = np.cumsum(rng.normal(0.0005, 0.01, n))
    true_beta = 1.7
    # log_a = 0.3 + 1.7 * log_b + tiny noise
    a_log = 0.3 + true_beta * b_path + rng.normal(0, 1e-4, n)
    a = np.exp(a_log)
    b = np.exp(b_path)
    s = PairsStatArb(hedge_window=120, z_window=20)
    log_a = np.log(pd.Series(a, index=_idx(n)))
    log_b = np.log(pd.Series(b, index=_idx(n)))
    beta = s._hedge_ratio(log_a, log_b)
    # Last estimate should be extremely close to 1.7
    assert beta.iloc[-1] == pytest.approx(true_beta, abs=0.01)


def test_zscore_matches_definition() -> None:
    """Hand-build a spread series and check the z formula bar-by-bar."""
    rng = np.random.default_rng(4)
    n = 200
    a = 100 + np.cumsum(rng.normal(0, 0.5, n))
    b = 100 + np.cumsum(rng.normal(0, 0.5, n))
    log_a = np.log(pd.Series(a, index=_idx(n)))
    log_b = np.log(pd.Series(b, index=_idx(n)))
    s = PairsStatArb(hedge_window=60, z_window=30)
    beta = s._hedge_ratio(log_a, log_b)
    z = s._spread_zscore(log_a, log_b, beta)
    # Recompute manually at t=199.
    spread = log_a - beta * log_b
    mu = spread.iloc[170:200].mean()
    sd = spread.iloc[170:200].std(ddof=0)
    expected = (spread.iloc[-1] - mu) / sd
    assert z.iloc[-1] == pytest.approx(expected, rel=1e-9, abs=1e-9)


# ---------------------------------------------------------------------------
# State machine semantics
# ---------------------------------------------------------------------------


def test_state_machine_entry_exit_stop_priority() -> None:
    """Build a z series that pushes through entry / exit / stop and check
    the resulting state."""
    # Hand-built z series. NaNs are 'hold' bars; values trigger events.
    z = np.array(
        [
            np.nan,
            np.nan,
            np.nan,  # warmup
            -2.5,  # below -entry → long-spread
            -1.0,  # neither stop nor revert → hold long
            -0.3,  # |z| < exit → flat
            +2.3,  # above +entry → short-spread
            +5.0,  # |z| > stop → flat
            -2.6,  # below -entry again → long-spread
            -1.5,  # hold long
        ],
        dtype=float,
    )
    state = PairsStatArb._state_machine(z, entry_z=2.0, exit_z=0.5, stop_z=4.0)
    expected = np.array([0, 0, 0, 1, 1, 0, -1, 0, 1, 1], dtype=np.int8)
    np.testing.assert_array_equal(state, expected)


def test_state_machine_nan_holds_position() -> None:
    """A NaN bar must not flip the position — strategy stays put."""
    z = np.array([np.nan, -2.5, np.nan, np.nan, -1.5, np.nan], dtype=float)
    state = PairsStatArb._state_machine(z, entry_z=2.0, exit_z=0.5, stop_z=4.0)
    expected = np.array([0, 1, 1, 1, 1, 1], dtype=np.int8)
    np.testing.assert_array_equal(state, expected)


# ---------------------------------------------------------------------------
# Causality / no-look-ahead — truncation invariance
# ---------------------------------------------------------------------------


def test_truncation_invariance_no_lookahead() -> None:
    """w_t computed on the full history must equal w_t computed on bars[:t+1].

    This is the single most important test: it proves no future information
    leaked into the position at time t.
    """
    rng = np.random.default_rng(7)
    n = 300
    a = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, n)))
    b = 100 * np.exp(np.cumsum(rng.normal(0, 0.018, n)))
    close = _two_col(a, b)
    strat = PairsStatArb(hedge_window=60, z_window=20)
    w_full = strat.target_weights(close)
    # Compare three cut-off points.
    for cut in [150, 200, 270]:
        w_part = strat.target_weights(close.iloc[: cut + 1])
        np.testing.assert_array_almost_equal(
            w_full.iloc[: cut + 1].to_numpy(),
            w_part.to_numpy(),
            decimal=10,
            err_msg=f"look-ahead detected at cut={cut}",
        )


# ---------------------------------------------------------------------------
# End-to-end: synthetic cointegrated pair with a known mispricing shock
# ---------------------------------------------------------------------------


def test_dollar_neutral_when_in_trade() -> None:
    """While the spread is in a trade, |w_a| + |w_b| ≈ gross_target and
    w_a * w_b ≤ 0 (opposite signs)."""
    rng = np.random.default_rng(11)
    n = 400
    # Build a true cointegrated pair: b drives, a = 1.5 * b + small noise.
    b_path = np.cumsum(rng.normal(0.0003, 0.01, n))
    a_path = 1.5 * b_path + rng.normal(0, 0.005, n)
    # Inject a mispricing shock around bar 250 to force an entry.
    a_path[250:260] += 0.05  # spread becomes too wide
    a = np.exp(a_path)
    b = np.exp(b_path)
    close = _two_col(a, b)
    strat = PairsStatArb(
        hedge_window=120, z_window=30, entry_z=1.5, exit_z=0.3, stop_z=5.0, gross_target=1.0
    )
    w = strat.target_weights(close)

    in_trade = (w.iloc[:, 0].abs() + w.iloc[:, 1].abs()) > 1e-6
    assert in_trade.any(), "expected at least one trade after the shock"

    # Where we are in a trade, gross ≈ gross_target and legs have opposite signs.
    gross = w.iloc[:, 0].abs() + w.iloc[:, 1].abs()
    legs_product = w.iloc[:, 0] * w.iloc[:, 1]

    np.testing.assert_allclose(gross.loc[in_trade].to_numpy(), 1.0, atol=1e-9)
    assert (legs_product.loc[in_trade] <= 0).all()


def test_long_spread_entry_direction() -> None:
    """When the spread plunges far below mean, position[0] (asset A leg)
    should be positive (we are long A) and position[1] (asset B) negative.

    We engineer a series so that around bar 200, log_A drops sharply relative
    to log_B → the spread (log_A - beta*log_B) becomes very negative → enter
    long-spread → long A, short B.
    """
    rng = np.random.default_rng(13)
    n = 350
    b_log = np.cumsum(rng.normal(0.0004, 0.008, n))
    # Build a near-deterministic cointegrated pair so no spurious entries
    # fire before the shock — leaves the post-shock direction unambiguous.
    a_log = 1.0 * b_log + rng.normal(0, 0.0005, n)
    # Shock: pull A down 8 % sustained from bar 200.
    shock_bar = 200
    a_log[shock_bar:] -= 0.08
    close = _two_col(np.exp(a_log), np.exp(b_log))
    strat = PairsStatArb(hedge_window=120, z_window=30, entry_z=1.5, exit_z=0.5, stop_z=5.0)
    w = strat.target_weights(close)
    # Trades that fire strictly after the shock — verify the *first* such
    # trade is long-A / short-B.
    post = w.iloc[shock_bar:]
    in_trade_post = (post.iloc[:, 0].abs() + post.iloc[:, 1].abs()) > 1e-6
    assert in_trade_post.any(), "shock did not trigger a trade"
    first_trade = post.index[in_trade_post].min()
    assert w.loc[first_trade, "A"] > 0
    assert w.loc[first_trade, "B"] < 0


# ---------------------------------------------------------------------------
# Integration: PortfolioEngine accepts negative target weights
# ---------------------------------------------------------------------------


def test_pairs_runs_through_portfolio_engine() -> None:
    """A pair strategy producing signed weights should run end-to-end and
    yield a finite, non-trivial equity curve."""
    from quant.backtest.portfolio_engine import PortfolioEngine

    rng = np.random.default_rng(17)
    n = 600
    b_log = np.cumsum(rng.normal(0.0003, 0.01, n))
    a_log = 1.4 * b_log + rng.normal(0, 0.004, n)
    # Periodic mispricings: ±10% to alternating sides every 80 bars.
    for k in range(80, n, 80):
        shock = 0.08 if (k // 80) % 2 == 0 else -0.08
        a_log[k : k + 8] += shock
    close = _two_col(np.exp(a_log), np.exp(b_log))

    strat = PairsStatArb(hedge_window=120, z_window=30, entry_z=2.0, exit_z=0.5, stop_z=4.0)
    w = strat.target_weights(close)
    eng = PortfolioEngine(init_cash=10000.0, fees_bps=5.0, periods_per_year=252)
    res = eng.run(close, w)
    assert np.isfinite(res.equity).all()
    assert res.equity.iloc[0] > 0
    assert res.equity.iloc[-1] > 0
    # We did some trading (turnover non-zero somewhere).
    assert res.turnover is not None and res.turnover.sum() > 0
