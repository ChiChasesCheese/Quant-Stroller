"""panel_view — the cadence-generic field-panel primitive, plus its private helpers.

Split out of ``quant.data.panel`` (qs-08jf, a review follow-up): that module had grown to 503
lines mixing two genuinely different things — the batch, market-specific, PIT-masked
``ohlcv_panels``/``us_ohlcv_panels`` entry points (unchanged, still in ``panel.py``) and this
cadence-generic primitive plus the seven private helpers only it uses. Pure move: no behavior
changed, nothing renamed. See ``quant.data.panel``'s own module docstring for the "which to
call, ``panel_view`` vs ``ohlcv_panels``" decision guide — that relationship note lives there
since ``ohlcv_panels`` is still the one every existing caller (qlib mining, ``run_experiment``
gating, deployment) actually uses; this module is the newer, not-yet-wired-to-a-production-
caller primitive (design: ``docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md``
§1.1).

``_rescale_prices`` is imported back into ``panel.py`` (``_raw_basket_panels``/``us_ohlcv_panels``
carried their own qs-yhs1 rescale before ``panel_view`` existed and still use the exact same
function) — one implementation, two callers, not a fork.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Mapping
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, runtime_checkable
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

if TYPE_CHECKING:
    from quant.core.symbols import Symbol

#: A day-over-day change in ``adjustment_scale`` at least this large is treated as "a real
#: corporate-action-scale step happened here" (qs-08jf double-apply guard, below) — comfortably
#: below the smallest common split ratio (5:4 = 25%) so it does not miss one, comfortably above
#: ordinary dividend-driven total-return drift (which moves the scale by a few bps/day, not a
#: double-digit percentage in one day).
_DOUBLE_APPLY_SCALE_JUMP = 0.10

#: A same-day rescaled-``close`` move at least this large, landing exactly on a date
#: ``_DOUBLE_APPLY_SCALE_JUMP`` already flagged, is the double-apply signature (see
#: ``_reject_if_adjustment_scale_looks_double_applied``'s docstring for why).
_DOUBLE_APPLY_PHANTOM_MOVE = 0.20


@runtime_checkable
class _MomentLike(Protocol):
    """Structural twin of :class:`quant.strategy.contract.DecisionMoment` — only the three
    members :func:`panel_view` reads.

    Not imported by name on purpose: ``quant.strategy`` already imports ``quant.data`` (e.g.
    ``quant.strategy.sell_vol`` -> ``quant.data.options.black_scholes``), so a runtime
    ``quant.data -> quant.strategy`` edge would close a cycle the module-graph's
    acyclic-siblings contract forbids (``uv run lint-imports``). See ``CONTEXT.md``'s
    "Protocol cycle-breaking" entry for why a structural Protocol (not ``Any``, not a merged/generic
    Protocol) is this repo's standard answer to that shape of problem — this is one of four
    instances of the same pattern, listed there."""

    @property
    def field(self) -> str: ...  # bar field this moment reads ("open" / "close" / ...)
    @property
    def at(self) -> dt.time: ...  # exchange-local wall-clock time
    @property
    def tz(self) -> ZoneInfo: ...  # the exchange's own timezone


def _day_grid(bars: Mapping[Symbol, pd.DataFrame]) -> pd.DatetimeIndex:
    """Every calendar day any symbol has a bar on, sorted — the panel's row axis.

    ``set()`` is used only to dedupe; the result is ALWAYS sorted before use, so process-level
    ``PYTHONHASHSEED`` randomization cannot leak into the returned order. This is the same
    lesson ``quant.papertrack.books._lowvol_momentum_blend`` documents inline: a raw ``set``
    iterated straight into a float accumulation broke the "same spec + same panel -> byte-
    identical replay" invariant across separate process launches (qs-x8s7's decision-sequence
    golden test caught it). Deduping into a ``set`` and then always sorting before any further
    use — never iterating the set itself — is order-independent by construction and does not
    have that failure mode."""
    days: set[pd.Timestamp] = set()
    for frame in bars.values():
        if frame.empty:
            continue
        days.update(pd.DatetimeIndex(frame["ts"]).normalize())
    # ``name="ts"`` matches ohlcv_panels/us_ohlcv_panels' own index (inherited from bars.set_index
    # ("ts")) — one contract, two entry points, should not disagree on something as basic as the
    # row axis's own name.
    return pd.DatetimeIndex(sorted(days), name="ts")


def _governing_moment_for(
    moments: tuple[_MomentLike, ...], fields: tuple[str, ...]
) -> dict[str, _MomentLike]:
    """Which declared moment materializes each requested field.

    A single moment (the common case: one SessionMoment(CLOSE) anchor) governs EVERY requested
    field — that is what lets ``ohlcv_panels`` be described as one moment reading all of
    open/high/low/close/volume off its own row. With more than one moment (e.g. an overnight
    book's OPEN + CLOSE anchors) each field must match exactly one moment's own ``.field`` —
    ambiguity is a caller error, not something to guess at."""
    if len(moments) == 1:
        return {f: moments[0] for f in fields}
    by_field = {m.field: m for m in moments}
    missing = [f for f in fields if f not in by_field]
    if missing:
        raise ValueError(
            f"fields {missing!r} have no governing moment (moments declare fields "
            f"{sorted(by_field)!r}) — panel_view needs either exactly one moment (it then "
            f"governs every requested field) or one moment per requested field"
        )
    return {f: by_field[f] for f in fields}


def _project_instants(days: pd.DatetimeIndex, moment: _MomentLike) -> pd.DatetimeIndex:
    """The concrete UTC instant ``moment`` occurs at, on each day in ``days``.

    ``days`` are UTC calendar dates (see :func:`_day_grid`); the moment's own ``at``/``tz`` are
    exchange-local, so each day's instant is built in the exchange timezone and converted back
    to UTC — the same construction :meth:`quant.strategy.contract.DecisionMoment.next_utc` uses
    for a single live instant, generalized here to every historical day at once."""
    instants = [
        dt.datetime.combine(day.date(), moment.at).replace(tzinfo=moment.tz).astimezone(dt.UTC)
        for day in days
    ]
    return pd.DatetimeIndex(instants)


def _asof_series(
    days: pd.DatetimeIndex, instants: pd.DatetimeIndex, frame: pd.DataFrame, field: str
) -> pd.Series:
    """The value of ``field`` visible at each ``instants[i]`` — the last bar with ``ts <=
    instants[i]`` (§3's "already-completed bar" as-of rule: a bar not yet closed is not visible,
    and ``frame`` is assumed pre-sorted by ``ts`` so "last" means the true chronological last).
    ``NaN`` where no bar has closed yet by that instant."""
    if field not in frame.columns:
        raise ValueError(f"bars have no column {field!r} (columns: {list(frame.columns)})")
    ts_index = pd.DatetimeIndex(frame["ts"])
    pos = ts_index.searchsorted(instants, side="right") - 1
    values = frame[field].to_numpy()
    out = np.full(len(days), np.nan, dtype="float64")
    visible = pos >= 0
    out[visible] = values[pos[visible]]
    return pd.Series(out, index=days)


def _scale_frame(
    adjustment_scale: Mapping[Symbol, pd.Series],
    days: pd.DatetimeIndex,
    codes: list[Symbol],
) -> pd.DataFrame:
    """Reshape the per-symbol ``adjustment_scale`` series into the (day x code) frame
    :func:`_rescale_prices` expects — the same shape ``data/panel.py``'s daily path already
    carries its ``price_scale``/vendor ``scale`` in, just assembled here from a per-symbol
    ``Mapping`` instead of computed in place."""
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


def _rescale_prices(field: pd.DataFrame, scale: pd.DataFrame, name: str) -> pd.DataFrame:
    """Apply the artifact repair's price multiplier to a *price* field (qs-yhs1).

    ``open/high/low`` must be back-adjusted by the same factor as ``close``, else a rescaled
    close would sit outside its own unrescaled high/low. ``volume`` is a share count, not a
    price, and is left alone (the repaired cells are NaN'd by the shared cell mask anyway)."""
    if name == "volume" or scale.empty:
        return field
    return field * scale.reindex(index=field.index, columns=field.columns)


def _reject_if_adjustment_scale_looks_double_applied(
    close: pd.DataFrame, scale: pd.DataFrame
) -> None:
    """Best-effort double-apply guard (qs-08jf review finding): catches the realistic mistake of
    handing :func:`panel_view` bars that are ALREADY on the adjusted basis while ALSO supplying
    a non-trivial ``adjustment_scale`` on top of them (e.g. wiring :func:`eodhd_adjustment_scale`
    against bars that came from an already-``adjusted=True`` vendor read instead of an as-traded
    one). This is deliberately NOT a general "is this bars frame adjusted" detector — panel_view
    has no independent as-traded reference to compare ``bars`` against, so inferring that in
    general is undecidable from what this function is given. It catches exactly ONE cheap,
    structurally-checkable signature instead:

    :func:`_rescale_prices` exists to iron a real corporate-action discontinuity OUT of
    ``close`` — that is the entire point of multiplying by ``scale``. So at a date
    ``adjustment_scale`` itself records a real factor step (a >=10% day-over-day change — see
    ``_DOUBLE_APPLY_SCALE_JUMP``), correctly-as-traded input should show a comparable OPPOSITE
    move in raw ``close`` (that is literally what a split/dividend does to an unadjusted price),
    so the two cancel and the rescaled series is smooth there. If instead the rescaled series
    STILL shows a big move at that exact date (``_DOUBLE_APPLY_PHANTOM_MOVE``), ``close`` must
    already have been smooth going in — i.e. already adjusted — and this rescale just
    reintroduced the jump it was supposed to remove, which is precisely the double-apply
    signature."""
    if scale.empty or close.empty:
        return
    shared_cols = [c for c in close.columns if c in scale.columns]
    if not shared_cols:
        return
    scale_step = scale[shared_cols].pct_change().abs()
    rescaled_step = (close[shared_cols] * scale[shared_cols]).pct_change().abs()
    suspects: list[str] = []
    for col in shared_cols:
        jump_dates = scale_step.index[scale_step[col] > _DOUBLE_APPLY_SCALE_JUMP]
        for ts in jump_dates:
            move = rescaled_step.at[ts, col]
            if pd.notna(move) and move > _DOUBLE_APPLY_PHANTOM_MOVE:
                suspects.append(f"{col}@{ts.date()}")
    if suspects:
        suspects.sort()
        shown = ", ".join(suspects[:10]) + ("..." if len(suspects) > 10 else "")
        raise ValueError(
            "panel_view: adjustment_scale looks double-applied — rescaling introduced a "
            f">={_DOUBLE_APPLY_PHANTOM_MOVE:.0%} same-day close move at exactly the date(s) "
            f"adjustment_scale itself records a >={_DOUBLE_APPLY_SCALE_JUMP:.0%} factor step "
            f"({shown}); a genuine as-traded input should show the OPPOSITE move there so the "
            "two cancel, not compound. Are these bars already on the adjusted basis? Pass "
            "adjustment_scale=None for bars that are already adjusted."
        )


def panel_view(
    bars: Mapping[Symbol, pd.DataFrame],
    moments: tuple[_MomentLike, ...],
    fields: tuple[str, ...],
    *,
    adjustment_scale: Mapping[Symbol, pd.Series] | None = None,
) -> dict[str, pd.DataFrame]:
    """Cadence-generic field-panel builder — the recorded contract's batch AND incremental seam
    (qs-v1nr; design: ``docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md``
    §1.1).

    **What it does.** Given native-cadence per-symbol ``bars`` (``[ts,o,h,l,c,v]``, any cadence
    the source hands over — daily, 1m, tick) and a declared ``moments`` tuple (WHEN a book
    decides — see :class:`quant.strategy.contract.DecisionMoment`, structurally accepted here as
    :class:`_MomentLike` to avoid a module-graph cycle), returns ``{field: (day x code)
    DataFrame}`` for every name in ``fields``: one row per calendar day any symbol has a bar on,
    one column per symbol (keyed by ``Symbol.code``), the cell holding the value of ``field`` on
    the LAST bar with ``ts <= that day's projected moment instant`` (NaN if none has closed yet).

    **Pure and deterministic** (§1.1): same ``bars``/``moments``/``fields``/``adjustment_scale``
    -> bit-identical output, every call, every process — no unordered-set accumulation feeds the
    result (day dedup uses ``set()`` but always sorts before use; see :func:`_day_grid`).

    **Two consumers, one function, not two implementations** (§1.1): a batch caller (VectorEngine)
    passes the FULL history in ``bars`` and reads every row at once; an incremental caller
    (BookStrategy/papertrack) passes ``bars`` truncated to "everything so far" and reads only the
    newest row. Because every cell only ever depends on rows with ``ts <=`` its own moment
    instant (the as-of rule below), a longer ``bars`` prefix can only ADD rows at the end, never
    change an already-computed one — batch and incremental agree automatically, with no separate
    "two implementations + equality guard" needed (unlike the fine-to-coarse cadence AGGREGATION
    sub-step in §1.2, which genuinely does need two implementations plus a parity test, because
    ``bars`` there is not yet at the moment's own cadence).

    **as-of semantics** (§3): "already completed bar", never a partial one — the visible value at
    a moment M is read off the last row with ``ts <= M``; a bar whose ``(start, end]`` interval
    has not yet closed by M does not exist yet. Matches the causal contract
    ``quant.papertrack.spec.WeightFn`` already enforces ("only read index <= asof") one level
    lower, and the ``drop_partial=True`` discipline ``quant.data.tick.aggregate`` already applies
    to fine-cadence aggregation ("a forming bar is not a bar").

    **Relationship to ``ohlcv_panels``/``us_ohlcv_panels`` (``quant.data.panel``).** They are NOT
    reimplemented in terms of this function and keep their existing bodies — they are the
    existing SPECIALIZATION this function generalizes: bars already at daily cadence + a single
    ``moments=(SessionMoment(CLOSE),)``-equivalent anchor + the SAME PIT-mask/clean/repair
    layering that module already applies on top. Call ``ohlcv_panels`` for the batch US/CN/basket
    research path (it still does the PIT masking and artifact repair ``panel_view`` does not);
    reach for ``panel_view`` when the caller needs the same field-panel contract off bars that
    are not already at the book's decision cadence, or needs the incremental (row-at-a-time) form.

    **What this function deliberately does NOT do** (scope of qs-v1nr / T2 — see the design
    spec's §7 dependency graph): it does not aggregate fine bars into a coarser cadence (that is
    §1.2's implementation R/N, a separate ticket); it does not apply PIT membership masking or
    ``clean_panel``/``repair_adjustment_artifacts`` (those stay in ``ohlcv_panels`` and its
    per-market builders); and it does not DERIVE an adjustment factor — ``adjustment_scale`` is
    accepted (shape only: ``Symbol -> date-indexed scale``, §2.2/§1.1) and, if given, applied to
    the four price fields via the SAME :func:`_rescale_prices` the daily path already uses
    (``volume`` is left alone); the vendor-scale LOOKUP that produces this argument is qs-spuj's
    job, not this function's. ``adjustment_scale=None`` (the default) is correct for crypto/fx
    (no split/dividend concept, §2.3) and for any caller not yet wired to a factor source.

    **Double-apply guard (qs-08jf).** When ``adjustment_scale`` is given and ``"close"`` is one
    of ``fields``, a best-effort check rejects the one cheaply-detectable case of bars that look
    ALREADY adjusted having a scale applied on top anyway — see
    :func:`_reject_if_adjustment_scale_looks_double_applied`'s own docstring for exactly what it
    can and cannot catch.
    """
    if not moments:
        raise ValueError("panel_view needs at least one moment — an empty tuple decides nothing")
    if not fields:
        raise ValueError(
            "panel_view needs at least one field — an empty tuple materializes nothing"
        )

    governing = _governing_moment_for(moments, fields)
    days = _day_grid(bars)
    if days.empty:
        return {f: pd.DataFrame() for f in fields}

    codes = sorted(bars, key=str)  # deterministic regardless of dict insertion/hash order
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

    if adjustment_scale is not None:
        scale = _scale_frame(adjustment_scale, days, codes)
        if "close" in out:
            _reject_if_adjustment_scale_looks_double_applied(out["close"], scale)
        out = {field: _rescale_prices(out[field], scale, field) for field in out}

    return out


def eodhd_adjustment_scale(
    symbols: Iterable[Symbol],
    *,
    exchange: str = "US",
    root: str | Path | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
) -> dict[Symbol, pd.Series]:
    """§2.2's scale LOOKUP, bridged into :func:`panel_view`'s own ``adjustment_scale`` shape
    (design: ``docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md`` §2.2).

    For each symbol, looks up the exact vendor ``adjusted_close/close`` multiplier
    :func:`quant.data.raw.raw_adjustment_scale` already computes from ``data/raw.py``'s own
    vendor-conversion pass — no scale is re-derived here, this is a table lookup keyed by
    ``(code, trading day)`` plus a ``Symbol``-keying wrapper (``panel_view``'s ``bars``/
    ``adjustment_scale`` are ``Mapping[Symbol, ...]``; ``raw.py`` itself is vendor-native and
    works in plain exchange/code strings, since it predates ``Symbol`` and is also CN's/FX's raw
    backend). The result is passed straight through as ``panel_view(..., adjustment_scale=...)``.

    Not the right lookup for crypto/fx — those have no split/dividend concept (§2.3); pass
    ``adjustment_scale=None`` to ``panel_view`` for them instead of calling this. A symbol with
    no archived vendor scale (or no ``adjusted_close`` column) is simply omitted from the
    result — matching ``panel_view``'s own contract that a symbol absent from
    ``adjustment_scale`` is left at whatever ``_rescale_prices`` does for a symbol column not in
    the scale frame (NaN via ``reindex``, i.e. explicitly "no factor known" rather than a
    silently-assumed identity scale)."""
    from quant.data.raw import raw_adjustment_scale

    out: dict[Symbol, pd.Series] = {}
    for sym in symbols:
        scale = raw_adjustment_scale(exchange, sym.code, root=root, start=start, end=end)
        if not scale.empty:
            out[sym] = scale
    return out
