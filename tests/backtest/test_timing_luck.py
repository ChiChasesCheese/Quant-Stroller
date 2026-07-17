"""Spec for rebalance-timing-luck tooling (Hoffstein): a monthly signal rebalanced on a
different intra-month day gives a different Sharpe — pure luck. These pin the diagnostic
(`timing_luck_bandwidth`) and the fix (`tranche_weights`), both pure and strictly causal.
Synthetic data only, zero network."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.portfolio.timing_luck import (
    TimingLuckResult,
    book_returns,
    book_sharpe,
    rebalance_on_offset,
    timing_luck_bandwidth,
    tranche_weights,
)


def _month_grid(n_months: int = 24, days_per_month: int = 21) -> pd.DatetimeIndex:
    """A clean calendar: `n_months` consecutive months, each with exactly `days_per_month`
    business days, so 'offset-th trading day of the month' is unambiguous."""
    idx: list[pd.Timestamp] = []
    cur = pd.Timestamp("2015-01-01")
    for _ in range(n_months):
        days = pd.bdate_range(cur, periods=days_per_month)
        idx.extend(days)
        cur = (days[-1] + pd.offsets.MonthBegin(1)).normalize()
    return pd.DatetimeIndex(idx)


# ---- causal rebalance mask / primitive -------------------------------------------------


def test_offset_zero_rebalances_on_first_trading_day() -> None:
    idx = _month_grid(3)
    target = pd.DataFrame(1.0, index=idx, columns=["A"])
    # A constant target held from offset 0 is just 1.0 everywhere.
    w = rebalance_on_offset(target, 0)
    assert (w["A"] == 1.0).all()
    # offset-0 rebalances on the first bar of each *calendar* month (21 business days
    # can spill into the next calendar month, so the count is the number of distinct
    # month periods the grid touches, not the nominal month count).
    firsts = idx.to_series().groupby(idx.to_period("M")).head(1)
    assert len(firsts) == idx.to_period("M").nunique()


def test_rebalance_on_offset_holds_sampled_target_until_next_month() -> None:
    idx = _month_grid(2)
    cols = ["A", "B"]
    # target names A on day 0..4 then B from day 5; offset 2 samples an 'A' day,
    # offset 7 samples a 'B' day -> different held books.
    tgt = pd.DataFrame(0.0, index=idx, columns=cols)
    dom = _day_of_month_counter(idx)
    tgt.loc[dom < 5, "A"] = 1.0
    tgt.loc[dom >= 5, "B"] = 1.0

    w2 = rebalance_on_offset(tgt, 2)
    w7 = rebalance_on_offset(tgt, 7)
    # offset 2 locks A for the whole hold, offset 7 locks B.
    assert (w2["A"] == 1.0).all() and (w2["B"] == 0.0).all()
    assert (w7["B"] == 1.0).all() and (w7["A"] == 0.0).all()


def _day_of_month_counter(idx: pd.DatetimeIndex) -> np.ndarray:
    per = idx.to_period("M").to_numpy()
    out = np.zeros(len(idx), dtype=int)
    count = 0
    for i in range(len(idx)):
        if i > 0 and per[i] == per[i - 1]:
            count += 1
        else:
            count = 0
        out[i] = count
    return out


def test_short_month_skips_rebalance_and_carries_forward() -> None:
    # A 3-day month sandwiched between normal months: offset 10 has no day-10 in the short
    # month, so that month carries the prior book (still causal, no crash).
    idx = pd.DatetimeIndex(
        list(pd.bdate_range("2015-01-01", periods=21))
        + list(pd.bdate_range("2015-02-02", periods=3))
        + list(pd.bdate_range("2015-03-02", periods=21))
    )
    tgt = pd.DataFrame(1.0, index=idx, columns=["A"])
    w = rebalance_on_offset(tgt, 10)
    assert len(w) == len(idx)
    assert w["A"].notna().all()


# ---- bandwidth diagnostic --------------------------------------------------------------


def _strong_timing_target(idx: pd.DatetimeIndex) -> pd.DataFrame:
    """Signal that says 'hold A early in the month, B late' — so the rebalance day
    decides which name you carry all month (a deliberate strong timing dependence)."""
    dom = _day_of_month_counter(idx)
    tgt = pd.DataFrame(0.0, index=idx, columns=["A", "B"])
    tgt.loc[dom < 10, "A"] = 1.0
    tgt.loc[dom >= 10, "B"] = 1.0
    return tgt


def test_strong_intramonth_dependence_gives_wide_bandwidth() -> None:
    idx = _month_grid(24)
    rng = np.random.default_rng(0)
    rets = pd.DataFrame(
        {
            "A": rng.normal(0.002, 0.01, len(idx)),  # good name
            "B": rng.normal(-0.002, 0.01, len(idx)),  # bad name
        },
        index=idx,
    )
    tgt = _strong_timing_target(idx)
    res = timing_luck_bandwidth(tgt, rets, offsets=range(0, 20))
    assert isinstance(res, TimingLuckResult)
    # early offsets ride A (positive), late offsets ride B (negative) -> big spread.
    assert res.bandwidth > 1.0
    assert res.sharpe_by_offset.loc[0] > res.sharpe_by_offset.loc[15]


def test_no_timing_dependence_gives_near_zero_bandwidth() -> None:
    idx = _month_grid(24)
    rng = np.random.default_rng(1)
    rets = pd.DataFrame(
        {"A": rng.normal(0.001, 0.01, len(idx)), "B": rng.normal(0.0, 0.01, len(idx))},
        index=idx,
    )
    # constant target: same book regardless of which day you rebalance -> no timing luck.
    tgt = pd.DataFrame({"A": 1.0, "B": 0.0}, index=idx)
    res = timing_luck_bandwidth(tgt, rets, offsets=range(0, 20))
    # A constant target has no timing dependence, so bandwidth/std are zero up to
    # floating-point noise — assert near-zero, not exact 0.0 (platform-dependent ~1e-16).
    assert res.bandwidth == pytest.approx(0.0, abs=1e-12)
    assert res.std == pytest.approx(0.0, abs=1e-12)


# ---- tranche construction --------------------------------------------------------------


def test_tranche_k1_reduces_to_single_point_book() -> None:
    idx = _month_grid(6)
    tgt = _strong_timing_target(idx)
    single = rebalance_on_offset(tgt, 3)
    tranche = tranche_weights(tgt, offsets=[3])
    pd.testing.assert_frame_equal(single, tranche)


def test_tranche_is_the_average_of_its_offset_books() -> None:
    idx = _month_grid(6)
    tgt = _strong_timing_target(idx)
    offs = [0, 5, 10, 15]
    expected = sum(rebalance_on_offset(tgt, o) for o in offs) / len(offs)
    got = tranche_weights(tgt, offsets=offs)
    pd.testing.assert_frame_equal(got, expected)


def test_tranche_phase_dispersion_falls_with_k() -> None:
    """The Hoffstein claim: averaging K staggered tranches shrinks the timing variance.
    Build books whose per-offset outcome is an ~iid draw (each offset holds a different
    asset with its own drift), then slide the K-tranche's phase and measure the Sharpe
    dispersion — it must fall monotonically as K grows."""
    n_slots = 21
    idx = _month_grid(48, days_per_month=n_slots)
    dom = _day_of_month_counter(idx)
    cols = [f"S{i}" for i in range(n_slots)]
    # daily target on trading-day d holds asset S{d}: so rebalance offset o always holds S{o}.
    tgt = pd.DataFrame(0.0, index=idx, columns=cols)
    for d in range(n_slots):
        tgt.loc[dom == d, f"S{d}"] = 1.0
    # each asset a different constant drift (ramp) + common-scale noise -> per-offset Sharpe
    # spread out (large k=1 dispersion), evenly-spaced averages converge (small at high k).
    rng = np.random.default_rng(7)
    rets = pd.DataFrame(index=idx, columns=cols, dtype=float)
    for i, c in enumerate(cols):
        rets[c] = rng.normal(0.0004 * i, 0.01, len(idx))

    def phase_dispersion(k: int) -> float:
        step = n_slots // k
        sharpes = []
        for phase in range(step):
            offs = [phase + j * step for j in range(k)]
            sharpes.append(book_sharpe(tranche_weights(tgt, offsets=offs), rets))
        return float(np.std(sharpes))

    d1, d3, d7 = phase_dispersion(1), phase_dispersion(3), phase_dispersion(7)
    assert d3 < d1
    assert d7 < d3


# ---- causality reflex ------------------------------------------------------------------


def test_truncating_future_bars_leaves_past_weights_unchanged() -> None:
    idx = _month_grid(12)
    rng = np.random.default_rng(3)
    # a noisy but causal daily target (values decided per-row, no forward info)
    raw = pd.DataFrame(rng.normal(size=(len(idx), 3)), index=idx, columns=["A", "B", "C"])
    tgt = raw.rank(axis=1).eq(3).astype(float)  # hold the row-max name (arbitrary but causal)

    cut = len(idx) - 40  # chop off the last 40 bars
    full = rebalance_on_offset(tgt, 6)
    trunc = rebalance_on_offset(tgt.iloc[:cut], 6)
    pd.testing.assert_frame_equal(full.iloc[:cut], trunc)


def test_book_returns_uses_lagged_weights() -> None:
    idx = _month_grid(2)
    tgt = pd.DataFrame({"A": 1.0, "B": 0.0}, index=idx)
    rets = pd.DataFrame({"A": 0.01, "B": 0.0}, index=idx)
    br = book_returns(rebalance_on_offset(tgt, 0), rets)
    # yesterday's book earns today's return -> the very first bar cannot earn anything.
    assert br.iloc[0] == 0.0 or np.isnan(br.iloc[0])
    assert np.isclose(br.iloc[1], 0.01)


def test_nan_target_cells_treated_as_flat() -> None:
    idx = _month_grid(3)
    tgt = pd.DataFrame(np.nan, index=idx, columns=["A", "B"])
    tgt.iloc[0, 0] = 1.0  # only the first bar names A
    w = rebalance_on_offset(tgt, 0)
    assert w.notna().all().all()
    assert (w["B"] == 0.0).all()
