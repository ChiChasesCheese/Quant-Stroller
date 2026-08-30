"""Market-structure layer: desired weights -> achievable weights given a market's rules."""

from __future__ import annotations

import pandas as pd
import pytest

from quant.core.market_structure import (
    ConstructFn,
    InstrumentKind,
    MarketStructure,
    TradeMode,
    compose_constructs,
    enforce_contract_life,
    enforce_t_plus_1_intraday,
    short_gross_fraction,
    weights_mode,
)


def _close(vals: list[float]) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=len(vals), freq="D", tz="UTC")
    return pd.DataFrame({"A": vals}, index=idx)


def _w(vals: list[float], index: pd.Index) -> pd.DataFrame:
    return pd.DataFrame({"A": vals}, index=index)


def test_no_short_clips_negative_weights() -> None:
    ms = MarketStructure(allow_short=False)
    close = _close([100, 101, 102])
    out = ms.enforce(_w([-0.5, 0.3, -1.0], close.index), close)
    assert out["A"].tolist() == [0.0, 0.3, 0.0]


def test_short_allowed_passes_negatives_through() -> None:
    ms = MarketStructure(allow_short=True)
    close = _close([100, 101, 102])
    out = ms.enforce(_w([-0.5, 0.3, -1.0], close.index), close)
    assert out["A"].tolist() == [-0.5, 0.3, -1.0]


def test_price_limit_carries_weight_on_limit_up_day() -> None:
    # day2 closes +12% (limit-up >10%): untradeable, so carry the prior tradeable weight.
    ms = MarketStructure(price_limit_pct=0.10)
    close = _close([100, 112, 113])  # +12% then +0.9%
    out = ms.enforce(_w([0.0, 1.0, 1.0], close.index), close)
    assert out["A"].iloc[1] == 0.0  # wanted to buy on the limit-up day -> blocked, carry 0.0
    assert out["A"].iloc[2] == 1.0  # next day is normal -> trade goes through


def test_no_price_limit_when_none() -> None:
    ms = MarketStructure(price_limit_pct=None)
    close = _close([100, 130, 113])  # huge move but no limit configured
    out = ms.enforce(_w([0.0, 1.0, 0.0], close.index), close)
    assert out["A"].tolist() == [0.0, 1.0, 0.0]


def test_from_market_cn_reads_ashare_rules() -> None:
    ms = MarketStructure.from_market("cn.stock")
    assert ms.allow_short is False
    assert ms.price_limit_pct == 0.10
    assert ms.same_day_resell is False


def test_from_market_us_is_a_noop() -> None:
    ms = MarketStructure.from_market("us.stock")
    assert ms.allow_short is True
    assert ms.price_limit_pct is None


def test_as_construct_applies_rules() -> None:
    ms = MarketStructure(allow_short=False)
    construct = ms.as_construct()
    close = _close([100, 101])
    out = construct(_w([-0.5, 0.3], close.index), {"close": close})
    assert out["A"].tolist() == [0.0, 0.3]


def test_as_construct_leaves_declared_hedge_columns_alone() -> None:
    # a futures short hedging an A-share basket trades where the no-short rule does not reach
    ms = MarketStructure(allow_short=False)
    idx = pd.date_range("2024-01-01", periods=2, freq="D", tz="UTC")
    close = pd.DataFrame({"A": [100.0, 101.0], "IF": [4000.0, 4010.0]}, index=idx)
    w = pd.DataFrame({"A": [-0.5, 0.3], "IF": [-1.0, -1.0]}, index=idx)

    out = ms.as_construct(hedge_cols=["IF"])(w, {"close": close})

    assert out["A"].tolist() == [0.0, 0.3]  # single-name short clipped
    assert out["IF"].tolist() == [-1.0, -1.0]  # declared hedge survives
    assert list(out.columns) == ["A", "IF"]  # and column order is preserved


def test_as_construct_treats_a_column_missing_from_close_the_same_on_both_paths() -> None:
    """A weights column absent from ``close`` must not behave differently just because the
    caller happened to declare a hedge.

    The whole-panel path reindexes inside :meth:`enforce` and carries such a column through
    (no price-limit test is possible for it, so only no-short applies); the hedge path used to
    index ``close[free]`` and raise ``KeyError`` instead. Two behaviors behind one seam is a
    bug that gets debugged twice."""
    ms = MarketStructure(allow_short=False, price_limit_pct=0.10)
    idx = pd.date_range("2024-01-01", periods=4, freq="D", tz="UTC")
    close = pd.DataFrame({"A": [100.0, 101.0, 102.0, 103.0]}, index=idx)  # no GHOST, no IF
    w = pd.DataFrame(
        {
            "A": [-0.5, 0.3, 0.3, 0.3],
            "GHOST": [0.7, 0.7, -0.2, 0.7],
            "IF": [-1.0, -1.0, -1.0, -1.0],
        },
        index=idx,
    )

    whole = ms.as_construct()(w, {"close": close})
    hedged = ms.as_construct(hedge_cols=["IF"])(w, {"close": close})

    # the ghost column survives on BOTH paths, clipped only by the no-short rule
    assert whole["GHOST"].tolist() == [0.7, 0.7, 0.0, 0.7]
    pd.testing.assert_series_equal(hedged["GHOST"], whole["GHOST"])
    pd.testing.assert_series_equal(hedged["A"], whole["A"])
    assert hedged["IF"].tolist() == [-1.0] * 4  # and the declared hedge is still exempt


