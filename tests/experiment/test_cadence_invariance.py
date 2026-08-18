"""cadence-invariance CI matrix — book x cadence-pair x hermetic sample (qs-uou4).

Design: ``docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md`` §4. This is
T7 of that spec's §7 dependency graph: for a registered book, replaying the SAME
:class:`~quant.papertrack.spec.BookSpec` off (a) native daily bars and (b) finer-cadence
("1m"-shaped) bars whose per-day aggregate EQUALS those same daily bars must produce
**bit-identical decision sequences** (:func:`~quant.experiment.replay_decisions.replay_decisions`
/ :func:`~quant.experiment.replay_decisions.diff_sequences`, ``weight_atol=0.0`` — qs-x8s7,
reused, not reimplemented).

**qs-6yyk.22 note.** The shared cadence-generic primitive this file originally validated
(``quant.data.panel_view.panel_view``, qs-v1nr/#584) was retired — zero production callers ever
wired to it, only this file and its own unit tests exercised it (see the spec doc, kept as the
design record). This file's real value was never "does panel_view exist" but "do REAL registered
papertrack books (``us_diversified``/``overnight_etf``) replay identically regardless of the
input bar granularity" — a genuine cross-seam regression guard over
``quant.papertrack.books``/``quant.experiment.replay_decisions``. So instead of deleting the
suite, :func:`_local_panel_view` below reproduces panel_view's exact as-of construction
(day-grid + governing-moment + last-bar-at-or-before-instant) as a test-local fixture helper —
same data shape/index/tz fed downstream, just no longer a shared ``src/`` primitive. No test
case here was deleted: none of them asserted on panel_view's own implementation as their
subject — they all assert on book/replay-decision behavior, which panel_view was only ever
plumbing for.

**The three rows** (§4.1):

* ``us_diversified`` / ``overnight_etf`` — real :data:`~quant.papertrack.books.BOOK_REGISTRY`
  specs, real ``target_weights`` logic, real universes. §2.3's ex-date exemption applies to
  these (stocks have splits/dividends); the guard is :data:`_KNOWN_CADENCE_EXEMPTIONS`
  (xfail ``strict=True`` — an unexpected pass is itself a failure, per the ticket's hard rule
  that a strict xfail must not silently rot into a stale entry).
* a minimal, test-local ``crypto.spot`` book (not registered in ``BOOK_REGISTRY`` — registering
  a book is a product decision, this is a test fixture) — §2.3's exemption CANNOT apply here
  (crypto has no split/dividend concept), so this row carries **zero possible exemptions**,
  checked directly by :func:`test_crypto_row_has_no_possible_exemption`.

**Why the stock rows' exemption table is empty, not just currently-empty-by-luck.** Two
independent reasons, both checked here rather than asserted in prose: (1) the fixtures embed no
corporate action at all — :func:`test_fixture_windows_are_selected_ex_date_free` confirms this
via the exact §2.3 guard (qs-spuj's ``ex_date_free_window``, #587) a real window-selection would
use; (2) even setting that aside, both registered books only decide at SESSION-BOUNDARY moments
(``us_diversified``: close only; ``overnight_etf``: open + close) — never mid-session. §2.3's
ambiguity is specifically about a moment landing INTRADAY on the ex-date itself (no intraday-
resolution adjustment table exists to answer "which factor applies at 10:30 on split day");
``tests/integration/test_v07_pipeline_e2e.py`` already demonstrates a real 2:1 split
comparing bit-identical at daily cadence for exactly this reason (per-trading-day scale lookup,
single CLOSE moment). A future book with an intraday ``PeriodicMoment`` schedule crossing an
ex-date is where a REAL entry would first appear — the table format matches
``tests/papertrack/test_dryrun_book_suite.py``'s ``_KNOWN_FINDINGS`` precedent exactly (a dict
keyed by what the row identifies, valued by a diagnosis string) so that day's PR only adds a
line, not a redesign.

**Data discipline — synthetic fixtures, not vendor luck.** Every bar here is authored (not
fetched): the "1m" bars are constructed so their per-day aggregate is EXACTLY the corresponding
daily bar (same float, not merely close-enough) — this comparison tests the PIPELINE's
invariance, not whether some vendor's 1m and 1d feeds happen to agree. Real 1m data (fornax's
543-name US archive) is real-data-realism territory for a follow-up *research* script, not this
hermetic CI matrix — see qs-cgfv (P3, filed by this ticket) for that comparison. Zero network
throughout.
"""

