"""replay_decisions — decision-sequence replay + comparator (qs-x8s7).

**Why this exists.** Retiring a parallel abstraction on the path to a broker (qs-jao4 /
qs-wnok / qs-df69) must first PROVE the refactor changed nothing observable. "Tests are green"
is not that proof — tests cover what we thought to test. The proof this module builds is
narrower and stronger: run the SAME :class:`~quant.papertrack.spec.BookSpec` against the SAME
panel before and after, and diff the two DECISION sequences bit-for-bit.

**This has an industry name.** The technique is a *characterization test* (also called
*golden master* or *approval test*): observe the existing behavior, freeze it as a baseline,
and afterwards regress OUTPUT against that baseline instead of re-deriving correctness from
first principles. See Michael Feathers' original framing
(https://understandlegacycode.com/blog/characterization-tests-or-approval-tests/) and
https://en.wikipedia.org/wiki/Characterization_test.

**Where a trading system's characterization test must diverge from the textbook one.** The
standard approval-test setup assumes "same input -> same output" is a clean causal chain worth
freezing whole. In a trading system the FILL layer breaks that assumption on purpose — a real
counterparty, a real order book, a real clock are none of them under this process's control, so
freezing "input -> executed fills" would be freezing noise. Comparing DECISIONS instead of
returns is what keeps the causal chain clean: ``spec.target_weights`` is a pure function of
panel history, so its output really is deterministic, and characterizing it is honest in a way
characterizing the fill layer would not be. This is the deeper reason "never compare returns"
below is a hard rule, not a style preference — two wrong executions can average to the same P&L
by coincidence (an execution change that trades the wrong instrument on the wrong day can still
land the same equity curve), but a decision sequence has no such coincidence: either the book
asked for the same weights at the same moment, or it did not.

**Not a second replay engine.** :func:`replay_decisions` walks the exact same
``(mark_dates x mark_fields)`` grid that :func:`quant.papertrack.track.run_track` replays
(:func:`mark_dates` here IS the function ``run_track`` calls — ``quant.papertrack.track``
imports it from this module, not the other way around; see "module-graph note" below) and
calls the SAME two lines of the book contract that decide anything -- ``spec.schedule.fires``
then ``spec.target_weights`` -- with no broker, risk manager, or capital policy in between.
Those mechanics are what a refactor is allowed to change; the decision under them is not.

**Module-graph note.** This module takes a :class:`ReplayableBook` PROTOCOL, not
``quant.papertrack.spec.BookSpec`` by name: ``quant.papertrack`` already imports
``quant.experiment`` (``reconcile``), so the reverse import would close a cycle the
module-graph's acyclic contract forbids (``uv run lint-imports``). ``BookSpec`` satisfies the
protocol structurally — neither module needs to import the other's concrete type.

**Scope boundary — read this before reusing the comparator elsewhere.** ``diff_sequences``'s
default ``weight_atol=0.0`` is correct for exactly one class of comparison: the SAME code path,
on the SAME fixed panel, before and after a refactor that changes callers but not arithmetic
(single-threaded, no venue, no wall clock, no concurrency — a pure function of its inputs). It is
NOT a tool for comparing across engines (e.g. ``VectorEngine`` vs ``NautilusEngine``): those
legitimately reduce floating-point operations in different orders and WILL disagree in the last
few bits even when both are correct, so exact equality there would manufacture false positives.
Cross-engine parity needs its own criterion (a tolerance derived from the engines' own numerics,
not this module's) — a different ticket, not a wider default here. That different criterion has
now landed as :func:`diff_shadow_replay` (qs-x7u0) below -- ``diff_sequences``'s own default is
UNCHANGED by it.

See ``docs/superpowers/specs/2026-07-28-strategy-lifecycle-contract-design.md`` §4 for the
replay-vs-shadow split (this is replay -- offline, cheap; shadow is qs-x7u0).

**qs-x7u0 addendum — shadow is a second, deliberately weaker comparator, not a wider
``diff_sequences``.** :class:`~quant.strategy.shadow_recorder.ShadowRecorder` records the SAME
``Decision`` vocabulary against a REAL-TIME feed rather than a fixed historical panel, so it has
no single panel to fingerprint — :func:`diff_shadow_replay` compares two
:class:`DecisionSequence` by their ``(moment_utc, mark_field)`` KEYS instead of requiring the
panel fingerprints or even the full moment sets to match (unlike :func:`diff_sequences`, which
raises :class:`PanelFingerprintMismatchError` on any panel mismatch and treats a moment-set
mismatch itself as the failure). Two honest reasons neither of those checks would work here:
(1) a live feed's timestamps are never byte-identical to a stored panel's, so ANY panel
fingerprint concept is meaningless for shadow's side; (2) :class:`~quant.strategy.book_strategy.
BookStrategy`'s clock timer fires the DAILY schedule regardless of a book's own monthly/weekly
``Schedule.freq`` (``target_weights`` is the thing that decides whether anything material
changed on a given fire), so a shadow run legitimately emits MORE decision timepoints than an
offline replay of the same window for such a book — an expected divergence in volume, not a bug.
This is why the design spec's §5 calls shadow a NECESSARY, not SUFFICIENT, check: it proves
consistency on the timepoints both sides happen to share, and reports (never gates on) the rest
for a human to read.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol

import pandas as pd


class _ScheduleLike(Protocol):
    """Structural twin of :class:`quant.papertrack.spec.Schedule` — only the method used here."""

    def fires(self, prev_bar: pd.Timestamp | None, bar: pd.Timestamp, field: str) -> bool: ...


class ReplayableBook(Protocol):
    """Structural twin of :class:`quant.papertrack.spec.BookSpec` — only what a replay reads.

    Deliberately NOT importing ``BookSpec`` by name (see the module docstring's "module-graph
    note"): any object with these four members replays, ``BookSpec`` included, with zero import
    between the two packages. Declared as read-only ``@property`` (not plain attributes) so a
    ``frozen`` dataclass like ``BookSpec`` — whose fields mypy treats as read-only — satisfies
    the protocol structurally; a mutable-attribute declaration here would reject it. See
    ``CONTEXT.md``'s "structural protocol decoupling" entry for the general pattern (one of four instances
    listed there)."""

    @property
    def name(self) -> str: ...
    @property
    def mark_fields(self) -> tuple[str, ...]: ...
    @property
    def schedule(self) -> _ScheduleLike: ...
    @property
    def target_weights(
        self,
    ) -> Callable[[Mapping[str, pd.DataFrame], pd.Timestamp, str], dict[str, float] | None]: ...


@dataclass(frozen=True, slots=True)
class Decision:
    """One evaluation of ``spec.target_weights`` at one ``(moment, mark_field)``.

    ``weights=None`` means "keep the current targets" (signal warm-up) — this is a REAL,
    recordable decision, not a gap in the sequence. ``weights={}`` means "flatten to cash".
    The two are opposite trading decisions that happen to look empty; a comparator that
    conflates them would pass a refactor that silently stopped holding a warm-up position.
    """

    moment_utc: pd.Timestamp
    mark_field: str
    weights: Mapping[str, float] | None


@dataclass(frozen=True, slots=True)
class DecisionSequence:
    """A book's full decision history over one panel, plus the fingerprint that panel measured.

    ``panel_fingerprint`` is a hard requirement: a decision sequence has no meaning divorced
    from the exact data it was computed over, and two sequences built on different panels are
    not comparable data — comparing them anyway would produce a diff about nothing."""

    book: str
    panel_fingerprint: str
    decisions: tuple[Decision, ...]


def panel_fingerprint(panel: Mapping[str, pd.DataFrame]) -> str:
    """Content hash of a field-panel mapping (field name, columns, and every value).

    Deterministic across process runs (``hash_pandas_object`` is value-based, not
    ``id()``-based), so the same panel loaded twice — even in two different processes on two
    different days — fingerprints identically, and a single changed cell anywhere flips it."""
    h = hashlib.sha256()
    for field in sorted(panel):
        frame = panel[field]
        h.update(field.encode())
        h.update(repr(list(frame.columns)).encode())
        h.update(repr(list(frame.index)).encode())
        h.update(pd.util.hash_pandas_object(frame, index=False).to_numpy().tobytes())
    return h.hexdigest()


def _to_utc(ts: pd.Timestamp) -> pd.Timestamp:
    return ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")


def mark_dates(panel: Mapping[str, pd.DataFrame], fields: tuple[str, ...]) -> pd.DatetimeIndex:
    """The bar dates every mark field agrees on (each bar must have all its marks).

    Lives here (not in ``quant.papertrack.track``, where it originated) so both
    :func:`replay_decisions` and ``run_track`` share ONE definition without either package
    importing the other's concrete types (see the module docstring's "module-graph note") —
    ``quant.papertrack.track`` imports this function from here."""
    idx = panel[fields[0]].dropna(how="all").index
    for field in fields[1:]:
        idx = idx.intersection(panel[field].dropna(how="all").index)
    return pd.DatetimeIndex(idx).sort_values()


def replay_decisions(
    spec: ReplayableBook,
    panel: Mapping[str, pd.DataFrame],
    *,
    dates: pd.DatetimeIndex | None = None,
) -> DecisionSequence:
    """Replay ``spec`` over ``panel`` and return the sequence of decisions it made.

    Pure and deterministic: given the same ``spec`` and ``panel``, calling this twice produces
    an identical :class:`DecisionSequence` (asserted by the test suite, not just claimed here).
    ``dates`` defaults to the full ``mark_dates(panel, spec.mark_fields)`` grid — the same one
    :func:`~quant.papertrack.track.run_track` replays — but can be narrowed (e.g. to keep a
    golden fixture small) without changing what any individual decision computes, since
    ``target_weights`` only ever reads panel history at or before ``asof`` (the panel itself can
    still carry earlier rows to feed a lookback warm-up even when ``dates`` starts later).

    Caveat: ``Schedule.fires`` treats the first date IN ``dates`` as "first bar of the track"
    (``prev_bar=None`` always fires), same as a fresh replay would. For the two schedules this
    repo ships (``D`` / always-fires, and ``M`` / fires on a month change) that boundary case is
    unobservable — a monthly book's window start is a month change anyway. A schedule that could
    fire MORE often on a bare boundary (e.g. weekly, mid-week) would see one extra decision at
    the very first narrowed date versus an unbroken replay from further back; keep that in mind
    before narrowing ``dates`` for such a book.
    """
    if dates is None:
        dates = mark_dates(panel, spec.mark_fields)
    decisions: list[Decision] = []
    prev_bar: pd.Timestamp | None = None
    for asof in dates:
        moment = _to_utc(asof)
        for field in spec.mark_fields:
            if spec.schedule.fires(prev_bar, asof, field):
                new = spec.target_weights(panel, asof, field)
                weights = None if new is None else dict(new)
                decisions.append(Decision(moment_utc=moment, mark_field=field, weights=weights))
        prev_bar = asof
    return DecisionSequence(
        book=spec.name,
        panel_fingerprint=panel_fingerprint(panel),
        decisions=tuple(decisions),
    )


class PanelFingerprintMismatchError(ValueError):
    """Two decision sequences were built on different panels — comparing them is meaningless.

    Raised instead of returning a diff: a diff implies "these measured the same thing and
    disagree", which is false here. The two sequences measured different histories, so any
    difference between them carries no information about whether a refactor changed behavior.
    """


class DiffKind(StrEnum):
    """The taxonomy a divergence gets named as — never a generic "sequences differ"."""

    IDENTICAL = "identical"
    LENGTH_MISMATCH = "length_mismatch"
    MOMENT_SET_MISMATCH = "moment_set_mismatch"
    WEIGHT_MISMATCH = "weight_mismatch"


#: Deviation magnitude, WITHOUT float repr noise, above which a numeric weight mismatch stops
#: looking like floating-point reduction-order noise and starts looking like a real change —
#: chosen well above float64 epsilon (~2.2e-16) and well below a meaningful position-sizing
#: difference (basis points of gross, i.e. >= 1e-4).
_TINY_CEIL = 1e-12
_SMALL_CEIL = 1e-6


class MagnitudeBucket(StrEnum):
    """One-glance triage for a :class:`SequenceDiff` (architect directive, 2026-07-28):
    classify divergences by MAGNITUDE/KIND, not just pass/fail, so a human can tell a float
    reorder from a real re-sizing from a structural mismatch without reading ``detail``.

    **Bucketing is informational only — it never changes ``SequenceDiff.ok``.** Any divergence,
    of any bucket, including :attr:`TINY`, is still a failure. The criterion stays "decision
    sequences match exactly, or they don't"; the bucket only helps a human triage WHY.
    """

    IDENTICAL = "identical"
    LENGTH_MISMATCH = "length_mismatch"
    MOMENT_SET_MISMATCH = "moment_set_mismatch"
    #: no numeric magnitude applies — the instrument set changed, or one side flattened/kept
    #: while the other rebalanced (None vs {}).
    CODES_DIFFER = "codes_differ"
    TINY = "<1e-12"
    SMALL = "1e-12..1e-6"
    LARGE = ">1e-6"


@dataclass(frozen=True, slots=True)
class SequenceDiff:
    """The result of :func:`diff_sequences` — always names WHICH kind of divergence, if any."""

    kind: DiffKind
    detail: str
    magnitude_bucket: MagnitudeBucket = MagnitudeBucket.IDENTICAL
    # LENGTH_MISMATCH
    len_a: int | None = None
    len_b: int | None = None
    # MOMENT_SET_MISMATCH
    only_in_a: tuple[tuple[pd.Timestamp, str], ...] = ()
    only_in_b: tuple[tuple[pd.Timestamp, str], ...] = ()
    # WEIGHT_MISMATCH
    first_divergence_moment: pd.Timestamp | None = None
    first_divergence_field: str | None = None
    weights_a: Mapping[str, float] | None = None
    weights_b: Mapping[str, float] | None = None
    changed_codes: tuple[str, ...] = ()
    # The LARGEST deviation seen anywhere in the sequence (not just at the first divergence),
    # so a human can tell a 1e-16 float-reorder from a real change of instrument at a glance.
    # inf marks a categorical mismatch (None-vs-dict, or a changed set of codes) somewhere in
    # the sequence, which has no numeric magnitude to report.
    max_abs_deviation: float = 0.0

    @property
    def ok(self) -> bool:
        return self.kind is DiffKind.IDENTICAL


def _magnitude_bucket_for(kind: DiffKind, max_abs_deviation: float) -> MagnitudeBucket:
    if kind is DiffKind.IDENTICAL:
        return MagnitudeBucket.IDENTICAL
    if kind is DiffKind.LENGTH_MISMATCH:
        return MagnitudeBucket.LENGTH_MISMATCH
    if kind is DiffKind.MOMENT_SET_MISMATCH:
        return MagnitudeBucket.MOMENT_SET_MISMATCH
    # WEIGHT_MISMATCH
    if max_abs_deviation == float("inf"):
        return MagnitudeBucket.CODES_DIFFER
    if max_abs_deviation < _TINY_CEIL:
        return MagnitudeBucket.TINY
    if max_abs_deviation < _SMALL_CEIL:
        return MagnitudeBucket.SMALL
    return MagnitudeBucket.LARGE


def _weight_delta(
    wa: Mapping[str, float] | None, wb: Mapping[str, float] | None, atol: float
) -> tuple[bool, tuple[str, ...], float]:
    """Compare one pair of decisions' weights. Returns (equal, changed_codes, deviation).

    ``deviation`` is ``float("inf")`` for a categorical mismatch (None-vs-dict, or a changed
    set of codes) — there is no meaningful numeric magnitude for "this book stopped holding
    cash and started holding AAPL", only for "it holds 0.31 instead of 0.30 of AAPL"."""
    if wa is None or wb is None:
        if wa is None and wb is None:
            return True, (), 0.0
        only = wa if wa is not None else wb
        assert only is not None  # exactly one of wa/wb is None in this branch
        return False, tuple(sorted(only)), float("inf")
    codes = sorted(set(wa) | set(wb))
    changed: list[str] = []
    max_dev = 0.0
    categorical = False
    for c in codes:
        va, vb = wa.get(c), wb.get(c)
        if va is None or vb is None:
            changed.append(c)
            categorical = True
            continue
        dev = abs(va - vb)
        if dev > atol:
            changed.append(c)
        max_dev = max(max_dev, dev)
    equal = not changed
    return equal, tuple(changed), (float("inf") if categorical else max_dev)


