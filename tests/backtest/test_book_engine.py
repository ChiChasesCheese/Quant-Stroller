"""BookNautilusEngine — whole-book (multi-instrument) execution gate, pure layer first.

The pure helpers (rebalance schedule, board-lot sizing, fills -> book equity) are
TDD'd without the [nautilus] extra; the event-driven engine tests are guarded by
importorskip further down (mirroring tests/backtest/test_nautilus_engine.py's guard).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.backtest.book_engine import (
    fill_commission,
    rebalance_dates,
    reconstruct_book_equity,
    target_shares,
)


def _idx(n: int, start: str = "2022-01-03") -> pd.DatetimeIndex:
    return pd.date_range(start, periods=n, freq="B")


class TestRebalanceDates:
    def test_first_nonzero_row_and_changes_are_rebalances(self) -> None:
        # monthly-style panel: all-zero warmup, then a target that changes once.
        idx = _idx(6)
        w = pd.DataFrame(
            {
                "AAA": [0.0, 0.5, 0.5, 0.5, 0.3, 0.3],
                "BBB": [0.0, 0.5, 0.5, 0.5, 0.7, 0.7],
            },
            index=idx,
        )
        mask = rebalance_dates(w)
        # first deployment (row 1) and the re-weight (row 4); constant rows are NOT trades.
        assert list(mask[mask].index) == [idx[1], idx[4]]

    def test_all_zero_panel_has_no_rebalances(self) -> None:
        w = pd.DataFrame(0.0, index=_idx(4), columns=["AAA"])
        assert not rebalance_dates(w).any()

    def test_tiny_jitter_below_tolerance_is_not_a_trade(self) -> None:
        # numerical noise from upstream float math must not cause daily churn.
        idx = _idx(3)
        w = pd.DataFrame({"AAA": [0.5, 0.5 + 1e-13, 0.5]}, index=idx)
        mask = rebalance_dates(w)
        assert list(mask[mask].index) == [idx[0]]


class TestTargetShares:
    def test_rounds_down_to_board_lot(self) -> None:
        # $500k NAV, 10% weight, ¥37 price -> 1351.35 shares -> 13 lots of 100.
        assert target_shares(500_000.0, 0.10, 37.0, lot=100.0) == 1300.0

    def test_lot_one_is_whole_shares(self) -> None:
        # US: lot 1 -> plain floor to integer shares.
        assert target_shares(500_000.0, 0.005, 4000.0, lot=1.0) == 0.0
        assert target_shares(1_000_000.0, 0.005, 4000.0, lot=1.0) == 1.0

    def test_position_below_one_lot_is_zero(self) -> None:
        # the propshop failure mode: a 0.5% position of a $0.5M book is $2.5k —
        # under one board lot of a ¥30 A-share it cannot be deployed at all.
        assert target_shares(500_000.0, 0.005, 30.0, lot=100.0) == 0.0

    def test_short_target_rounds_toward_zero(self) -> None:
        # negative weight -> negative shares, truncated toward zero (never over-short).
        assert target_shares(500_000.0, -0.10, 37.0, lot=100.0) == -1300.0

    def test_fractional_lot_zero_means_no_rounding(self) -> None:
        # crypto/FX: lot 0.0 = fractional sizing untouched.
        assert target_shares(1000.0, 0.5, 400.0, lot=0.0) == 1.25

    def test_negative_nav_flattens_instead_of_flipping_sign(self) -> None:
        # A blown-out account (nav <= 0) must size EVERY target to flat (0), never
        # a share count: raw = nav*weight/price flips sign when nav is negative, so
        # a short (weight < 0) at negative nav would otherwise compute a large
        # POSITIVE target — sizing UP a wrong-direction position off a margin-call
        # nav, exactly backwards. Found re-running cn_pead_neutral's dollar-neutral
        # long+short-index book through the hardened live path: an unhedged
        # drawdown drove nav negative and the pre-fix formula spiraled (reconcile
        # correlation collapsed to 0.09, MaxDD printed -152%) instead of flattening.
        assert target_shares(-50_000.0, -0.10, 37.0, lot=100.0) == 0.0
        assert target_shares(-50_000.0, 0.10, 37.0, lot=100.0) == 0.0
        assert target_shares(0.0, 0.5, 400.0, lot=0.0) == 0.0

    def test_zero_nav_is_flat_even_without_lot_rounding(self) -> None:
        # nav==0 must not slip through the lot<=0 (fractional) branch either.
        assert target_shares(0.0, -1.0, 100.0, lot=0.0) == 0.0


class TestReconstructBookEquity:
    def _close(self) -> pd.DataFrame:
        idx = _idx(4)
        return pd.DataFrame(
            {"AAA": [10.0, 11.0, 12.0, 13.0], "BBB": [50.0, 50.0, 49.0, 48.0]}, index=idx
        )

    def test_flat_book_is_constant_cash(self) -> None:
        close = self._close()
        eq = reconstruct_book_equity(close, pd.DataFrame(), starting_balance=100_000.0)
        assert (eq == 100_000.0).all()
        assert list(eq.index) == list(close.index)

    def test_two_name_book_marks_both_to_market(self) -> None:
        close = self._close()
        idx = close.index
        fills = pd.DataFrame(
            [
                {"ts": idx[1], "code": "AAA", "qty": 1000.0, "px": 11.0},
                {"ts": idx[1], "code": "BBB", "qty": -100.0, "px": 50.0},
            ]
        )
        eq = reconstruct_book_equity(close, fills, starting_balance=100_000.0)
        # day1: cash = 100k - 11k + 5k = 94k; MTM = 1000*11 - 100*50 = 6k -> 100k
        assert eq.iloc[1] == 100_000.0
        # day3: 94k + 1000*13 - 100*48 = 102.2k — long gain + short gain both counted
        assert eq.iloc[3] == 102_200.0

    def test_commission_bps_reduces_cash_on_both_sides(self) -> None:
        close = self._close()
        idx = close.index
        fills = pd.DataFrame(
            [
                {"ts": idx[1], "code": "AAA", "qty": 1000.0, "px": 11.0},
                {"ts": idx[2], "code": "AAA", "qty": -1000.0, "px": 12.0},
            ]
        )
        free = reconstruct_book_equity(close, fills, starting_balance=100_000.0)
        paid = reconstruct_book_equity(
            close, fills, starting_balance=100_000.0, commission_bps=10.0
        )
        # 10bps on 11k buy + 10bps on 12k sell = 11 + 12 = 23 total drag
        assert free.iloc[3] - paid.iloc[3] == pytest.approx(23.0)

    def test_fill_between_bars_lands_on_next_close(self) -> None:
        # Nautilus fill timestamps can sit between daily closes (next-open fills);
        # the fill must be booked on the first close at-or-after its ts, not dropped.
        close = self._close()
        idx = close.index
        fills = pd.DataFrame(
            [{"ts": idx[1] + pd.Timedelta(hours=5), "code": "AAA", "qty": 100.0, "px": 11.5}]
        )
        eq = reconstruct_book_equity(close, fills, starting_balance=10_000.0)
        assert eq.iloc[1] == 10_000.0  # not yet booked at day1 close
        # day2: cash = 10k - 1150, MTM = 100*12 -> 10k + 100*(12-11.5) = 10_050
        assert eq.iloc[2] == pytest.approx(10_050.0)

    def test_min_fee_floors_each_order_not_each_fill(self) -> None:
        # qs-qhxw: two ¥550 fills. As two orders each pays max(5, 0.1375) = 5 -> 10; as two
        # pieces of ONE order (shared `order` id) the order pays max(5, 0.275) = 5 once.
        close = self._close()
        idx = close.index
        rows = [
            {"ts": idx[1], "code": "AAA", "qty": 50.0, "px": 11.0, "order": "o1"},
            {"ts": idx[1], "code": "AAA", "qty": 50.0, "px": 11.0, "order": "o1"},
        ]
        free = reconstruct_book_equity(close, pd.DataFrame(rows), starting_balance=10_000.0)
        one = reconstruct_book_equity(
            close, pd.DataFrame(rows), starting_balance=10_000.0, commission_bps=2.5, min_fee=5.0
        )
        two = reconstruct_book_equity(
            close,
            pd.DataFrame(rows).drop(columns="order"),
            starting_balance=10_000.0,
            commission_bps=2.5,
            min_fee={"AAA": 5.0},
        )
        assert free.iloc[3] - one.iloc[3] == pytest.approx(5.0)
        assert free.iloc[3] - two.iloc[3] == pytest.approx(10.0)


class TestFillCommission:
    def test_single_fill_order_pays_max_of_floor_and_rate(self) -> None:
        assert fill_commission(0.0, 1_000.0, rate_bps=2.5, min_fee=5.0) == pytest.approx(5.0)
        assert fill_commission(0.0, 1_000_000.0, rate_bps=2.5, min_fee=5.0) == pytest.approx(250.0)
        assert fill_commission(0.0, 1_000.0, rate_bps=2.5) == pytest.approx(0.25)

    def test_partial_fills_sum_to_the_order_total(self) -> None:
        # three pieces of a ¥30k order: total = max(5, 30k x 2.5bps = 7.5) = 7.5
        pieces = [10_000.0, 10_000.0, 10_000.0]
        prior, paid = 0.0, 0.0
        for p in pieces:
            paid += fill_commission(prior, p, rate_bps=2.5, min_fee=5.0)
            prior += p
        assert paid == pytest.approx(7.5)


# ---------------------------------------------------------------------------
# Event-driven whole-book engine (needs the [nautilus] extra)
# ---------------------------------------------------------------------------


def _bars(
    n: int,
    lo: float,
    hi: float,
    *,
    start: str = "2022-01-03",
    volume: float = 1e6,
) -> pd.DataFrame:
    idx = pd.date_range(start, periods=n, freq="B", tz="UTC")
    px = np.linspace(lo, hi, n)
    eps = (hi - lo) / max(n, 2) * 0.1 + 1e-4
    return pd.DataFrame(
        {"ts": idx, "open": px, "high": px + eps, "low": px - eps, "close": px, "volume": volume}
    )


def _panel(
    bars_by_code: dict[str, pd.DataFrame], weights_rows: dict[str, list[float]]
) -> pd.DataFrame:
    idx = pd.DatetimeIndex(bars_by_code[next(iter(bars_by_code))]["ts"]).tz_localize(None)
    return pd.DataFrame(weights_rows, index=idx)


class TestBookNautilusEngine:
    @pytest.fixture(autouse=True)
    def _need_nautilus(self) -> None:
        pytest.importorskip("nautilus_trader")

    def _engine(self, **kw: object):  # type: ignore[no-untyped-def]
        from quant.backtest.book_engine import BookNautilusEngine

        return BookNautilusEngine(**kw)  # type: ignore[arg-type]

    def _two_name_book(self, n: int = 60) -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
        bars = {"AAA": _bars(n, 100.0, 120.0), "BBB": _bars(n, 50.0, 55.0)}
        w = _panel(bars, {"AAA": [0.5] * n, "BBB": [0.5] * n})
        return bars, w

    def test_buy_and_hold_book_fills_both_names_once(self) -> None:
        bars, w = self._two_name_book()
        res = self._engine(starting_balance=500_000.0, commission_bps=0.0).run(
            w, bars, market="us.stock"
        )
        # one deployment trade per name, no churn on the constant panel
        assert sorted(res.fills["code"].unique()) == ["AAA", "BBB"]
        assert len(res.fills) == 2
        assert (res.fills["qty"] > 0).all()
        # both names rise -> the book NAV must end above start
        assert res.equity.iloc[-1] > res.equity.iloc[0]

    def test_fill_notional_is_cash_coupled_to_book_nav(self) -> None:
        # targets are sized off the book's real NAV (starting_balance), not a fixed
        # per-leg notional — the retired sampled proxy's blind spot this engine closed.
        bars, w = self._two_name_book()
        res = self._engine(starting_balance=500_000.0, commission_bps=0.0).run(
            w, bars, market="us.stock"
        )
        for _, f in res.fills.iterrows():
            assert f["qty"] * f["px"] == pytest.approx(250_000.0, rel=0.02)

    def test_reweight_trades_only_on_change_dates(self) -> None:
        n = 60
        bars = {"AAA": _bars(n, 100.0, 120.0), "BBB": _bars(n, 50.0, 55.0)}
        w = _panel(bars, {"AAA": [0.6] * 30 + [0.2] * 30, "BBB": [0.4] * 30 + [0.8] * 30})
        res = self._engine(starting_balance=500_000.0, commission_bps=0.0).run(
            w, bars, market="us.stock"
        )
        fill_days = pd.DatetimeIndex(res.fills["ts"]).tz_localize(None).normalize().unique()
        # deployment day (row 0), re-weight day (row 30) — fills may land next bar,
        # so allow each event's fills within one bar of the instruction.
        assert len(fill_days) <= 4
        assert len(res.fills) == 4  # 2 names x 2 rebalances

    def test_matches_vectorized_book_when_frictionless(self) -> None:
        # THE framework-parity e2e: same weights, same closes, zero fees -> the event
        # book's total return must be close to the vectorized book's (small fill-timing gap).
        n = 250
        bars, w = self._two_name_book(n)
        res = self._engine(starting_balance=10_000_000.0, commission_bps=0.0).run(
            w, bars, market="us.stock"
        )
        close = pd.DataFrame({c: b.set_index("ts")["close"] for c, b in bars.items()})
        close.index = pd.DatetimeIndex(close.index).tz_localize(None)
        ret = close.pct_change(fill_method=None).fillna(0.0)
        vec_total = float((1.0 + (w.shift(1).fillna(0.0) * ret).sum(axis=1)).prod()) - 1.0
        e2e_total = float(res.equity.iloc[-1] / res.equity.iloc[0]) - 1.0
        assert e2e_total == pytest.approx(vec_total, abs=0.01)  # within 100bps total

    def test_explicit_rebalance_schedule_resets_drift(self) -> None:
        # a constant-weight panel never *changes*, so on_change alone would buy-and-hold
        # forever; an explicit monthly schedule must trade the drift back to target.
        n = 60
        bars = {"AAA": _bars(n, 100.0, 160.0), "BBB": _bars(n, 50.0, 51.0)}  # AAA runs away
        w = _panel(bars, {"AAA": [0.5] * n, "BBB": [0.5] * n})
        idx = pd.DatetimeIndex(w.index)
        per = idx.to_period("M")
        monthly = idx[[True, *(per[1:] != per[:-1])]]  # positional month boundaries
        assert 2 <= len(monthly) <= 4  # ~3 months of business days, not every row
        plain = self._engine(starting_balance=1_000_000.0, commission_bps=0.0).run(
            w, bars, market="us.stock"
        )
        scheduled = self._engine(starting_balance=1_000_000.0, commission_bps=0.0).run(
            w, bars, market="us.stock", rebalance_on=monthly
        )
        assert len(plain.fills) == 2  # deployment only — never trades again
        # the schedule sells the runner / buys the laggard at each month turn
        assert len(scheduled.fills) > 2
        assert (scheduled.fills["qty"] < 0).any()

    def test_unpriced_name_is_skipped_and_audited(self) -> None:
        bars, _ = self._two_name_book()
        n = len(bars["AAA"])
        w = _panel(bars, {"AAA": [0.5] * n, "BBB": [0.3] * n, "GHOST": [0.2] * n})
        res = self._engine(starting_balance=500_000.0, commission_bps=0.0).run(
            w, bars, market="us.stock"
        )
        assert "GHOST" not in set(res.fills["code"])
        ghost = res.skipped[res.skipped["code"] == "GHOST"]
        assert len(ghost) >= 1
        assert (ghost["reason"] == "unpriced").all()

    def test_default_commission_comes_from_market_yaml(self) -> None:
        # config single-source: commission_bps=None resolves instrument_spec(market).fee_bps
        # (us.stock taker_bps=1), so the yaml-priced run must cost more than a free run.
        bars, w = self._two_name_book()
        free = self._engine(starting_balance=500_000.0, commission_bps=0.0).run(
            w, bars, market="us.stock"
        )
        priced = self._engine(starting_balance=500_000.0).run(w, bars, market="us.stock")
        assert priced.equity.iloc[-1] < free.equity.iloc[-1]

    def test_annualization_defaults_to_market_calendar(self) -> None:
        bars, w = self._two_name_book()
        res = self._engine(starting_balance=500_000.0, commission_bps=0.0).run(
            w, bars, market="us.stock"
        )
        assert res.periods_per_year == 252
        assert set(res.summary()) >= {"sharpe", "max_drawdown", "cagr"}


class TestRiskGate:
    """qs-snpp: the repo's own ``RiskManager`` is opt-in via ``risk=`` -- ``None`` by
    default (every pre-qs-snpp caller unaffected); the venue-level Nautilus fat-finger
    notional cap stays explicitly EXEMPT from this engine (see the class docstring's
    adjudication). Both halves of that verdict need a guard test, not just a docstring."""

    @pytest.fixture(autouse=True)
    def _need_nautilus(self) -> None:
        pytest.importorskip("nautilus_trader")

    def _engine(self, **kw: object):  # type: ignore[no-untyped-def]
        from quant.backtest.book_engine import BookNautilusEngine

        return BookNautilusEngine(**kw)  # type: ignore[arg-type]

    def _two_name_book(self, n: int = 60) -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
        bars = {"AAA": _bars(n, 100.0, 120.0), "BBB": _bars(n, 50.0, 55.0)}
        w = _panel(bars, {"AAA": [0.5] * n, "BBB": [0.5] * n})
        return bars, w

    def test_no_risk_default_matches_pre_qs_snpp_behavior(self) -> None:
        # risk=None (the default) must reproduce the exact fills every risk-naive test
        # above already asserts -- the opt-in must never silently turn itself on.
        bars, w = self._two_name_book()
        implicit = self._engine(starting_balance=500_000.0, commission_bps=0.0).run(
            w, bars, market="us.stock"
        )
        explicit = self._engine(starting_balance=500_000.0, commission_bps=0.0, risk=None).run(
            w, bars, market="us.stock"
        )
        assert len(implicit.fills) == len(explicit.fills) == 2
        assert (implicit.equity == explicit.equity).all()

    def test_generous_risk_caps_do_not_distort_a_well_sized_book(self) -> None:
        # a RiskManager with caps wide of what this book actually needs must let the
        # SAME deployment through unchanged -- wiring the gate must not, by itself,
        # change a well-sized book's fills.
        from quant.execution.risk import RiskManager

        bars, w = self._two_name_book()
        free = self._engine(starting_balance=500_000.0, commission_bps=0.0).run(
            w, bars, market="us.stock"
        )
        gated = self._engine(
            starting_balance=500_000.0,
            commission_bps=0.0,
            risk=RiskManager(max_position_pct=1.0, max_gross_exposure=2.0),
        ).run(w, bars, market="us.stock")
        assert len(gated.fills) == len(free.fills) == 2
        assert (gated.equity == free.equity).all()

    def test_risk_denies_an_opening_order_over_max_position_pct_and_audits_it(self) -> None:
        # each leg wants $250k of a $500k book (0.5 weight) -- a 0.3 max_position_pct
        # caps a single opening trade at $150k, so BOTH legs must be refused, exactly
        # what run_track's live RiskManager.check() would do for the same decision.
        from quant.execution.risk import RiskManager

        bars, w = self._two_name_book()
        res = self._engine(
            starting_balance=500_000.0,
            commission_bps=0.0,
            risk=RiskManager(max_position_pct=0.3),
        ).run(w, bars, market="us.stock")
        assert len(res.fills) == 0
        denied = res.skipped[res.skipped["reason"] == "risk_denied"]
        assert set(denied["code"]) == {"AAA", "BBB"}
        # nothing traded -> the book sat in cash at its starting balance throughout.
        assert (res.equity == 500_000.0).all()

    def test_ib_venue_notional_cap_is_exempt_from_this_gate(self) -> None:
        # a $500k opening trade would trip the IB TradingNode shell's $125k fat-finger
        # cap (settings().ib_max_notional_per_order_usd) -- but that cap is deliberately
        # NOT reproduced here (qs-snpp): with risk=None, the identical order must still
        # fill, proving the exemption is real and not just a docstring claim.
        n = 60
        bars = {"AAA": _bars(n, 100.0, 120.0)}
        w = _panel(bars, {"AAA": [1.0] * n})
        res = self._engine(starting_balance=500_000.0, commission_bps=0.0).run(
            w, bars, market="us.stock"
        )
        assert len(res.fills) == 1
        assert res.fills.iloc[0]["qty"] * res.fills.iloc[0]["px"] == pytest.approx(
            500_000.0, rel=0.02
        )


class TestCnStockConstraints:
    """A-share structural rules must flow from config/markets/cn_stock.yaml — board lot
    100, no single-stock shorts, ±10% price limit, T+1 — with zero rules hardcoded in
    the engine."""

    @pytest.fixture(autouse=True)
    def _need_nautilus(self) -> None:
        pytest.importorskip("nautilus_trader")

    def _engine(self, **kw: object):  # type: ignore[no-untyped-def]
        from quant.backtest.book_engine import BookNautilusEngine

        return BookNautilusEngine(**kw)  # type: ignore[arg-type]

    def test_every_fill_is_a_whole_board_lot(self) -> None:
        n = 40
        bars = {"600000.XSHG": _bars(n, 37.0, 40.0), "000001.XSHE": _bars(n, 12.0, 13.0)}
        w = _panel(bars, {"600000.XSHG": [0.5] * n, "000001.XSHE": [0.5] * n})
        res = self._engine(starting_balance=500_000.0, commission_bps=0.0).run(
            w, bars, market="cn.stock"
        )
        assert len(res.fills) == 2
        assert (res.fills["qty"] % 100 == 0).all()

    def test_sub_lot_position_is_skipped_and_audited(self) -> None:
        # 0.4% of ¥500k = ¥2000 < one lot of a ¥40 stock (¥4000): undeployable.
        n = 40
        bars = {"600000.XSHG": _bars(n, 40.0, 41.0), "000001.XSHE": _bars(n, 12.0, 13.0)}
        w = _panel(bars, {"600000.XSHG": [0.004] * n, "000001.XSHE": [0.5] * n})
        res = self._engine(starting_balance=500_000.0, commission_bps=0.0).run(
            w, bars, market="cn.stock"
        )
        assert "600000.XSHG" not in set(res.fills["code"])
        lot_skips = res.skipped[res.skipped["code"] == "600000.XSHG"]
        assert len(lot_skips) >= 1
        assert (lot_skips["reason"] == "lot").all()
        assert res.constraints["lot_truncated_notional"] > 0

    def test_no_short_market_clips_short_leg(self) -> None:
        n = 40
        bars = {"600000.XSHG": _bars(n, 37.0, 40.0), "000001.XSHE": _bars(n, 12.0, 13.0)}
        w = _panel(bars, {"600000.XSHG": [0.5] * n, "000001.XSHE": [-0.5] * n})
        res = self._engine(starting_balance=500_000.0, commission_bps=0.0).run(
            w, bars, market="cn.stock"
        )
        # the short leg cannot exist on a no-short market: no SELL-to-open fills at all
        assert "000001.XSHE" not in set(res.fills["code"])
        assert (res.fills["qty"] > 0).all()
        assert res.constraints["short_gross_clipped"] == pytest.approx(0.5)

    def test_limit_up_day_does_not_trade_that_name(self) -> None:
        # the rebalance lands on a +12% day for one name -> beyond the ±10% limit, no
        # fill for it that day (the carried weight means no order at all).
        n = 40
        aaa = _bars(n, 37.0, 38.0)
        jump = 20
        px = aaa["close"].to_numpy().copy()
        px[jump:] = px[jump - 1] * 1.12  # one +12% limit-locked day, flat after
        for col in ("open", "high", "low", "close"):
            aaa[col] = px + (aaa[col] - aaa["close"])
        bars = {"600000.XSHG": aaa, "000001.XSHE": _bars(n, 12.0, 13.0)}
        rows = {
            "600000.XSHG": [0.3] * jump + [0.6] * (n - jump),
            "000001.XSHE": [0.3] * jump + [0.2] * (n - jump),
        }
        w = _panel(bars, rows)
        res = self._engine(starting_balance=500_000.0, commission_bps=0.0).run(
            w, bars, market="cn.stock"
        )
        limit_day = pd.DatetimeIndex(w.index)[jump]
        aaa_fills = res.fills[res.fills["code"] == "600000.XSHG"]
        fill_days = pd.DatetimeIndex(aaa_fills["ts"]).tz_localize(None).normalize()
        # no fill for the limit-locked name ON the limit day (even a NAV-drift delta);
        # the deferred rebalance completes on the next tradeable day, and the block
        # is visible in the audit trail.
        assert limit_day not in set(fill_days)
        next_day = pd.DatetimeIndex(w.index)[jump + 1]
        assert next_day in set(fill_days)
        blocked = res.skipped[res.skipped["reason"] == "price_limit"]
        assert "600000.XSHG" in set(blocked["code"])

    def test_t_plus_1_blocks_same_day_resell_intraday(self) -> None:
        # minute bars, two sessions: buy in day-1 morning, target drops to 0 an hour
        # later -> T+1 forbids the same-day sell; the exit must fill on day 2.
        d1 = pd.date_range("2022-01-04 01:30", periods=60, freq="1min", tz="UTC")
        d2 = pd.date_range("2022-01-05 01:30", periods=60, freq="1min", tz="UTC")
        idx = d1.append(d2)
        px = np.linspace(20.0, 21.0, len(idx))
        bars_df = pd.DataFrame(
            {"ts": idx, "open": px, "high": px + 0.01, "low": px - 0.01, "close": px, "volume": 1e5}
        )
        bars = {"600000.XSHG": bars_df}
        w = pd.DataFrame(
            {"600000.XSHG": [0.0] * 5 + [0.5] * 30 + [0.0] * 85}, index=idx.tz_localize(None)
        )
        res = self._engine(starting_balance=500_000.0, commission_bps=0.0).run(
            w, bars, market="cn.stock"
        )
        sells = res.fills[res.fills["qty"] < 0]
        assert len(sells) == 1
        sell_day = pd.Timestamp(sells.iloc[0]["ts"]).normalize()
        assert sell_day == pd.Timestamp("2022-01-05", tz="UTC")

    def test_partial_truncation_is_aggregated_not_skipped(self) -> None:
        # a position that IS deployable (>= 1 lot) but loses a fraction to rounding
        # must not spam the skip table — the residual goes to the aggregate only.
        n = 40
        bars = {"600000.XSHG": _bars(n, 37.0, 40.0)}
        w = _panel(bars, {"600000.XSHG": [0.9] * n})
        res = self._engine(starting_balance=500_000.0, commission_bps=0.0).run(
            w, bars, market="cn.stock"
        )
        assert len(res.fills) == 1
        assert len(res.skipped[res.skipped["reason"] == "lot"]) == 0
        assert res.constraints["lot_truncated_notional"] > 0  # the rounding residual

    def test_cn_commission_defaults_to_yaml_taker_bps(self) -> None:
        n = 40
        bars = {"600000.XSHG": _bars(n, 37.0, 40.0)}
        w = _panel(bars, {"600000.XSHG": [1.0] * n})
        free = self._engine(starting_balance=500_000.0, commission_bps=0.0, min_fee=0.0).run(
            w, bars, market="cn.stock"
        )
        priced = self._engine(starting_balance=500_000.0).run(w, bars, market="cn.stock")
        drag = float(free.equity.iloc[-1] - priced.equity.iloc[-1])
        # one deployment buy of ~500k at cn taker_bps=2.5 -> ~¥125 commission drag
        notional = float((priced.fills["qty"] * priced.fills["px"]).abs().sum())
        assert drag == pytest.approx(notional * 2.5 / 1e4, rel=0.05)

    def test_min_fee_is_per_order_even_when_the_order_fills_in_pieces(self) -> None:
        # qs-qhxw: a thin bar (volume 300) makes Nautilus split ONE order into several fills;
        # the 5-CNY floor is per order, so the whole ¥50k buy pays max(5, 0) = 5 once, not 5
        # per fill. Flat closes: the NAV drop is the commission plus the remainder's walk past
        # the close (Nautilus fills the leftover a tick away).
        n = 6
        idx = pd.date_range("2024-01-02", periods=n, freq="B", tz="UTC")
        px = np.full(n, 10.0)
        bars = {
            "600000.XSHG": pd.DataFrame(
                {"ts": idx, "open": px, "high": px, "low": px, "close": px, "volume": 300.0}
            )
        }
        w = pd.DataFrame({"600000.XSHG": [0.5] * n}, index=idx.tz_localize(None))
        res = self._engine(starting_balance=100_000.0, commission_bps=0.0).run(
            w, bars, market="cn.stock"
        )
        assert len(res.fills) >= 2  # precondition: the order really was split
        assert res.fills["order"].nunique() == 1
        walk = float((res.fills["qty"] * (res.fills["px"] - 10.0)).sum())
        assert 100_000.0 - float(res.equity.iloc[-1]) - walk == pytest.approx(5.0)

    def test_min_fee_zero_switches_the_floor_off(self) -> None:
        n = 10
        bars = {"600000.XSHG": _bars(n, 10.0, 10.0)}
        w = _panel(bars, {"600000.XSHG": [0.01] * n})  # 1% of 100k = one ¥1,000 lot
        res = self._engine(starting_balance=100_000.0, min_fee=0.0).run(w, bars, market="cn.stock")
        assert 100_000.0 - float(res.equity.iloc[-1]) == pytest.approx(1_000.0 * 2.5 / 1e4)


class TestCnFuturesContracts:
    """CFFEX index futures (config/markets/cn_futures.yaml): the board lot is ONE contract
    (200 index units at the 200 CNY/pt multiplier), shorts are native, and a roll is a sell of
    the old dated contract plus a buy of the new one on the same bar — all from the yaml."""

    @pytest.fixture(autouse=True)
    def _need_nautilus(self) -> None:
        pytest.importorskip("nautilus_trader")

    def _engine(self, **kw: object):  # type: ignore[no-untyped-def]
        from quant.backtest.book_engine import BookNautilusEngine

        return BookNautilusEngine(**kw)  # type: ignore[arg-type]

    def test_fills_are_whole_contracts(self) -> None:
        # CNY 3.5M at IC ~5000 pt: 3.5M / (5000 x 200) = 3.5 -> 3 contracts = 600 units.
        n = 30
        bars = {"IC2203.CCFX": _bars(n, 5000.0, 5100.0)}
        w = _panel(bars, {"IC2203.CCFX": [1.0] * n})
        res = self._engine(starting_balance=3_500_000.0, commission_bps=0.0).run(
            w, bars, market="cn.futures"
        )
        assert len(res.fills) == 1
        assert res.fills.iloc[0]["qty"] == 600.0
        assert res.constraints["lot_truncated_notional"] > 0  # the 0.5-contract residue

    def test_one_contract_above_nav_is_undeployable_and_audited(self) -> None:
        # CNY 500k < one IC contract (~CNY 1.0M): the book cannot express the target at all.
        n = 30
        bars = {"IC2203.CCFX": _bars(n, 5000.0, 5100.0)}
        w = _panel(bars, {"IC2203.CCFX": [1.0] * n})
        res = self._engine(starting_balance=500_000.0, commission_bps=0.0).run(
            w, bars, market="cn.futures"
        )
        assert res.fills.empty
        assert (res.skipped["reason"] == "lot").any()

    def test_short_contract_is_allowed(self) -> None:
        n = 30
        bars = {"IC2203.CCFX": _bars(n, 5000.0, 5100.0)}
        w = _panel(bars, {"IC2203.CCFX": [-1.0] * n})
        res = self._engine(starting_balance=3_500_000.0, commission_bps=0.0).run(
            w, bars, market="cn.futures"
        )
        assert res.constraints.get("short_gross_clipped", 0.0) == 0.0
        assert res.fills.iloc[0]["qty"] == -600.0

    def test_roll_sells_old_and_buys_new_contract_same_bar(self) -> None:
        n = 30
        roll = 15
        bars = {"IC2203.CCFX": _bars(n, 5000.0, 5050.0), "IC2206.CCFX": _bars(n, 4950.0, 5000.0)}
        w = _panel(
            bars,
            {
                "IC2203.CCFX": [1.0] * roll + [0.0] * (n - roll),
                "IC2206.CCFX": [0.0] * roll + [1.0] * (n - roll),
            },
        )
        res = self._engine(starting_balance=3_500_000.0, commission_bps=0.0).run(
            w, bars, market="cn.futures"
        )
        f = res.fills.assign(day=pd.DatetimeIndex(res.fills["ts"]).tz_localize(None).normalize())
        roll_day = pd.DatetimeIndex(w.index)[roll]
        on_roll = f[f["day"] == roll_day].set_index("code")["qty"]
        assert on_roll["IC2203.CCFX"] == -600.0  # the whole old position closed
        assert on_roll["IC2206.CCFX"] > 0 and on_roll["IC2206.CCFX"] % 200 == 0


class TestMixedMarketBook:
    """qs-k2rm: a per-column ``market`` mapping — CFFEX IC contracts (cn.futures) + a CSI500
    ETF residual (cn.stock) on ONE cash account, each leg on its own yaml lot, fee and
    structure (probe: tests/probes/test_qs_k2rm.py)."""

    IC, ETF = "IC2203.CCFX", "510500.XSHG"

    def test_mapping_must_name_every_column(self) -> None:
        from quant.backtest.book_engine import markets_by_code

        assert markets_by_code("cn.stock", ["A", "B"]) == {"A": "cn.stock", "B": "cn.stock"}
        with pytest.raises(ValueError, match="no market for columns"):
            markets_by_code({"A": "cn.futures"}, ["A", "B"])

    def test_mixed_calendars_are_refused(self) -> None:
        from quant.backtest.book_engine import book_periods_per_year

        assert book_periods_per_year(["cn.futures", "cn.stock"]) > 200  # both XSHG
        with pytest.raises(ValueError, match="calendars"):
            book_periods_per_year(["cn.stock", "us.stock"])

    def test_reconstruct_charges_each_code_its_own_rate(self) -> None:
        idx = _idx(2)
        close = pd.DataFrame({self.IC: [5000.0, 5000.0], self.ETF: [7.0, 7.0]}, index=idx)
        fills = pd.DataFrame(
            [
                {"ts": idx[0], "code": self.IC, "qty": 200.0, "px": 5000.0},
                {"ts": idx[0], "code": self.ETF, "qty": 10_000.0, "px": 7.0},
            ]
        )
        eq = reconstruct_book_equity(
            close,
            fills,
            starting_balance=2_000_000.0,
            commission_bps={self.IC: 0.5, self.ETF: 2.5},
        )
        assert 2_000_000.0 - eq.iloc[0] == pytest.approx(1e6 * 0.5e-4 + 7e4 * 2.5e-4)

    def test_each_leg_trades_on_its_own_market_rules(self) -> None:
        pytest.importorskip("nautilus_trader")
        from quant.backtest.book_engine import BookNautilusEngine

        n = 30
        bars = {self.IC: _bars(n, 5000.0, 5100.0), self.ETF: _bars(n, 7.00, 7.14)}
        # the ETF asked SHORT: cn.stock is no-short (clipped), the future is not asked short
        w = _panel(bars, {self.IC: [1.0] * n, self.ETF: [-0.1] * n})
        res = BookNautilusEngine(starting_balance=3_500_000.0).run(
            w, bars, market={self.IC: "cn.futures", self.ETF: "cn.stock"}
        )
        assert set(res.fills["code"]) == {self.IC}
        assert res.fills.iloc[0]["qty"] == 600.0  # 3 whole contracts
        # the clipped share is the ETF's short gross over the WHOLE book's gross
        assert res.constraints["short_gross_clipped"] == pytest.approx(0.1 / 1.1)

    def test_single_market_string_is_unchanged(self) -> None:
        # back-compat: a str market is exactly the pre-qs-k2rm single-market book
        pytest.importorskip("nautilus_trader")
        from quant.backtest.book_engine import BookNautilusEngine

        n = 30
        bars = {self.IC: _bars(n, 5000.0, 5100.0)}
        w = _panel(bars, {self.IC: [1.0] * n})
        one = BookNautilusEngine(starting_balance=3_500_000.0).run(w, bars, market="cn.futures")
        mapped = BookNautilusEngine(starting_balance=3_500_000.0).run(
            w, bars, market={self.IC: "cn.futures"}
        )
        pd.testing.assert_series_equal(one.equity, mapped.equity)
        pd.testing.assert_frame_equal(one.fills, mapped.fills)


class TestCurrencyGuard:
    """qs-2ytu.26: one cash ledger, one currency. A column quoted in another currency is refused
    unless the caller declares its bars FX-translated (probe: tests/probes/test_qs_2ytu_26.py)."""

    def test_single_currency_books_resolve_their_own_currency(self) -> None:
        from quant.backtest.book_engine import book_account_currency

        assert book_account_currency({"AAPL": "us.stock", "SPY": "us.stock"}) == "USD"
        # a CN book's ledger is CNY, not a hard-coded USD (podR / podX / podW shapes)
        assert book_account_currency({"IC2203.CCFX": "cn.futures"}) == "CNY"
        mixed_cn = {"IC2203.CCFX": "cn.futures", "510500.XSHG": "cn.stock"}
        assert book_account_currency(mixed_cn) == "CNY"
        assert book_account_currency(mixed_cn, account_currency="cny") == "CNY"

    def test_two_currencies_without_an_account_are_refused(self) -> None:
        from quant.backtest.book_engine import book_account_currency

        with pytest.raises(ValueError, match="spans currencies"):
            book_account_currency({"SPY": "us.stock", "510500.XSHG": "cn.stock"})
        # FX pairs are quoted in their quote leg: EURUSD in USD, USDJPY in JPY
        with pytest.raises(ValueError, match=r"\['JPY', 'USD'\]"):
            book_account_currency({"EURUSD": "fx.spot", "USDJPY": "fx.spot"})

    def test_foreign_leg_needs_the_fx_translated_marker(self) -> None:
        from quant.backtest.book_engine import book_account_currency

        book = {"SPY": "us.stock", "510500.XSHG": "cn.stock"}
        with pytest.raises(ValueError, match="fx_translated"):
            book_account_currency(book, account_currency="USD")
        assert book_account_currency(book, account_currency="USD", fx_translated=True) == "USD"
        # a CN book handed a USD ledger is the same mismatch, the other way round
        with pytest.raises(ValueError, match=r"510500\.XSHG"):
            book_account_currency({"510500.XSHG": "cn.stock"}, account_currency="USD")

    def test_per_column_currency_declares_a_local_listing(self) -> None:
        from quant.backtest.book_engine import book_account_currency

        # podAD shape: a TO listing traded on the us.stock rules, its bars left in CAD
        book = {"US_EQ": "us.stock", "CA_EQ": "us.stock"}
        assert book_account_currency(book) == "USD"  # undeclared: the yaml says USD
        with pytest.raises(ValueError, match="CAD"):
            book_account_currency(book, currency={"CA_EQ": "CAD"})
        with pytest.raises(ValueError, match="fx_translated"):
            book_account_currency(book, currency={"CA_EQ": "CAD"}, account_currency="USD")
        assert (
            book_account_currency(
                book, currency={"CA_EQ": "CAD"}, account_currency="USD", fx_translated=True
            )
            == "USD"
        )
        assert book_account_currency(book, currency="GBP") == "GBP"  # a str names every column

    def test_unknown_currency_must_be_declared(self) -> None:
        from quant.backtest.book_engine import book_account_currency

        opt = {"BTC-27DEC24-60000-C": "crypto.option"}  # premium in the coin: no market currency
        with pytest.raises(ValueError, match="unknown"):
            book_account_currency(opt)
        assert book_account_currency(opt, currency="BTC") == "BTC"

    def test_engine_refuses_a_foreign_leg_and_runs_it_once_translated(self) -> None:
        pytest.importorskip("nautilus_trader")
        from quant.backtest.book_engine import BookNautilusEngine

        n = 30
        bars = {"SPY": _bars(n, 470.0, 480.0), "510500.XSHG": _bars(n, 0.76, 0.78)}
        w = _panel(bars, {"SPY": [0.5] * n, "510500.XSHG": [0.4] * n})
        market = {"SPY": "us.stock", "510500.XSHG": "cn.stock"}
        engine = BookNautilusEngine(starting_balance=1e6, account_currency="USD")
        with pytest.raises(ValueError, match="fx_translated"):
            engine.run(w, bars, market=market, periods_per_year=252)
        res = engine.run(w, bars, market=market, periods_per_year=252, fx_translated=True)
        assert set(res.fills["code"]) == {"SPY", "510500.XSHG"}
        # a CNY engine runs a CN book with no marker at all
        cn = {"510500.XSHG": bars["510500.XSHG"]}
        BookNautilusEngine(starting_balance=1e6, account_currency="CNY").run(
            w[["510500.XSHG"]], cn, market="cn.stock"
        )

    def test_unpriced_column_is_not_judged(self) -> None:
        pytest.importorskip("nautilus_trader")
        from quant.backtest.book_engine import BookNautilusEngine

        n = 30
        bars = {"SPY": _bars(n, 470.0, 480.0)}  # the CNY leg has no bars: dropped, audited
        w = _panel(bars, {"SPY": [0.5] * n, "510500.XSHG": [0.4] * n})
        res = BookNautilusEngine(starting_balance=1e6).run(
            w, bars, market={"SPY": "us.stock", "510500.XSHG": "cn.stock"}, periods_per_year=252
        )
        assert set(res.skipped["reason"]) == {"unpriced"}


@pytest.mark.parametrize(
    ("market", "code"),
    [("us.stock", "AAPL"), ("cn.stock", "600000.XSHG"), ("cn.futures", "IC2509.CCFX")],
)
def test_book_engine_lot_matches_nautilus_instrument_lot(market: str, code: str) -> None:
    """qs-30mv acceptance: the `lot` this engine enforces via `target_shares` (Python
    side) and the `lot_size` Nautilus's own instrument reports must never silently
    disagree -- both are built from the SAME `instrument_spec(market)` now
    (`_instrument_for`'s docstring has the full writeup of why Nautilus's field is
    correct metadata but not itself an enforcement mechanism)."""
    pytest.importorskip("nautilus_trader")
    from quant.backtest.nautilus_engine import _instrument_for
    from quant.core.instruments import instrument_spec

    spec = instrument_spec(market)
    ins = _instrument_for(f"{market}.{code}")
    assert float(ins.lot_size) == spec.lot_size


# ---------------------------------------------------------------------------
# Share-space order rule (qs-2ytu.10): one OrderRule, applied by the event engine AND by its
# close-fill twin share_ledger (the vectorised side / research-gate construct hook)
# ---------------------------------------------------------------------------


def _drifting_cn_book(
    n: int = 120,
) -> tuple[dict[str, pd.DataFrame], pd.DataFrame, pd.DatetimeIndex]:
    """Three cheap A-shares random-walking ~1%/day, EW, rebalanced every 20 sessions: each
    rebalance trades a few lots of drift back -- the one-lot residue the rule targets."""
    rng = np.random.default_rng(7)
    idx = pd.date_range("2024-01-02", periods=n, freq="B", tz="UTC")
    bars: dict[str, pd.DataFrame] = {}
    for k, code in enumerate(("600000.XSHG", "600001.XSHG", "000002.XSHE")):
        px = np.round((5.0 + k) * np.exp(np.cumsum(rng.normal(0.0, 0.01, n))), 2)
        bars[code] = pd.DataFrame(
            {"ts": idx, "open": px, "high": px, "low": px, "close": px, "volume": 1e8}
        )
    w = pd.DataFrame(1.0 / 3.0, index=idx.tz_localize(None), columns=list(bars))
    return bars, w, pd.DatetimeIndex(w.index[::20])


def _close_panel(bars: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return pd.DataFrame(
        {
            c: pd.Series(b["close"].to_numpy(), index=pd.DatetimeIndex(b["ts"]).tz_localize(None))
            for c, b in bars.items()
        }
    )


class TestShareLedger:
    def test_band_rule_removes_only_small_resizes(self) -> None:
        from quant.backtest.book_engine import share_ledger
        from quant.portfolio.sizing import OrderRule

        bars, w, sched = _drifting_cn_book()
        close = _close_panel(bars)
        base = share_ledger(w, close, starting_balance=60_000.0, lot=100.0, rebalance_on=sched)
        band = share_ledger(
            w,
            close,
            starting_balance=60_000.0,
            lot=100.0,
            rebalance_on=sched,
            order_rule=OrderRule(band_lots=1.0),
        )
        assert len(base.fills) > 3  # three entries plus drift resizes
        assert len(band.fills) < len(base.fills)
        resizes = band.fills.iloc[3:]
        assert (resizes["qty"].abs() > 100.0).all()  # every surviving resize is > 1 lot
        assert (base.holdings.to_numpy() % 100 == 0).all()

    def test_min_fee_charged_per_order(self) -> None:
        from quant.backtest.book_engine import share_ledger

        # flat ¥10 prices, 1% each of ¥100k = one ¥1,000 lot per name: 3 orders x max(5, 0.25)
        idx = pd.date_range("2024-01-02", periods=5, freq="B")
        close = pd.DataFrame(10.0, index=idx, columns=["A", "B", "C"])
        w = pd.DataFrame(0.01, index=idx, columns=["A", "B", "C"])
        led = share_ledger(
            w, close, starting_balance=100_000.0, lot=100.0, commission_bps=2.5, min_fee=5.0
        )
        assert len(led.fills) == 3
        assert 100_000.0 - float(led.equity.iloc[-1]) == pytest.approx(15.0)

    def test_construct_hook_emits_held_weights_carried_between_rebalances(self) -> None:
        from quant.backtest.book_engine import share_ledger_construct
        from quant.portfolio.sizing import OrderRule

        bars, w, _ = _drifting_cn_book()
        close = _close_panel(bars)
        # a panel that really changes every 20 rows (its own rebalance schedule)
        tilt = np.where((np.arange(len(w)) // 20) % 2 == 0, 1.0 / 3.0, 0.30)
        panel = w.copy()
        panel.iloc[:, 0] = tilt
        hook = share_ledger_construct(OrderRule(band_lots=1.0), capital=60_000.0, market="cn.stock")
        out = hook(panel, {"close": close})
        assert out.shape == panel.shape
        # held, lot-rounded weights near the target (a kept name may sit up to a lot above it)
        assert ((out - panel).abs().to_numpy() < 0.05).all()
        reb = (panel.diff().abs() > 1e-12).any(axis=1)
        reb.iloc[0] = True
        segments = out.groupby(reb.cumsum().to_numpy())
        assert (segments.nunique() <= 1).all().all()  # constant between rebalance rows


class TestOrderRuleEngineAgreement:
    @pytest.fixture(autouse=True)
    def _need_nautilus(self) -> None:
        pytest.importorskip("nautilus_trader")

    @pytest.mark.parametrize("band_lots", [0.0, 1.0])
    def test_event_engine_and_close_fill_twin_agree(self, band_lots: float) -> None:
        from quant.backtest.book_engine import BookNautilusEngine, share_ledger
        from quant.portfolio.sizing import OrderRule

        bars, w, sched = _drifting_cn_book()
        rule = OrderRule(band_lots=band_lots)
        eng = BookNautilusEngine(starting_balance=60_000.0, order_rule=rule).run(
            w, bars, market="cn.stock", rebalance_on=sched
        )
        twin = share_ledger(
            w,
            _close_panel(bars),
            starting_balance=60_000.0,
            lot=100.0,
            commission_bps=2.5,
            min_fee=5.0,
            order_rule=rule,
            price_limit_pct=0.10,
            rebalance_on=sched,
        )
        # the same orders: both size every name of a rebalance off ONE NAV marked at that
        # row's closes (qs-2ytu.18 -- the event engine used to re-mark per bar)
        assert len(eng.fills) == len(twin.fills)
        assert float(eng.equity.iloc[-1]) == pytest.approx(float(twin.equity.iloc[-1]), rel=1e-3)

    def test_band_rule_cuts_orders_in_the_event_engine(self) -> None:
        from quant.backtest.book_engine import BookNautilusEngine
        from quant.portfolio.sizing import OrderRule

        bars, w, sched = _drifting_cn_book()
        n_fills = {
            b: len(
                BookNautilusEngine(starting_balance=60_000.0, order_rule=OrderRule(band_lots=b))
                .run(w, bars, market="cn.stock", rebalance_on=sched)
                .fills
            )
            for b in (0.0, 1.0)
        }
        assert n_fills[1.0] < n_fills[0.0]
