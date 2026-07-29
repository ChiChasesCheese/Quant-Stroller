"""PaperTrack framework — the spec, via synthetic data (zero network, zero mocks).

The framework generalizes ``research/paper_track.py``: a ``BookSpec`` (universe +
causal ``target_weights`` callback + rebalance ``Schedule`` + risk/cost knobs) is
replayed through the FULL execution loop (``LiveEngine.tick`` → ``PaperBroker``)
at one or more **mark points per bar** (open/close), reconciled against the
vectorized expected stream, and persisted as a deterministic, forward-extending
track under ``research/paper_track/<name>/``.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant.papertrack import BookSpec, Schedule, run_track
from quant.strategy.contract import ENTRY_INSET, EXIT_INSET, SessionAnchor, session_moment

#: The two-moment declaration ``mark_fields=("open", "close")`` used to express directly
#: (ADR-0011 decision 3, qs-ohjv: ``mark_fields`` is now derived FROM ``moments``, never
#: hand-set — see ``BookSpec.mark_fields``'s docstring). Same insets ``overnight_etf_book``
#: declares (open = exit, close = entry): these synthetic specs model the identical
#: close->open holding shape.
_OPEN_CLOSE_MOMENTS = (
    session_moment("us.stock", SessionAnchor.OPEN, inset=EXIT_INSET),
    session_moment("us.stock", SessionAnchor.CLOSE, inset=ENTRY_INSET),
)


def _ts(day: str) -> pd.Timestamp:
    return pd.Timestamp(day, tz="UTC")


def _close_panel(n_days: int = 90) -> pd.DataFrame:
    """Two deterministic drifting-price series on a business-day index."""
    idx = pd.bdate_range("2024-01-02", periods=n_days, tz="UTC")
    t = np.arange(n_days, dtype=float)
    return pd.DataFrame(
        {
            "AAA": 100.0 * (1.004 + 0.003 * np.sin(t / 5.0)).cumprod(),
            "BBB": 50.0 * (1.001 + 0.004 * np.cos(t / 7.0)).cumprod(),
        },
        index=idx,
    )


def _fixed_blend(
    panel: Mapping[str, pd.DataFrame], asof: pd.Timestamp, field: str
) -> dict[str, float]:
    """A trivially causal monthly book: constant 0.5/0.4 blend."""
    return {"AAA": 0.5, "BBB": 0.4}


def _frictionless_spec(tmp_path: Path, **overrides: object) -> BookSpec:
    kwargs: dict[str, object] = dict(
        name="synthetic_blend",
        market="us.stock",
        universe=("AAA", "BBB"),
        target_weights=_fixed_blend,
        schedule=Schedule.monthly(),
        initial_cash=1_000_000.0,
        max_position_pct=0.60,
        max_gross_exposure=1.0,
        slippage_bps=0.0,
        min_trade_notional=0.0,
        expected_fee_bps=0.0,
    )
    kwargs.update(overrides)
    return BookSpec(**kwargs)  # type: ignore[arg-type]


class TestRunTrackReplay:
    def test_live_engine_replay_matches_vectorized_stream_when_frictionless(
        self, tmp_path: Path
    ) -> None:
        spec = _frictionless_spec(tmp_path)
        panel = {"close": _close_panel()}
        res = run_track(spec, panel=panel, out_root=tmp_path)

        # both streams exist on the common mark index and agree closely — but not
        # to float precision any more: qs-6b3 mandatory board-lot rounding (lot=1
        # for us.stock) leaves a small, real, permanent cash-drag gap vs the
        # continuous-weight vectorized stream even with zero cost/slippage. That
        # gap is exactly the capital-granularity reality this ticket exists to
        # surface, not a regression to paper over.
        aligned = pd.concat(
            [res.live_returns.rename("live"), res.expected_returns.rename("paper")], axis=1
        ).dropna()
        assert len(aligned) > 50
        assert np.allclose(aligned["live"], aligned["paper"], atol=1e-5)
        assert res.reconcile.correlation > 0.9999
        assert abs(res.reconcile.mean_drift) < 2e-4


class TestReplayClock:
    """The replay must drive the engine (and thus RiskManager) on simulated bar
    time via ``tick(now=...)`` — never on wall clock."""

    @staticmethod
    def _spy_tick_now(monkeypatch: pytest.MonkeyPatch) -> list[pd.Timestamp | None]:
        from quant.execution.engine import LiveEngine

        seen: list[pd.Timestamp | None] = []
        orig_tick = LiveEngine.tick

        def spy(self, marks, targets, locked=None, now=None, **kwargs):  # type: ignore[no-untyped-def]
            seen.append(now)
            return orig_tick(self, marks, targets, locked=locked, now=now, **kwargs)

        monkeypatch.setattr(LiveEngine, "tick", spy)
        return seen

    def test_engine_ticks_on_the_bar_clock_not_wall_clock(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen = self._spy_tick_now(monkeypatch)
        panel = {"close": _close_panel(n_days=10)}
        run_track(_frictionless_spec(tmp_path), panel=panel, out_root=None)
        assert seen == list(panel["close"].index)

    def test_naive_panel_dates_reach_the_engine_utc_aware(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen = self._spy_tick_now(monkeypatch)
        naive = _close_panel(n_days=10)
        naive.index = naive.index.tz_localize(None)
        run_track(_frictionless_spec(tmp_path), panel={"close": naive}, out_root=None)
        # risk.check does datetime arithmetic against its deque: a naive asof must
        # be UTC-localized at the call site, never passed through as-is
        assert all(ts is not None and ts.tzinfo is not None for ts in seen)
        assert [ts.tz_localize(None) for ts in seen if ts is not None] == list(naive.index)


def _overnight_weights(
    panel: Mapping[str, pd.DataFrame], asof: pd.Timestamp, field: str
) -> dict[str, float]:
    """Hold-overnight book: full targets at every close, flat at every open."""
    if field == "open":
        return {}
    return {"AAA": 0.5}


def _open_close_panel(n_days: int = 30) -> dict[str, pd.DataFrame]:
    idx = pd.bdate_range("2024-01-02", periods=n_days, tz="UTC")
    t = np.arange(n_days, dtype=float)
    close = pd.DataFrame({"AAA": 100.0 * (1.003 + 0.002 * np.sin(t / 3.0)).cumprod()}, index=idx)
    # opens gap up/down vs the prior close in a deterministic pattern
    gap = pd.Series(1.002 + 0.001 * np.cos(t / 4.0), index=idx)
    open_ = close.mul(gap, axis=0).shift(1)
    open_.iloc[0] = close.iloc[0] * 0.999
    return {"open": open_, "close": close}


class TestOvernightBook:
    def test_overnight_book_flattens_at_open_tick_and_rebuilds_at_close_tick(
        self, tmp_path: Path
    ) -> None:
        spec = BookSpec(
            name="synthetic_overnight",
            market="us.stock",
            universe=("AAA",),
            target_weights=_overnight_weights,
            schedule=Schedule.daily(fields=("open", "close")),
            moments=_OPEN_CLOSE_MOMENTS,
            max_position_pct=0.60,
            max_gross_exposure=1.0,
            slippage_bps=0.0,
            min_trade_notional=0.0,
            expected_fee_bps=0.0,
        )
        panel = _open_close_panel()
        res = run_track(spec, panel=panel, out_root=tmp_path)

        eq = res.equity  # MultiIndex (ts, mark)
        dates = panel["close"].index
        for i in range(1, len(dates)):
            held_overnight = (eq[(dates[i], "open")] - eq[(dates[i - 1], "close")]) / eq[
                (dates[i - 1], "close")
            ]
            overnight_ret = 0.5 * (panel["open"].iloc[i, 0] / panel["close"].iloc[i - 1, 0] - 1.0)
            # position is ON between close and next open... (abs=1e-6, not 1e-12:
            # qs-6b3 mandatory whole-share rounding leaves a tiny real granularity
            # gap vs the continuous 0.5-weight formula, even frictionless)
            assert held_overnight == pytest.approx(overnight_ret, abs=1e-6)
            # ...and OFF between open and close of the same day (flat intraday)
            assert eq[(dates[i], "close")] == pytest.approx(eq[(dates[i], "open")], abs=1e-6)

    def test_overnight_expected_stream_books_only_the_close_to_open_leg(
        self, tmp_path: Path
    ) -> None:
        spec = BookSpec(
            name="synthetic_overnight",
            market="us.stock",
            universe=("AAA",),
            target_weights=_overnight_weights,
            schedule=Schedule.daily(fields=("open", "close")),
            moments=_OPEN_CLOSE_MOMENTS,
            max_position_pct=0.60,
            max_gross_exposure=1.0,
            slippage_bps=0.0,
            min_trade_notional=0.0,
            expected_fee_bps=0.0,
        )
        panel = _open_close_panel()
        res = run_track(spec, panel=panel, out_root=tmp_path)

        # frictionless: live and expected agree tick-for-tick on the mark sequence,
        # modulo qs-6b3 mandatory whole-share rounding (a real, small granularity
        # gap vs the continuous-weight vectorized stream — not float noise).
        aligned = pd.concat(
            [res.live_returns.rename("live"), res.expected_returns.rename("paper")], axis=1
        ).dropna()
        assert np.allclose(aligned["live"], aligned["paper"], atol=1e-6)
        # intraday (open -> close) legs carry exactly zero weight in the paper stream
        intraday = aligned.xs("close", level="mark")["paper"].iloc[1:]
        assert np.allclose(intraday, 0.0, atol=1e-12)
        # overnight (close -> open) legs book the anomaly's return
        overnight = aligned.xs("open", level="mark")["paper"]
        assert (overnight.abs() > 0).any()


class TestUsDiversifiedBook:
    def test_blend_gives_half_gross_to_lowest_vol_and_half_to_momentum_winner(self) -> None:
        from quant.papertrack.books import us_diversified_book

        spec = us_diversified_book(universe=("AAA", "BBB", "CCC", "DDD"))
        idx = pd.bdate_range("2023-01-02", periods=260, tz="UTC")
        t = np.arange(260, dtype=float)
        panel = {
            "close": pd.DataFrame(
                {
                    "AAA": np.full(260, 100.0),  # zero vol, zero momentum
                    "BBB": 100.0 * 1.003**t,  # the 12-1 momentum winner
                    "CCC": 100.0 + 5.0 * np.sin(t / 3.0),  # noisy, flat
                    "DDD": 100.0 + 7.0 * np.cos(t / 5.0),  # noisier, flat
                },
                index=idx,
            )
        }
        w = spec.target_weights(panel, idx[-1], "close")
        assert w is not None
        # frac=0.3 of 4 names -> 1 per sleeve: AAA (low-vol) and BBB (momentum),
        # half the book each, renormalized to gross 0.9
        assert w["AAA"] == pytest.approx(0.45)
        assert w["BBB"] == pytest.approx(0.45)
        assert set(w) == {"AAA", "BBB"}

    def test_blend_keeps_current_targets_during_warmup(self) -> None:
        from quant.papertrack.books import us_diversified_book

        spec = us_diversified_book(universe=("AAA", "BBB"))
        idx = pd.bdate_range("2024-01-02", periods=50, tz="UTC")
        panel = {"close": pd.DataFrame({"AAA": 100.0, "BBB": 100.0}, index=idx)}
        # < MOM_LB + MOM_SKIP bars of history -> no signal yet -> None (keep targets)
        assert spec.target_weights(panel, idx[-1], "close") is None


class TestOvernightEtfBook:
    @staticmethod
    def _panel(n_days: int = 60) -> dict[str, pd.DataFrame]:
        """UP gaps up 20bps overnight every day; DN gaps down 20bps."""
        idx = pd.bdate_range("2024-01-02", periods=n_days, tz="UTC")
        close_up = pd.Series(100.0 * 1.001 ** np.arange(n_days), index=idx)
        close_dn = pd.Series(100.0 * 0.999 ** np.arange(n_days), index=idx)
        open_up = close_up.shift(1) * 1.002
        open_dn = close_dn.shift(1) * 0.998
        open_up.iloc[0], open_dn.iloc[0] = 100.0, 100.0
        return {
            "open": pd.DataFrame({"UP": open_up, "DN": open_dn}),
            "close": pd.DataFrame({"UP": close_up, "DN": close_dn}),
        }

    def test_close_tick_holds_only_names_with_positive_overnight_momentum(self) -> None:
        from quant.papertrack.books import overnight_etf_book

        spec = overnight_etf_book(universe=("UP", "DN"), window=40, gross=0.95)
        panel = self._panel()
        w = spec.target_weights(panel, panel["close"].index[-1], "close")
        # per-name slot is gross / N_universe (the promoted equal-slot accounting)
        assert w == {"UP": pytest.approx(0.475)}

    def test_open_tick_always_flattens(self) -> None:
        from quant.papertrack.books import overnight_etf_book

        spec = overnight_etf_book(universe=("UP", "DN"), window=40)
        panel = self._panel()
        assert spec.target_weights(panel, panel["close"].index[-1], "open") == {}

    def test_close_tick_keeps_targets_during_warmup(self) -> None:
        from quant.papertrack.books import overnight_etf_book

        spec = overnight_etf_book(universe=("UP", "DN"), window=40)
        panel = self._panel(n_days=20)  # < window bars of overnight history
        assert spec.target_weights(panel, panel["close"].index[-1], "close") is None


class TestPersistence:
    def test_run_writes_the_three_piece_track_set(self, tmp_path: Path) -> None:
        spec = _frictionless_spec(tmp_path)
        res = run_track(spec, panel={"close": _close_panel()}, out_root=tmp_path)

        assert res.out_dir == tmp_path / spec.name
        assert (res.out_dir / "equity.csv").exists()
        assert (res.out_dir / "reconcile.txt").exists()
        targets = sorted(res.out_dir.glob("target_*.csv"))
        assert len(targets) == 1
        # the target file carries the LATEST non-flat rebalance weights
        tw = pd.read_csv(targets[0], index_col="symbol")["weight"]
        assert tw["AAA"] == pytest.approx(0.5)
        assert tw["BBB"] == pytest.approx(0.4)
        # reconcile.txt names the book and carries the reconcile keys
        text = (res.out_dir / "reconcile.txt").read_text()
        assert f"book={spec.name}" in text
        assert "reconcile.mean_drift=" in text

    def test_rerunning_the_same_window_is_byte_identical(self, tmp_path: Path) -> None:
        spec = _frictionless_spec(tmp_path)
        panel = {"close": _close_panel()}
        res1 = run_track(spec, panel=panel, out_root=tmp_path)
        assert res1.out_dir is not None
        first = {p.name: p.read_bytes() for p in res1.out_dir.iterdir()}

        res2 = run_track(spec, panel=panel, out_root=tmp_path)
        assert res2.out_dir is not None
        second = {p.name: p.read_bytes() for p in res2.out_dir.iterdir()}
        assert first == second

    def test_extending_end_appends_to_equity_history_without_rewriting_it(
        self, tmp_path: Path
    ) -> None:
        spec = _frictionless_spec(tmp_path)
        full = _close_panel(n_days=90)
        run_track(spec, panel={"close": full.iloc[:70]}, out_root=tmp_path)
        short_bytes = (tmp_path / spec.name / "equity.csv").read_bytes()

        run_track(spec, panel={"close": full}, out_root=tmp_path)
        long_bytes = (tmp_path / spec.name / "equity.csv").read_bytes()
        # the shorter track is a byte-prefix of the extended one: history untouched
        assert long_bytes.startswith(short_bytes)
        assert len(long_bytes) > len(short_bytes)


class TestSchedule:
    def test_monthly_fires_at_first_close_mark_of_a_new_month(self) -> None:
        sched = Schedule.monthly()
        # very first bar of the track (no previous bar) -> fires
        assert sched.fires(None, _ts("2024-01-03"), "close")
        # same month as the previous bar -> silent
        assert not sched.fires(_ts("2024-01-03"), _ts("2024-01-04"), "close")
        # first bar of February -> fires
        assert sched.fires(_ts("2024-01-31"), _ts("2024-02-01"), "close")
        # only at its own mark field, never at other marks of the bar
        assert not sched.fires(_ts("2024-01-31"), _ts("2024-02-01"), "open")

    def test_daily_fires_every_bar_at_each_of_its_mark_fields(self) -> None:
        sched = Schedule.daily(fields=("open", "close"))
        assert sched.fires(_ts("2024-01-03"), _ts("2024-01-04"), "open")
        assert sched.fires(_ts("2024-01-03"), _ts("2024-01-04"), "close")
        # a field outside the schedule's marks never fires
        assert not sched.fires(_ts("2024-01-03"), _ts("2024-01-04"), "high")

    def test_weekly_fires_at_first_bar_of_a_new_iso_week(self) -> None:
        sched = Schedule.weekly()
        # Fri 2024-01-05 -> Mon 2024-01-08 crosses the ISO-week boundary
        assert sched.fires(_ts("2024-01-05"), _ts("2024-01-08"), "close")
        # Mon -> Tue of the same week is silent
        assert not sched.fires(_ts("2024-01-08"), _ts("2024-01-09"), "close")

    def test_unknown_freq_raises(self) -> None:
        sched = Schedule(freq="Q", fields=("close",))
        with pytest.raises(ValueError, match="unknown schedule freq"):
            sched.fires(_ts("2024-01-03"), _ts("2024-04-01"), "close")


class _StubBarStore:
    """Minimal BarStore stand-in: ``read_bars`` only, keyed by ``str(Symbol)``."""

    def __init__(self, bars: Mapping[str, pd.DataFrame]) -> None:
        self._bars = bars

    def read_bars(
        self,
        symbol: object,
        timeframe: str,
        start: object = None,
        end: object = None,
    ) -> pd.DataFrame:
        return self._bars.get(str(symbol), pd.DataFrame()).copy()


class TestLoadFieldPanels:
    def test_drops_empty_symbols_and_slices_the_requested_window(self) -> None:
        from quant.papertrack.track import load_field_panels

        idx = pd.bdate_range("2024-01-02", periods=5, tz="UTC")
        aaa = pd.DataFrame(
            {
                "ts": idx,
                "open": np.linspace(99.0, 103.0, 5),
                "high": np.linspace(100.0, 104.0, 5),
                "low": np.linspace(98.0, 102.0, 5),
                "close": np.linspace(99.5, 103.5, 5),
                "volume": np.full(5, 1_000.0),
            }
        )
        store = _StubBarStore(
            {
                "us.stock.AAA": aaa,
                "us.stock.BBB": pd.DataFrame(),  # no bars -> dropped
            }
        )
        spec = BookSpec(
            name="panel_load",
            market="us.stock",
            universe=("AAA", "BBB"),
            target_weights=_fixed_blend,
            schedule=Schedule.monthly(),
            moments=_OPEN_CLOSE_MOMENTS,
        )
        panels = load_field_panels(
            spec,
            start=pd.Timestamp("2024-01-03", tz="UTC").to_pydatetime(),
            end=pd.Timestamp("2024-01-05", tz="UTC").to_pydatetime(),
            store=store,  # type: ignore[arg-type]
        )
        assert set(panels) == {"open", "close"}
        assert list(panels["close"].columns) == ["AAA"]
        assert panels["close"].index.min() >= pd.Timestamp("2024-01-03", tz="UTC")
        assert panels["close"].index.max() <= pd.Timestamp("2024-01-05", tz="UTC")
        assert (
            panels["open"]["AAA"].tolist()
            == aaa.set_index("ts").loc[panels["close"].index, "open"].tolist()
        )


class TestRunTrackInputs:
    def test_requires_panel_or_store_window(self, tmp_path: Path) -> None:
        spec = _frictionless_spec(tmp_path)
        with pytest.raises(ValueError, match="pre-built panel or"):
            run_track(spec, out_root=None)


def _crash_then_flat_panel(n_days: int = 90) -> pd.DataFrame:
    """Flat 100 for the first ~3 weeks, then a sharp -30% crash, then flat."""
    idx = pd.bdate_range("2024-01-02", periods=n_days, tz="UTC")
    prices = np.full(n_days, 100.0)
    prices[15:] = 70.0
    return pd.DataFrame({"AAA": prices}, index=idx)


def _step_up_then_exit(
    panel: Mapping[str, pd.DataFrame], asof: pd.Timestamp, field: str
) -> dict[str, float]:
    """Jan: enter 0.5. Feb: try to increase to 0.9 (post-crash -> should get locked).
    Mar+: flatten (exit must still work even while locked)."""
    if asof.month == 1:
        return {"AAA": 0.5}
    if asof.month == 2:
        return {"AAA": 0.9}
    return {"AAA": 0.0}


class TestRunTrackProtection:
    def test_manager_blocks_post_crash_entry_increase_but_allows_exit(self, tmp_path: Path) -> None:
        """qs-jl1: run_track (papertrack's own production entrypoint — there is no
        separate flow wrapper the way daily_flow wraps the book path) must accept
        the SAME ProtectionManager wiring the book path now has. The replay's own
        incrementally-built equity curve (not a single-point fallback) gives
        MaxDrawdownStop real multi-tick history within one call."""
        from datetime import timedelta

        from quant.execution.protections import MaxDrawdownStop, ProtectionManager

        spec = BookSpec(
            name="synthetic_crash",
            market="us.stock",
            universe=("AAA",),
            target_weights=_step_up_then_exit,
            schedule=Schedule.monthly(),
            initial_cash=1_000_000.0,
            max_position_pct=0.95,
            max_gross_exposure=1.0,
            slippage_bps=0.0,
            min_trade_notional=0.0,
            expected_fee_bps=0.0,
        )
        mgr = ProtectionManager(
            [
                MaxDrawdownStop(
                    max_drawdown=0.08, lookback=timedelta(days=45), lock=timedelta(days=20)
                )
            ]
        )
        panel = {"close": _crash_then_flat_panel()}
        res = run_track(spec, panel=panel, out_root=tmp_path, manager=mgr)

        # ``weights`` records the *desired* (pre-lock) target, not the locked
        # outcome — the real proof is in the fills: Feb's attempted increase to
        # 0.9 must be BLOCKED (locked -> skipped, never reaches the broker), so
        # NO fill lands in February; March's exit-to-zero must still fill despite
        # the still-active lock (protections always allow reductions/exits).
        fills_by_month = {pd.Timestamp(f.ts).month for f in res.fills if f.ts is not None}
        assert 1 in fills_by_month  # January entry filled
        assert 2 not in fills_by_month  # February increase BLOCKED
        assert 3 in fills_by_month  # March exit still filled

    def test_manager_none_is_backward_compatible_default(self, tmp_path: Path) -> None:
        """No manager= -> identical to pre-qs-jl1 behavior (no locks at all)."""
        spec = _frictionless_spec(tmp_path)
        panel = {"close": _close_panel()}
        res = run_track(spec, panel=panel, out_root=tmp_path)
        assert len(res.live_returns) > 50

    def test_manager_survives_a_tz_naive_panel_index(self, tmp_path: Path) -> None:
        """Regression: the CN books (``research/paper_track_zz1000.py``,
        ``research/cn_papertrack_extend.py``) localize their close panel to a
        tz-naive index before calling ``run_track``. ``_replay`` used to build
        ``ProtectionContext(now=...)`` from a separately UTC-forced ``now``
        while ``eq``'s own index kept the panel's original (naive) ``asof`` —
        so ``MaxDrawdownStop.evaluate``'s ``eq.index >= ctx.now - lookback``
        raised ``TypeError: Cannot compare tz-naive and tz-aware datetime-like
        objects`` the first time the lookback window was non-empty. Found
        re-running the v0.5 paper-tracks through the now-mandatory
        ``default_live_protections()`` wiring (qs-jl1) — every tz-naive-panel
        book crashed on tick 2+. Fixed by keying ``ctx.now`` off ``asof``
        (matching ``eq``'s own convention) instead of the RiskManager-only
        forced-UTC ``now``."""
        from datetime import timedelta

        from quant.execution.protections import MaxDrawdownStop, ProtectionManager

        spec = _frictionless_spec(tmp_path)
        naive = _close_panel(n_days=10)
        naive.index = naive.index.tz_localize(None)
        mgr = ProtectionManager(
            [MaxDrawdownStop(max_drawdown=0.5, lookback=timedelta(days=45), lock=timedelta(days=5))]
        )
        # must not raise
        res = run_track(spec, panel={"close": naive}, out_root=tmp_path, manager=mgr)
        assert len(res.live_returns) > 5


def test_cn_pead_book_callback_surfaces_the_long_leg() -> None:
    """The one assertion tests/alpha/test_cn_pead_book.py does not carry: the book
    callback's latest rebalance row holds the long top-surprise leg (the alpha-side
    callback test only checks the -1.0 index hedge leg)."""
    from quant.papertrack.cn_pead import cn_pead_neutral_book, pead_neutral_weights

    idx = pd.date_range("2026-01-30", "2026-03-31", freq="B", tz="UTC")
    close = pd.DataFrame(100.0, index=idx, columns=["000001", "000002", "INDEX"])
    guidance = pd.DataFrame(
        {
            "code": ["000001", "000002"],
            "end_date": pd.to_datetime(["2026-03-31"] * 2),
            "pub_date": pd.to_datetime(["2026-02-10"] * 2),
            "profit_ratio_min": [80.0, 5.0],
            "profit_ratio_max": [100.0, 15.0],
        }
    )
    w = pead_neutral_weights(close, guidance, frac=0.5, index_col="INDEX")
    book = cn_pead_neutral_book(w, universe=tuple(close.columns))
    late = book.target_weights({"close": close}, pd.Timestamp("2026-02-27", tz="UTC"), "close")
    assert late is not None
    assert late["000001"] > 0