def diff_sequences(
    a: DecisionSequence, b: DecisionSequence, *, weight_atol: float = 0.0
) -> SequenceDiff:
    """Compare two decision sequences measured on the SAME panel.

    ``weight_atol=0.0`` (default) means exact equality: if a refactor reordered floating-point
    operations, that is a real finding to surface, not noise to swallow. Widen it only with a
    documented reason (e.g. a known, audited change of numeric library) — never as a default.
    See the module docstring's "scope boundary" for WHERE this default applies (same code path,
    fixed panel) and where it does not (cross-engine comparisons need a different criterion).

    Divergences are named, never lumped into "sequences differ": a length mismatch, a set of
    timepoints that don't line up, and a weight mismatch at a matching timepoint are three
    different failure modes with three different fixes, so they get three different
    :class:`DiffKind` values — and every result also carries a :class:`MagnitudeBucket` so a
    human can triage "1e-16 reorder" vs "really changed" at a glance. The bucket is advisory:
    ``ok`` is always ``kind is DiffKind.IDENTICAL``, no matter how small the bucket.
    """
    if a.panel_fingerprint != b.panel_fingerprint:
        raise PanelFingerprintMismatchError(
            f"panel_fingerprint differs ({a.panel_fingerprint!r} vs {b.panel_fingerprint!r}) — "
            f"these two decision sequences were computed on different panels, so a diff between "
            f"them carries no information about whether the book's behavior changed; rebuild "
            f"both sequences from the SAME panel before comparing. If neither side's CODE "
            f"changed, check first whether `.baseline_cache` was cold-rebuilt/re-provisioned in "
            f"between: a vendor's adjusted price series can shift wholesale on a new split/"
            f"dividend event, which changes the panel (and therefore its fingerprint) with zero "
            f"code diff on either side (see `csv_store.py`'s cross-platform float-parsing "
            f"precedent, qs-3qyx, for the same shape of bug — external cause, spurious "
            f"fingerprint mismatch, not a real behavior regression)"
        )
    if len(a.decisions) != len(b.decisions):
        return SequenceDiff(
            kind=DiffKind.LENGTH_MISMATCH,
            detail=f"{len(a.decisions)} decisions vs {len(b.decisions)}",
            magnitude_bucket=MagnitudeBucket.LENGTH_MISMATCH,
            len_a=len(a.decisions),
            len_b=len(b.decisions),
        )
    moments_a = tuple((d.moment_utc, d.mark_field) for d in a.decisions)
    moments_b = tuple((d.moment_utc, d.mark_field) for d in b.decisions)
    if moments_a != moments_b:
        set_a, set_b = set(moments_a), set(moments_b)
        return SequenceDiff(
            kind=DiffKind.MOMENT_SET_MISMATCH,
            detail=(
                f"same length ({len(moments_a)}) but the decision timepoints don't line up: "
                f"{len(set_a - set_b)} only in a, {len(set_b - set_a)} only in b"
            ),
            magnitude_bucket=MagnitudeBucket.MOMENT_SET_MISMATCH,
            only_in_a=tuple(sorted(set_a - set_b)),
            only_in_b=tuple(sorted(set_b - set_a)),
        )

    first_divergence: tuple[pd.Timestamp, str] | None = None
    weights_a: Mapping[str, float] | None = None
    weights_b: Mapping[str, float] | None = None
    changed_codes: tuple[str, ...] = ()
    max_abs_deviation = 0.0
    for da, db in zip(a.decisions, b.decisions, strict=True):
        equal, codes, dev = _weight_delta(da.weights, db.weights, weight_atol)
        if dev != float("inf"):
            max_abs_deviation = max(max_abs_deviation, dev)
        elif not equal:
            max_abs_deviation = float("inf")
        if not equal and first_divergence is None:
            first_divergence = (da.moment_utc, da.mark_field)
            weights_a, weights_b = da.weights, db.weights
            changed_codes = codes

    if first_divergence is None:
        return SequenceDiff(kind=DiffKind.IDENTICAL, detail="decision sequences match exactly")
    moment, field = first_divergence
    return SequenceDiff(
        kind=DiffKind.WEIGHT_MISMATCH,
        detail=f"first divergence at {moment} / {field}: codes {changed_codes} differ",
        magnitude_bucket=_magnitude_bucket_for(DiffKind.WEIGHT_MISMATCH, max_abs_deviation),
        first_divergence_moment=moment,
        first_divergence_field=field,
        weights_a=weights_a,
        weights_b=weights_b,
        changed_codes=changed_codes,
        max_abs_deviation=max_abs_deviation,
    )


