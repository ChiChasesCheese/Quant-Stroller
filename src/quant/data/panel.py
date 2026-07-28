"""UniversePanel — the market-agnostic cross-sectional research contract.

A cross-sectional equity factor only needs two aligned (date x code) panels: an adjusted,
survivorship-free close (non-members NaN) and the point-in-time membership mask. Both the CN
(:func:`quant.data.cn_ashare.cn_panel`) and US (:func:`sp500_panel`) data layers produce that
shape, so a factor written against ``UniversePanel`` runs on either market — the per-market
data dirty-work (jqdata pre_close adjustment vs Yahoo, different index files) stays behind the
respective builders. ``Panel`` is the plain concrete holder adapters return.

**panel_view (qs-v1nr) vs ohlcv_panels/us_ohlcv_panels — which to call.** :func:`panel_view` is
the cadence-generic primitive (design:
``docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md`` §1.1): given
native-cadence per-symbol ``bars`` (daily, 1m, tick — whatever the source hands over) and a
declared set of decision ``moments``, it produces the SAME ``field -> (moment x code)`` panel
shape either engine consumes, without caring what cadence the input arrived at.
``ohlcv_panels``/``us_ohlcv_panels`` are NOT superseded by it and are not rewritten here — they
remain the batch, US-market, daily-only, PIT-masked + artifact-repaired entry point every
existing caller (qlib mining, ``run_experiment`` gating, deployment) already uses. The precise
relationship: ``ohlcv_panels("us.stock", ...)`` is what you get by (a) handing ``panel_view``
bars that are ALREADY daily-cadence, (b) declaring a single moment — the session's CLOSE anchor
— so every requested field is read off that one anchor's own row, and (c) layering the SAME PIT
membership mask + ``clean_panel`` + ``repair_adjustment_artifacts`` treatments (data/panel.py's
own module logic) on top, which ``panel_view`` itself deliberately does NOT perform (see its
docstring). Call ``ohlcv_panels`` for the batch US/CN/basket research path unchanged; reach for
``panel_view`` when a caller (a finer-cadence VectorEngine window, or a live BookStrategy/
papertrack replay) needs the same field-panel CONTRACT off bars that are not already at the
book's decision cadence — see :func:`panel_view`'s own docstring for the full contract.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, runtime_checkable
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

if TYPE_CHECKING:
    from quant.core.symbols import Symbol
    from quant.data.universe import SP500Universe

_OHLCV = ["open", "high", "low", "close", "volume"]


@runtime_checkable
class UniversePanel(Protocol):
    """Aligned (date x code) cross-sectional inputs. ``close`` is adjusted + PIT-masked (non-member
    cells NaN); ``members`` is the boolean point-in-time index-membership mask on the same grid."""

    @property
    def close(self) -> pd.DataFrame: ...

    @property
    def members(self) -> pd.DataFrame: ...


@dataclass(frozen=True)
class Panel:
    """Concrete :class:`UniversePanel` holder — what market adapters return."""

    close: pd.DataFrame
    members: pd.DataFrame


def sp500_panel(
    start: datetime,
    end: datetime,
    *,
    store: object | None = None,
    source: object | None = None,
    universe: SP500Universe | None = None,
) -> Panel:
    """US adapter: the survivorship-free, PIT-masked S&P 500 close panel as a UniversePanel.

    A thin wrapper over :func:`quant.data.universe.sp500_close_panel` (which already returns the
    masked close + membership matrix), so US cross-sectional research uses the same contract as
    CN's :func:`quant.data.cn_ashare.cn_panel`."""
    from quant.data.universe import sp500_close_panel

    close, members, _missing = sp500_close_panel(
        start, end, store=store, source=source, universe=universe
    )
    return Panel(close=close, members=members)


