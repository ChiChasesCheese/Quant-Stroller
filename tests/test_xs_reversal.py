"""Cross-sectional short-horizon reversal (dollar-neutral L/S).

The tests are the spec — column contract, dollar-neutrality, mechanism (biggest losers
long / winners short), rebalance cadence, NaN handling, and the truncation-invariance
property that would fail if the signal peeked at the future.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.cross_section import _week_start, xs_reversal_ls


def _panel(n: int = 40, seed: int = 0) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=n, freq="D", tz="UTC")
    rng = np.random.default_rng(seed)
    rets = rng.normal(0.0, 0.01, size=(n, 4))
    close = 100 * np.exp(rets.cumsum(axis=0))
    return pd.DataFrame(close, index=idx, columns=["A", "B", "C", "D"])


def test_dollar_neutral_and_shape() -> None:
    close = _panel()
    w = xs_reversal_ls(close, lookback=5, frac=0.25)
    assert w.shape == close.shape
    assert list(w.columns) == list(close.columns)
    # Dollar-neutral: leg sums to zero on every held bar.
    active = w.abs().sum(axis=1) > 0
    assert active.any(), "no rebalance ever happened"
    assert np.allclose(w[active].sum(axis=1).to_numpy(), 0.0, atol=1e-12)


def test_reversal_mechanism_biggest_loser_is_long() -> None:
    """One name plunges over 5 days, another rallies — reversal longs the loser."""
    idx = pd.date_range("2024-01-01", periods=10, freq="D", tz="UTC")
    close = pd.DataFrame(
        {
            "LOSER": [100, 99, 98, 96, 94, 92, 92, 92, 92, 92],
            "RALLY": [100, 101, 103, 105, 107, 109, 109, 109, 109, 109],
            "FLAT_A": [100.0] * 10,
            "FLAT_B": [100.0] * 10,
        },
        index=idx,
    )
    w = xs_reversal_ls(close, lookback=5, frac=0.25, rebalance="weekly")
    # The last row of the first week reflects the score computed at that bar; use the
    # last held bar to inspect the picks.
    last = w.iloc[-1]
    assert last["LOSER"] > 0, "the biggest 5-day loser must be long"
    assert last["RALLY"] < 0, "the biggest 5-day winner must be short"
    assert last["LOSER"] == pytest.approx(-last["RALLY"])  # equal-weight legs


def test_weekly_rebalance_holds_flat_between() -> None:
    close = _panel(n=25)
    w = xs_reversal_ls(close, lookback=3, frac=0.25, rebalance="weekly")
    # ffill means positions between rebalances are constant.
    diffs = w.diff().abs().sum(axis=1)
    reb_mask = _week_start(pd.DatetimeIndex(close.index))
    reb_days = int(reb_mask.sum())
    changed_days = int((diffs > 1e-12).sum())
    # At most every rebalance day can change weights; between them, no change.
    assert changed_days <= reb_days


def test_nan_names_are_skipped_not_ranked() -> None:
    idx = pd.date_range("2024-01-01", periods=15, freq="D", tz="UTC")
    close = pd.DataFrame(
        {"A": np.linspace(100, 90, 15), "B": np.linspace(100, 110, 15), "C": [np.nan] * 15},
        index=idx,
    )
    w = xs_reversal_ls(close, lookback=5, frac=0.5, rebalance="weekly")
    # A NaN name can never carry a live weight — dropna() drops it before ranking.
    assert (w["C"] == 0.0).all()


def test_empty_columns_short_circuit() -> None:
    # Too few names to rank -> no positions, no crash.
    idx = pd.date_range("2024-01-01", periods=10, freq="D", tz="UTC")
    close = pd.DataFrame({"A": np.linspace(100, 110, 10)}, index=idx)
    w = xs_reversal_ls(close, lookback=3, frac=0.5)
    assert (w.to_numpy() == 0.0).all()


def test_rebalance_argument_validated() -> None:
    with pytest.raises(ValueError, match="rebalance"):
        xs_reversal_ls(_panel(), rebalance="daily")


def test_truncation_invariance_no_lookahead() -> None:
    """Truncating the panel at bar T must NOT change any signal value <= T.

    A signal that peeks at the future (e.g. using an end-anchored ``max`` or
    ``.rolling(...).max()`` that shifts under truncation) fails this. This is the
    same check ``run_experiment`` runs via ``truncation_invariance_gate`` — we
    verify it here so failures surface in a unit test with a concrete diff.
    """
    close = _panel(n=40, seed=7)
    full = xs_reversal_ls(close, lookback=5, frac=0.25, rebalance="weekly")
    for cut in (15, 22, 30):
        truncated = xs_reversal_ls(close.iloc[:cut], lookback=5, frac=0.25, rebalance="weekly")
        # Every bar the truncated view knows about must agree with the full view
        # exactly. NaN reconciliation: `_week_start` fills the head with a
        # deterministic first-flag so both frames share their first rebalance.
        pd.testing.assert_frame_equal(
            truncated,
            full.iloc[:cut],
            check_dtype=False,
        )


def test_zero_names_when_lookback_exceeds_history() -> None:
    close = _panel(n=6)
    w = xs_reversal_ls(close, lookback=20, frac=0.25)
    # Log-diff over a window longer than history is NaN everywhere -> zero positions.
    assert (w.to_numpy() == 0.0).all()