def test_compose_constructs_applies_left_to_right() -> None:
    # order matters: halve-then-floor is not floor-then-halve, so the operator must pin it
    close = _close([100, 101])
    halve: ConstructFn = lambda w, _b: w * 0.5  # noqa: E731
    floor_at_one: ConstructFn = lambda w, _b: w.clip(lower=1.0)  # noqa: E731

    w = _w([4.0, 4.0], close.index)
    assert compose_constructs(halve, floor_at_one)(w, {"close": close})["A"].tolist() == [2.0, 2.0]
    assert compose_constructs(floor_at_one, halve)(w, {"close": close})["A"].tolist() == [2.0, 2.0]

    w = _w([0.4, 0.4], close.index)
    assert compose_constructs(halve, floor_at_one)(w, {"close": close})["A"].tolist() == [1.0, 1.0]
    assert compose_constructs(floor_at_one, halve)(w, {"close": close})["A"].tolist() == [0.5, 0.5]


def test_compose_constructs_skips_none_so_an_optional_hook_needs_no_branch() -> None:
    close = _close([100, 101])
    halve: ConstructFn = lambda w, _b: w * 0.5  # noqa: E731

    out = compose_constructs(None, halve, None)(_w([1.0, 1.0], close.index), {"close": close})

    assert out["A"].tolist() == [0.5, 0.5]


def test_compose_constructs_with_nothing_is_the_identity() -> None:
    """ "nothing to compose" must be a usable answer, not a case the caller has to guard."""
    close = _close([100, 101])
    w = _w([-0.5, 0.3], close.index)

    pd.testing.assert_frame_equal(compose_constructs()(w, {"close": close}), w)
    pd.testing.assert_frame_equal(compose_constructs(None)(w, {"close": close}), w)


def test_compose_constructs_puts_market_enforcement_last() -> None:
    """The composition the harness relies on: a caller's layer can no longer take the market's
    turn — whatever it does, the venue's rules are applied to its output (qs-e1nu.2)."""
    close = _close([100, 101])
    flip_short: ConstructFn = lambda w, _b: -w.abs()  # noqa: E731
    cn = MarketStructure(allow_short=False)

    out = compose_constructs(flip_short, cn.as_construct())(
        _w([0.5, 0.5], close.index), {"close": close}
    )

    assert out["A"].tolist() == [0.0, 0.0]  # the short a no-short market cannot hold is gone


def test_t_plus_1_intraday_blocks_same_day_resell() -> None:
    idx = pd.to_datetime(
        ["2024-01-01 09:30", "2024-01-01 10:00", "2024-01-02 09:30", "2024-01-02 10:00"], utc=True
    )
    w = _w([1.0, 0.0, 0.0, 0.0], idx)  # buy then try to sell same day; next day sell
    out = enforce_t_plus_1_intraday(w, idx)
    # same-day resell blocked (day1 bar2 holds 1.0); next-day sell allowed (day2 -> 0.0)
    assert out["A"].tolist() == [1.0, 1.0, 0.0, 0.0]


def test_t_plus_1_intraday_noop_on_daily() -> None:
    close = _close([100, 101, 102])
    w = _w([1.0, 0.0, 1.0], close.index)  # daily: each bar its own day -> no constraint
    out = enforce_t_plus_1_intraday(w, close.index)
    assert out["A"].tolist() == [1.0, 0.0, 1.0]


def _wide(rows: list[list[float]]) -> pd.DataFrame:
    idx = pd.date_range("2024-01-01", periods=len(rows), freq="D", tz="UTC")
    return pd.DataFrame(rows, index=idx, columns=["A", "B"])


def test_weights_mode_classifies_direction() -> None:
    assert weights_mode(_wide([[1.0, 0.0], [0.0, 1.0]])) is TradeMode.LONG_ONLY
    assert weights_mode(_wide([[1.0, -1.0], [-1.0, 1.0]])) is TradeMode.LONG_SHORT
    assert weights_mode(_wide([[-1.0, 0.0], [0.0, -1.0]])) is TradeMode.SHORT_ONLY
    assert weights_mode(_wide([[0.0, 0.0]])) is TradeMode.LONG_ONLY  # flat = no shorts


def test_market_supports_modes() -> None:
    cn, us = MarketStructure(allow_short=False), MarketStructure(allow_short=True)
    assert cn.max_mode is TradeMode.LONG_ONLY
    assert us.max_mode is TradeMode.LONG_SHORT
    assert cn.supports(TradeMode.LONG_ONLY)
    assert not cn.supports(TradeMode.LONG_SHORT)
    assert not cn.supports(TradeMode.SHORT_ONLY)
    assert us.supports(TradeMode.LONG_SHORT)


