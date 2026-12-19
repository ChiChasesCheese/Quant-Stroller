"""Spec for lot-aware allocation (BACKLOG deployment line: lot-size-aware weights).

A-shares trade in 100-share lots. With a small book (propshop < $0.5M), a per-name budget of
~10k CNY buys ZERO lots of any stock above ~100 CNY — the naive emitter silently held cash for
~20% of the names. ``lot_allocate`` makes the granularity explicit: drop names whose budget
can't afford one lot, redistribute their capital to the survivors, floor to whole lots, then
greedily top up with the leftover cash.

A property worth knowing: dropping a name only ever RAISES the survivors' budgets, so a name
that was affordable stays affordable — the skip-and-redistribute loop converges in one round.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.portfolio.sizing import lot_allocate


def test_all_affordable_floors_to_whole_lots() -> None:
    w = pd.Series({"A": 0.5, "B": 0.5})
    px = pd.Series({"A": 10.0, "B": 20.0})
    res = lot_allocate(w, px, capital=100_000.0, lot_size=100)
    # budgets 50k each: A -> floor(50k/1000)=50 lots, B -> floor(50k/2000)=25 lots.
    assert res.lots["A"] >= 50 and res.lots["B"] >= 25  # >= because greedy top-up may add
    assert res.cash_left >= 0
    spent = float((res.lots * px * 100).sum())
    assert spent + res.cash_left == pytest.approx(100_000.0)


def test_expensive_name_is_dropped_and_capital_redistributed() -> None:
    # per-name budget 10k; EXP costs 150*100=15k per lot -> unaffordable -> dropped.
    w = pd.Series({"EXP": 1 / 3, "A": 1 / 3, "B": 1 / 3})
    px = pd.Series({"EXP": 150.0, "A": 10.0, "B": 20.0})
    res = lot_allocate(w, px, capital=30_000.0, lot_size=100)
    assert res.lots.get("EXP", 0) == 0
    assert "EXP" in res.dropped
    # the freed 10k flows to A and B: each now budgets ~15k, not 10k.
    assert res.lots["A"] >= 14  # floor(15k/1k)
    assert res.lots["B"] >= 7  # floor(15k/2k)


def test_every_kept_name_gets_at_least_one_lot() -> None:
    rng = np.random.default_rng(0)
    names = [f"S{i}" for i in range(50)]
    w = pd.Series(1.0 / 50, index=names)
    px = pd.Series(rng.uniform(2, 300, 50), index=names)  # some names cost >20k per lot
    res = lot_allocate(w, px, capital=500_000.0, lot_size=100)  # 10k per name budget
    kept = res.lots[res.lots > 0]
    assert len(kept) > 0
    assert (kept >= 1).all()
    # budget invariant: never spend more than capital.
    assert float((res.lots * px * 100).sum()) <= 500_000.0 + 1e-6


def test_greedy_topup_shrinks_cash_below_cheapest_lot() -> None:
    w = pd.Series({"A": 0.5, "B": 0.5})
    px = pd.Series({"A": 7.0, "B": 13.0})
    res = lot_allocate(w, px, capital=100_000.0, lot_size=100)
    cheapest = float((px[res.lots > 0] * 100).min())
    assert res.cash_left < cheapest  # leftover can't buy even the cheapest kept lot


def test_nan_or_zero_price_names_are_dropped() -> None:
    w = pd.Series({"A": 0.5, "B": 0.25, "C": 0.25})
    px = pd.Series({"A": 10.0, "B": float("nan"), "C": 0.0})
    res = lot_allocate(w, px, capital=10_000.0, lot_size=100)
    assert set(res.dropped) == {"B", "C"}
    assert res.lots["A"] >= 1


def test_nothing_affordable_returns_all_cash() -> None:
    w = pd.Series({"A": 1.0})
    px = pd.Series({"A": 500.0})  # one lot = 50k > capital
    res = lot_allocate(w, px, capital=10_000.0, lot_size=100)
    assert (res.lots == 0).all()
    assert res.cash_left == pytest.approx(10_000.0)


# ------------------------------------------ min_fee floor (per-order minimum, microcap penalty)


def test_min_fee_default_zero_is_backward_compatible() -> None:
    # no min_fee -> fee_floor_bps all zero, lots/cash untouched (byte-for-byte unchanged).
    w = pd.Series({"A": 0.5, "B": 0.5})
    px = pd.Series({"A": 10.0, "B": 20.0})
    res = lot_allocate(w, px, capital=100_000.0, lot_size=100)
    assert (res.fee_floor_bps == 0.0).all()
    assert list(res.fee_floor_bps.index) == list(w.index)


def test_fee_floor_bps_reports_microcap_penalty() -> None:
    # A 5-CNY floor on a ~1,000-CNY single lot is ~50 bps — the microcap rebalance penalty.
    w = pd.Series({"CHEAP": 1.0})
    px = pd.Series({"CHEAP": 10.0})  # one 100-share lot = 1,000 CNY notional
    res = lot_allocate(w, px, capital=1_000.0, lot_size=100, min_fee=5.0)
    assert res.lots["CHEAP"] == 1
    # deployed notional = 1 lot * 10 * 100 = 1,000 -> 5/1000*1e4 = 50 bps.
    assert res.fee_floor_bps["CHEAP"] == pytest.approx(50.0)


def test_fee_floor_bps_small_on_large_position() -> None:
    # a large deployed notional makes the 5-CNY floor negligible (< 1 bp).
    w = pd.Series({"BIG": 1.0})
    px = pd.Series({"BIG": 10.0})
    res = lot_allocate(w, px, capital=1_000_000.0, lot_size=100, min_fee=5.0)
    deployed = float(res.lots["BIG"] * 10.0 * 100)
    assert res.fee_floor_bps["BIG"] == pytest.approx(5.0 / deployed * 1e4)
    assert res.fee_floor_bps["BIG"] < 1.0


def test_fee_floor_bps_zero_for_dropped_and_zero_lot_names() -> None:
    # dropped / zero-lot names have no deployed notional -> reported floor bps is 0, not inf.
    w = pd.Series({"A": 0.5, "EXP": 0.5})
    px = pd.Series({"A": 10.0, "EXP": 150.0})  # EXP one lot = 15k > its budget -> dropped
    res = lot_allocate(w, px, capital=20_000.0, lot_size=100, min_fee=5.0)
    assert res.fee_floor_bps["EXP"] == 0.0
    assert res.fee_floor_bps["A"] > 0.0