def ohlcv_panels(
    market: str,
    start: datetime,
    end: datetime,
    *,
    raw_root: str | Path | None = None,
    universe: SP500Universe | None = None,
    codes: list[str] | None = None,
    cn_universe: str = "hs300+zz500",
    audit: bool = True,
) -> dict[str, pd.DataFrame]:
    """One L2 OHLCV entry point across markets — callers stop branching per market.

    Returns aligned ``{open,high,low,close,volume,vwap}`` for ``market`` with the
    correct per-market layering behind the seam:

    * ``cn.stock`` → :func:`quant.data.cn_ashare.cn_ohlcv_panels` (jqdata pre_close,
      survivorship-free, PIT-masked);
    * ``us.stock`` → :func:`us_ohlcv_panels` (lake L1 adjusted + SP500 PIT mask + clean);
    * ``fx.spot`` / ``crypto.spot`` → the lake basket (adjusted L1 + clean; a fixed
      basket has no index-membership/survivorship concept, so no PIT mask).

    Mining, gating and deployment all call this, so they share one universe per market.
    """
    if market == "cn.stock":
        from quant.data.cn_ashare import cn_ohlcv_panels

        panels = cn_ohlcv_panels(cn_universe, start=start, end=end)
    elif market == "us.stock":
        panels = us_ohlcv_panels(start, end, raw_root=raw_root, universe=universe)
    elif market in ("fx.spot", "crypto.spot"):
        if not codes:
            raise ValueError(
                f"{market} needs an explicit codes=[...] basket (a fixed basket has no "
                "index-membership concept to default to) — an empty basket would silently "
                "return empty panels"
            )
        exchange = "FOREX" if market == "fx.spot" else "CC"
        panels = _raw_basket_panels(exchange, codes, raw_root=raw_root, start=start, end=end)
    else:
        raise ValueError(f"no L2 ohlcv_panels for market {market!r}")

    if audit:
        # hard gate on the default read path: a phantom split move / non-positive print in a
        # supposedly adjusted panel makes every downstream return fiction — fail loud here
        # rather than let it reach a backtest. Opt out with audit=False for raw inspection.
        from quant.data.quality import audit_panels

        audit_panels(panels).raise_if_failed()
    return panels


@runtime_checkable
class _MomentLike(Protocol):
    """Structural twin of :class:`quant.strategy.contract.DecisionMoment` — only the three
    members :func:`panel_view` reads.

    Not imported by name on purpose: ``quant.strategy`` already imports ``quant.data`` (e.g.
    ``quant.strategy.sell_vol`` -> ``quant.data.options.black_scholes``), so a runtime
    ``quant.data -> quant.strategy`` edge would close a cycle the module-graph's
    acyclic-siblings contract forbids (``uv run lint-imports``) — the same seam
    ``quant.experiment.replay_decisions.ReplayableBook`` already uses to dodge the identical
    problem one layer up. Declared as read-only ``@property`` (not plain attributes) so
    ``DecisionMoment`` — a frozen dataclass whose fields mypy treats as read-only — satisfies
    this protocol structurally, exactly as that module's docstring explains for its own twins.
    """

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

    **Relationship to ``ohlcv_panels``/``us_ohlcv_panels`` (this module).** They are NOT
    reimplemented in terms of this function and keep their existing bodies — they are the
    existing SPECIALIZATION this function generalizes: bars already at daily cadence + a single
    ``moments=(SessionMoment(CLOSE),)``-equivalent anchor + the SAME PIT-mask/clean/repair
    layering this module already applies on top. Call ``ohlcv_panels`` for the batch US/CN/basket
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


def _rescale_prices(field: pd.DataFrame, scale: pd.DataFrame, name: str) -> pd.DataFrame:
    """Apply the artifact repair's price multiplier to a *price* field (qs-yhs1).

    ``open/high/low`` must be back-adjusted by the same factor as ``close``, else a rescaled
    close would sit outside its own unrescaled high/low. ``volume`` is a share count, not a
    price, and is left alone (the repaired cells are NaN'd by the shared cell mask anyway)."""
    if name == "volume" or scale.empty:
        return field
    return field * scale.reindex(index=field.index, columns=field.columns)