from __future__ import annotations

import datetime as dt
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.quality import audit_panels
from quant.data.raw import ex_date_free_window
from quant.experiment.replay_decisions import SequenceDiff, diff_sequences, replay_decisions
from quant.papertrack.books import (
    OVERNIGHT_ETF_SYMS,
    US_DIVERSIFIED_SYMS,
    overnight_etf_book,
    us_diversified_book,
)
from quant.papertrack.spec import BookSpec, Schedule
from quant.strategy.contract import DecisionMoment, SessionAnchor, moments_of

_CADENCE_PAIR = "1m_to_daily"

_CRYPTO_SYMS = ("BTC/USDT", "ETH/USDT")

# --------------------------------------------------------------------------------- exemptions

#: §4.2's format, reused verbatim from ``tests/papertrack/test_dryrun_book_suite.py``'s
#: ``_KNOWN_FINDINGS`` — keyed here by ``(book, cadence_pair)`` since this file adds a second
#: axis ``_KNOWN_FINDINGS`` never needed (one book only ever runs one path there). A value is a
#: WRITTEN DIAGNOSIS, never a threshold tweak — see the module docstring for why this is
#: currently empty for every row (both stock rows AND the crypto row) rather than a placeholder
#: waiting to be filled in. Every entry here is applied as a ``strict=True`` xfail (below): an
#: unexpected PASS fails the suite, exactly like ``_KNOWN_FINDINGS``'s own docstring promises
#: ("any xfail unexpectedly turning green is a signal — the entry must be removed").
_KNOWN_CADENCE_EXEMPTIONS: dict[tuple[str, str], str] = {}


def _marks_for(book: str) -> list[pytest.MarkDecorator]:
    reason = _KNOWN_CADENCE_EXEMPTIONS.get((book, _CADENCE_PAIR))
    return [] if reason is None else [pytest.mark.xfail(reason=reason, strict=True)]


# ------------------------------------------------------------------------- synthetic price paths


def _close_series(n_days: int, *, seed: int, base: float) -> list[float]:
    """Deterministic, per-``seed`` smooth trend + oscillation close path.

    No real randomness (reproducible byte-for-byte on every run, every process); the seed varies
    phase/amplitude enough that momentum/vol ranking (``us_diversified``) and trailing-return
    ranking (the crypto book) actually differentiate codes across the fixture, rather than
    exercising only the ``None`` (warm-up / tie) branch of each book's ``target_weights``."""
    return [
        base + 0.05 * t + 0.02 * base * math.sin(2 * math.pi * (t + seed * 5) / 23)
        for t in range(n_days)
    ]


def _open_series(close: list[float], *, seed: int) -> list[float]:
    """Open derived from the PRIOR close plus a small, ~zero-median oscillation.

    Keeps ``audit_panels``' unwaivable open/close basis-consistency check (§2.4,
    ``panel_field_basis_consistency``) clean (median close->open return << the 0.5%/day
    threshold — verified empirically at fixture-construction time, not just asserted) while
    still giving ``overnight_etf``'s overnight-momentum gate real, code-differentiated signal
    (the whole point of testing the REAL book, not a stub)."""
    out = [close[0] * (1.0 + 0.0005 * math.cos(2 * math.pi * seed / 7))]
    for t in range(1, len(close)):
        drift = 0.0008 * math.cos(2 * math.pi * (t + seed * 3) / 13)
        out.append(close[t - 1] * (1.0 + drift))
    return out


# --------------------------------------------------------------------------------- bar fixtures


def _trading_days(n_days: int, start: str = "2024-01-02") -> pd.DatetimeIndex:
    return pd.date_range(start, periods=n_days, freq="D")


def _instant(day: pd.Timestamp, at: dt.time, tz: ZoneInfo) -> pd.Timestamp:
    """The same construction :func:`_project_instants` (below) uses internally for one day's
    governing-moment instant — mirrored here (not re-derived via a different pandas path) so a
    fine-bar "real" row's ``ts`` lands EXACTLY on the instant :func:`_local_panel_view` will
    query for, with no risk of an independent tz-conversion path drifting by a nanosecond."""
    local = dt.datetime.combine(day.date(), at).replace(tzinfo=tz)
    return pd.Timestamp(local.astimezone(dt.UTC))


