"""Spec for the universal differential fixtures (``quant.backtest.fixtures``).

Test names are the spec. These pin the *contract* the differential harness relies on:
the fixture set spans at least six divergence dimensions, every case's ``signal`` and
``bars`` are index-aligned with self-consistent OHLC, and the whole set is deterministic
(re-invoking yields byte-for-byte identical data). Zero network, zero wall-clock.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.fixtures import FixtureCase, universal_fixtures

_OHLC = ["open", "high", "low", "close", "volume"]


def test_universal_fixtures_span_at_least_six_divergence_dimensions() -> None:
    dims: set[str] = set()
    for case in universal_fixtures():
        dims.update(case.dims)
    assert len(dims) >= 6, f"only {len(dims)} dims covered: {sorted(dims)}"


def test_each_case_is_a_named_fixturecase_with_a_nonempty_name() -> None:
    for case in universal_fixtures():
        assert isinstance(case, FixtureCase)
        assert case.name
        assert case.dims  # every case declares the axes it exercises


def test_the_six_required_dimensions_are_each_covered_by_some_case() -> None:
    required = {
        "long_only",
        "long_short",
        "all_flat",
        "high_turnover",
        "halt_gap",
        "intraday_freq",
    }
    covered: set[str] = set()
    for case in universal_fixtures():
        covered.update(case.dims)
    assert required <= covered, f"missing: {sorted(required - covered)}"


def test_signal_index_is_aligned_with_bars_index() -> None:
    for case in universal_fixtures():
        assert case.signal.index.equals(case.bars.index), case.name


def test_bars_have_the_full_ohlcv_column_set() -> None:
    for case in universal_fixtures():
        assert list(case.bars.columns) == _OHLC, case.name


def test_bars_index_is_a_utc_datetimeindex() -> None:
    for case in universal_fixtures():
        idx = case.bars.index
        assert isinstance(idx, pd.DatetimeIndex), case.name
        assert idx.tz is not None and str(idx.tz) == "UTC", case.name


def test_ohlc_are_self_consistent_and_prices_positive_where_present() -> None:
    # Halt rows are legitimately all-NaN; consistency is asserted on populated bars only.
    for case in universal_fixtures():
        present = case.bars[["open", "high", "low", "close"]].dropna()
        assert not present.empty, case.name
        assert (present > 0).all().all(), f"{case.name}: non-positive price"
        assert (present["high"] >= present["open"]).all(), case.name
        assert (present["high"] >= present["close"]).all(), case.name
        assert (present["low"] <= present["open"]).all(), case.name
        assert (present["low"] <= present["close"]).all(), case.name
        assert (present["high"] >= present["low"]).all(), case.name


def test_all_flat_case_has_an_identically_zero_signal() -> None:
    flat = [c for c in universal_fixtures() if "all_flat" in c.dims]
    assert flat
    for case in flat:
        assert (case.signal == 0.0).all(), case.name


def test_long_only_signal_stays_non_negative() -> None:
    for case in universal_fixtures():
        if case.dims == ("long_only",):
            assert (case.signal >= 0.0).all(), case.name


def test_high_turnover_case_flips_exposure_every_bar() -> None:
    hi = [c for c in universal_fixtures() if "high_turnover" in c.dims]
    assert hi
    for case in hi:
        # every consecutive pair differs -> turnover is maximal
        assert (case.signal.to_numpy()[1:] != case.signal.to_numpy()[:-1]).all(), case.name


def test_fixtures_are_deterministic_across_repeated_calls() -> None:
    first = universal_fixtures()
    second = universal_fixtures()
    assert len(first) == len(second)
    for a, b in zip(first, second, strict=True):
        assert a.name == b.name
        assert a.dims == b.dims
        pd.testing.assert_series_equal(a.signal, b.signal)
        pd.testing.assert_frame_equal(a.bars, b.bars)
        # byte-for-byte on the raw arrays too
        assert np.array_equal(a.signal.to_numpy(), b.signal.to_numpy())
        assert np.array_equal(a.bars.to_numpy(), b.bars.to_numpy(), equal_nan=True)
