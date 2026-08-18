"""v0.7 full-chain acceptance e2e — one synthetic universe through every seam landed today.

Each seam already has its own unit tests (``tests/experiment/test_cadence_invariance.py``,
``tests/backtest/test_cost_model_minute.py``, ``tests/execution/test_risk_trading_state.py``,
``tests/risk/test_risk_router.py``, ...). This file does NOT re-litigate any of those — it wires
the SAME primitives together on one hermetic synthetic universe and asserts the seams AGREE WITH
EACH OTHER, the thing no single unit test can see:

    synthetic raw bars (fine "1m"-shaped cadence, one real 2:1 split)
      -> panel construction (daily view, adjustment_scale via #587's raw_adjustment_scale lookup)
      -> audit_panels (must pass; the un-adjusted panel must FAIL — proves the fixture is real)
      -> BookSpec (moments declared directly, #589) + certify_book (test-local sanctioned table)
      -> replay_decisions x2 (determinism) + daily-native vs 1m-aggregated diff (#588, on a real
         composed book rather than the registry's own fixtures)
      -> run_track (papertrack/LiveEngine) on the SAME panel: its recorded target-weight sequence
         must be the SAME decisions replay_decisions computed (same source, not just same shape)
      -> RiskManager full gate battery wired to the certified book's own risk knobs: opening a
         short past the cap is rejected (#592), a drawdown trip latches to REDUCING and rejects
         opening while still passing a close (#591), and a limit far outside the price band is
         rejected
      -> cost cadence (#590): the certified book's own market/scenario, daily vs minute tier

Hermetic, zero network: every bar and every lake parquet row is authored in-process. Runtime
budget: the whole file must stay well under 60s (CI-friendly) — nothing here touches a real
BarStore or the fornax lake.

Any assertion below that fails is a REAL cross-seam finding, not a fixture bug to paper over —
per the acceptance mandate, a discovered inconsistency gets reported, not massaged into passing.

**qs-6yyk.22 note.** The panel-construction step above used to be a single call into the shared
cadence-generic primitive ``quant.data.panel_view.panel_view`` (+ its
``eodhd_adjustment_scale`` helper). That primitive was retired — zero production callers ever
wired to it (design record: ``docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract
.md``). This file's actual claim was never "panel_view exists" — it is that
``audit_panels``/``BookSpec``/``replay_decisions``/``run_track``/``RiskManager``/``cost_bps``
agree with each other on one real, adjusted, cross-cadence-consistent panel, which is still true
and still worth guarding. So :func:`_local_panel_view` / :func:`_local_adjustment_scale` below
reproduce the same as-of + scale-lookup + rescale computation as test-local fixture helpers,
composed from the ``src/`` primitives that DID survive the retirement
(``quant.data.raw.raw_adjustment_scale`` for the lookup, ``quant.data.panel._rescale_prices`` for
the rescale) — same data shape/index/tz fed downstream. No test case here was deleted: every one
of them asserts on a still-live seam (audit_panels / certify_book / replay_decisions / run_track
/ RiskManager / cost_bps), never on panel_view's own retired implementation.
"""

from __future__ import annotations

import datetime as dt
import math
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from quant.core.cadence import Cadence
from quant.core.cost_model import cost_bps
from quant.core.symbols import Symbol
from quant.core.types import Account, Order, OrderSide, OrderType, Position
from quant.data.panel import _rescale_prices
from quant.data.quality import Severity, audit_panels
from quant.data.raw import raw_adjustment_scale
from quant.execution.risk import RiskManager, TradingState
from quant.experiment.replay_decisions import diff_sequences, replay_decisions
from quant.papertrack.spec import BookSpec, Schedule
from quant.papertrack.track import run_track
from quant.strategy.contract import SessionAnchor, SessionMoment, certify_tradable, session_moment