def _decision_to_json(d: Decision) -> dict[str, object]:
    return {
        "moment_utc": d.moment_utc.isoformat(),
        "mark_field": d.mark_field,
        "weights": None if d.weights is None else dict(sorted(d.weights.items())),
    }


def _decision_from_json(raw: Mapping[str, object]) -> Decision:
    weights_raw = raw["weights"]
    weights: dict[str, float] | None = None
    if weights_raw is not None:
        assert isinstance(weights_raw, dict)
        weights = {str(k): float(v) for k, v in weights_raw.items()}
    return Decision(
        moment_utc=pd.Timestamp(str(raw["moment_utc"])),
        mark_field=str(raw["mark_field"]),
        weights=weights,
    )


def write_jsonl(seq: DecisionSequence, path: Path) -> None:
    """Write ``seq`` as a small, git-diffable JSONL file: one header line, then one line
    per decision in order. This is the golden-fixture format under ``research/golden/decisions/``."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w") as f:
        f.write(json.dumps({"book": seq.book, "panel_fingerprint": seq.panel_fingerprint}) + "\n")
        for d in seq.decisions:
            f.write(json.dumps(_decision_to_json(d)) + "\n")


def read_jsonl(path: Path) -> DecisionSequence:
    """Inverse of :func:`write_jsonl`."""
    with path.open() as f:
        lines = [line for line in f.read().splitlines() if line]
    header = json.loads(lines[0])
    decisions = tuple(_decision_from_json(json.loads(line)) for line in lines[1:])
    return DecisionSequence(
        book=str(header["book"]),
        panel_fingerprint=str(header["panel_fingerprint"]),
        decisions=decisions,
    )


# ============================================================================================
# Shadow (qs-x7u0) -- recording a live decision stream, and comparing it against an offline
# replay. See the module docstring's "qs-x7u0 addendum" for why this is a SEPARATE, deliberately
# weaker comparator rather than a wider ``diff_sequences``.
# ============================================================================================

#: A shadow run has no single fixed panel to fingerprint (its "panel" is whatever bars a live
#: feed happened to deliver by the time each decision fired) -- this sentinel makes that fact
#: loud rather than silent. It can never equal a real ``panel_fingerprint`` (those are 64-hex-char
#: sha256 digests; this is neither hex nor that length), so a caller that mistakenly reaches for
#: ``diff_sequences`` on a shadow sequence gets ``PanelFingerprintMismatchError`` -- an honest,
#: informative failure pointing at :func:`diff_shadow_replay` -- instead of a comparison that
#: silently means something different than it looks like it means.
SHADOW_PANEL_FINGERPRINT = "shadow:no-fixed-panel"


class DecisionRecorder:
    """In-process sink for a live/shadow strategy's decisions -- the thing
    :class:`~quant.strategy.shadow_recorder.ShadowRecorder`'s ``on_decision`` callback is wired
    to (by :mod:`quant.papertrack.shadow`, which is allowed to import both packages).

    Every call to :meth:`record` is also, if ``path`` was given, flushed to disk immediately by
    rewriting the whole (small -- a handful of decisions a day) file: a shadow run that crashes
    mid-session loses at most its newest decision, never the ones already recorded, and there is
    exactly one on-disk representation to go stale, not an in-memory log plus a separate
    forgot-to-flush copy."""

    def __init__(self, book: str, *, path: Path | None = None) -> None:
        self.book = book
        self._path = path
        self._decisions: list[Decision] = []

    def record(
        self, moment_utc: pd.Timestamp, field: str, weights: Mapping[str, float] | None
    ) -> None:
        self._decisions.append(
            Decision(
                moment_utc=_to_utc(pd.Timestamp(moment_utc)),
                mark_field=field,
                weights=None if weights is None else dict(weights),
            )
        )
        if self._path is not None:
            write_jsonl(self.sequence(), self._path)

    def sequence(self) -> DecisionSequence:
        """The decisions recorded so far, wrapped with :data:`SHADOW_PANEL_FINGERPRINT` -- never
        a real content hash, because there is no single panel this sequence was measured over."""
        return DecisionSequence(
            book=self.book,
            panel_fingerprint=SHADOW_PANEL_FINGERPRINT,
            decisions=tuple(self._decisions),
        )

    def flush(self, path: Path) -> Path:
        """Write the full recorded sequence to ``path`` (in addition to, or instead of, the
        per-``record`` writes ``path=`` at construction already does)."""
        write_jsonl(self.sequence(), path)
        return path


@dataclass(frozen=True, slots=True)
class ShadowDivergence:
    """One ``(moment_utc, mark_field)`` present in BOTH a shadow and a replay sequence, where the
    two disagree -- the per-timepoint unit :func:`diff_shadow_replay` reports (never just a
    pass/fail, per the design spec's §5 "human reads it" framing)."""

    moment_utc: pd.Timestamp
    mark_field: str
    shadow_weights: Mapping[str, float] | None
    replay_weights: Mapping[str, float] | None
    max_abs_deviation: float  # inf marks a categorical mismatch (None-vs-dict, or changed codes)


@dataclass(frozen=True, slots=True)
class ShadowDiffReport:
    """The result of :func:`diff_shadow_replay` -- a REPORT, not a verdict.

    Deliberately carries no ``ok``/pass-fail property the way :class:`SequenceDiff` does: the
    design spec's §5 is explicit that shadow proves consistency only on the timepoints it
    happened to run over, and a moment present in only one side is EXPECTED for any book whose
    ``Schedule.freq`` fires less often than :class:`~quant.strategy.book_strategy.BookStrategy`'s
    daily clock timer (see the module docstring's "qs-x7u0 addendum") -- collapsing that into a
    boolean would manufacture a false failure out of an honest, documented gap. A human reads
    :attr:`divergences` and :attr:`divergence_rate` and judges; nothing here exits non-zero on
    its own (the CLI wraps this report, it does not gate on it)."""

    book: str
    matched: int
    only_in_shadow: tuple[tuple[pd.Timestamp, str], ...]
    only_in_replay: tuple[tuple[pd.Timestamp, str], ...]
    divergences: tuple[ShadowDivergence, ...]

    @property
    def divergence_rate(self) -> float:
        """Divergences as a fraction of MATCHED timepoints (the only ones a disagreement is even
        meaningful for) -- 0.0 when nothing matched rather than raising, since "no overlap yet"
        is a real, reportable state for a shadow run that just started."""
        return len(self.divergences) / self.matched if self.matched else 0.0


def diff_shadow_replay(
    shadow: DecisionSequence, replay: DecisionSequence, *, weight_atol: float = 1e-9
) -> ShadowDiffReport:
    """Compare a shadow-recorded sequence against an offline replay of (nominally) the same book
    and window -- the "B. Shadow" comparator of the design spec's §4, deliberately NOT
    :func:`diff_sequences` (see the module docstring's "qs-x7u0 addendum" for why panel
    fingerprints and full moment-set equality are both the wrong check here).

    ``weight_atol`` defaults to ``1e-9``, NOT ``0.0``: even when both sides evaluate the exact
    same ``target_weights`` at the exact same ``(asof, field)``, the panel each side built that
    call from was assembled by two different code paths reading two different data sources (a
    live feed's accumulated bars vs. a stored historical panel) -- they are not guaranteed
    bit-identical the way two calls in the SAME process on the SAME in-memory panel are (which is
    what makes ``diff_sequences``'s ``atol=0.0`` correct for ITS narrower job). A real behavior
    difference is still orders of magnitude above this floor; widen it with a documented reason,
    never past "real position-sizing difference" (basis points of gross, ``>= 1e-4``).

    Only keys present in BOTH sequences are compared for equality; keys present in only one are
    reported separately (:attr:`~ShadowDiffReport.only_in_shadow` /
    :attr:`~ShadowDiffReport.only_in_replay`) and never treated as a failure by this function --
    see :class:`ShadowDiffReport`'s docstring for why."""
    if shadow.book != replay.book:
        raise ValueError(
            f"comparing different books ({shadow.book!r} vs {replay.book!r}) -- a shadow-vs-"
            f"replay diff is only meaningful for the SAME book's own decisions"
        )
    by_shadow = {(d.moment_utc, d.mark_field): d for d in shadow.decisions}
    by_replay = {(d.moment_utc, d.mark_field): d for d in replay.decisions}
    keys_shadow, keys_replay = set(by_shadow), set(by_replay)
    common = sorted(keys_shadow & keys_replay)
    only_shadow = tuple(sorted(keys_shadow - keys_replay))
    only_replay = tuple(sorted(keys_replay - keys_shadow))

    divergences: list[ShadowDivergence] = []
    for key in common:
        da, db = by_shadow[key], by_replay[key]
        equal, _changed, dev = _weight_delta(da.weights, db.weights, weight_atol)
        if not equal:
            divergences.append(
                ShadowDivergence(
                    moment_utc=key[0],
                    mark_field=key[1],
                    shadow_weights=da.weights,
                    replay_weights=db.weights,
                    max_abs_deviation=dev,
                )
            )
    return ShadowDiffReport(
        book=shadow.book,
        matched=len(common),
        only_in_shadow=only_shadow,
        only_in_replay=only_replay,
        divergences=tuple(divergences),
    )
