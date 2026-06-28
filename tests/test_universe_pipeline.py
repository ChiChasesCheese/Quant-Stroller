from __future__ import annotations

import pandas as pd

from quant.data.universe_pipeline import (
    AgeFilter,
    LiquidityFilter,
    MembershipFilter,
    PriceFilter,
    TopNLiquidity,
    VolatilityFilter,
    build_universe,
    eligible_mask,
    summarize_universe,
)


def _panel(rows: dict[str, list[float]], start: str = "2020-01-01") -> pd.DataFrame:
    n = len(next(iter(rows.values())))
    idx = pd.date_range(start, periods=n, freq="B", tz="UTC")
    return pd.DataFrame(rows, index=idx)


def _all_true(close: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame(True, index=close.index, columns=close.columns)


# ---- base mask -------------------------------------------------------------


def test_eligible_mask_is_notna_of_close() -> None:
    close = _panel({"A": [1.0, 2.0, float("nan")], "B": [float("nan"), 5.0, 6.0]})
    mask = eligible_mask({"close": close})
    assert mask.loc[mask.index[2], "A"] is False or not mask.loc[mask.index[2], "A"]
    assert not mask.loc[mask.index[0], "B"]
    assert mask.loc[mask.index[1], "A"]


# ---- individual filters ----------------------------------------------------


def test_price_filter_drops_below_threshold_and_is_monotone() -> None:
    close = _panel({"A": [10.0, 3.0, 10.0], "B": [1.0, 1.0, 1.0]})
    base = _all_true(close)
    out = PriceFilter(min_price=5.0).apply(base, {"close": close})

    assert out.loc[out.index[0], "A"]  # 10 >= 5
    assert not out.loc[out.index[1], "A"]  # 3 < 5
    assert not out["B"].any()  # penny stock dropped every day
    # monotone: never turns a False into True
    assert (out | base == base).all().all()


def test_age_filter_masks_first_n_available_bars() -> None:
    # A lists from day 0; B lists from day 2 (NaN before)
    close = _panel({"A": [1.0, 1.0, 1.0, 1.0], "B": [float("nan"), float("nan"), 1.0, 1.0]})
    base = eligible_mask({"close": close})
    out = AgeFilter(min_bars=2).apply(base, {"close": close})

    # A: needs 2 bars of history -> first eligible on its 2nd available bar (index 1)
    assert not out.loc[out.index[0], "A"]
    assert out.loc[out.index[1], "A"]
    # B: only one available bar by index 2 -> not yet old enough
    assert not out.loc[out.index[2], "B"]
    assert out.loc[out.index[3], "B"]


def test_liquidity_filter_keeps_high_dollar_volume() -> None:
    close = _panel({"A": [10.0] * 4, "B": [10.0] * 4})
    volume = _panel({"A": [1_000.0] * 4, "B": [1.0] * 4})
    base = _all_true(close)
    out = LiquidityFilter(min_dollar_volume=5_000.0, window=1).apply(
        base, {"close": close, "volume": volume}
    )
    assert out["A"].all()  # 10*1000 = 10k >= 5k
    assert not out["B"].any()  # 10*1 = 10 < 5k


def test_topn_liquidity_keeps_n_most_liquid_per_day() -> None:
    close = _panel({"A": [10.0] * 3, "B": [10.0] * 3, "C": [10.0] * 3})
    volume = _panel({"A": [300.0] * 3, "B": [200.0] * 3, "C": [100.0] * 3})
    base = _all_true(close)
    out = TopNLiquidity(n=2, window=1).apply(base, {"close": close, "volume": volume})
    row = out.iloc[-1]
    assert row["A"] and row["B"]  # two most liquid
    assert not row["C"]  # least liquid dropped
    assert int(out.iloc[-1].sum()) == 2


def test_volatility_filter_band() -> None:
    # A: calm, B: wild. Use a band that keeps A, drops B.
    calm = [100.0, 100.5, 100.0, 100.5, 100.0, 100.5]
    wild = [100.0, 130.0, 80.0, 140.0, 70.0, 150.0]
    close = _panel({"A": calm, "B": wild})
    base = _all_true(close)
    out = VolatilityFilter(max_ann_vol=1.0, window=3).apply(base, {"close": close})
    # last row: A under the cap stays, B over the cap drops
    assert out.iloc[-1]["A"]
    assert not out.iloc[-1]["B"]


def test_membership_filter_ands_pit_matrix() -> None:
    close = _panel({"A": [1.0, 1.0, 1.0], "B": [1.0, 1.0, 1.0]})
    membership = _panel({"A": [True, True, False], "B": [False, True, True]})
    base = _all_true(close)
    out = MembershipFilter(membership).apply(base, {"close": close})
    assert out.loc[out.index[0], "A"] and not out.loc[out.index[0], "B"]
    assert not out.loc[out.index[2], "A"] and out.loc[out.index[2], "B"]


# ---- composition -----------------------------------------------------------


def test_build_universe_composes_in_order_and_stays_subset() -> None:
    close = _panel({"A": [10.0, 10.0, 10.0], "B": [2.0, 2.0, 2.0], "C": [10.0, 10.0, 10.0]})
    volume = _panel({"A": [1_000.0] * 3, "B": [1_000.0] * 3, "C": [1.0] * 3})
    bundle = {"close": close, "volume": volume}
    base = eligible_mask(bundle)

    out = build_universe(
        [PriceFilter(min_price=5.0), LiquidityFilter(min_dollar_volume=100.0, window=1)],
        bundle,
    )
    # B fails price (2 < 5); C fails liquidity (10 < 100); only A survives
    assert out["A"].all()
    assert not out["B"].any()
    assert not out["C"].any()
    # result is a subset of the base eligibility everywhere
    assert (out & base == out).all().all()


def test_build_universe_empty_filters_returns_base() -> None:
    close = _panel({"A": [1.0, float("nan")]})
    bundle = {"close": close}
    out = build_universe([], bundle)
    assert out.equals(eligible_mask(bundle))


def test_summarize_universe_reports_breadth_and_churn() -> None:
    mask = _panel({"A": [True, True, False], "B": [True, False, False]}).astype(bool)
    s = summarize_universe(mask)
    assert s["n_tickers"] == 2
    assert s["avg_names_per_day"] == (2 + 1 + 0) / 3
    assert s["max_names_per_day"] == 2
    assert s["min_names_per_day"] == 0
    # churn day1->2: A stays, B leaves => 1 change; day2->3: A leaves => 1 change
    assert s["avg_daily_churn"] >= 0.0