_MARKET = "us.stock"
_CODES = ("SPLITCO", "STEADYCO", "GROCO")
_N_DAYS = 40
_SPLIT_IDX = 18  # SPLITCO's split is effective starting this trading day
# Textbook split ratios are exact rationals (2/1, 3/2...); this fixture uses a hair over 2:1
# (2.2x) so the raw day-of-split return safely and unambiguously clears audit_panels' 50%
# phantom-move threshold despite this fixture's own continuous upward drift (an exact 2.0x
# split return magnitude gets DILUTED below 0.50 by one day's worth of trend growth — verified
# numerically, not assumed: at 2.0x the fixture's own split-day return is -0.4919, just under
# the >= 0.50 gate). What is under test is the AS-TRADED discontinuity itself, not calibration
# to one specific corporate action's exact ratio.
_SPLIT_RATIO = 2.2
_WARMUP = 6  # target_weights' own trailing-return lookback


# --------------------------------------------------------------------- synthetic price paths


def _trend(seed: int, base: float, n: int) -> list[float]:
    """Deterministic, per-``seed`` smooth trend + oscillation — no real randomness, so the
    momentum ranking in ``_target_weights`` below actually differentiates the three codes
    instead of hitting only the tie/warm-up branch, and the whole fixture is bit-reproducible."""
    return [
        base + 0.35 * t + 0.04 * base * math.sin(2 * math.pi * (t + seed * 6) / 19)
        for t in range(n)
    ]


def _splitco_raw_close(n: int) -> list[float]:
    """SPLITCO's AS-TRADED close: a smooth economic trend, scaled up by ``_SPLIT_RATIO`` before
    the split, effective at ``_SPLIT_IDX`` — the vendor ``adjusted_close/close`` ratio the #587
    lookup returns is ``1/_SPLIT_RATIO`` pre-split / 1.0 post-split (see ``_SPLIT_RATIO``'s own
    comment for why a continuously-trending price needs a hair over the textbook 2:1)."""
    adj = _trend(seed=0, base=60.0, n=n)
    return [v * (_SPLIT_RATIO if t < _SPLIT_IDX else 1.0) for t, v in enumerate(adj)]


# --------------------------------------------------------------------------------- bar fixtures


def _instant(day: pd.Timestamp, at: dt.time, tz: ZoneInfo) -> pd.Timestamp:
    """The exact UTC instant a session moment occurs on ``day`` — same construction
    :func:`_project_instants` (below) uses internally, mirrored here (not imported: a test
    module reaching into another test module's private helpers is more fragile than four lines
    of timestamp arithmetic) so a fine-bar "real" row lands exactly on
    :func:`_local_panel_view`'s own query."""
    local = dt.datetime.combine(day.date(), at).replace(tzinfo=tz)
    return pd.Timestamp(local.astimezone(dt.UTC))


def _offset_time(at: dt.time, minutes: int) -> dt.time:
    base = dt.datetime.combine(dt.date.today(), at) - dt.timedelta(minutes=minutes)
    return base.time()


def _trading_days(n_days: int, start: str = "2024-01-02") -> pd.DatetimeIndex:
    return pd.date_range(start, periods=n_days, freq="D")


# ------------------------------------------------------------------------ panel construction
#
# The retired ``quant.data.panel_view`` module's as-of + adjustment-scale algorithm, reproduced
# here as test-local fixture helpers — see the module docstring's "qs-6yyk.22 note" for why.
# Composed from the two ``src/`` primitives that survived the retirement: the scale LOOKUP
# (``quant.data.raw.raw_adjustment_scale``) and the price RESCALE
# (``quant.data.panel._rescale_prices``, still used in production by
# ``quant.data.panel.us_ohlcv_panels``/``_raw_basket_panels``).


def _day_grid(bars: dict[Symbol, pd.DataFrame]) -> pd.DatetimeIndex:
    """Every calendar day any symbol has a bar on, sorted — the panel's row axis."""
    days: set[pd.Timestamp] = set()
    for frame in bars.values():
        if frame.empty:
            continue
        days.update(pd.DatetimeIndex(frame["ts"]).normalize())
    return pd.DatetimeIndex(sorted(days), name="ts")


