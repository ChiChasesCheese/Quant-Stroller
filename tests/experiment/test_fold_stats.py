"""FoldStats — the fold geometry travels WITH the result (qs-shaj).

The defect this closes lives in the pods, not here: a per-fold report needs fold boundaries,
the harness didn't publish any, so every pod re-cut the folds itself — and to re-cut it had to
re-derive the embargo by hand. Five of eleven derived a different number than the harness
(``tests/probes/test_qs_shaj.py`` holds that claim). These tests pin the other half: the
harness now hands the geometry over, so there is nothing left to re-derive.

The contract worth defending is narrow and mostly about honesty at the edges — an
under-determined fold must say ``nan``, not ``0.0``, and an all-``nan`` book must say ``-1``,
not "fold 0 is the worst". A worst-fold gate reading a fabricated ``0.0`` ranks a flat fold
ABOVE a genuinely losing one, which is exactly backwards.
"""

from __future__ import annotations

import pickle

import numpy as np
import pandas as pd
import pytest

from quant.backtest.metrics import compute_metrics
from quant.experiment.harness import FoldStats, _fold_stats, run_experiment
from quant.experiment.splits import purged_embargo_split


def _panel(n: int = 800, cols: int = 6, seed: int = 0) -> pd.DataFrame:
    idx = pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    return pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0003, 0.01, (n, cols)), axis=0),
        index=idx,
        columns=[f"S{i}" for i in range(cols)],
    )


