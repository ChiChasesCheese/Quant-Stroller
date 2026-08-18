"""panel_view — the cadence-generic field-panel builder (qs-v1nr).

Design: docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md §1.1. This file
pins the three properties the design demands of the batch-path landing (T2 of that spec's
dependency graph, §7):

* **purity/determinism** — same inputs -> bit-identical output, including across separate
  process launches (the ``us_diversified``/``_lowvol_momentum_blend`` ``set()`` lesson:
  ``PYTHONHASHSEED`` randomizes per-process, so only a same-process repeat call cannot catch a
  regression that reintroduces unordered accumulation);
* **batch == incremental** — §1.1's core claim: a batch call over the full history and an
  incremental call over a truncated prefix must agree bit-for-bit on every row the prefix
  covers, with no separate "two implementations" needed;
* **equivalence guard** — panel_view, specialized to daily bars + a single CLOSE moment, must
  reproduce ``us_ohlcv_panels``' own OHLCV output exactly (the "one contract, two entry points,
  must not drift" anchor requirement #5).

Hermetic throughout: no network, tmp_path-backed parquet fixtures only.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.panel import us_ohlcv_panels
from quant.data.panel_view import panel_view
from quant.data.raw import raw_bars
from quant.data.universe import SP500Universe
from quant.strategy.contract import DecisionMoment, SessionAnchor, moments_from_anchors

_UTC = ZoneInfo("UTC")


def _daily_bars(days: int, *, base: float, tz: str = "UTC") -> pd.DataFrame:
    """A trivial daily-cadence bars frame: one row per calendar day, ts at UTC midnight (the
    same convention ``raw_bars``/EODHD-derived bars actually use, per the design spec's §1.2
    discovery — the vendor date carries no time-of-day)."""
    idx = pd.date_range("2024-01-01", periods=days, freq="D", tz=tz)
    px = base + pd.Series(range(days), dtype=float).to_numpy()
    return pd.DataFrame(
        {
            "ts": idx,
            "open": px,
            "high": px + 0.5,
            "low": px - 0.5,
            "close": px + 0.1,
            "volume": [1_000.0 + 10.0 * i for i in range(days)],
        }
    )


def _close_moment(at: dt.time = dt.time(15, 55), tz: ZoneInfo = _UTC) -> DecisionMoment:
    return DecisionMoment(anchor=SessionAnchor.CLOSE, field="close", at=at, tz=tz)


# --------------------------------------------------------------------------- as-of / bar shape


def test_visible_row_is_the_last_bar_closed_by_the_moment() -> None:
    """§3's as-of rule: the moment sees the last bar with ts <= moment, never a forming one.

    Five 1-minute bars the same UTC day, closes 1..5 at :31..:35; a moment at :33:30 must read
    the :33 bar's close (3), not :34/:35 (not yet closed) and not :31/:32 (stale — a later
    closed bar exists)."""
    ts = pd.to_datetime([f"2024-01-02 09:{m}:00" for m in (31, 32, 33, 34, 35)], utc=True)
    bars = pd.DataFrame(
        {
            "ts": ts,
            "open": [10.0, 20.0, 30.0, 40.0, 50.0],
            "high": [11.0, 21.0, 31.0, 41.0, 51.0],
            "low": [9.0, 19.0, 29.0, 39.0, 49.0],
            "close": [1.0, 2.0, 3.0, 4.0, 5.0],
            "volume": [100.0, 200.0, 300.0, 400.0, 500.0],
        }
    )
    sym = Symbol.parse("us.stock.AAA")
    moment = DecisionMoment(
        anchor=SessionAnchor.CLOSE, field="close", at=dt.time(9, 33, 30), tz=_UTC
    )
    out = panel_view({sym: bars}, (moment,), ("close",))
    day = pd.Timestamp("2024-01-02", tz="UTC")
    assert out["close"].loc[day, "AAA"] == 3.0


def test_moment_before_any_bar_closes_is_nan() -> None:
    """A moment earlier than the day's first closed bar has nothing visible yet — NaN, not a
    fabricated value and not a lookahead into a later bar."""
    ts = pd.to_datetime(["2024-01-02 09:31:00"], utc=True)
    bars = pd.DataFrame(
        {"ts": ts, "open": [10.0], "high": [11.0], "low": [9.0], "close": [1.0], "volume": [100.0]}
    )
    sym = Symbol.parse("us.stock.AAA")
    moment = DecisionMoment(anchor=SessionAnchor.CLOSE, field="close", at=dt.time(9, 0), tz=_UTC)
    out = panel_view({sym: bars}, (moment,), ("close",))
    day = pd.Timestamp("2024-01-02", tz="UTC")
    assert pd.isna(out["close"].loc[day, "AAA"])


# --------------------------------------------------------------------------- purity / determinism


def test_repeated_call_same_process_is_bit_identical() -> None:
    sym_a, sym_b = Symbol.parse("us.stock.AAA"), Symbol.parse("us.stock.BBB")
    bars = {sym_a: _daily_bars(6, base=100.0), sym_b: _daily_bars(6, base=50.0)}
    moment = _close_moment()
    fields = ("open", "high", "low", "close", "volume")
    first = panel_view(bars, (moment,), fields)
    second = panel_view(bars, (moment,), fields)
    for field in fields:
        pd.testing.assert_frame_equal(first[field], second[field], check_exact=True)


def test_deterministic_across_separate_processes() -> None:
    """The ``PYTHONHASHSEED`` lesson (``quant.papertrack.books._lowvol_momentum_blend``): a
    single-process repeat call cannot see randomized-hash-order drift because the seed is fixed
    for the process's own lifetime. Running the SAME computation in two subprocesses with
    different, explicit hash seeds is the only way to actually exercise that failure mode."""
    src_dir = str(Path(__file__).resolve().parents[2] / "src")
    lines = [
        f"import sys; sys.path.insert(0, {src_dir!r})",
        "import pandas as pd",
        "from quant.core.symbols import Symbol",
        "from quant.data.panel_view import panel_view",
        "from quant.strategy.contract import DecisionMoment, SessionAnchor",
        "from zoneinfo import ZoneInfo",
        "import datetime as dt",
        "days = 5",
        "idx = pd.date_range('2024-01-01', periods=days, freq='D', tz='UTC')",
        "def frame(base):",
        "    px = base + pd.Series(range(days), dtype=float).to_numpy()",
        "    return pd.DataFrame({'ts': idx, 'open': px, 'high': px + .5, 'low': px - .5, "
        "'close': px + .1, 'volume': [1000.0 + 10*i for i in range(days)]})",
        "syms = [Symbol.parse('us.stock.' + c) for c in "
        "('AAA', 'BBB', 'CCC', 'DDD', 'EEE', 'FFF', 'GGG')]",
        "bars = {s: frame(100.0 + i) for i, s in enumerate(syms)}",
        "moment = DecisionMoment(anchor=SessionAnchor.CLOSE, field='close', "
        "at=dt.time(15, 55), tz=ZoneInfo('UTC'))",
        "out = panel_view(bars, (moment,), ('open', 'high', 'low', 'close', 'volume'))",
        "import hashlib",
        "h = hashlib.sha256()",
        "for f in sorted(out):",
        "    h.update(f.encode())",
        "    h.update(repr(list(out[f].columns)).encode())",
        "    h.update(pd.util.hash_pandas_object(out[f], index=True).to_numpy().tobytes())",
        "print(h.hexdigest())",
    ]
    script = "\n".join(lines)
    outs = []
    for seed in ("0", "1", "42"):
        result = subprocess.run(
            [sys.executable, "-c", script],
            env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, result.stderr
        outs.append(result.stdout.strip())
    assert len(set(outs)) == 1, f"panel_view output hash differs across PYTHONHASHSEED: {outs}"


# --------------------------------------------------------------------------- batch == incremental


def test_batch_and_incremental_agree_bit_for_bit_at_every_cutoff() -> None:
    """§1.1's core claim, pinned as code: a batch call over the FULL history and an incremental
    call fed only a growing PREFIX of ``bars`` must produce identical rows for every day the
    prefix covers — no separate implementation, no equality guard beyond this regression."""
    sym_a, sym_b = Symbol.parse("us.stock.AAA"), Symbol.parse("us.stock.BBB")
    full = {sym_a: _daily_bars(12, base=100.0), sym_b: _daily_bars(12, base=250.0)}
    moment = _close_moment()
    fields = ("open", "high", "low", "close", "volume")
    batch = panel_view(full, (moment,), fields)

    for cutoff in (1, 3, 6, 9, 12):
        prefix = {sym: frame.iloc[:cutoff].reset_index(drop=True) for sym, frame in full.items()}
        incremental = panel_view(prefix, (moment,), fields)
        for field in fields:
            inc_frame = incremental[field]
            assert len(inc_frame) == cutoff
            expected = batch[field].loc[inc_frame.index]
            pd.testing.assert_frame_equal(inc_frame, expected, check_exact=True)


def test_incremental_last_row_matches_batch_as_bars_arrive_one_at_a_time() -> None:
    """The literal 'BookStrategy accumulates one bar at a time' shape (book_strategy.py's
    ``on_bar``/``_decide``): re-run panel_view after every single new bar and check only the
    newest row each time — the row a live node would actually act on."""
    sym = Symbol.parse("us.stock.AAA")
    full = {sym: _daily_bars(8, base=42.0)}
    moment = _close_moment()
    batch = panel_view(full, (moment,), ("close",))
    for n in range(1, 9):
        prefix = {sym: full[sym].iloc[:n].reset_index(drop=True)}
        step = panel_view(prefix, (moment,), ("close",))
        last_day = step["close"].index[-1]
        assert step["close"].loc[last_day, "AAA"] == batch["close"].loc[last_day, "AAA"]


# --------------------------------------------------------------------------- multi-moment governance


def test_multiple_moments_each_govern_their_own_field() -> None:
    """An overnight-style book (mark_fields=("open","close")) declares TWO anchors; with several
    intraday bars per day, the OPEN anchor's early instant and the CLOSE anchor's late instant
    must read DIFFERENT bars — proof ``fields`` are not all silently read off one row when more
    than one moment is declared."""
    ts = pd.to_datetime(
        [f"2024-01-02 09:{m}:00" for m in (31, 45, 55)]
        + [f"2024-01-02 15:{m}:00" for m in (50, 55, 59)],
        utc=True,
    )
    bars = pd.DataFrame(
        {
            "ts": ts,
            "open": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
            "high": [1.0] * 6,
            "low": [1.0] * 6,
            "close": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0],
            "volume": [1.0] * 6,
        }
    )
    sym = Symbol.parse("us.stock.AAA")
    open_moment = DecisionMoment(
        anchor=SessionAnchor.OPEN, field="open", at=dt.time(9, 32), tz=_UTC
    )
    close_moment = DecisionMoment(
        anchor=SessionAnchor.CLOSE, field="close", at=dt.time(15, 56), tz=_UTC
    )
    out = panel_view({sym: bars}, (open_moment, close_moment), ("open", "close"))
    day = pd.Timestamp("2024-01-02", tz="UTC")
    # open anchor at 09:32 -> last bar closed by then is 09:31 -> open=1.0
    assert out["open"].loc[day, "AAA"] == 1.0
    # close anchor at 15:56 -> last bar closed by then is 15:55 -> close=50.0
    assert out["close"].loc[day, "AAA"] == 50.0


def test_field_with_no_governing_moment_raises() -> None:
    sym = Symbol.parse("us.stock.AAA")
    bars = {sym: _daily_bars(3, base=1.0)}
    open_moment = DecisionMoment(
        anchor=SessionAnchor.OPEN, field="open", at=dt.time(9, 31), tz=_UTC
    )
    close_moment = DecisionMoment(
        anchor=SessionAnchor.CLOSE, field="close", at=dt.time(15, 55), tz=_UTC
    )
    with pytest.raises(ValueError, match="no governing moment"):
        panel_view(bars, (open_moment, close_moment), ("open", "close", "volume"))


def test_empty_moments_rejected() -> None:
    sym = Symbol.parse("us.stock.AAA")
    with pytest.raises(ValueError, match="at least one moment"):
        panel_view({sym: _daily_bars(2, base=1.0)}, (), ("close",))


def test_empty_fields_rejected() -> None:
    sym = Symbol.parse("us.stock.AAA")
    with pytest.raises(ValueError, match="at least one field"):
        panel_view({sym: _daily_bars(2, base=1.0)}, (_close_moment(),), ())


# --------------------------------------------------------------------------- adjustment_scale seam


def test_adjustment_scale_rescales_price_fields_not_volume() -> None:
    """§2.2's placement contract: applied AFTER the asof read, to open/high/low/close only,
    reusing the SAME ``_rescale_prices`` the daily path already carries its own scale through —
    this test only exercises the parameter SHAPE and application point (T2's scope); deriving a
    real vendor scale from raw.py is qs-spuj's job. The scale step is kept below qs-08jf's
    double-apply guard's jump threshold (a synthetic shape-only scale has no real split behind
    it, so ``bars`` shows no offsetting move — a bigger step would trip the guard as a false
    positive; the guard's own dedicated tests below cover the real-split-shaped case)."""
    sym = Symbol.parse("us.stock.AAA")
    bars = {sym: _daily_bars(2, base=10.0)}  # close = [10.1, 11.1]
    moment = _close_moment()
    day0 = pd.Timestamp("2024-01-01", tz="UTC")
    day1 = pd.Timestamp("2024-01-02", tz="UTC")
    scale = pd.Series([1.0, 1.05], index=[day0, day1])
    out = panel_view(bars, (moment,), ("close", "volume"), adjustment_scale={sym: scale})
    assert out["close"].loc[day0, "AAA"] == pytest.approx(10.1)
    assert out["close"].loc[day1, "AAA"] == pytest.approx(11.1 * 1.05)
    # volume is a share count, never rescaled (mirrors _rescale_prices's own rule)
    unscaled = panel_view(bars, (moment,), ("volume",))
    pd.testing.assert_frame_equal(out["volume"], unscaled["volume"], check_exact=True)


def _bars_with_close(
    codes_and_closes: dict[Symbol, list[float]], days: int
) -> dict[Symbol, pd.DataFrame]:
    idx = pd.date_range("2024-01-01", periods=days, freq="D", tz="UTC")
    out: dict[Symbol, pd.DataFrame] = {}
    for sym, close in codes_and_closes.items():
        out[sym] = pd.DataFrame(
            {"ts": idx, "open": close, "high": close, "low": close, "close": close}
        )
    return out


def test_adjustment_scale_double_apply_is_rejected_when_bars_already_smooth() -> None:
    """qs-08jf double-apply guard: ``bars`` here is ALREADY on the adjusted basis (a smooth
    close, no split-shaped move) while ``scale`` records a real 2:1-style factor step (0.5 ->
    1.0). Rescaling reintroduces the exact jump the scale claims to remove — the double-apply
    signature — and must be rejected rather than silently corrupting the panel."""
    sym = Symbol.parse("us.stock.AAA")
    bars = _bars_with_close({sym: [100.0, 101.0, 102.0]}, days=3)  # smooth — already adjusted
    idx = pd.date_range("2024-01-01", periods=3, freq="D", tz="UTC")
    scale = {sym: pd.Series([0.5, 0.5, 1.0], index=idx)}  # a real factor step on day 3
    moment = _close_moment()
    with pytest.raises(ValueError, match="double-applied"):
        panel_view(bars, (moment,), ("close",), adjustment_scale=scale)


def test_adjustment_scale_correct_usage_with_offsetting_split_is_not_rejected() -> None:
    """The mirror-image, correct case: ``bars`` is AS-TRADED (the raw close genuinely halves on
    the split date, exactly what an unadjusted split does to a traded price) and ``scale``
    records the matching factor step. The two cancel — rescaled close is smooth — so the guard
    must not fire; this is the ordinary, intended use of ``adjustment_scale``."""
    sym = Symbol.parse("us.stock.AAA")
    bars = _bars_with_close({sym: [100.0, 100.0, 50.0]}, days=3)  # as-traded: halves on day 3
    idx = pd.date_range("2024-01-01", periods=3, freq="D", tz="UTC")
    scale = {sym: pd.Series([0.5, 0.5, 1.0], index=idx)}
    moment = _close_moment()
    out = panel_view(bars, (moment,), ("close",), adjustment_scale=scale)
    rescaled = out["close"]["AAA"]
    assert rescaled.pct_change().abs().max() < 0.01  # smooth — no phantom jump reintroduced


def test_no_adjustment_scale_is_identity() -> None:
    sym = Symbol.parse("us.stock.AAA")
    bars = {sym: _daily_bars(3, base=5.0)}
    moment = _close_moment()
    with_none = panel_view(bars, (moment,), ("close",), adjustment_scale=None)
    without_kw = panel_view(bars, (moment,), ("close",))
    pd.testing.assert_frame_equal(with_none["close"], without_kw["close"], check_exact=True)


# --------------------------------------------------------------------------- equivalence guard vs us_ohlcv_panels


@pytest.fixture()
def _hermetic_universe(tmp_path: Path) -> tuple[Path, SP500Universe, list[str]]:
    """No PIT exclusion (every code a member for the whole window) and no adjustment/repair
    triggers (adjusted_close == close, constant volume) — the trivial case where panel_view's
    output (no PIT mask, no clean, no repair) and us_ohlcv_panels' output (all three, but each a
    no-op here) must coincide exactly."""
    codes = ["AAA", "BBB"]
    eod = tmp_path / "raw" / "eodhd" / "eod" / "US"
    eod.mkdir(parents=True)
    dates = pd.bdate_range("2020-01-02", periods=40)
    for i, code in enumerate(codes):
        px = 100.0 + i * 10.0 + pd.Series(range(len(dates)), dtype=float).to_numpy() * 0.1
        pd.DataFrame(
            {
                "date": dates.strftime("%Y-%m-%d"),
                "open": px * 0.999,
                "high": px * 1.01,
                "low": px * 0.99,
                "close": px,
                "adjusted_close": px,  # no vendor adjustment -> scale == 1 exactly
                "volume": [1_000_000.0] * len(dates),  # constant -> no repair trigger
            }
        ).to_parquet(eod / f"{code}.parquet", index=False)
    lists = tmp_path / "raw" / "eodhd" / "symbol_lists"
    lists.mkdir(parents=True)
    lists.joinpath("US.json").write_text(
        json.dumps([{"Code": c, "Type": "Common Stock"} for c in codes])
    )
    lists.joinpath("US_delisted.json").write_text("[]")
    const = tmp_path / "constituents.csv"
    const.write_text(
        "ticker,start_date,end_date\n" + "\n".join(f"{c},2019-01-01," for c in codes) + "\n"
    )
    return tmp_path, SP500Universe(path=const), codes


def test_panel_view_matches_us_ohlcv_panels_on_daily_close_specialization(
    _hermetic_universe: tuple[Path, SP500Universe, list[str]],
) -> None:
    """The equivalence anchor requirement (#5): panel_view fed the SAME raw bars
    ``us_ohlcv_panels`` reads, with moments=(the CLOSE session anchor,), must reproduce
    ``us_ohlcv_panels``' own {open,high,low,close,volume} bit-for-bit. This is what "ohlcv_panels
    is panel_view's daily+CLOSE specialization" means as executable proof, not narration."""
    root, uni, codes = _hermetic_universe
    start, end = datetime(2020, 1, 1, tzinfo=UTC), datetime(2020, 3, 1, tzinfo=UTC)
    reference = us_ohlcv_panels(start, end, raw_root=root, universe=uni)

    bars = {
        Symbol.parse(f"us.stock.{code}"): raw_bars("US", code, root=root, start=start, end=end)
        for code in codes
    }
    close_moment = moments_from_anchors("us.stock", (SessionAnchor.CLOSE,))[0]
    fields = ("open", "high", "low", "close", "volume")
    got = panel_view(bars, (close_moment,), fields)

    for field in fields:
        pd.testing.assert_frame_equal(got[field], reference[field], check_exact=True)
