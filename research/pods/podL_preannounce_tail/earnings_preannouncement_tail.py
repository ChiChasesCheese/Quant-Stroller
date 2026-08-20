"""Tail-risk layers for the CN 业绩预告 (pre-announcement) drift book — the v3 "third pass".

Where this comes from
---------------------
v1 (:mod:`quant.alpha.earnings_preannouncement`) judged the 业绩预告 profit-ratio drift factor
``REJECT (weak-lead)``: 5f-OOS 0.28, cost-robust, but 0.85-correlated with an equal-weight basket.
v2 (:mod:`quant.alpha.earnings_preannouncement_v2`) ran the beta-neutralization ablation and found
the specific edge is **real**: restricting to big surprises (``|cross-sectional z| >= 1.5``) lifts
excess-over-EW Sharpe to ~1.05, survives 2x cost (0.865) and is parameter-stable. It was still
``REJECT`` — the single blocker being a **worst-fold of -1.21** (a specific blow-up in the
2022-12..2024-02 fold, where the EW basket lost less than the big-surprise book did).

This module is the third pass: **a-priori tail-risk layers**, nothing else. It adds no new alpha
and no new selection rule — every function here can only *reduce or delay* exposure the v2 signal
already asked for. That matters for research honesty: a layer that can only de-risk cannot
manufacture an edge, so the only question it can answer is "does capping the left tail cost more
headline than it buys in worst-fold?".

Discipline baked into the defaults
----------------------------------
Every parameter below is an **industry-convention constant, not a searched optimum**, and the
same constant is applied to every fold (no regime-specific tuning, no peeking at the bad fold):

- ``target_vol=0.12`` / ``window=63`` — the standard quarter-window 10-15% annualized vol target.
- ``window=200`` for the regime filter — Faber's 200-day moving-average trend rule, the single
  most-published market-level regime switch.
- ``stop=0.20`` per position and ``threshold=0.20`` for the book circuit breaker — the same 20%
  convention as :func:`quant.portfolio.risk_overlay.drawdown_guard`'s own default.
- ``confirm_days=5`` — one trading week of post-announcement confirmation.

Causality
---------
Every layer decides date ``t``'s exposure from information observable at or before ``t``, and the
backtest engine shifts the resulting weight panel one more bar before it earns anything. Two of
the layers are path-dependent (the position stop and the book drawdown guard) but only ever look
*backwards* along the path, so truncating the future leaves earlier output byte-identical — which
is exactly what ``run_experiment``'s ``truncation_invariance_gate`` checks when these are passed
as ``construct=``.

A footgun this module used to work around — **now obsolete (qs-e1nu.2)**
-----------------------------------------------------------------------
``run_experiment(market=...)`` used to auto-apply :meth:`MarketStructure.enforce` (A-share
no-short / limit-up-down) **only when ``construct`` was None**, so passing a custom ``construct``
silently *disabled* market-structure enforcement and this module re-applied it by hand.
The harness now composes the market's enforcement after the caller's construct unconditionally
(``quant.core.market_structure.compose_constructs``), so :func:`as_construct`'s ``market=``
argument is redundant **when routed through** ``run_experiment(market=...)`` — harmless (enforce
is idempotent), but no longer load-bearing there. It stays load-bearing for callers that invoke
the hook directly, outside the harness (podL's attribution panel does exactly that). Retiring it
belongs to this module's own maintainer, and means checking each call site for which of the two
shapes it is.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "podF2_preannounce_neutral"))

from earnings_preannouncement_v2 import ew_market_return

from quant.core.market_structure import ConstructFn, MarketStructure
from quant.portfolio.construction import vol_target
from quant.portfolio.risk_overlay import drawdown_guard

#: A tail layer: ``(weights, close) -> weights``. Same shape in, same shape out.
WeightLayer = Callable[[pd.DataFrame, pd.DataFrame], pd.DataFrame]


# --------------------------------------------------------------- signal-level: entry confirmation --
def event_age(surprise: pd.DataFrame) -> pd.DataFrame:
    """Bars elapsed since the CURRENT event became visible (0 on the ``pub_date`` bar).

    A "live" run in the PIT surprise panel starts the bar a pre-announcement is published and ends
    when it goes stale. NaN wherever no event is live."""
    live = surprise.notna()
    start = live & ~live.shift(1, fill_value=False)
    pos = np.arange(len(surprise.index), dtype=float)
    start_pos = pd.DataFrame(
        np.where(start.to_numpy(), pos[:, None], np.nan),
        index=surprise.index,
        columns=surprise.columns,
    ).ffill()
    return start_pos.rsub(pd.Series(pos, index=surprise.index), axis=0).where(live)


def since_event_return(surprise: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
    """Cumulative price return from the current event's ``pub_date`` bar through each bar.

    The entry reference is the close of the bar the surprise first became visible, so the value on
    bar ``t`` uses only prices up to ``t``."""
    live = surprise.notna()
    start = live & ~live.shift(1, fill_value=False)
    px = close.reindex(index=surprise.index, columns=surprise.columns)
    entry = px.where(start).ffill().where(live)
    return (px / entry - 1.0).where(live)


def confirmed_surprise(
    surprise: pd.DataFrame, close: pd.DataFrame, *, confirm_days: int = 5
) -> pd.DataFrame:
    """Keep a surprise only once the PRICE has confirmed its direction (v2's other retry path).

    A positive pre-announcement is traded only after ``confirm_days`` bars have passed since the
    announcement AND the cumulative return since the announcement is positive; a negative surprise
    symmetrically requires a negative post-event return. The thesis: the left tail of a drift book
    is dominated by names whose "good news" the market immediately disagreed with, so waiting for
    the market to agree trades away a slice of the drift for a shorter left tail. Non-confirmed
    names read NaN (the downstream ranker simply never sees them)."""
    if confirm_days < 0:
        raise ValueError("confirm_days must be non-negative")
    age = event_age(surprise)
    move = since_event_return(surprise, close)
    aged = age >= float(confirm_days)
    agrees = np.sign(surprise) * np.sign(move) > 0
    return surprise.where(aged & agrees)


# ------------------------------------------------------------------- portfolio-level: tail layers --
def market_index(close: pd.DataFrame) -> pd.Series:
    """Equal-weight price index of the live cross-section — the market-level regime input.

    Same basket :func:`quant.alpha.earnings_preannouncement_v2.ew_market_return` defines, so the
    regime switch is measured on exactly the benchmark the book is judged against."""
    return (1.0 + ew_market_return(close).fillna(0.0)).cumprod().rename("ew_index")


def regime_scale(close: pd.DataFrame, *, window: int = 200) -> pd.Series:
    """Faber 200-day trend filter as a causal 0/1 exposure multiplier on the whole book.

    Invested while the equal-weight market index sits above its ``window``-bar moving average,
    flat below it. The decision on bar ``t`` reads the index through ``t-1`` (a final ``shift(1)``).
    During the warm-up, where no moving average is estimable yet, the scale is 1 (no opinion means
    stay invested — the filter may only ever *remove* exposure on evidence)."""
    if window < 2:
        raise ValueError("window must be >= 2")
    idx = market_index(close)
    ma = idx.rolling(window, min_periods=window).mean()
    above = (idx > ma).where(ma.notna(), True).astype(float)
    return above.shift(1).fillna(1.0).rename("regime_scale")


def apply_regime_gate(
    weights: pd.DataFrame, close: pd.DataFrame, *, window: int = 200
) -> pd.DataFrame:
    """De-risk the whole book to zero while the market index is below its 200-day average."""
    return weights.mul(regime_scale(close, window=window).reindex(weights.index), axis=0)


def apply_vol_target(
    weights: pd.DataFrame,
    close: pd.DataFrame,
    *,
    target_vol: float = 0.12,
    window: int = 63,
    periods_per_year: int = 252,
    max_gross: float = 1.0,
) -> pd.DataFrame:
    """Volatility-target the book (:func:`quant.portfolio.construction.vol_target`), un-levered.

    The textbook tail layer: shrink when trailing realized portfolio vol runs hot. ``max_gross``
    caps gross exposure at 1.0 because an A-share cash book cannot lever up — so this layer is
    strictly de-risking, never a hidden leverage bet. Warm-up bars (no trailing vol estimate yet)
    and degenerate bars (a book held flat across the whole trailing window has zero realized vol,
    so the raw scale is infinite) keep the unscaled book rather than sitting out or exploding."""
    rets = close.pct_change(fill_method=None)
    scaled = vol_target(
        weights, rets, target_vol=target_vol, window=window, periods_per_year=periods_per_year
    ).replace([np.inf, -np.inf], np.nan)
    out = scaled.where(scaled.notna(), weights)
    gross = out.abs().sum(axis=1).replace([np.inf, -np.inf], np.nan)
    cap = (max_gross / gross.replace(0.0, np.nan)).clip(upper=1.0).fillna(1.0)
    return out.mul(cap, axis=0)


def apply_drawdown_guard(
    weights: pd.DataFrame, close: pd.DataFrame, *, threshold: float = 0.20
) -> pd.DataFrame:
    """Book-level circuit breaker: stand aside once the book is ``threshold`` below its peak.

    Wraps :func:`quant.portfolio.risk_overlay.drawdown_guard` — the book's own return path is
    reconstructed from the target weights (yesterday's weights earn today's return) and the guard
    lags its decision one further bar, so no return can move the same bar's exposure."""
    rets = close.pct_change(fill_method=None).reindex_like(weights)
    port = (weights.shift(1) * rets).sum(axis=1, min_count=1).fillna(0.0)
    return weights.mul(drawdown_guard(port, threshold=threshold), axis=0)


def apply_position_stop(
    weights: pd.DataFrame, close: pd.DataFrame, *, stop: float = 0.20
) -> pd.DataFrame:
    """Per-name stop-loss: flatten a leg once it is ``stop`` below its own entry price.

    A "leg" is one contiguous run of positive weight in a name. The entry reference is the close
    of the bar the leg opened; once the cumulative return from that close breaches ``-stop`` the
    name is held at zero for the rest of that leg (no re-entry until the signal drops and re-picks
    it). Freed weight goes to cash — it is deliberately NOT redistributed, so the stop can only
    shrink the book. Uses closes through bar ``t`` for bar ``t``'s decision, which the engine then
    shifts one more bar before trading it."""
    if not 0.0 < stop < 1.0:
        raise ValueError("stop must be a fraction in (0, 1)")
    w = weights.fillna(0.0)
    px = close.reindex(index=w.index, columns=w.columns).to_numpy(dtype=float)
    vals = w.to_numpy(dtype=float).copy()
    n_cols = vals.shape[1]
    entry = np.full(n_cols, np.nan)
    stopped = np.zeros(n_cols, dtype=bool)
    for i in range(vals.shape[0]):
        active = vals[i] > 0.0
        flat = ~active
        entry[flat] = np.nan
        stopped[flat] = False
        opening = active & np.isnan(entry)
        entry[opening] = px[i][opening]
        with np.errstate(invalid="ignore", divide="ignore"):
            cum = px[i] / entry - 1.0
        stopped |= active & np.isfinite(cum) & (cum <= -stop)
        vals[i] = np.where(active & stopped, 0.0, vals[i])
    return pd.DataFrame(vals, index=w.index, columns=w.columns)


# --------------------------------------------------------------------------------- composition ----
def compose(*layers: WeightLayer) -> WeightLayer:
    """Chain tail layers left-to-right (each sees the previous layer's output)."""

    def _composed(weights: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
        out = weights
        for layer in layers:
            out = layer(out, close)
        return out

    return _composed


def as_construct(layer: WeightLayer, *, market: str | None = None) -> ConstructFn:
    """Adapt a tail layer to ``run_experiment(construct=...)``, re-applying market structure.

    **``market=`` is redundant ONLY when this construct is routed through
    ``run_experiment(market=...)``** (qs-e1nu.2): the harness used to auto-enforce a named
    market's no-short / price-limit rules only when ``construct`` was None, so a custom construct
    had to re-apply them itself; it now always composes the market's own enforcement after the
    caller's, making that second application a no-op there (enforce is idempotent).

    It is **not** redundant for a caller that invokes the returned hook directly, without the
    harness — e.g. ``research/pods/podL_preannounce_tail/eval.py:_effective_weights``, which
    calls ``construct(w, bundle)`` by hand to build its attribution panel. Dropping ``market=``
    there silently un-enforces that panel (measured: 0.08 of weight). So this argument is not
    dead code to delete on sight; retiring it means checking each call site for which of the two
    shapes it is."""
    structure = MarketStructure.from_market(market) if market is not None else None

    def _construct(weights: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close = bundle["close"]
        out = layer(weights, close)
        return structure.enforce(out, close) if structure is not None else out

    return _construct
