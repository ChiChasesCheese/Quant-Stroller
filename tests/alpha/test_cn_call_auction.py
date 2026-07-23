"""Contract tests for the A-share opening call-auction microstructure primitives.

Everything here is hermetic (hand-built frames, no network, no fornax): the point is to pin the
three things that decide whether this pod's numbers mean anything — (1) the imbalance arithmetic
ignores empty book levels instead of multiplying a 0.0 price into the notional, (2) the limit
screen catches an unbuyable 一字涨停 auction by BOTH the price test and the empty-ask-touch test,
and (3) every transform is strictly causal, so truncating the future never moves an earlier row.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.cn_call_auction import (
    annualized_turnover,
    auction_date,
    auction_features,
    auction_gap,
    auction_tradable,
    breakeven_bps,
    ewma,
    hold_overlap,
    limit_screen,
    tail_weights,
    to_panel,
    unfilled_pressure,
    volume_shock,
)


def _snapshot_row(
    code: str,
    day: str,
    *,
    current: float = 10.0,
    volume: float = 1_000.0,
    ask: list[tuple[float, float]] | None = None,
    bid: list[tuple[float, float]] | None = None,
) -> dict[str, object]:
    """One 09:25 snapshot row; ``ask``/``bid`` are 5 (price, volume) levels, padded with zeros."""
    ask = (ask or [])[:5] + [(0.0, 0.0)] * (5 - len(ask or []))
    bid = (bid or [])[:5] + [(0.0, 0.0)] * (5 - len(bid or []))
    row: dict[str, object] = {
        "code": code,
        "time": pd.Timestamp(f"{day} 09:25:03"),
        "current": current,
        "volume": volume,
        "money": current * volume,
    }
    for i, ((ap, av), (bp, bv)) in enumerate(zip(ask, bid, strict=True), start=1):
        row[f"a{i}_p"] = ap
        row[f"a{i}_v"] = av
        row[f"b{i}_p"] = bp
        row[f"b{i}_v"] = bv
    return row


# ------------------------------------------------------------------------------ date handling ----
def test_auction_date_maps_0925_to_utc_midnight_same_day() -> None:
    naive = pd.Series([pd.Timestamp("2024-03-05 09:25:07"), pd.Timestamp("2024-03-06 09:25:01")])
    out = auction_date(naive)
    assert list(out) == [pd.Timestamp("2024-03-05", tz="UTC"), pd.Timestamp("2024-03-06", tz="UTC")]


def test_auction_date_tz_aware_input_does_not_slip_a_day() -> None:
    """09:25 Shanghai is 01:25 UTC — naive UTC normalization would keep the day, and so must this."""
    aware = pd.Series([pd.Timestamp("2024-03-05 09:25:07", tz="Asia/Shanghai")])
    assert list(auction_date(aware)) == [pd.Timestamp("2024-03-05", tz="UTC")]


# ------------------------------------------------------------------------- imbalance arithmetic --
def test_oib_qty_and_money_on_a_hand_computed_book() -> None:
    snap = pd.DataFrame(
        [
            _snapshot_row(
                "000001.XSHE",
                "2024-03-05",
                current=10.0,
                volume=500.0,
                ask=[(10.1, 100.0), (10.2, 100.0)],
                bid=[(9.9, 300.0)],
            )
        ]
    )
    f = auction_features(snap).iloc[0]
    assert f["ask_qty"] == pytest.approx(200.0)
    assert f["bid_qty"] == pytest.approx(300.0)
    assert f["oib_qty"] == pytest.approx((300.0 - 200.0) / 500.0)
    ask_notional = 10.1 * 100.0 + 10.2 * 100.0
    bid_notional = 9.9 * 300.0
    assert f["ask_notional"] == pytest.approx(ask_notional)
    assert f["oib_money"] == pytest.approx(
        (bid_notional - ask_notional) / (bid_notional + ask_notional)
    )
    assert f["spread_bps"] == pytest.approx((10.1 - 9.9) / 10.0 * 1e4)
    assert f["depth_skew"] == pytest.approx((300.0 - 100.0) / 400.0)
    assert f["fill_ratio"] == pytest.approx(500.0 / (500.0 + 200.0 + 300.0))
    assert unfilled_pressure(auction_features(snap)).iloc[0] == pytest.approx(1.0 - f["fill_ratio"])


def test_zero_priced_levels_are_absent_not_free_size() -> None:
    """A 0.0-priced level is an EMPTY level: it must add neither quantity nor notional.

    Counting it would silently inflate the ask side with free size and flip the imbalance sign.
    """
    padded = _snapshot_row(
        "000001.XSHE", "2024-03-05", ask=[(10.1, 100.0), (0.0, 999_999.0)], bid=[(9.9, 100.0)]
    )
    clean = _snapshot_row("000001.XSHE", "2024-03-05", ask=[(10.1, 100.0)], bid=[(9.9, 100.0)])
    a = auction_features(pd.DataFrame([padded])).iloc[0]
    b = auction_features(pd.DataFrame([clean])).iloc[0]
    assert a["ask_qty"] == pytest.approx(b["ask_qty"]) == pytest.approx(100.0)
    assert a["oib_money"] == pytest.approx(b["oib_money"])


def test_empty_book_side_gives_extreme_imbalance_and_zero_qty() -> None:
    snap = pd.DataFrame([_snapshot_row("000001.XSHE", "2024-03-05", ask=[], bid=[(9.9, 100.0)])])
    f = auction_features(snap).iloc[0]
    assert f["ask_qty"] == 0.0
    assert f["ask_touch_qty"] == 0.0
    assert f["oib_qty"] == pytest.approx(1.0)
    assert f["oib_money"] == pytest.approx(1.0)


def test_depth_limits_the_levels_aggregated() -> None:
    snap = pd.DataFrame(
        [
            _snapshot_row(
                "000001.XSHE",
                "2024-03-05",
                ask=[(10.1, 10.0), (10.2, 90.0)],
                bid=[(9.9, 10.0), (9.8, 90.0)],
            )
        ]
    )
    assert auction_features(snap, depth=1).iloc[0]["ask_qty"] == pytest.approx(10.0)
    assert auction_features(snap, depth=5).iloc[0]["ask_qty"] == pytest.approx(100.0)


def test_auction_features_rejects_bad_input() -> None:
    snap = pd.DataFrame([_snapshot_row("000001.XSHE", "2024-03-05")])
    with pytest.raises(ValueError, match="depth"):
        auction_features(snap, depth=9)
    with pytest.raises(KeyError, match="missing columns"):
        auction_features(snap.drop(columns=["a3_v"]))


# ---------------------------------------------------------------------------------- panel shape --
def test_to_panel_pivots_and_keeps_last_duplicate() -> None:
    long = pd.DataFrame(
        {
            "date": pd.to_datetime(["2024-03-05", "2024-03-05", "2024-03-06"], utc=True),
            "code": ["A", "A", "B"],
            "oib_money": [0.1, 0.9, -0.3],
        }
    )
    panel = to_panel(long, "oib_money")
    assert panel.loc[pd.Timestamp("2024-03-05", tz="UTC"), "A"] == pytest.approx(0.9)
    assert panel.loc[pd.Timestamp("2024-03-06", tz="UTC"), "B"] == pytest.approx(-0.3)
    with pytest.raises(KeyError):
        to_panel(long, "nope")


# --------------------------------------------------------------------------------- derived math --
def test_volume_shock_baseline_excludes_today() -> None:
    """Today's spike must not inflate its own denominator, or the shock measures itself."""
    idx = pd.date_range("2024-01-01", periods=8, freq="B", tz="UTC")
    vol = pd.DataFrame({"A": [100.0] * 7 + [1_000.0]}, index=idx)
    shock = volume_shock(vol, window=5, min_periods=3)
    assert shock.iloc[-1]["A"] == pytest.approx(10.0)
    assert shock.iloc[-2]["A"] == pytest.approx(1.0)
    assert np.isnan(shock.iloc[0]["A"])  # no trailing history yet


