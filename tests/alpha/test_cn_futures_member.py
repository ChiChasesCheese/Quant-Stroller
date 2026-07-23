"""Contract tests for pod K's CN commodity-futures machinery.

The thing that can silently turn this whole pod into garbage is the **splice**: a "continuous"
futures price built by pasting successive contracts together prints the price *difference between
two different instruments* as a return on every roll day. In contango the deferred contract is
dearer, so the paste jumps up; in backwardation it jumps down. A carry book is long backwardation
and short contango, so those fabricated jumps land systematically on both legs — a spliced
backtest of a carry factor is not "noisy", it is biased. Most of this file therefore pins
:func:`back_adjust` and :func:`dominant_contract`, including a head-to-head against the naive
splice on a curve whose roll gap is known by construction.

The rest pins the other three ways this pod could lie to itself: the member panels' publication
lag (exchanges publish after the close, so a same-bar fill would be a look-ahead), the roll charge
that ``|Δw|`` structurally cannot express, and the tercile construction's refusal to trade a
cross-section too thin to be one.

No network, no fornax — every fixture is built in-process.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.cn_futures_member import (
    LONG_RANK,
    MEMBER_PUBLICATION_LAG,
    SHORT_RANK,
    RollAwareCost,
    back_adjust,
    continuous_series,
    cs_thirds_ls,
    dominant_contract,
    hold_every,
    member_feature_panels,
    reduce_member_rows,
    term_structure_carry,
    tick_size_bps,
    ts_momentum_weights,
)

DATES = pd.date_range("2020-01-01", periods=10, freq="D", tz="UTC")


def _frame(data: dict[str, list[float | None]]) -> pd.DataFrame:
    return pd.DataFrame(data, index=DATES, dtype=float)


# ------------------------------------------------------------------------------ back-adjustment --
def test_back_adjust_never_books_the_roll_gap_as_a_return() -> None:
    """The whole pod rests on this: a roll must cost money, never *print* a return.

    Contract A rises 1%/day and dies after day 5; contract B trades a flat 10% above A (a
    contango curve) and rises 2%/day. The naive splice would print +10% on the roll day. The
    back-adjusted series must print exactly B's own +2%.
    """
    a = [100.0, 101.0, 102.01, 103.03, 104.06, 105.10, None, None, None, None]
    b = [None, None, None, None, 114.47, 115.61, 117.92, 120.28, 122.68, 125.14]
    close = _frame({"A": a, "B": b})
    dom = pd.Series(["A"] * 5 + ["B"] * 5, index=DATES, dtype=object)

    price, ret, roll, n_filled = back_adjust(close, dom)

    # the roll executes at the close of day 5 (index 5), so day 6 is the first B-funded return
    assert bool(roll.iloc[5]) and roll.sum() == 1
    naive_gap = close["B"].iloc[5] / close["A"].iloc[5] - 1.0
    assert naive_gap > 0.08  # the splice really would have printed ~+9%
    assert ret.iloc[5] == pytest.approx(a[5] / a[4] - 1.0, abs=1e-9)  # still inside A
    assert ret.iloc[6] == pytest.approx(b[6] / b[5] - 1.0, abs=1e-9)  # inside B, gap gone
    assert n_filled == 0
    # price is exactly the compounding of those within-contract returns
    rebuilt = 100.0 * (1.0 + ret.fillna(0.0)).cumprod()
    pd.testing.assert_series_equal(price.dropna(), rebuilt.reindex(price.dropna().index))


def test_back_adjusted_return_equals_the_held_contracts_own_return_everywhere() -> None:
    """Element-wise: every booked return belongs to exactly one contract, no exceptions."""
    rng = np.random.default_rng(3)
    idx = pd.date_range("2021-01-01", periods=60, freq="B", tz="UTC")
    close = pd.DataFrame(
        {
            "X01": 100.0 * np.exp(np.cumsum(rng.normal(0, 0.01, 60))),
            "X02": 130.0 * np.exp(np.cumsum(rng.normal(0, 0.01, 60))),
            "X03": 170.0 * np.exp(np.cumsum(rng.normal(0, 0.01, 60))),
        },
        index=idx,
    )
    dom = pd.Series(["X01"] * 20 + ["X02"] * 20 + ["X03"] * 20, index=idx, dtype=object)
    _price, ret, roll, _ = back_adjust(close, dom)

    held = dom.shift(1)
    for i in range(1, len(idx)):
        code = held.iloc[i]
        expected = close[code].iloc[i] / close[code].iloc[i - 1] - 1.0
        assert ret.iloc[i] == pytest.approx(expected, abs=1e-12)
    assert list(roll[roll].index) == [idx[20], idx[40]]


def test_back_adjust_counts_interior_holes_instead_of_silently_filling_them() -> None:
    close = _frame({"A": [100.0, 101.0, None, 103.0, 104.0, 105.0, 106.0, 107.0, 108.0, 109.0]})
    dom = pd.Series(["A"] * 10, index=DATES, dtype=object)
    price, ret, _roll, n_filled = back_adjust(close, dom)
    # Day 2 has no close and day 3 has no usable PREDECESSOR, so both are unbookable and both
    # are counted. Refusing to bridge the hole loses two days of move; inventing a two-day
    # return to "recover" it is exactly the fabrication this module exists to prevent.
    assert n_filled == 2
    assert np.isnan(ret.iloc[2]) and np.isnan(ret.iloc[3])
    # index 0 is never bookable (no predecessor); from index 1 the level carries through flat
    assert price.iloc[1:].notna().all()
    assert price.iloc[2] == pytest.approx(price.iloc[1])  # flat over the hole, no invented move


def test_back_adjust_masks_history_outside_the_varietys_live_span() -> None:
    close = _frame({"A": [None, None, 100.0, 101.0, 102.0, 103.0, None, None, None, None]})
    dom = pd.Series(
        [np.nan, np.nan, "A", "A", "A", "A", np.nan, np.nan, np.nan, np.nan],
        index=DATES,
        dtype=object,
    )
    price, _ret, _roll, _ = back_adjust(close, dom)
    assert price.iloc[:3].isna().all()  # first usable return is day 3
    assert price.iloc[3:6].notna().all()
    assert price.iloc[6:].isna().all()


# --------------------------------------------------------------------------- dominant selection --
def test_dominant_contract_never_rolls_backwards() -> None:
    """A near contract's open interest spiking must never drag the book back down the curve."""
    oi = _frame(
        {
            "N": [10.0, 10.0, 10.0, 900.0, 900.0, 900.0, 900.0, 900.0, 900.0, 900.0],
            "F": [900.0, 900.0, 900.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0, 10.0],
        }
    )
    expiry = pd.Series(
        {"N": pd.Timestamp("2020-03-31"), "F": pd.Timestamp("2020-09-30")}, dtype="datetime64[ns]"
    )
    dom = dominant_contract(oi, expiry)
    assert dom.iloc[0] == "F"
    assert (dom == "F").all()  # never steps back to the earlier-expiring N


