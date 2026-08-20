"""Cross-sectional exit overlay — per-position stop-loss / take-profit / trailing.

The vectorized research book (:func:`quant.experiment.vault_gate.panel_signal`) holds each
selected name from one rebalance to the next, close-to-close. A real hedge-fund book manages
each position *between* rebalances: a stop-loss cuts a name that craters, a take-profit banks
a spike, a trailing stop protects an open gain. This module is that overlay as a pure weight
transform — ``apply_exit_overlay(weights, bundle, policy)`` returns an adjusted weight panel
where a held name is set to cash (weight 0) from the bar an exit would trigger until its next
rebalance, and re-enters when the book is re-struck.

It composes with **any** cross-sectional signal: wrap the ``SignalFn`` with
:func:`exit_overlay_signal` and pass it to ``run_experiment`` (market-structure enforcement
still runs afterwards on the effective book). Exit triggers reuse :class:`ExitPolicy` and its
``minimal_roi`` bucket logic (``_roi_for``) — the same rules the single-name freqtrade path
(:func:`quant.strategy.exits.simulate_exits`) uses — sign-aware so short legs stop on adverse
*up* moves.

**Fidelity contract.** The research book is close-to-close, so the overlay is an
*approximation*: when an intrabar extreme (low for a long, high for a short) would have
pierced a level during bar *j*, the name is flattened from bar *j* onward — the trigger bar's
own close-to-close move is still booked, then the position is flat. True intrabar fill prices
are the execution gate's job (``NautilusEngine``); this is the honest research-gate view of
"would exit management have helped this factor". Strictly causal: the decision at bar *j*
depends only on bars up to and including *j* within the holding run (truncation-invariant).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.engine import SignalFn
from quant.strategy.exits import ExitPolicy, _roi_for


def _run_starts(rebalance: np.ndarray | None, w: np.ndarray, n: int) -> list[int]:
    """Bar indices that start a fresh holding run.

    With an explicit ``rebalance`` mask (the book was re-struck on those bars) a run starts on
    every rebalance bar — a name held at the same weight across a re-strike is still re-entered
    at the new price. Without one, infer runs from weight changes (a new nonzero level)."""
    if rebalance is not None:
        return [i for i in range(n) if rebalance[i]]
    starts = []
    prev = 0.0
    for i in range(n):
        cur = 0.0 if not np.isfinite(w[i]) else w[i]
        if cur != prev and cur != 0.0:
            starts.append(i)
        prev = cur
    return starts


def apply_exit_overlay(
    weights: pd.DataFrame,
    bundle: dict[str, pd.DataFrame],
    policy: ExitPolicy,
    *,
    rebalance: np.ndarray | None = None,
    bar_minutes: int | None = None,
) -> pd.DataFrame:
    """Return ``weights`` with each held position flattened to cash after its first exit.

    ``bundle`` supplies ``close`` (entry reference at a run's first bar) and ``high``/``low``
    (intrabar extremes for trigger checks; default to ``close`` if absent). ``rebalance`` is a
    boolean mask over the date index marking re-strike bars — pass
    :func:`quant.alpha.cross_section._month_start` for a monthly book; when ``None``, runs are
    inferred from weight changes. Long and short legs are handled by the weight's sign.
    """
    idx = weights.index
    n = len(idx)
    cols = list(weights.columns)
    close = bundle["close"].reindex(index=idx, columns=cols)
    high = bundle.get("high", close).reindex(index=idx, columns=cols)
    low = bundle.get("low", close).reindex(index=idx, columns=cols)
    if bar_minutes is None and isinstance(idx, pd.DatetimeIndex) and n > 1:
        spacing = idx.to_series().diff().median()
        bar_minutes = max(1, int(spacing.total_seconds() // 60)) if pd.notna(spacing) else 1
    bar_minutes = bar_minutes or 1

    adj = weights.copy()
    for c in cols:
        w = weights[c].to_numpy(dtype=float)
        hi = high[c].to_numpy(dtype=float)
        lo = low[c].to_numpy(dtype=float)
        cl = close[c].to_numpy(dtype=float)
        starts = _run_starts(rebalance, w, n)
        for k, s in enumerate(starts):
            e = starts[k + 1] if k + 1 < len(starts) else n
            wv = w[s]
            if not np.isfinite(wv) or wv == 0.0 or not np.isfinite(cl[s]) or cl[s] <= 0:
                continue
            trigger = _first_trigger(hi, lo, cl[s], s, e, policy, bar_minutes, sign=np.sign(wv))
            if trigger is not None:
                adj.iloc[trigger:e, adj.columns.get_loc(c)] = 0.0
    return adj


def _first_trigger(
    hi: np.ndarray,
    lo: np.ndarray,
    entry: float,
    start: int,
    end: int,
    policy: ExitPolicy,
    bar_minutes: int,
    *,
    sign: float,
) -> int | None:
    """First bar in ``(start, end)`` where an exit triggers, else ``None``.

    Priority mirrors ``simulate_exits``: stop-loss → roi → trailing. Returns computed from
    the position's own P&L (``sign``-aware): a long loses on the low, a short on the high."""
    peak = entry  # best price seen in the position's favor
    for j in range(start + 1, end):
        if not np.isfinite(hi[j]) or not np.isfinite(lo[j]):
            continue
        if sign > 0:
            adverse_ret = lo[j] / entry - 1.0
            favor_ret = hi[j] / entry - 1.0
            peak = max(peak, hi[j])
            peak_ret = peak / entry - 1.0
        else:
            adverse_ret = entry / hi[j] - 1.0
            favor_ret = entry / lo[j] - 1.0
            peak = min(peak, lo[j])
            peak_ret = entry / peak - 1.0
        elapsed = (j - start) * bar_minutes
        if policy.stoploss > -1.0 and adverse_ret <= policy.stoploss:
            return j
        if favor_ret >= _roi_for(policy, elapsed):
            return j
        if policy.trailing_stop and peak_ret >= policy.trailing_stop_positive_offset:
            if sign > 0 and lo[j] <= peak * (1.0 - policy.trailing_stop_positive):
                return j
            if sign < 0 and hi[j] >= peak * (1.0 + policy.trailing_stop_positive):
                return j
    return None


def exit_overlay_signal(
    base: SignalFn, policy: ExitPolicy, *, bar_minutes: int | None = None
) -> SignalFn:
    """Wrap a ``SignalFn`` so its book is run through the exit overlay, rebalanced monthly.

    The wrapped signal computes the base weights, then flattens each held name after its first
    exit trigger within the month, re-entering survivors at the next month-start. Drop-in for
    ``run_experiment(exit_overlay_signal(panel_signal(...), policy), bundle, market=...)``.
    """
    from quant.alpha.cross_section import _month_start

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        w = base(bundle)
        reb = _month_start(w.index) if isinstance(w.index, pd.DatetimeIndex) else None
        return apply_exit_overlay(w, bundle, policy, rebalance=reb, bar_minutes=bar_minutes)

    return signal