def test_auction_gap_is_price_over_prior_close() -> None:
    idx = pd.date_range("2024-01-01", periods=3, freq="B", tz="UTC")
    price = pd.DataFrame({"A": [10.0, 11.0, 9.0]}, index=idx)
    close = pd.DataFrame({"A": [10.0, 10.0, 10.0]}, index=idx)
    gap = auction_gap(price, close.shift(1))
    assert np.isnan(gap.iloc[0]["A"])
    assert gap.iloc[1]["A"] == pytest.approx(0.10)
    assert gap.iloc[2]["A"] == pytest.approx(-0.10)


# ---------------------------------------------------------------------------------- limit screen -
def _screen_panels() -> dict[str, pd.DataFrame]:
    idx = pd.date_range("2024-01-01", periods=1, freq="B", tz="UTC")
    cols = ["normal", "limit_up_price", "limit_up_no_ask", "limit_down", "no_auction"]

    def p(vals: list[float]) -> pd.DataFrame:
        return pd.DataFrame([vals], index=idx, columns=cols)

    return {
        "auction_price": p([10.0, 11.0, 10.99, 9.0, 0.0]),
        "high_limit": p([11.0, 11.0, 11.0, 11.0, 11.0]),
        "low_limit": p([9.0, 9.0, 9.0, 9.0, 9.0]),
        "ask_touch_qty": p([100.0, 100.0, 0.0, 100.0, 0.0]),
        "ask_qty": p([500.0, 500.0, 0.0, 500.0, 0.0]),
    }