def test_dominant_contract_hysteresis_defers_a_marginal_roll() -> None:
    """A 2% open-interest blip must not trigger a roll; a decisive move must.

    (Ping-pong is already structurally impossible — the no-backward-roll rule means the book
    can never come back — so the buffer's job is to stop rolling *early* on noise, which would
    park the book in a thin contract and pay a roll for the privilege.)
    """
    oi = _frame(
        {
            "N": [100.0] * 10,
            "F": [95.0, 102.0, 90.0, 90.0, 90.0, 90.0, 90.0, 130.0, 130.0, 130.0],
        }
    )
    expiry = pd.Series(
        {"N": pd.Timestamp("2020-03-31"), "F": pd.Timestamp("2020-06-30")}, dtype="datetime64[ns]"
    )
    strict = dominant_contract(oi, expiry, switch_buffer=0.0)
    sticky = dominant_contract(oi, expiry, switch_buffer=0.10)
    assert strict.iloc[1] == "F"  # rolls on the 2% blip
    assert list(sticky.iloc[:7]) == ["N"] * 7  # buffer holds through the blip
    assert sticky.iloc[7] == "F"  # 130 vs 100 clears 10% -> roll
    n_switch = lambda s: int((s != s.shift(1)).iloc[1:].sum())  # noqa: E731
    assert n_switch(strict) == n_switch(sticky) == 1