def _offset_time(at: dt.time, minutes: int) -> dt.time:
    base = dt.datetime.combine(dt.date.today(), at) - dt.timedelta(minutes=minutes)
    return base.time()


# ------------------------------------------------------------------------ panel construction
#
# The retired ``quant.data.panel_view.panel_view`` (qs-6yyk.22) as-of algorithm, reproduced here
# as a test-local fixture helper — see the module docstring's "qs-6yyk.22 note" for why this file
# still needs it (real cross-seam coverage of papertrack books + replay_decisions) even though
# the shared src primitive is gone. No ``adjustment_scale`` support: this file never used it.


def _day_grid(bars: Mapping[Symbol, pd.DataFrame]) -> pd.DatetimeIndex:
    """Every calendar day any symbol has a bar on, sorted — the panel's row axis."""
    days: set[pd.Timestamp] = set()
    for frame in bars.values():
        if frame.empty:
            continue
        days.update(pd.DatetimeIndex(frame["ts"]).normalize())
    return pd.DatetimeIndex(sorted(days), name="ts")


def _governing_moment_for(
    moments: tuple[DecisionMoment, ...], fields: tuple[str, ...]
) -> dict[str, DecisionMoment]:
    """Which declared moment materializes each requested field (see the retired panel_view's own
    docstring, quoted in its design spec, for the full ambiguity rule this mirrors)."""
    if len(moments) == 1:
        return {f: moments[0] for f in fields}
    by_field = {m.field: m for m in moments}
    return {f: by_field[f] for f in fields}


def _project_instants(days: pd.DatetimeIndex, moment: DecisionMoment) -> pd.DatetimeIndex:
    """The concrete UTC instant ``moment`` occurs at, on each day in ``days`` — same construction
    :func:`_instant` (above) uses for one day at a time."""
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


def _local_panel_view(
    bars: Mapping[Symbol, pd.DataFrame],
    moments: tuple[DecisionMoment, ...],
    fields: tuple[str, ...],
) -> dict[str, pd.DataFrame]:
    """Test-local stand-in for the retired ``panel_view`` — one row per day any symbol has a bar
    on, one column per symbol, each cell the last bar's ``field`` value at or before that day's
    governing-moment instant. Same day-grid/as-of semantics, same output shape, just no longer a
    shared ``src/`` primitive (qs-6yyk.22)."""
    if not moments:
        raise ValueError("needs at least one moment")
    if not fields:
        raise ValueError("needs at least one field")
    governing = _governing_moment_for(moments, fields)
    days = _day_grid(bars)
    if days.empty:
        return {f: pd.DataFrame() for f in fields}
    codes = sorted(bars, key=str)
    sorted_bars = {
        sym: frame.sort_values("ts").reset_index(drop=True) for sym, frame in bars.items()
    }
    instants_cache: dict[int, pd.DatetimeIndex] = {}
    out: dict[str, pd.DataFrame] = {}
    for field in fields:
        moment = governing[field]
        key = id(moment)
        if key not in instants_cache:
            instants_cache[key] = _project_instants(days, moment)
        instants = instants_cache[key]
        columns = {sym.code: _asof_series(days, instants, sorted_bars[sym], field) for sym in codes}
        out[field] = pd.DataFrame(columns, index=days)
    return out


@dataclass(frozen=True)
class _FieldSeries:
    """One governed field's per-day values, plus the moment that reads it."""

    moment: DecisionMoment
    values: list[float]