def momentum_weights(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close = bundle["close"]
    r = close.pct_change(20, fill_method=None)
    top = r.rank(axis=1, ascending=False) <= 2
    w = top.astype(float)
    return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def _noisy(index: pd.DatetimeIndex, *, seed: int = 7) -> pd.Series:
    rng = np.random.default_rng(seed)
    return pd.Series(rng.normal(0.0004, 0.01, len(index)), index=index)


def test_the_result_carries_the_fold_geometry(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """The headline contract: a caller wanting a per-fold report never has to cut folds again."""
    res = run_experiment(
        momentum_weights,
        {"close": _panel()},
        family="mom",
        lookback=20,
        holding=5,
        n_trials=3,
        ledger_root=tmp_path,
    )

    folds = res.detail["folds"]

    assert isinstance(folds, FoldStats)
    assert folds.n_folds == len(folds.spans) == len(folds.sharpes) == 5
    assert folds.embargo == 20  # max(lookback=20, holding=5) — the number the engine was handed


def test_the_embargo_follows_holding_when_holding_dominates(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """``max(lookback, holding)`` — both arms, so nobody can hard-code one of them and pass.

    This is the exact expression five pods re-derived differently; it has to be readable off
    the result rather than reconstructed by hand from the two declared numbers.
    """
    res = run_experiment(
        momentum_weights,
        {"close": _panel()},
        family="mom",
        lookback=5,
        holding=40,
        n_trials=3,
        ledger_root=tmp_path,
    )

    assert res.detail["folds"].embargo == 40


def test_the_spans_are_the_windows_the_returns_came_from(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Not "some folds" — the engine's own test windows, in order, tiling the scored series."""
    close = _panel()
    res = run_experiment(
        momentum_weights,
        {"close": close},
        family="mom",
        lookback=20,
        holding=5,
        n_trials=3,
        ledger_root=tmp_path,
    )
    folds = res.detail["folds"]
    oos = res.detail["oos_returns"]

    expected = [
        (test[0], test[-1])
        for _train, test in purged_embargo_split(close.index, n_folds=5, embargo=folds.embargo)
    ]

    assert folds.spans == expected
    assert folds.spans[0][0] == oos.index.min()
    assert folds.spans[-1][1] == oos.index.max()
    assert all(a[1] < b[0] for a, b in zip(folds.spans, folds.spans[1:], strict=False))


def test_each_fold_sharpe_is_that_fold_slice_of_the_scored_series(tmp_path) -> None:  # type: ignore[no-untyped-def]
    """Same statistic, same series, same calendar as the headline — so the two compare.

    The failure this guards is a mis-slice: an off-by-one span, or scoring the pre-financing
    returns while the headline is post-financing, both produce plausible-looking numbers.
    """
    res = run_experiment(
        momentum_weights,
        {"close": _panel()},
        family="mom",
        lookback=20,
        holding=5,
        n_trials=3,
        ledger_root=tmp_path,
    )
    folds = res.detail["folds"]
    oos = res.detail["oos_returns"]

    for (lo, hi), sr in zip(folds.spans, folds.sharpes, strict=True):
        seg = oos.loc[lo:hi]
        assert len(seg) > 3
        assert sr == pytest.approx(
            compute_metrics((1 + seg).cumprod(), periods_per_year=252).sharpe
        )


def test_a_flat_fold_reports_nan_rather_than_zero() -> None:
    """Zero dispersion is not a Sharpe of 0.0 — that reads as "a real, mediocre fold".

    ``compute_metrics`` answers 0.0 there (defensible in isolation); a worst-fold gate reading
    it would rank a flat book ABOVE a genuinely losing one.
    """
    idx = pd.date_range("2018-01-01", periods=600, freq="B", tz="UTC")
    flat = pd.Series(0.0, index=idx)

    stats = _fold_stats(idx, flat, n_folds=5, embargo=10, periods_per_year=252)

    assert stats.n_folds == 5
    assert all(np.isnan(s) for s in stats.sharpes)
    assert stats.worst_idx == -1  # no finite fold -> the caller decides, not a silent 0


def test_a_fold_too_short_to_support_the_statistic_reports_nan() -> None:
    """Fewer than 3 finite observations in a fold is not a Sharpe at all."""
    idx = pd.date_range("2018-01-01", periods=600, freq="B", tz="UTC")
    last_test = purged_embargo_split(idx, n_folds=5, embargo=10)[-1][1]
    starved = _noisy(idx).drop(index=last_test[2:])  # last fold keeps 2 observations

    stats = _fold_stats(idx, starved, n_folds=5, embargo=10, periods_per_year=252)

    assert np.isnan(stats.sharpes[-1])
    assert all(np.isfinite(s) for s in stats.sharpes[:-1])
    assert stats.worst_idx != len(stats.sharpes) - 1  # a nan fold can never BE the worst


def test_worst_idx_points_at_the_lowest_finite_fold() -> None:
    """The one field a PASS clause reads directly (``worst_fold >= 0``)."""
    idx = pd.date_range("2018-01-01", periods=600, freq="B", tz="UTC")
    oos = _noisy(idx)
    bad = purged_embargo_split(idx, n_folds=5, embargo=10)[2][1]
    oos.loc[bad] = -0.01 + _noisy(bad, seed=1) * 0.1  # fold 2 loses steadily, with dispersion

    stats = _fold_stats(idx, oos, n_folds=5, embargo=10, periods_per_year=252)

    assert stats.worst_idx == 2
    assert stats.sharpes[2] == min(stats.sharpes)


def test_a_nan_fold_never_wins_the_worst_slot() -> None:
    """``min`` over a list containing nan is order-dependent — and silently wrong here."""
    idx = pd.date_range("2018-01-01", periods=600, freq="B", tz="UTC")
    oos = _noisy(idx)
    folds = purged_embargo_split(idx, n_folds=5, embargo=10)
    oos.loc[folds[0][1]] = 0.0  # fold 0 flat -> nan
    oos.loc[folds[3][1]] = -0.01 + _noisy(folds[3][1], seed=2) * 0.1  # fold 3 genuinely bad

    stats = _fold_stats(idx, oos, n_folds=5, embargo=10, periods_per_year=252)

    assert np.isnan(stats.sharpes[0])
    assert stats.worst_idx == 3


def test_an_index_too_short_for_the_embargo_reports_the_folds_it_actually_got() -> None:
    """``purged_embargo_split`` silently drops folds whose train side the embargo empties.

    ``n_folds`` is therefore the REALIZED count — a caller who asked for 5 can see it didn't
    get 5, instead of dividing by a number that never happened.
    """
    idx = pd.date_range("2018-01-01", periods=40, freq="B", tz="UTC")

    stats = _fold_stats(idx, _noisy(idx), n_folds=5, embargo=30, periods_per_year=252)

    assert stats.n_folds == len(stats.spans) == len(stats.sharpes)
    assert stats.n_folds < 5


def test_a_duplicate_timestamp_bundle_does_not_kill_the_chokepoint() -> None:
    """`oos.reindex(test)` raises on duplicate labels — and this runs inside `run_experiment`.

    `VectorEngine` itself tolerates a repeated timestamp and `data_quality_gate` does not check
    index uniqueness, so a hand-assembled or resampled bundle (research scripts build these)
    used to run fine end to end. Adding a fold report must not be the thing that starts killing
    it: a label slice over a contiguous fold is duplicate-safe where `reindex` is not.
    """
    idx = pd.DatetimeIndex(
        sorted(
            list(pd.date_range("2020-01-01", periods=299, freq="B", tz="UTC"))
            + [pd.Timestamp("2020-06-01", tz="UTC")] * 3
        )
    )
    oos = pd.Series(np.random.default_rng(0).normal(0.0004, 0.01, len(idx)), index=idx)

    stats = _fold_stats(idx, oos, n_folds=5, embargo=10, periods_per_year=252)

    assert stats.n_folds == 5
    assert all(np.isfinite(s) for s in stats.sharpes)


def test_a_non_datetime_index_is_refused_rather_than_coerced() -> None:
    """`pd.DatetimeIndex(RangeIndex(5))` succeeds and returns five 1970-01-01 timestamps.

    Spans built from that are fiction that reads like data — a 1970 OOS window in a ledger row
    is worse than a crash, because nothing downstream can tell it apart from a real one.
    """
    with pytest.raises(TypeError, match="DatetimeIndex"):
        _fold_stats(
            pd.RangeIndex(600),
            pd.Series(np.zeros(600)),
            n_folds=5,
            embargo=10,
            periods_per_year=252,
        )


def test_a_bigger_embargo_drops_folds_rather_than_moving_them() -> None:
    """The one channel through which a mis-derived embargo actually bites (qs-shaj).

    The embargo touches the TRAIN side only, so test spans do not move; what it does is empty
    the early folds' train side, and `purged_embargo_split` then drops them. A pod re-cutting at
    60 against a harness cut of 20 therefore reports a fold list that no longer corresponds
    one-to-one with the folds its returns came from. Both halves are asserted here — the spans
    that survive are the SAME spans, and the count is what changes.
    """
    idx = pd.date_range("2020-01-01", periods=120, freq="B", tz="UTC")
    oos = _noisy(idx)

    tight = _fold_stats(idx, oos, n_folds=5, embargo=5, periods_per_year=252)
    wide = _fold_stats(idx, oos, n_folds=5, embargo=90, periods_per_year=252)

    assert (tight.n_folds, wide.n_folds) == (5, 2)
    assert wide.spans == tight.spans[-2:]  # the survivors kept their exact windows


def test_fold_stats_survives_a_pickle_round_trip() -> None:
    """It rides inside ``PrecomputedExperiment`` across the joblib/loky worker boundary."""
    idx = pd.date_range("2018-01-01", periods=600, freq="B", tz="UTC")
    stats = _fold_stats(idx, _noisy(idx), n_folds=5, embargo=10, periods_per_year=252)

    revived = pickle.loads(pickle.dumps(stats))

    assert revived == stats
    assert revived.spans[0][0] == stats.spans[0][0]


def test_the_fold_sharpes_are_annualized_on_the_given_calendar() -> None:
    """Crypto 365 vs equities 252 — a fold Sharpe uses the same calendar as the headline."""
    idx = pd.date_range("2018-01-01", periods=600, freq="B", tz="UTC")
    oos = _noisy(idx)

    daily = _fold_stats(idx, oos, n_folds=5, embargo=10, periods_per_year=252)
    crypto = _fold_stats(idx, oos, n_folds=5, embargo=10, periods_per_year=365)

    ratio = (365 / 252) ** 0.5
    for d, c in zip(daily.sharpes, crypto.sharpes, strict=True):
        assert c == pytest.approx(d * ratio)