def _project_instants(days: pd.DatetimeIndex, moment: SessionMoment) -> pd.DatetimeIndex:
    """The concrete UTC instant ``moment`` occurs at, on each day in ``days``."""
    instants = [
        dt.datetime.combine(day.date(), moment.at).replace(tzinfo=moment.tz).astimezone(dt.UTC)
        for day in days
    ]
    return pd.DatetimeIndex(instants)


def _asof_series(
    days: pd.DatetimeIndex, instants: pd.DatetimeIndex, frame: pd.DataFrame, field: str
) -> pd.Series:
    """The value of ``field`` visible at each ``instants[i]`` — the last bar with
    ``ts <= instants[i]``; ``NaN`` where no bar has closed yet by that instant."""
    ts_index = pd.DatetimeIndex(frame["ts"])
    pos = ts_index.searchsorted(instants, side="right") - 1
    values = frame[field].to_numpy()
    out = np.full(len(days), np.nan, dtype="float64")
    visible = pos >= 0
    out[visible] = values[pos[visible]]
    return pd.Series(out, index=days)


def _scale_frame(
    adjustment_scale: dict[Symbol, pd.Series], days: pd.DatetimeIndex, codes: list[Symbol]
) -> pd.DataFrame:
    """Reshape the per-symbol ``adjustment_scale`` series into the (day x code) frame
    :func:`quant.data.panel._rescale_prices` expects."""
    columns: dict[str, pd.Series] = {}
    for sym in codes:
        series = adjustment_scale.get(sym)
        if series is None:
            continue
        idx = pd.DatetimeIndex(series.index)
        idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
        columns[sym.code] = pd.Series(series.to_numpy(), index=idx.normalize())
    if not columns:
        return pd.DataFrame(index=days)
    return pd.DataFrame(columns).reindex(index=days)


def _local_panel_view(
    bars: dict[Symbol, pd.DataFrame],
    moments: tuple[SessionMoment, ...],
    fields: tuple[str, ...],
    *,
    adjustment_scale: dict[Symbol, pd.Series] | None = None,
) -> dict[str, pd.DataFrame]:
    """Test-local stand-in for the retired ``panel_view`` — one row per day any symbol has a bar
    on, one column per symbol, each cell the last bar's ``field`` value at or before that day's
    governing-moment instant; optionally rescaled by a per-(symbol, trading day) adjustment
    factor. Same construction, same output shape (qs-6yyk.22) — this fixture's book only ever
    declares a single CLOSE moment, so (unlike the retired primitive) there is no multi-moment
    field-to-moment routing to reproduce."""
    assert len(moments) == 1, "this fixture's book declares a single CLOSE moment"
    moment = moments[0]
    days = _day_grid(bars)
    if days.empty:
        return {f: pd.DataFrame() for f in fields}
    codes = sorted(bars, key=str)
    sorted_bars = {
        sym: frame.sort_values("ts").reset_index(drop=True) for sym, frame in bars.items()
    }
    instants = _project_instants(days, moment)
    out: dict[str, pd.DataFrame] = {
        field: pd.DataFrame(
            {sym.code: _asof_series(days, instants, sorted_bars[sym], field) for sym in codes},
            index=days,
        )
        for field in fields
    }
    if adjustment_scale is not None:
        scale = _scale_frame(adjustment_scale, days, codes)
        out = {field: _rescale_prices(out[field], scale, field) for field in out}
    return out


def _local_adjustment_scale(
    symbols: list[Symbol], *, exchange: str = "US", root: Path | str | None = None
) -> dict[Symbol, pd.Series]:
    """Test-local stand-in for the retired ``eodhd_adjustment_scale`` — a thin per-symbol wrapper
    over the still-live ``quant.data.raw.raw_adjustment_scale`` lookup."""
    out: dict[Symbol, pd.Series] = {}
    for sym in symbols:
        scale = raw_adjustment_scale(exchange, sym.code, root=root)
        if not scale.empty:
            out[sym] = scale
    return out