def test_short_gross_fraction() -> None:
    assert short_gross_fraction(_wide([[1.0, -1.0]])) == 0.5  # gross 2, short 1
    assert short_gross_fraction(_wide([[1.0, 1.0]])) == 0.0  # all long
    assert short_gross_fraction(_wide([[0.0, 0.0]])) == 0.0  # flat (no div-by-zero)


# --- option markets (qs-cob0) ------------------------------------------------------------


def test_crypto_option_market_config_loads() -> None:
    from quant.config import market_config

    cfg = market_config("crypto.option")
    assert cfg["market"] == "crypto.option"
    assert cfg["calendar"] == "24x7"  # 365-day annualization, like the rest of crypto


def test_from_market_crypto_option_reads_contract_structure() -> None:
    ms = MarketStructure.from_market("crypto.option")
    assert ms.instrument_kind is InstrumentKind.OPTION
    assert ms.is_option
    assert ms.contract_size == 1.0  # Deribit: 1 contract = 1 BTC/ETH of the underlying
    assert ms.short_margin_pct == 0.15
    assert ms.price_limit_pct is None


def test_option_short_needs_no_borrow_unlike_equity() -> None:
    """The structural point of an option market: a short is *written*, not borrowed."""
    option = MarketStructure.from_market("crypto.option")
    cn = MarketStructure.from_market("cn.stock")
    us = MarketStructure.from_market("us.stock")

    assert option.allow_short is True and cn.allow_short is False
    assert option.short_requires_borrow is False  # writing a contract needs no locate
    assert us.short_requires_borrow is True  # shortable, but only against a borrow
    assert cn.short_requires_borrow is False  # can't short at all -> no borrow question
    assert option.max_mode is TradeMode.LONG_SHORT
    assert option.supports(TradeMode.SHORT_ONLY)


def test_option_enforce_passes_short_premium_weights_through() -> None:
    ms = MarketStructure.from_market("crypto.option")
    close = _close([100, 101, 102])
    out = ms.enforce(_w([-1.0, -1.0, -0.5], close.index), close)
    assert out["A"].tolist() == [-1.0, -1.0, -0.5]  # a sold-premium book survives intact


def test_short_option_book_passes_trade_mode_gate() -> None:
    """A short-only option book must NOT be rejected the way a short A-share book is."""
    from quant.experiment.gates import Severity, trade_mode_gate

    weights = _wide([[-0.5, -0.5], [-0.5, -0.5]])  # short both wings of a strangle
    option = trade_mode_gate(weights, MarketStructure.from_market("crypto.option"))
    assert option.severity is Severity.OK
    assert option.detail["used"] == TradeMode.SHORT_ONLY.value

    cn = trade_mode_gate(weights, MarketStructure.from_market("cn.stock"))
    assert cn.severity is Severity.FAIL  # same weights, un-shortable market


def test_short_margin_scales_with_short_gross() -> None:
    ms = MarketStructure.from_market("crypto.option")
    margin = ms.short_margin(_wide([[-0.5, -0.5], [1.0, -1.0], [1.0, 1.0]]))
    assert margin.tolist() == [0.15, 0.15, 0.0]  # long legs lock no initial margin


def test_short_margin_raises_when_market_declares_no_schedule() -> None:
    """Silent 0.0 would read as 'margin is free' — markets must declare the number."""
    with pytest.raises(ValueError, match="short_margin_pct"):
        MarketStructure.from_market("crypto.spot").short_margin(_wide([[-1.0, 0.0]]))


def test_linear_markets_keep_default_contract_structure() -> None:
    for market in ("us.stock", "cn.stock", "crypto.spot", "fx.spot"):
        ms = MarketStructure.from_market(market)
        assert ms.instrument_kind is InstrumentKind.LINEAR, market
        assert ms.contract_size == 1.0, market
        assert ms.short_margin_pct is None, market
        assert ms.is_option is False, market


def test_contract_life_zeroes_weights_after_expiry_and_before_listing() -> None:
    idx = pd.date_range("2024-01-01", periods=4, freq="D", tz="UTC")
    w = pd.DataFrame(
        {"BTC-3JAN24-100000-C": [1.0, 1.0, 1.0, 1.0], "BTC-4JAN24-90000-P": [1.0] * 4},
        index=idx,
    )
    out = enforce_contract_life(
        w,
        expiry={"BTC-3JAN24-100000-C": pd.Timestamp("2024-01-03")},
        listed={"BTC-4JAN24-90000-P": pd.Timestamp("2024-01-02")},
    )
    # expiry date itself is tradeable (settles 08:00 UTC that day); the day after is not
    assert out["BTC-3JAN24-100000-C"].tolist() == [1.0, 1.0, 1.0, 0.0]
    # a strike that had not listed yet can't be held -- that would be a PIT leak
    assert out["BTC-4JAN24-90000-P"].tolist() == [0.0, 1.0, 1.0, 1.0]


def test_contract_life_leaves_unknown_columns_untouched() -> None:
    close = _close([100, 101])
    w = _w([1.0, 1.0], close.index)
    assert enforce_contract_life(w, expiry={})["A"].tolist() == [1.0, 1.0]