def test_dominant_contract_moves_when_the_incumbent_expires() -> None:
    oi = _frame(
        {
            "N": [500.0, 500.0, 500.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
            "F": [100.0, 100.0, 100.0, 400.0, 400.0, 400.0, 400.0, 400.0, 400.0, 400.0],
        }
    )
    expiry = pd.Series(
        {"N": pd.Timestamp("2020-01-04"), "F": pd.Timestamp("2020-04-30")}, dtype="datetime64[ns]"
    )
    dom = dominant_contract(oi, expiry)
    assert dom.iloc[2] == "N"
    assert dom.iloc[3] == "F"  # forced out even though 400 < 500 * 1.1


# ------------------------------------------------------------------------------ term structure ---
def test_term_structure_carry_is_positive_in_backwardation_and_annualized() -> None:
    """Front 2% above a contract expiring 6 months later -> +4% annualized backwardation."""
    close = _frame({"N": [102.0] * 10, "F": [100.0] * 10})
    oi = _frame({"N": [500.0] * 10, "F": [300.0] * 10})
    expiry = pd.Series(
        {"N": pd.Timestamp("2020-04-01"), "F": pd.Timestamp("2020-10-01")}, dtype="datetime64[ns]"
    )
    dom = pd.Series(["N"] * 10, index=DATES, dtype=object)
    carry = term_structure_carry(close, oi, expiry, dom)
    assert carry.notna().all()
    assert carry.iloc[0] == pytest.approx(0.02 * 12.0 / 6.0, rel=0.02)

    contango = term_structure_carry(_frame({"N": [100.0] * 10, "F": [102.0] * 10}), oi, expiry, dom)
    assert contango.iloc[0] < 0.0


def test_term_structure_carry_ignores_contracts_with_no_open_interest() -> None:
    close = _frame({"N": [100.0] * 10, "M": [90.0] * 10, "F": [102.0] * 10})
    oi = _frame({"N": [500.0] * 10, "M": [0.0] * 10, "F": [300.0] * 10})
    expiry = pd.Series(
        {
            "N": pd.Timestamp("2020-04-01"),
            "M": pd.Timestamp("2020-07-01"),
            "F": pd.Timestamp("2020-10-01"),
        },
        dtype="datetime64[ns]",
    )
    dom = pd.Series(["N"] * 10, index=DATES, dtype=object)
    carry = term_structure_carry(close, oi, expiry, dom)
    # the untraded M would have implied backwardation; only the live F may set the slope
    assert carry.iloc[0] < 0.0


def test_continuous_series_wires_the_pieces_and_reports_its_rolls() -> None:
    idx = pd.date_range("2020-01-01", periods=12, freq="D", tz="UTC")
    close = pd.DataFrame(
        {"A": [100.0 + i for i in range(12)], "B": [110.0 + 2 * i for i in range(12)]}, index=idx
    )
    oi = pd.DataFrame({"A": [900.0] * 6 + [10.0] * 6, "B": [10.0] * 6 + [900.0] * 6}, index=idx)
    expiry = pd.Series(
        {"A": pd.Timestamp("2020-02-01"), "B": pd.Timestamp("2020-05-01")}, dtype="datetime64[ns]"
    )
    cs = continuous_series(close, oi, expiry)
    assert cs.n_rolls == 1
    assert cs.dominant.iloc[0] == "A" and cs.dominant.iloc[-1] == "B"
    assert cs.front.iloc[-1] == pytest.approx(close["B"].iloc[-1])
    # index 0 has no bookable return, so the whole row is masked; carry starts at index 1
    assert np.isnan(cs.carry.iloc[0])
    assert cs.carry.iloc[1] == pytest.approx(
        (close["A"].iloc[1] / close["B"].iloc[1] - 1.0) * 12.0 / 3.0, rel=0.05
    )
    assert cs.carry.iloc[1] < 0.0  # A below B = contango
    # the roll-day return is A's own, not the A->B gap
    roll_day = int(np.argmax(cs.roll.to_numpy()))
    assert cs.ret.iloc[roll_day] == pytest.approx(
        close["A"].iloc[roll_day] / close["A"].iloc[roll_day - 1] - 1.0, abs=1e-12
    )


# ------------------------------------------------------------------------------ member-rank flow -
def _member_rows(days: pd.DatetimeIndex, long_oi: list[float], short_oi: list[float]):
    rows = []
    for i, day in enumerate(days):
        for rank_type, tot in ((LONG_RANK, long_oi[i]), (SHORT_RANK, short_oi[i])):
            for k, share in enumerate((0.5, 0.3, 0.15, 0.05)):
                rows.append(
                    {
                        "day": day,
                        "underlying_code": "cu",
                        "rank_type": rank_type,
                        "rank": k + 1,
                        "indicator": tot * share,
                        "indicator_increase": tot * share * 0.01,
                    }
                )
    return pd.DataFrame(rows)


def test_member_panels_are_published_with_a_one_bar_lag() -> None:
    """Exchanges publish session t's ranks AFTER t closes; a same-bar panel is a look-ahead."""
    days = pd.date_range("2020-01-01", periods=5, freq="D", tz="UTC")
    member = _member_rows(days, [300.0, 400.0, 500.0, 600.0, 700.0], [100.0] * 5)
    panels = member_feature_panels(member)
    tilt = panels["net_tilt"]["CU"]
    assert MEMBER_PUBLICATION_LAG == 1
    assert np.isnan(tilt.iloc[0])
    # day 1 shows day 0's data: (300-100)/400 = 0.5
    assert tilt.iloc[1] == pytest.approx(0.5)
    assert tilt.iloc[2] == pytest.approx((400.0 - 100.0) / 500.0)

    unlagged = member_feature_panels(member, lag=0)["net_tilt"]["CU"]
    assert unlagged.iloc[0] == pytest.approx(0.5)


def test_member_panels_normalise_the_variety_code_and_bound_the_tilt() -> None:
    days = pd.date_range("2020-01-01", periods=4, freq="D", tz="UTC")
    member = _member_rows(days, [1000.0] * 4, [0.0] * 4)
    panels = member_feature_panels(member, lag=0)
    assert list(panels["net_tilt"].columns) == ["CU"]  # 'cu' upper-cased
    assert panels["net_tilt"]["CU"].dropna().tolist() == pytest.approx([1.0] * 4)  # all long
    # every seat in the fixture ranks in the top 5, so the top-5 share is the whole book
    assert panels["concentration"]["CU"].dropna().tolist() == pytest.approx([1.0] * 4)


def test_member_panels_aggregate_every_contract_of_a_variety() -> None:
    """Member ranks are published per CONTRACT; a variety-level stance must pool them."""
    day = pd.Timestamp("2020-01-01", tz="UTC")
    member = pd.DataFrame(
        [
            {
                "day": day,
                "underlying_code": "RB",
                "rank_type": LONG_RANK,
                "rank": 1,
                "indicator": 100.0,
                "indicator_increase": 0.0,
            },
            {
                "day": day,
                "underlying_code": "RB",
                "rank_type": LONG_RANK,
                "rank": 1,
                "indicator": 300.0,
                "indicator_increase": 0.0,
            },
            {
                "day": day,
                "underlying_code": "RB",
                "rank_type": SHORT_RANK,
                "rank": 1,
                "indicator": 200.0,
                "indicator_increase": 0.0,
            },
        ]
    )
    panels = member_feature_panels(member, lag=0)
    assert panels["net_tilt"]["RB"].iloc[0] == pytest.approx((400.0 - 200.0) / 600.0)


def test_member_panels_survive_an_empty_or_wrong_shaped_frame() -> None:
    panels = member_feature_panels(pd.DataFrame())
    assert set(panels) == {"net_tilt", "flow_change", "concentration"}
    assert panels["net_tilt"].empty


def test_reduce_member_rows_is_lossless_for_every_panel() -> None:
    """The 50x memory reduction must not perturb a single number in any panel.

    ~40M raw rows cannot all sit in memory, so the loader pre-sums each year into two buckets per
    (day, variety, side). This test is the whole justification: reduce, rebuild, compare.
    """
    rng = np.random.default_rng(11)
    days = pd.date_range("2020-01-01", periods=12, freq="D", tz="UTC")
    rows = []
    for day in days:
        for variety in ("CU", "RB", "M"):
            for contract in ("01", "05", "09"):  # ranks are published PER CONTRACT
                for rank_type in (LONG_RANK, SHORT_RANK, "成交量排名"):
                    for rank in range(1, 21):
                        rows.append(
                            {
                                "day": day,
                                "underlying_code": variety.lower(),
                                "contract": contract,
                                "rank_type": rank_type,
                                "rank": rank,
                                "indicator": float(rng.integers(100, 10_000)),
                                "indicator_increase": float(rng.integers(-500, 500)),
                            }
                        )
    raw = pd.DataFrame(rows)
    reduced = reduce_member_rows(raw)

    assert len(reduced) < len(raw) / 20  # the point of the exercise
    full = member_feature_panels(raw, lag=0)
    thin = member_feature_panels(reduced, lag=0)
    for key in ("net_tilt", "flow_change", "concentration"):
        pd.testing.assert_frame_equal(full[key], thin[key], check_exact=False, rtol=1e-12)


# ---------------------------------------------------------------------------------- construction -
def test_cs_thirds_ls_is_dollar_neutral_and_gross_one() -> None:
    score = pd.DataFrame(
        np.arange(9, dtype=float).reshape(1, 9), index=DATES[:1], columns=list("abcdefghi")
    )
    w = cs_thirds_ls(score)
    assert w.sum(axis=1).iloc[0] == pytest.approx(0.0, abs=1e-12)
    assert w.abs().sum(axis=1).iloc[0] == pytest.approx(1.0)
    assert w.iloc[0]["i"] > 0 and w.iloc[0]["a"] < 0


def test_cs_thirds_ls_refuses_a_cross_section_too_thin_to_be_one() -> None:
    score = pd.DataFrame([[1.0, 2.0, 3.0]], index=DATES[:1], columns=list("abc"))
    assert (cs_thirds_ls(score, min_names=6).iloc[0] == 0.0).all()
    assert cs_thirds_ls(score, min_names=3).abs().sum(axis=1).iloc[0] == pytest.approx(1.0)


def test_hold_every_is_anchored_at_row_zero_so_folds_share_a_rebalance_calendar() -> None:
    w = pd.DataFrame({"a": np.arange(10, dtype=float)}, index=DATES)
    held = hold_every(w, 3)
    assert list(held["a"]) == [0, 0, 0, 3, 3, 3, 6, 6, 6, 9]
    # a truncated window (what each walk-forward fold sees) keeps the same grid
    pd.testing.assert_frame_equal(hold_every(w.iloc[:7], 3), held.iloc[:7])


def test_ts_momentum_weights_follow_the_sign_of_the_trailing_return() -> None:
    idx = pd.date_range("2020-01-01", periods=8, freq="D", tz="UTC")
    close = pd.DataFrame(
        {
            "up": [100.0, 101, 102, 103, 104, 105, 106, 107],
            "dn": [100.0, 99, 98, 97, 96, 95, 94, 93],
            "up2": [50.0, 51, 52, 53, 54, 55, 56, 57],
            "dn2": [50.0, 49, 48, 47, 46, 45, 44, 43],
            "up3": [20.0, 21, 22, 23, 24, 25, 26, 27],
            "dn3": [20.0, 19, 18, 17, 16, 15, 14, 13],
        },
        index=idx,
    )
    w = ts_momentum_weights(close, lookback=3, min_names=6)
    last = w.iloc[-1]
    assert (last[["up", "up2", "up3"]] > 0).all()
    assert (last[["dn", "dn2", "dn3"]] < 0).all()
    assert last.abs().sum() == pytest.approx(1.0)


# ------------------------------------------------------------------------------------- cost model -
def test_roll_aware_cost_charges_a_roll_the_weight_change_cannot_see() -> None:
    """The book rolls at full size on a day its target weight never moved — |Δw| is blind to it."""
    dw = pd.DataFrame(0.0, index=DATES[:4], columns=["a", "b"])
    roll_share = pd.DataFrame(
        {"a": [0.0, 0.5, 0.0, 0.0], "b": [0.0, 0.0, 0.0, 0.5]}, index=DATES[:4]
    )
    flat = RollAwareCost(1.0).cost(dw, {})
    assert (flat == 0.0).all()
    with_roll = RollAwareCost(1.0, roll_bps=4.0).cost(dw, {"roll_share": roll_share})
    assert with_roll.iloc[0] == pytest.approx(0.0)
    assert with_roll.iloc[1] == pytest.approx(0.5 * 4.0 / 1e4)
    assert with_roll.iloc[3] == pytest.approx(0.5 * 4.0 / 1e4)


def test_roll_aware_cost_applies_a_per_variety_bps_panel() -> None:
    dw = pd.DataFrame({"a": [0.4, 0.0], "b": [0.0, 0.2]}, index=DATES[:2])
    bps = pd.DataFrame({"a": [2.0, 2.0], "b": [10.0, 10.0]}, index=DATES[:2])
    cost = RollAwareCost(bps).cost(dw, {})
    assert cost.iloc[0] == pytest.approx(0.4 * 2.0 / 1e4)
    assert cost.iloc[1] == pytest.approx(0.2 * 10.0 / 1e4)


# ------------------------------------------------------------------------------------- tick size --
def test_tick_size_bps_recovers_the_exchange_price_grid() -> None:
    rng = np.random.default_rng(0)
    tick = 1.0
    level = 4000.0
    px = pd.Series(np.round(level + np.cumsum(rng.normal(0, 3, 500)) / tick) * tick)
    assert tick_size_bps(px) == pytest.approx(tick / level * 1e4, rel=0.3)


def test_tick_size_bps_is_clipped_and_degrades_safely_on_a_short_series() -> None:
    assert tick_size_bps(pd.Series([1.0, 2.0, 3.0])) == 25.0  # too short -> conservative cap
    assert tick_size_bps(pd.Series([100.0] * 200)) == 25.0  # never moves -> conservative cap