def _symbol_bars(
    days: pd.DatetimeIndex, moment: SessionMoment, raw_close: list[float]
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One symbol's (native-daily, "1m"-shaped-fine) AS-TRADED bar pair, single CLOSE moment.

    Daily: one row/day at UTC midnight, every OHLC field set to that day's raw close (single
    moment governs every field, so open==close and the panel-level basis-consistency audit never
    flags a phantom overnight gap — the only thing under test here is the split, not basis drift).
    Fine: two rows/day — a DECOY a few minutes before the moment's own instant (a distinctly
    wrong value) and the REAL row exactly at it — proving the daily VIEW :func:`_local_panel_view`
    builds off these fine bars reads the as-of rule correctly rather than "whatever row is nearby"
    (same discipline tests/experiment/test_cadence_invariance.py's ``_synth_bars`` established).
    """
    daily_rows: list[dict[str, object]] = []
    fine_rows: list[dict[str, object]] = []
    decoy_at = _offset_time(moment.at, 4)
    for i, day in enumerate(days):
        val = raw_close[i]
        vol = 1_000.0 + 2.0 * i  # slow drift, never a spike -> no volume corroboration anywhere
        daily_rows.append(
            {
                "ts": pd.Timestamp(day.date(), tz="UTC"),
                "open": val,
                "high": val,
                "low": val,
                "close": val,
                "volume": vol,
            }
        )
        for at, v in ((decoy_at, val * 1.5 + 7.0), (moment.at, val)):
            ts = _instant(day, at, moment.tz)
            fine_rows.append({"ts": ts, "open": v, "high": v, "low": v, "close": v, "volume": vol})
    cols = ["ts", "open", "high", "low", "close", "volume"]
    daily = pd.DataFrame(daily_rows)[cols]
    fine = pd.DataFrame(fine_rows)[cols].sort_values("ts").reset_index(drop=True)
    return daily, fine


def _build_lake(tmp_path: Path, days: pd.DatetimeIndex, series: dict[str, list[float]]) -> Path:
    """A minimal EODHD-shaped raw lake — just enough for #587's ``raw_adjustment_scale`` (the
    daily ``adjusted_close/close`` table LOOKUP) to resolve each code's per-trading-day scale.
    The OHLC/volume columns here are unused by the lookup (only ``close``/``adjusted_close``
    matter) so they are filled from the same raw close for simplicity."""
    eod = tmp_path / "raw" / "eodhd" / "eod" / "US"
    eod.mkdir(parents=True)
    dates = [d.date().isoformat() for d in days]
    for code, raw_close in series.items():
        adj_close = (
            _trend(seed=0, base=60.0, n=len(days))
            if code == "SPLITCO"
            else raw_close  # STEADYCO/GROCO: no split, adjusted == raw (scale == 1.0 throughout)
        )
        pd.DataFrame(
            {
                "date": dates,
                "open": raw_close,
                "high": raw_close,
                "low": raw_close,
                "close": raw_close,
                "adjusted_close": adj_close,
                "volume": [1_000.0 + 2.0 * i for i in range(len(days))],
            }
        ).to_parquet(eod / f"{code}.parquet", index=False)
    return tmp_path


# ------------------------------------------------------------------------------- the book itself


def _target_weights(
    panel: dict[str, pd.DataFrame], asof: pd.Timestamp, field: str
) -> dict[str, float] | None:
    """Real, non-trivial, causal logic: equal-weight the top-2 of 3 names by trailing
    ``_WARMUP``-day return (only data <= ``asof``), 0.2 each — differentiates the codes (not a
    stub returning a constant), so cadence-invariance/determinism actually exercise arithmetic,
    not just "keep waiting". 0.2 per name (not 0.25+) is deliberate: it must clear
    ``_build_spec``'s own ``max_position_pct=0.25`` single-trade cap, or RiskManager silently
    rejects every opening order (qs-8zjb's exact failure mode, engine.py's own docstring) and
    the book sits in cash forever — caught here by
    ``test_run_track_weight_sequence_matches_replay_decisions_same_source`` wanting a NON-flat
    realized equity curve before it was tightened to this value."""
    hist = panel["close"].loc[:asof].dropna(axis=1, how="any")
    if len(hist) <= _WARMUP:
        return None  # warm-up: keep current targets
    ret = hist.iloc[-1] / hist.iloc[-1 - _WARMUP] - 1.0
    winners = sorted(ret.nlargest(2).index)  # sorted(): no PYTHONHASHSEED-order float drift
    return {code: 0.2 for code in winners}


def _build_spec() -> BookSpec:
    moment = session_moment(_MARKET, SessionAnchor.CLOSE)
    return BookSpec(
        name="v07_e2e_book",
        market=_MARKET,
        universe=_CODES,
        target_weights=_target_weights,
        schedule=Schedule.daily(),
        moments=(moment,),
        initial_cash=200_000.0,
        max_position_pct=0.25,
        max_gross_exposure=0.60,
        slippage_bps=1.0,
        min_trade_notional=100.0,
        cost_scenario="central",
    )


def _certify_book(spec: BookSpec):
    """certify_book (#589) through a TEST-LOCAL sanctioned table — ``quant.papertrack.books
    .certify_book`` hard-codes ``BOOK_REGISTRY``, and this book is a test fixture, not a
    real/traded one, so it has no business being added to that production registry. Calling
    ``certify_tradable`` directly with a local set is the intended escape hatch (the same
    injected-``sanctioned`` seam ``certify_book`` itself is a thin wrapper over)."""
    return certify_tradable(spec, sanctioned=frozenset({spec.name}))


# ---------------------------------------------------------------------------------- the fixture


@pytest.fixture()
def chain(tmp_path: Path):
    """Build the whole synthetic universe once: lake (for the #587 scale lookup), fine ("1m")
    bars, native daily bars, the certified book, and both adjusted daily-view panels. Everything
    downstream (replay/run_track/risk/cost) reads from this one bundle so every test in this file
    is provably looking at the SAME universe."""
    spec = _build_spec()
    assert spec.moments is not None
    moment = spec.moments[0]
    assert isinstance(moment, SessionMoment)

    days = _trading_days(_N_DAYS)
    raw_close = {
        "SPLITCO": _splitco_raw_close(_N_DAYS),
        "STEADYCO": _trend(seed=1, base=40.0, n=_N_DAYS),
        "GROCO": _trend(seed=2, base=80.0, n=_N_DAYS),
    }
    lake = _build_lake(tmp_path, days, raw_close)

    symbols = {code: Symbol.parse(f"{_MARKET}.{code}") for code in _CODES}
    daily_bars: dict[Symbol, pd.DataFrame] = {}
    fine_bars: dict[Symbol, pd.DataFrame] = {}
    for code, sym in symbols.items():
        d, f = _symbol_bars(days, moment, raw_close[code])
        daily_bars[sym] = d
        fine_bars[sym] = f

    scale = _local_adjustment_scale(list(symbols.values()), exchange="US", root=lake)
    assert set(scale) == set(symbols.values()), "every code archived a vendor scale to look up"

    fields = ("open", "high", "low", "close", "volume")
    daily_panel = _local_panel_view(daily_bars, spec.moments, fields, adjustment_scale=scale)
    fine_panel = _local_panel_view(fine_bars, spec.moments, fields, adjustment_scale=scale)

    return {
        "spec": spec,
        "days": days,
        "symbols": symbols,
        "daily_bars": daily_bars,
        "fine_bars": fine_bars,
        "scale": scale,
        "daily_panel": daily_panel,
        "fine_panel": fine_panel,
    }


# --------------------------------------------------------------- 1. panel construction + audit


def test_unadjusted_panel_shows_the_phantom_split_audit_panels_catches(chain) -> None:
    """Negative control: prove the fixture really embeds an un-adjusted 2:1 split, and that
    ``audit_panels`` (the default read path's gate) really catches it, BEFORE trusting the
    positive result below. Without this, a passing adjusted-panel test could just mean the
    fixture never had a split to begin with."""
    unadjusted = _local_panel_view(chain["daily_bars"], chain["spec"].moments, ("close", "volume"))
    report = audit_panels(unadjusted)
    fails = {c.name for c in report.checks if c.severity is Severity.FAIL}
    assert "panel_phantom_move" in fails, (
        f"expected an un-adjusted SPLITCO split to trip panel_phantom_move; got checks={report.checks}"
    )


def test_adjustment_scale_lookup_makes_the_daily_view_panel_pass_audit(chain) -> None:
    """The positive claim (#587): the ``adjustment_scale`` fed into panel construction (#587's
    ``raw_adjustment_scale`` lookup + ``_rescale_prices``) undoes the split, so the SAME
    panel_field_basis + phantom-move gate that failed above now passes clean."""
    report = audit_panels(chain["daily_panel"])
    report.raise_if_failed()  # a FAIL here is the real assertion — message is the diagnosis
    assert report.ok


def test_fine_cadence_view_also_passes_audit(chain) -> None:
    """The SAME adjustment_scale table, applied to the fine ("1m"-shaped) panel read instead of
    the daily-native one, must also pass — the scale lookup is per TRADING DAY, not per input
    cadence."""
    audit_panels(chain["fine_panel"]).raise_if_failed()


# --------------------------------------------------------------- 2. certify_book (#589, moments)


def test_certify_book_mints_a_token_carrying_the_declared_moments(chain) -> None:
    spec = chain["spec"]
    token = _certify_book(spec)
    assert token.spec is spec
    assert token.moments == spec.moments
    assert spec.mark_fields == ("close",)  # derived from the single SessionMoment, never hand-set


# --------------------------------------------------------- 3. replay_decisions determinism (#588)


def test_replay_decisions_is_deterministic_on_the_fine_panel(chain) -> None:
    spec, fine_panel = chain["spec"], chain["fine_panel"]
    seq_a = replay_decisions(spec, fine_panel)
    seq_b = replay_decisions(spec, fine_panel)
    diff = diff_sequences(seq_a, seq_b, weight_atol=0.0)
    assert diff.ok, f"same spec + same panel produced different decisions: {diff.detail}"


def test_composed_book_produces_real_non_warmup_decisions(chain) -> None:
    """Guard against a vacuous cadence-invariance pass below: if every decision were
    ``weights=None`` (warm-up never completing), daily and fine would trivially agree forever."""
    seq = replay_decisions(chain["spec"], chain["daily_panel"])
    assert any(d.weights for d in seq.decisions), "no real (non-empty) decision ever fired"


# ------------------------------------------------- 4. cadence invariance on THIS composed book


def test_daily_native_and_1m_aggregated_decisions_match_bit_for_bit(chain) -> None:
    """#588's property, re-run on a real composed book (not the registry's own us_diversified/
    overnight_etf fixtures): replaying off native daily bars vs off the fine "1m"-shaped bars'
    aggregate must produce IDENTICAL decision sequences, split included."""
    spec = chain["spec"]
    seq_daily = replay_decisions(spec, chain["daily_panel"])
    seq_fine = replay_decisions(spec, chain["fine_panel"])
    diff = diff_sequences(seq_daily, seq_fine, weight_atol=0.0)
    assert diff.ok, (
        f"cadence divergence ({diff.kind.value}) at {diff.first_divergence_moment}/"
        f"{diff.first_divergence_field}: {diff.detail} "
        f"(bucket={diff.magnitude_bucket.value}, max_abs_deviation={diff.max_abs_deviation})"
    )


# --------------------------------------------------- 5. run_track vs replay_decisions same-source


def test_run_track_weight_sequence_matches_replay_decisions_same_source(chain) -> None:
    """``run_track`` (the papertrack/LiveEngine replay) and ``replay_decisions`` (the pure
    characterization replay) both walk ``spec.target_weights`` over the SAME panel — they must
    therefore record the SAME rebalance decisions. This is the one thing neither module's own
    unit tests can see: that the two independently-shaped replays are provably the same source,
    not just structurally similar."""
    spec, fine_panel = chain["spec"], chain["fine_panel"]
    seq = replay_decisions(spec, fine_panel)
    result = run_track(spec, panel=fine_panel, out_root=None)

    # Sanity the comparison below is not vacuous: the book must have actually FILLED (not just
    # decided) — a book whose orders are silently rejected (e.g. a per-name weight past
    # max_position_pct, qs-8zjb's exact failure mode: "250 of 490 orders rejected ... NOTHING
    # reported it") sits frozen in cash, and target vs decision would trivially "match" while
    # the book never traded at all.
    assert result.fills, "run_track never filled a single order — nothing was actually traded"
    assert (result.realized_weights.abs().sum(axis=1) > 0).any(), (
        "run_track's realized (achieved) weights are all-zero — every order was rejected"
    )
    assert result.live_returns.std() > 0.0, (
        "live equity curve never moved — the replay traded on paper but not in the ledger"
    )

    decided = [d for d in seq.decisions if d.weights is not None]
    assert decided, "no rebalance ever fired — nothing to cross-check"
    for d in decided:
        key = (d.moment_utc, d.mark_field)
        assert key in result.weights.index, (
            f"run_track never recorded a rebalance at {key}, but replay_decisions did "
            f"(weights={d.weights})"
        )
        got = result.weights.loc[key].reindex(spec.universe).astype(float)
        want = pd.Series(d.weights, dtype=float).reindex(spec.universe).fillna(0.0)
        pd.testing.assert_series_equal(
            got.sort_index(),
            want.sort_index(),
            check_names=False,
            obj=f"run_track vs replay_decisions weights at {key}",
        )
    # and the reverse direction: run_track must not have invented an extra rebalance
    # replay_decisions never decided.
    decided_keys = {(d.moment_utc, d.mark_field) for d in decided}
    recorded_keys = set(result.weights.index)
    assert recorded_keys <= decided_keys, (
        f"run_track recorded rebalances replay_decisions never decided: "
        f"{recorded_keys - decided_keys}"
    )


# -------------------------------------------------------------- 6. RiskManager full gate battery


def _pos(sym: Symbol, qty: float, price: float) -> Position:
    return Position(symbol=sym, qty=qty, avg_price=price, market_price=price)


def test_opening_short_past_max_position_pct_is_rejected(chain) -> None:
    """#592: RiskManager's single-trade notional cap is gated on EXPOSURE (opening vs reducing),
    never ``order.side`` — a naked SELL-to-open must be capped exactly like a BUY-to-open, wired
    here to the certified book's OWN ``max_position_pct``."""
    spec = chain["spec"]
    sym = chain["symbols"]["SPLITCO"]
    rm = RiskManager(
        max_position_pct=spec.max_position_pct, max_gross_exposure=spec.max_gross_exposure
    )
    acct = Account(cash=100_000.0, equity=100_000.0)

    # 300 * 100 = 30_000 = 30% of equity > the book's 25% cap -> opening a naked short rejected.
    over = Order(client_id="t", symbol=sym, side=OrderSide.SELL, type=OrderType.MARKET, qty=300.0)
    chk = rm.check(over, acct, mark_price=100.0)
    assert not chk.ok, "opening a short beyond max_position_pct must be rejected"
    assert "single-trade notional" in chk.reason

    # Positive control (proves the cap, not something else, is what fired above): a smaller
    # short well within the cap must clear.
    under = Order(client_id="t", symbol=sym, side=OrderSide.SELL, type=OrderType.MARKET, qty=100.0)
    assert rm.check(under, acct, mark_price=100.0).ok


def test_drawdown_trip_latches_reducing_allows_close_rejects_open(chain) -> None:
    """#591: the AUTOMATIC intraday-drawdown breaker latches to REDUCING (not HALTED) — a
    stopped-out book must still be able to exit (matching a real margin-call liquidation) while
    new/increasing exposure stays denied, wired to the certified book's own caps."""
    spec = chain["spec"]
    sym = chain["symbols"]["SPLITCO"]
    rm = RiskManager(
        max_position_pct=spec.max_position_pct,
        max_gross_exposure=spec.max_gross_exposure,
        max_intraday_drawdown_pct=0.10,
    )
    held = _pos(sym, qty=100.0, price=100.0)

    # establish the peak at 100k equity (a small reduce-only order, no cap concerns).
    peak_acct = Account(cash=0.0, equity=100_000.0, positions=[held])
    trim = Order(client_id="t", symbol=sym, side=OrderSide.SELL, type=OrderType.MARKET, qty=1.0)
    assert rm.check(trim, peak_acct, mark_price=100.0).ok
    assert rm.state is TradingState.ACTIVE

    # -12% from peak -> breaker trips. The tripping order is itself reduce-only -> still clears.
    dd_acct = Account(cash=0.0, equity=88_000.0, positions=[held])
    closing = Order(client_id="t", symbol=sym, side=OrderSide.SELL, type=OrderType.MARKET, qty=10.0)
    tripped = rm.check(closing, dd_acct, mark_price=100.0)
    assert tripped.ok, "a reduce-only order must clear the gate even on the tripping tick"
    assert rm.state is TradingState.REDUCING

    # opening/increasing exposure is now denied.
    opening = Order(client_id="t", symbol=sym, side=OrderSide.BUY, type=OrderType.MARKET, qty=10.0)
    blocked = rm.check(opening, dd_acct, mark_price=100.0)
    assert not blocked.ok
    assert "reduce-only" in blocked.reason.lower()

    # a full flatten of the remainder is still fine — the exit door stays open.
    flatten = Order(client_id="t", symbol=sym, side=OrderSide.SELL, type=OrderType.MARKET, qty=89.0)
    assert rm.check(flatten, dd_acct, mark_price=100.0).ok


def test_price_band_rejects_a_limit_far_from_mark(chain) -> None:
    spec = chain["spec"]
    sym = chain["symbols"]["SPLITCO"]
    rm = RiskManager(
        max_position_pct=spec.max_position_pct,
        max_gross_exposure=spec.max_gross_exposure,
        price_band_pct=0.05,
    )
    acct = Account(cash=100_000.0, equity=100_000.0)

    far = Order(
        client_id="t",
        symbol=sym,
        side=OrderSide.BUY,
        type=OrderType.LIMIT,
        qty=1.0,
        limit_price=120.0,
    )
    chk = rm.check(far, acct, mark_price=100.0)  # 20% away, band is 5%
    assert not chk.ok
    assert "price band" in chk.reason

    near = Order(
        client_id="t",
        symbol=sym,
        side=OrderSide.BUY,
        type=OrderType.LIMIT,
        qty=1.0,
        limit_price=103.0,
    )
    assert rm.check(near, acct, mark_price=100.0).ok


# --------------------------------------------------------------------- 7. cost cadence (#590)


def test_minute_cadence_cost_strictly_exceeds_daily_for_this_books_own_market(chain) -> None:
    """#590's property, re-verified through the certified book's own ``market``/``cost_scenario``
    knobs (not a hard-coded literal elsewhere): a minute-cadence execution must never look
    cheaper than the daily tier the book was actually costed at."""
    spec = chain["spec"]
    daily = cost_bps(spec.market, spec.cost_scenario, cadence="daily")
    minute = cost_bps(spec.market, spec.cost_scenario, cadence="minute")
    assert minute > daily
    assert minute >= 1.1 * daily


def test_run_track_daily_cost_matches_the_explicit_daily_cadence_profile(chain) -> None:
    """``run_track`` IS the daily reconcile-tick replay (``periods_per_year_for`` refuses any
    book whose ``resolved_cadence`` is not ``Cadence.DAILY`` before it ever reaches the cost
    calculation) — so its implicit ``cost_bps(market, scenario)`` call (no ``cadence=`` kwarg)
    is provably the SAME number as the explicit daily-cadence profile, never a stale/wrong tier
    silently substituting for it."""
    spec = chain["spec"]
    assert spec.resolved_cadence is Cadence.DAILY
    implicit = cost_bps(spec.market, spec.cost_scenario)  # what run_track's _expected_returns uses
    explicit_daily = cost_bps(spec.market, spec.cost_scenario, cadence="daily")
    assert implicit == pytest.approx(explicit_daily)