def test_limit_screen_flags_each_reason_independently() -> None:
    r = limit_screen(**_screen_panels())
    assert not r["limit_up"].iloc[0]["normal"]
    assert r["limit_up"].iloc[0]["limit_up_price"], "price at high_limit must be excluded"
    assert r["limit_up"].iloc[0]["limit_up_no_ask"], "empty ask touch is a limit-up tell too"
    assert r["limit_down"].iloc[0]["limit_down"]
    assert r["no_auction"].iloc[0]["no_auction"]
    assert not r["no_auction"].iloc[0]["normal"]


def test_auction_tradable_keeps_only_the_buyable_name() -> None:
    mask = auction_tradable(**_screen_panels())
    assert mask.iloc[0]["normal"] == 1.0
    assert mask.iloc[0].drop("normal").isna().all()


def test_limit_up_names_cannot_be_selected_even_with_maximal_imbalance() -> None:
    """The pod's headline trap: a 一字涨停 auction has OIB = +1 and must never enter the book."""
    panels = _screen_panels()
    score = pd.DataFrame(
        [[0.2, 1.0, 1.0, -1.0, 1.0]],
        index=panels["auction_price"].index,
        columns=list(panels["auction_price"].columns),
    )
    masked = score * auction_tradable(**panels)
    w = tail_weights(masked, frac=0.5)
    assert w.iloc[0]["normal"] == pytest.approx(1.0)
    assert w.iloc[0].drop("normal").eq(0.0).all()


# ------------------------------------------------------------------------------ weights / holding -
def test_tail_weights_long_only_picks_the_top_and_sums_to_one() -> None:
    idx = pd.date_range("2024-01-01", periods=1, freq="B", tz="UTC")
    score = pd.DataFrame([[0.9, 0.8, 0.1, -0.5, np.nan]], index=idx, columns=list("ABCDE"))
    w = tail_weights(score, frac=0.5)  # 4 live names -> k = 2
    assert w.iloc[0]["A"] == pytest.approx(0.5)
    assert w.iloc[0]["B"] == pytest.approx(0.5)
    assert w.iloc[0][["C", "D", "E"]].eq(0.0).all()
    assert w.iloc[0].sum() == pytest.approx(1.0)