def _raw_basket_panels(
    exchange: str,
    codes: list[str],
    *,
    raw_root: str | Path | None,
    start: datetime,
    end: datetime,
) -> dict[str, pd.DataFrame]:
    """L2 for a fixed basket (FX/crypto): lake L1 (adjusted) + clean, no PIT mask."""
    from quant.data.artifacts import clean_panel, repair_adjustment_artifacts
    from quant.data.raw import raw_ohlcv_panels

    panels = raw_ohlcv_panels(exchange, codes, root=raw_root, start=start, end=end)
    empty = {f: pd.DataFrame() for f in [*_OHLCV, "vwap"]}
    if panels["close"].empty:
        return empty
    # qs-yhs1: date-local adjustment repair BEFORE the cleaner, so an unadjusted split costs one
    # bar's return instead of the instrument's whole history. ``scale`` carries the same
    # multiplier to open/high/low so the OHLC bar stays internally coherent.
    repaired, scale, _repairs = repair_adjustment_artifacts(panels["close"], panels["volume"])
    cleaned, _n, dropped = clean_panel(repaired)
    cleaned = cleaned[[c for c in cleaned.columns if c not in set(dropped)]]
    cleaned = cleaned.dropna(how="all", axis=1).dropna(how="all", axis=0)
    if cleaned.empty:
        return empty
    cell = cleaned.notna()
    out = {
        f: _rescale_prices(panels[f], scale, f)
        .reindex(index=cleaned.index, columns=cleaned.columns)
        .where(cell)
        for f in _OHLCV
    }
    out["close"] = cleaned
    out["vwap"] = (out["high"] + out["low"] + out["close"]) / 3.0
    return out


def us_ohlcv_panels(
    start: datetime,
    end: datetime,
    *,
    raw_root: str | Path | None = None,
    universe: SP500Universe | None = None,
) -> dict[str, pd.DataFrame]:
    """US L2 OHLCV builder: EODHD lake (L1 adjusted) + SP500 PIT mask + clean.

    The US twin of :func:`quant.data.cn_ashare.cn_ohlcv_panels`. Composes the three
    layers explicitly and in order:

    * **L1** — :func:`quant.data.raw.raw_ohlcv_panels` reads the archived lake on the
      adjusted basis (splits/dividends/spinoffs folded; the MO-class phantom is gone);
    * **L2 mask** — :class:`SP500Universe`'s point-in-time membership matrix NaNs any
      cell for a date the ticker was not an index member (survivorship-free: a name
      that later left the index is held only while it belonged, then liquidated);
    * **L2 clean** — :func:`quant.data.artifacts.clean_panel` drops whole-ticker
      garbage feeds and impossible ticks, applied coherently across all OHLCV fields.

    Returns ``{open,high,low,close,volume,vwap}`` on one aligned (date x code) grid, so
    the same universe feeds qlib mining, ``run_experiment`` gating, and deployment —
    no caller re-masks L1 by hand. ``vwap`` is the typical price (H+L+C)/3."""
    from quant.data.artifacts import clean_panel, repair_adjustment_artifacts
    from quant.data.raw import raw_ohlcv_panels
    from quant.data.universe import SP500Universe

    uni = universe or SP500Universe()
    codes = uni.tickers_in_range(pd.Timestamp(start), pd.Timestamp(end))
    panels = raw_ohlcv_panels("US", codes, root=raw_root, start=start, end=end)
    close = panels["close"]
    empty = {f: pd.DataFrame() for f in [*_OHLCV, "vwap"]}
    if close.empty:
        return empty
    idx = close.index
    assert isinstance(idx, pd.DatetimeIndex)
    members = uni.membership_matrix(idx).reindex(columns=close.columns, fill_value=False)
    # qs-yhs1: repair adjustment artifacts per DATE before cleaning. A leaked split / spinoff
    # step / terminal merger print used to cost the name its entire history (whole-ticker
    # exclusion) — an outcome-correlated edit, since the criterion is a realized return and the
    # names it deletes are disproportionately the merger delistings a survivorship-free panel
    # exists to carry. The volume panel supplies the evidence that separates artifact from event.
    masked_close = close.where(members)
    masked_volume = panels["volume"].reindex(columns=close.columns).where(members)
    repaired, scale, _repairs = repair_adjustment_artifacts(masked_close, masked_volume)
    cleaned, _n, dropped = clean_panel(repaired)
    keep_cols = [c for c in cleaned.columns if c not in set(dropped)]
    cleaned = cleaned[keep_cols].dropna(how="all", axis=1).dropna(how="all", axis=0)
    if cleaned.empty:
        return empty
    cell_mask = cleaned.notna()  # PIT + clean, coherent across fields
    out = {
        f: _rescale_prices(panels[f], scale, f)
        .reindex(index=cleaned.index, columns=cleaned.columns)
        .where(cell_mask)
        for f in _OHLCV
    }
    out["close"] = cleaned
    out["vwap"] = (out["high"] + out["low"] + out["close"]) / 3.0
    return out
