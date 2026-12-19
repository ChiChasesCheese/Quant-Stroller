"""book_e2e — the whole-book execution gate (the full solution to the sampled-e2e ticket).

One number out: the annualized gap between the vectorized book and the SAME book run
whole through NautilusTrader (shared cash account, board lots, structural constraints).
The sole portfolio-level execution gate — the sampled per-leg proxy was retired 2026-07-10.
The verdict logic is tested nautilus-free via an injected engine; the real end-to-end
runs (existing strategies: low-vol, momentum, equal-weight buy-hold) are guarded.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.alpha.cross_section import low_vol_long, monthly_long
from quant.backtest.book_engine import BookBacktestResult
from quant.backtest.metrics import compute_metrics
from quant.experiment.book_e2e import book_e2e_check, vector_book_cagr


def _bars(n: int, lo: float, hi: float, *, seed: int, start: str = "2021-01-04") -> pd.DataFrame:
    idx = pd.date_range(start, periods=n, freq="B", tz="UTC")
    rng = np.random.default_rng(seed)
    px = np.linspace(lo, hi, n) * np.exp(np.cumsum(rng.normal(0, 0.004, n)))
    eps = np.abs(px) * 0.002 + 1e-4
    return pd.DataFrame(
        {"ts": idx, "open": px, "high": px + eps, "low": px - eps, "close": px, "volume": 1e6}
    )


def _book(n: int = 260) -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
    bars = {
        "AAA": _bars(n, 100.0, 118.0, seed=1),
        "BBB": _bars(n, 50.0, 54.0, seed=2),
        "CCC": _bars(n, 20.0, 26.0, seed=3),
    }
    close = pd.DataFrame({c: b.set_index("ts")["close"] for c, b in bars.items()})
    close.index = pd.DatetimeIndex(close.index).tz_localize(None)
    return bars, close


class TestVectorBookCagr:
    def test_flat_weights_no_fees_is_buyhold_blend(self) -> None:
        _, close = self._setup()
        w = pd.DataFrame(1.0 / 3.0, index=close.index, columns=close.columns)
        got = vector_book_cagr(w, close, fee_bps=0.0, periods_per_year=252)
        ret = close.pct_change(fill_method=None).fillna(0.0)
        net = (w.shift(1).fillna(0.0) * ret).sum(axis=1)
        want = compute_metrics((1 + net).cumprod(), periods_per_year=252).cagr
        assert got == pytest.approx(float(want))

    def test_fees_reduce_cagr(self) -> None:
        _, close = self._setup()
        w = monthly_long(close.pct_change(fill_method=None).rolling(20).std(), frac=0.34)
        free = vector_book_cagr(w, close, fee_bps=0.0, periods_per_year=252)
        paid = vector_book_cagr(w, close, fee_bps=25.0, periods_per_year=252)
        assert paid < free

    def test_per_column_fee_series_charges_each_leg_its_own_rate(self) -> None:
        # qs-k2rm: a mixed-market book (IC on cn.futures 0.5 bps + ETF on cn.stock 2.5 bps)
        _, close = self._setup()
        w = monthly_long(close.pct_change(fill_method=None).rolling(20).std(), frac=0.34)
        uniform = vector_book_cagr(w, close, fee_bps=10.0, periods_per_year=252)
        series = vector_book_cagr(
            w, close, fee_bps=pd.Series(10.0, index=close.columns), periods_per_year=252
        )
        assert series == pytest.approx(uniform)
        cheap_one = pd.Series({"AAA": 0.0, "BBB": 10.0, "CCC": 10.0})
        assert vector_book_cagr(w, close, fee_bps=cheap_one, periods_per_year=252) > uniform

    def _setup(self) -> tuple[dict[str, pd.DataFrame], pd.DataFrame]:
        return _book()


class TestMixedMarketGate:
    def test_mixed_book_resolves_each_columns_yaml_fee_on_both_paths(self) -> None:
        pytest.importorskip("nautilus_trader")
        n = 120
        ic = _bars(n, 5000.0, 5200.0, seed=4)
        etf = _bars(n, 7.0, 7.3, seed=5)
        bars = {"IC2203.CCFX": ic, "510500.XSHG": etf}
        idx = pd.DatetimeIndex(ic["ts"]).tz_localize(None)
        w = pd.DataFrame({"IC2203.CCFX": 1.0, "510500.XSHG": 0.14}, index=idx)
        res = book_e2e_check(
            w,
            bars,
            market={"IC2203.CCFX": "cn.futures", "510500.XSHG": "cn.stock"},
            starting_balance=3_500_000.0,
        )
        # one deployment: 3 contracts + the ETF, then pure drift (no churn)
        by = res.book.fills.groupby("code")["qty"].sum()
        assert by["IC2203.CCFX"] == 600.0 and by["510500.XSHG"] % 100 == 0
        # vector side holds the full 1.14 target, the account only 3 contracts + the ETF
        assert np.isfinite(res.gap_bps)


class TestCurrencyGuard:
    """qs-2ytu.26: the gate refuses a foreign-quoted column before EITHER path runs, and hands
    the declaration (``currency`` / ``fx_translated``) on to the engine it calls."""

    class _Recorder:
        def __init__(self) -> None:
            self.kw: dict[str, object] | None = None

        def run(
            self, weights: pd.DataFrame, bars_by_code: dict, **kw: object
        ) -> BookBacktestResult:
            self.kw = kw
            close = pd.DataFrame({c: b.set_index("ts")["close"] for c, b in bars_by_code.items()})
            eq = pd.Series(1.0, index=close.index)
            return BookBacktestResult(
                equity=eq,
                fills=pd.DataFrame(columns=["ts", "code", "qty", "px"]),
                skipped=pd.DataFrame(columns=["ts", "code", "reason", "detail"]),
                constraints={},
                periods_per_year=252,
                metrics=compute_metrics(eq, periods_per_year=252),
            )

    def test_declared_local_listing_is_refused_before_the_engine_runs(self) -> None:
        bars, close = _book()
        w = pd.DataFrame(1.0 / 3.0, index=close.index, columns=close.columns)
        rec = self._Recorder()
        with pytest.raises(ValueError, match="fx_translated"):
            book_e2e_check(
                w,
                bars,
                market="us.stock",
                fee_bps=0.0,
                engine=rec,
                currency={"CCC": "CAD"},
                account_currency="USD",
            )
        assert rec.kw is None  # neither path ran

    def test_marker_passes_and_is_forwarded_to_the_engine(self) -> None:
        bars, close = _book()
        w = pd.DataFrame(1.0 / 3.0, index=close.index, columns=close.columns)
        rec = self._Recorder()
        book_e2e_check(
            w,
            bars,
            market="us.stock",
            fee_bps=0.0,
            engine=rec,
            currency={"CCC": "CAD"},
            account_currency="USD",
            fx_translated=True,
        )
        assert rec.kw is not None
        assert rec.kw["currency"] == {"CCC": "CAD"} and rec.kw["fx_translated"] is True

    def test_account_currency_builds_the_default_engine(self) -> None:
        pytest.importorskip("nautilus_trader")
        n = 60
        bars = {"510500.XSHG": _bars(n, 7.0, 7.3, seed=5)}
        idx = pd.DatetimeIndex(bars["510500.XSHG"]["ts"]).tz_localize(None)
        w = pd.DataFrame({"510500.XSHG": 0.5}, index=idx)
        ok = book_e2e_check(w, bars, market="cn.stock", account_currency="CNY")
        assert np.isfinite(ok.gap_bps)
        with pytest.raises(ValueError, match=r"510500\.XSHG"):
            book_e2e_check(w, bars, market="cn.stock", account_currency="USD")


class TestVerdictLogic:
    class _FakeEngine:
        """Injected in place of BookNautilusEngine: returns a canned equity curve."""

        def __init__(self, cagr: float, index: pd.DatetimeIndex) -> None:
            n = len(index)
            growth = (1.0 + cagr) ** (np.arange(n) / 252.0)
            eq = pd.Series(500_000.0 * growth, index=index)
            self._res = BookBacktestResult(
                equity=eq,
                fills=pd.DataFrame(columns=["ts", "code", "qty", "px"]),
                skipped=pd.DataFrame(columns=["ts", "code", "reason", "detail"]),
                constraints={},
                periods_per_year=252,
                metrics=compute_metrics(eq, periods_per_year=252),
            )

        def run(
            self, weights: pd.DataFrame, bars_by_code: dict, **kw: object
        ) -> BookBacktestResult:
            return self._res

    def test_small_gap_is_ok(self) -> None:
        bars, close = _book()
        w = pd.DataFrame(1.0 / 3.0, index=close.index, columns=close.columns)
        vec = vector_book_cagr(w, close, fee_bps=0.0, periods_per_year=252)
        fake = self._FakeEngine(vec + 0.001, pd.DatetimeIndex(close.index))  # +10bps/yr
        res = book_e2e_check(w, bars, market="us.stock", fee_bps=0.0, engine=fake)
        assert res.verdict == "ok"
        assert abs(res.gap_bps) < 50

    def test_large_gap_warns(self) -> None:
        bars, close = _book()
        w = pd.DataFrame(1.0 / 3.0, index=close.index, columns=close.columns)
        vec = vector_book_cagr(w, close, fee_bps=0.0, periods_per_year=252)
        fake = self._FakeEngine(vec - 0.05, pd.DatetimeIndex(close.index))  # -500bps/yr
        res = book_e2e_check(w, bars, market="us.stock", fee_bps=0.0, engine=fake)
        assert res.verdict == "warn"
        assert res.gap_bps < -200


class TestMeasurementSpan:
    """qs-6ig8: the book is measured over the weight panel's own index span -- bars outside
    it never reach either path, so a sub-window panel is not annualised over idle history."""

    class _Recorder:
        def __init__(self) -> None:
            self.bars: dict[str, pd.DataFrame] = {}

        def run(
            self, weights: pd.DataFrame, bars_by_code: dict, **kw: object
        ) -> BookBacktestResult:
            self.bars = bars_by_code
            close = pd.DataFrame({c: b.set_index("ts")["close"] for c, b in bars_by_code.items()})
            eq = pd.Series(1.0, index=close.index)
            return BookBacktestResult(
                equity=eq,
                fills=pd.DataFrame(columns=["ts", "code", "qty", "px"]),
                skipped=pd.DataFrame(columns=["ts", "code", "reason", "detail"]),
                constraints={},
                periods_per_year=252,
                metrics=compute_metrics(eq, periods_per_year=252),
            )

    def test_bars_outside_the_panel_span_reach_neither_path(self) -> None:
        bars, close = _book()
        w = pd.DataFrame(1.0 / 3.0, index=close.index[60:200], columns=close.columns)
        rec = self._Recorder()
        res = book_e2e_check(w, bars, market="us.stock", fee_bps=0.0, engine=rec)
        for b in rec.bars.values():
            t = pd.DatetimeIndex(b["ts"]).tz_localize(None)
            assert t.min() == w.index[0] and t.max() == w.index[-1] and len(b) == 140
        assert res.span == (w.index[0], w.index[-1])
        want = vector_book_cagr(w, close.loc[w.index], fee_bps=0.0, periods_per_year=252)
        assert res.vector_cagr == pytest.approx(want)

    def test_full_span_panel_is_unchanged(self) -> None:
        bars, close = _book()
        w = pd.DataFrame(1.0 / 3.0, index=close.index, columns=close.columns)
        w.iloc[:30] = 0.0  # warm-up rows inside the panel's own index still count as time
        rec = self._Recorder()
        res = book_e2e_check(w, bars, market="us.stock", fee_bps=0.0, engine=rec)
        assert all(len(b) == len(close) for b in rec.bars.values())
        want = vector_book_cagr(w, close, fee_bps=0.0, periods_per_year=252)
        assert res.vector_cagr == pytest.approx(want)

    def test_trim_handles_index_form_bars_and_drops_codes_left_empty(self) -> None:
        from quant.experiment.book_e2e import trim_bars_to_span

        bars, close = _book()
        idx_form = bars["AAA"].set_index("ts")
        late = _bars(10, 1.0, 2.0, seed=9, start="2030-01-01")
        lo, hi = close.index[10], close.index[19]
        out = trim_bars_to_span({"AAA": idx_form, "BBB": bars["BBB"], "LATE": late}, lo, hi)
        assert set(out) == {"AAA", "BBB"}
        assert len(out["AAA"]) == 10 and isinstance(out["AAA"].index, pd.DatetimeIndex)
        assert len(out["BBB"]) == 10 and list(out["BBB"].index) == list(range(10))


class TestRiskGateThreading:
    """qs-snpp: ``risk=`` opts the repo's own RiskManager INTO the default
    ``BookNautilusEngine`` this function builds; it is ignored when the caller supplies
    ``engine=`` directly (that engine's own construction already decided its risk gate)."""

    @pytest.fixture(autouse=True)
    def _need_nautilus(self) -> None:
        pytest.importorskip("nautilus_trader")

    def test_risk_gates_the_default_engine_and_the_denial_is_audited(self) -> None:
        from quant.execution.risk import RiskManager

        n = 60
        bars = {"AAA": _bars(n, 100.0, 118.0, seed=1)}
        idx = pd.DatetimeIndex(bars["AAA"]["ts"]).tz_localize(None)
        w = pd.DataFrame({"AAA": [1.0] * n}, index=idx)
        # a $500k book fully deployed into one name is a $500k opening trade; a 5%
        # max_position_pct caps a single trade at $25k -- the same order run_track's
        # live RiskManager.check() would also refuse.
        res = book_e2e_check(
            w, bars, market="us.stock", fee_bps=0.0, risk=RiskManager(max_position_pct=0.05)
        )
        assert len(res.book.fills) == 0
        denied = res.book.skipped[res.book.skipped["reason"] == "risk_denied"]
        assert "AAA" in set(denied["code"])

    def test_risk_is_ignored_when_engine_is_supplied_directly(self) -> None:
        from quant.execution.risk import RiskManager

        bars, close = _book()
        w = pd.DataFrame(1.0 / 3.0, index=close.index, columns=close.columns)
        vec = vector_book_cagr(w, close, fee_bps=0.0, periods_per_year=252)
        fake = TestVerdictLogic._FakeEngine(vec + 0.001, pd.DatetimeIndex(close.index))
        res = book_e2e_check(
            w,
            bars,
            market="us.stock",
            fee_bps=0.0,
            engine=fake,
            risk=RiskManager(max_position_pct=0.0),  # would deny everything, if it were used
        )
        assert res.book is fake._res  # untouched: `risk` never reached this engine


class TestExistingStrategiesWholeBook:
    """Framework before/after parity on real strategy shapes: the whole-book event run
    must land near the vectorized book (same weights, same closes, same fee basis)."""

    @pytest.fixture(autouse=True)
    def _need_nautilus(self) -> None:
        pytest.importorskip("nautilus_trader")

    @pytest.mark.parametrize("name", ["equal_weight", "low_vol", "momentum"])
    def test_whole_book_tracks_vectorized_book(self, name: str) -> None:
        bars, close = _book()
        if name == "equal_weight":
            w = pd.DataFrame(1.0 / 3.0, index=close.index, columns=close.columns)
        elif name == "low_vol":
            w = low_vol_long(close, lookback=30, frac=0.34)
        else:
            mom = close.pct_change(60, fill_method=None)
            w = monthly_long(mom, frac=0.34)
        res = book_e2e_check(w, bars, market="us.stock", fee_bps=0.0, starting_balance=10_000_000.0)
        assert np.isfinite(res.vector_cagr) and np.isfinite(res.e2e_cagr)
        # frictionless + $10M (granularity negligible): the two frameworks must agree
        # to within the fill-timing tolerance (measured: +47 / -4 / -3 bps)
        assert abs(res.gap_bps) <= 100
        assert res.verdict in ("ok", "warn")
        assert len(res.book.fills) > 0