def test_tail_weights_dollar_neutral_is_net_zero_gross_one() -> None:
    idx = pd.date_range("2024-01-01", periods=1, freq="B", tz="UTC")
    score = pd.DataFrame([[0.9, 0.8, 0.1, -0.5]], index=idx, columns=list("ABCD"))
    w = tail_weights(score, frac=0.5, mode="dollar_neutral")
    assert w.iloc[0].sum() == pytest.approx(0.0)
    assert w.iloc[0].abs().sum() == pytest.approx(1.0)
    assert w.iloc[0]["A"] > 0 and w.iloc[0]["D"] < 0


def test_tail_weights_validates_arguments() -> None:
    score = pd.DataFrame([[1.0]], columns=["A"])
    with pytest.raises(ValueError, match="mode"):
        tail_weights(score, frac=0.5, mode="net_short")
    with pytest.raises(ValueError, match="frac"):
        tail_weights(score, frac=0.0)


def test_hold_overlap_averages_the_last_h_books_and_cuts_turnover() -> None:
    idx = pd.date_range("2024-01-01", periods=6, freq="B", tz="UTC")
    # a book that flips completely every bar: raw one-way turnover is 2.0 per bar.
    raw = pd.DataFrame(
        [[1.0, 0.0], [0.0, 1.0], [1.0, 0.0], [0.0, 1.0], [1.0, 0.0], [0.0, 1.0]],
        index=idx,
        columns=["A", "B"],
    )
    held = hold_overlap(raw, 2)
    assert held.iloc[-1].sum() == pytest.approx(1.0)  # gross exposure preserved
    raw_to = annualized_turnover(raw, periods_per_year=250)
    held_to = annualized_turnover(held, periods_per_year=250)
    assert held_to < raw_to / 1.5
    assert hold_overlap(raw, 1) is raw


def test_breakeven_bps_is_the_fee_that_erases_the_mean_bar() -> None:
    idx = pd.date_range("2024-01-01", periods=4, freq="B", tz="UTC")
    w = pd.DataFrame([[0.0], [1.0], [0.0], [1.0]], index=idx, columns=["A"])
    gross = pd.Series([0.0, 0.001, 0.001, 0.001], index=idx)
    # mean |dw| over the series = 3/4 (first diff is NaN -> 0), mean gross = 0.00075
    assert breakeven_bps(gross, w) == pytest.approx(0.00075 / 0.75 * 1e4)
    assert np.isnan(breakeven_bps(gross, w * 0.0))


# ---------------------------------------------------------------------------------- causality -----
def _pipeline(bundle: dict[str, pd.DataFrame], *, span: int, hold: int) -> pd.DataFrame:
    """The eval's signal shape, built only from module primitives."""
    px = bundle["close"]
    score = ewma(bundle["oib"], span).where(px.notna()) * bundle["tradable"]
    return hold_overlap(tail_weights(score, frac=0.4), hold)


@pytest.mark.parametrize(("span", "hold"), [(1, 1), (1, 5), (20, 1), (20, 5)])
def test_pipeline_is_truncation_invariant(span: int, hold: int) -> None:
    """Delete the future, recompute: every shared row must be byte-identical (no look-ahead)."""
    rng = np.random.default_rng(3)
    idx = pd.date_range("2024-01-01", periods=120, freq="B", tz="UTC")
    cols = list("ABCDE")
    bundle = {
        "close": pd.DataFrame(rng.lognormal(2.0, 0.1, (120, 5)), index=idx, columns=cols),
        "oib": pd.DataFrame(rng.normal(0, 0.5, (120, 5)), index=idx, columns=cols),
        "tradable": pd.DataFrame(
            np.where(rng.random((120, 5)) < 0.9, 1.0, np.nan), index=idx, columns=cols
        ),
    }
    full = _pipeline(bundle, span=span, hold=hold)
    for cut in (20, 25):
        trunc = _pipeline({k: v.iloc[:-cut] for k, v in bundle.items()}, span=span, hold=hold)
        pd.testing.assert_frame_equal(full.loc[trunc.index], trunc)


def test_ewma_span_one_is_the_identity_object() -> None:
    panel = pd.DataFrame({"A": [1.0, 2.0, 3.0]})
    assert ewma(panel, 1) is panel
    assert ewma(panel, 0) is panel