def _synth_bars(
    days: pd.DatetimeIndex, fields: list[_FieldSeries]
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """One symbol's (native-daily, 1m-shaped-fine) bar pair for a cadence-invariance comparison.

    **Daily**: one row/day, ``ts`` at UTC midnight (the repo's established daily-bar test
    convention — the actual ``raw_bars``/EODHD-derived shape: the vendor date carries no
    time-of-day). Every requested field's value for that day is written into this one row.

    **Fine**: for EACH governed field and EACH day, two rows — a DECOY strictly ``minutes``
    before the field's own governing instant (an intentionally WRONG value, proof the as-of
    read is not "whatever row happens to be near this field") and the REAL row exactly at the
    governing instant (built via :func:`_instant`, so :func:`_local_panel_view`'s
    ``ts <= moment`` as-of rule picks it as the LAST eligible row for that field's own query —
    see the module docstring for why a different field's rows
    on the same or adjacent days cannot interfere: each field's query only ever considers rows
    with ``ts`` at or before ITS OWN instant, and within a day the real row is always the latest
    such row).
    """
    daily_rows: list[dict[str, object]] = []
    fine_rows: list[dict[str, object]] = []
    for i, day in enumerate(days):
        by_field = {fs.moment.field: fs.values[i] for fs in fields}
        anchor = next(iter(by_field.values()))
        drow: dict[str, object] = {"ts": pd.Timestamp(day.date(), tz="UTC")}
        for name in ("open", "high", "low", "close"):
            drow[name] = by_field.get(name, anchor)
        drow["volume"] = 1_000.0 + i
        daily_rows.append(drow)

        for fs in fields:
            value = by_field[fs.moment.field]
            decoy_at = _offset_time(fs.moment.at, 3)
            for at, val in ((decoy_at, value + 999.0), (fs.moment.at, value)):
                ts = _instant(day, at, fs.moment.tz)
                frow: dict[str, object] = {"ts": ts}
                for name in ("open", "high", "low", "close"):
                    frow[name] = val
                frow["volume"] = 10.0
                fine_rows.append(frow)

    cols = ["ts", "open", "high", "low", "close", "volume"]
    daily = pd.DataFrame(daily_rows)[cols]
    fine = pd.DataFrame(fine_rows)[cols].sort_values("ts").reset_index(drop=True)
    return daily, fine


_FixtureBundle = tuple[
    BookSpec,
    tuple[DecisionMoment, ...],
    tuple[str, ...],
    dict[Symbol, pd.DataFrame],
    dict[Symbol, pd.DataFrame],
]


def _us_diversified_fixture() -> _FixtureBundle:
    spec = us_diversified_book()
    moments = tuple(moments_of(spec))  # single CLOSE anchor (mark_fields default ("close",))
    fields = spec.mark_fields
    close_moment = moments[0]
    # > _MOM_LB(220) + _MOM_SKIP(20) = 240, with margin for >= 2 real (post-warmup) monthly
    # ``schedule.fires`` events — every calendar day here is treated as a session (freq="D"),
    # so month-boundary row indices land at 244 and 274 (both > 240); verified directly by
    # test_stock_rows_produce_real_non_warmup_decisions below, not just asserted in this comment.
    n_days = 290
    days = _trading_days(n_days)
    daily: dict[Symbol, pd.DataFrame] = {}
    fine: dict[Symbol, pd.DataFrame] = {}
    for i, code in enumerate(US_DIVERSIFIED_SYMS):
        sym = Symbol.parse(f"us.stock.{code}")
        close = _close_series(n_days, seed=i, base=100.0 + 5.0 * i)
        d, f = _synth_bars(days, [_FieldSeries(close_moment, close)])
        daily[sym] = d
        fine[sym] = f
    return spec, moments, fields, daily, fine


def _overnight_etf_fixture() -> _FixtureBundle:
    spec = overnight_etf_book()
    moments = tuple(moments_of(spec))  # OPEN + CLOSE anchors (mark_fields=("open","close"))
    fields = spec.mark_fields
    open_moment = next(m for m in moments if m.field == "open")
    close_moment = next(m for m in moments if m.field == "close")
    n_days = 70  # > window(40), safe margin for repeated real (non-None) daily decisions
    days = _trading_days(n_days)
    daily: dict[Symbol, pd.DataFrame] = {}
    fine: dict[Symbol, pd.DataFrame] = {}
    for i, code in enumerate(OVERNIGHT_ETF_SYMS):
        sym = Symbol.parse(f"us.stock.{code}")
        close = _close_series(n_days, seed=i, base=100.0 + 20.0 * i)
        open_ = _open_series(close, seed=i)
        d, f = _synth_bars(
            days, [_FieldSeries(open_moment, open_), _FieldSeries(close_moment, close)]
        )
        daily[sym] = d
        fine[sym] = f
    return spec, moments, fields, daily, fine


def _crypto_min_book() -> BookSpec:
    """A minimal, test-LOCAL ``crypto.spot`` book — deliberately NOT added to
    :data:`~quant.papertrack.books.BOOK_REGISTRY` (registering a book for live trading is a
    product decision this test has no business making; see the ticket's own instruction). Real
    ``target_weights`` logic (not a stub returning a constant): hold half-gross long whichever
    of the two names has the higher trailing 5-day return, once 6 days of history exist."""
    universe = _CRYPTO_SYMS

    def weights(
        panel: Mapping[str, pd.DataFrame], asof: pd.Timestamp, field: str
    ) -> dict[str, float] | None:
        hist = panel["close"].loc[:asof].dropna(axis=1, how="any")
        if len(hist) < 6:
            return None  # warm-up: keep current targets
        ret5 = hist.iloc[-1] / hist.iloc[-6] - 1.0
        winner = str(ret5.idxmax())
        return {winner: 0.5}

    # crypto.spot has no exchange session (config/markets/crypto_spot.yaml: calendar 24x7, no
    # regular_open/regular_close) — moments_of()/market_config would raise ValueError ("declares
    # no regular session") for a market with no session boundaries to anchor OPEN/CLOSE to. A
    # fixed daily UTC mark (23:59 UTC — "end of the UTC trading day") is THIS TEST's own,
    # explicit convention, not a claim about any real/registered crypto book's schedule.
    #
    # Built here (not `mark_fields=("close",)`, qs-ohjv/ADR-0011 decision 3: `mark_fields` is
    # now derived FROM `moments`, never hand-set) and passed to BookSpec directly as a declared
    # `moments` tuple — `spec.mark_fields` below then derives to exactly `("close",)` via
    # `bar_fields_for`, so this fixture keeps its old shape with zero behavior change.
    moment = DecisionMoment(
        anchor=SessionAnchor.CLOSE, field="close", at=dt.time(23, 59), tz=ZoneInfo("UTC")
    )
    return BookSpec(
        name="crypto_min_book",
        market="crypto.spot",
        universe=universe,
        target_weights=weights,
        schedule=Schedule.daily(fields=("close",)),
        moments=(moment,),
    )


def _crypto_fixture() -> _FixtureBundle:
    spec = _crypto_min_book()
    assert spec.moments is not None
    moments = spec.moments
    fields = spec.mark_fields
    n_days = 20  # > the book's 6-day warm-up, with repeated real decisions after
    days = _trading_days(n_days)
    daily: dict[Symbol, pd.DataFrame] = {}
    fine: dict[Symbol, pd.DataFrame] = {}
    for i, code in enumerate(_CRYPTO_SYMS):
        sym = Symbol.parse(f"crypto.spot.{code}")
        close = _close_series(n_days, seed=i, base=20_000.0 + 5_000.0 * i)
        d, f = _synth_bars(days, [_FieldSeries(moments[0], close)])
        daily[sym] = d
        fine[sym] = f
    return spec, moments, fields, daily, fine


# ------------------------------------------------------------------------------------ the matrix


def _cadence_diff(
    spec: BookSpec,
    moments: tuple[DecisionMoment, ...],
    fields: tuple[str, ...],
    daily_bars: dict[Symbol, pd.DataFrame],
    fine_bars: dict[Symbol, pd.DataFrame],
) -> SequenceDiff:
    """§4.3: build both cadence's field-panels via the SAME ``_local_panel_view`` call shape, gate both
    on the unwaivable §2.4 basis-consistency audit, replay the SAME spec on each, and diff the
    decision sequences — no new comparator, ``replay_decisions``/``diff_sequences`` (qs-x8s7)
    exactly as delivered."""
    daily_panel = _local_panel_view(daily_bars, moments, fields)
    fine_panel = _local_panel_view(fine_bars, moments, fields)
    audit_panels(daily_panel).raise_if_failed()
    audit_panels(fine_panel).raise_if_failed()
    seq_daily = replay_decisions(spec, daily_panel)
    seq_fine = replay_decisions(spec, fine_panel)
    return diff_sequences(seq_daily, seq_fine, weight_atol=0.0)


@dataclass(frozen=True)
class _MatrixRow:
    id: str
    book: str
    builder: Callable[[], _FixtureBundle]


_MATRIX = [
    _MatrixRow("us_diversified", "us_diversified", _us_diversified_fixture),
    _MatrixRow("overnight_etf", "overnight_etf", _overnight_etf_fixture),
    _MatrixRow("crypto_min_book", "crypto_min_book", _crypto_fixture),
]


@pytest.mark.parametrize(
    "row", [pytest.param(r, id=r.id, marks=_marks_for(r.book)) for r in _MATRIX]
)
def test_cadence_invariance_matrix(row: _MatrixRow) -> None:
    """§4's crux: daily-native panel replay vs 1m-sourced panel replay, decision sequences must
    match bit-for-bit (``weight_atol=0.0``). Divergence at a stock row is either a real pipeline
    bug (fix it, do not add an entry here) or a documented §2.3 ex-date case (add an entry to
    ``_KNOWN_CADENCE_EXEMPTIONS`` with a written diagnosis — never a bare threshold tweak); the
    crypto row can NEVER carry an entry (see :func:`test_crypto_row_has_no_possible_exemption`).
    """
    spec, moments, fields, daily_bars, fine_bars = row.builder()
    diff = _cadence_diff(spec, moments, fields, daily_bars, fine_bars)
    assert diff.ok, f"{row.book}: cadence divergence ({diff.kind.value}) — {diff.detail}"


def test_crypto_row_has_no_possible_exemption() -> None:
    """§4.2's hard line, checked directly rather than left true only by omission: crypto has no
    split/dividend concept, so §2.3's ex-date ambiguity cannot arise for it — the ONE row this
    contract promises unconditionally green, zero exemptions, ever. A future PR that adds a
    crypto entry to ``_KNOWN_CADENCE_EXEMPTIONS`` fails this guard instead of silently eroding
    that guarantee."""
    assert ("crypto_min_book", _CADENCE_PAIR) not in _KNOWN_CADENCE_EXEMPTIONS


def test_stock_rows_produce_real_non_warmup_decisions() -> None:
    """Guards against a vacuous pass: if every decision in a sequence were ``weights=None``
    (warm-up never completing), the two cadence paths would trivially agree on "keep waiting"
    forever and the matrix test above would prove nothing about the REAL ``target_weights``
    arithmetic. Confirms at least one genuine (non-warm-up) decision fires for both stock
    fixtures — a real rebalance for ``us_diversified`` (``weights`` a non-empty dict), and for
    ``overnight_etf`` at least one non-``None`` decision at either mark field (its ``open``
    field always returns ``{}`` by design — flatten before the session — a REAL decision, just
    never the momentum-gated one; the ``close`` field is where the gated logic lives)."""
    spec, moments, fields, daily_bars, _fine_bars = _us_diversified_fixture()
    panel = _local_panel_view(daily_bars, moments, fields)
    seq = replay_decisions(spec, panel)
    assert any(d.weights for d in seq.decisions), (
        "us_diversified: no real (non-empty) decision fired"
    )

    spec, moments, fields, daily_bars, _fine_bars = _overnight_etf_fixture()
    panel = _local_panel_view(daily_bars, moments, fields)
    seq = replay_decisions(spec, panel)
    assert any(d.weights is not None for d in seq.decisions), (
        "overnight_etf: every decision was None (warm-up never completed)"
    )


def test_fixture_windows_are_selected_ex_date_free(tmp_path: Path) -> None:
    """§4.1's fixture-selection discipline, checked rather than only narrated: every stock code
    used above is confirmed ex-date-free via the exact §2.3 guard (qs-spuj's
    ``ex_date_free_window``, #587) a real cadence-invariance window selection would consult. An
    empty, hermetic archive root is sufficient proof here — these fixtures are wholly synthetic
    price paths that never embed a corporate action, so there is nothing for a real archive to
    find even off this ``tmp_path`` (mirroring ``ex_date_free_window``'s own documented "a code
    with no archived events is always eligible" contract, ``tests/data/test_ex_date_window.py``).
    """
    codes = [*US_DIVERSIFIED_SYMS, *OVERNIGHT_ETF_SYMS]
    result = ex_date_free_window(codes, "2024-01-01", "2025-12-31", root=tmp_path)
    assert all(check.eligible for check in result.values()), {
        code: check.ex_dates for code, check in result.items() if not check.eligible
    }
