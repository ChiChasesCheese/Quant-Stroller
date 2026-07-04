"""Central two-tier risk + dynamic capital allocation — the "pod book".

This is the missing pillar identified in ``docs/architecture/citadel-framework-prd.md``:
the layer that turns a pile of independent alpha *pods* (return streams) into a
Citadel-style book. It is *superordinate* to any single pod and runs two tiers of
control at once — per-pod drawdown stop-outs (the documented Millennium
5%->de-risk / 7.5%->kill pattern) and a firm-aggregate gross cap — on top of
dynamic, Sharpe-keyed capital allocation (capital flows to the high-Sharpe
survivors, away from the limit-breachers).

Every decision is strictly CAUSAL: the capital/risk applied on day t is a function
of returns observed only through t-1 (mirrors ``portfolio.construction.vol_target``
and ``portfolio.risk_overlay.drawdown_guard``). The output is a plain return/weight
panel, so a book composed here flows straight into ``experiment.run_experiment``'s
gates — a leaky allocator fails the truncation gate exactly like a leaky signal does.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from quant.portfolio.construction import cap_weights, risk_parity
from quant.portfolio.risk_overlay import drawdown_series
from quant.portfolio.sleeves import align_returns


@dataclass(frozen=True)
class PodRiskLimits:
    """Per-pod risk budget.

    Defaults follow the documented Millennium stop-out pattern: a drawdown past
    ``derisk_drawdown`` (≈5%) cuts the pod's capital to ``derisk_scale`` (≈half);
    a drawdown past ``kill_drawdown`` (≈7.5%) terminates the pod. The de-risk band
    is recoverable; the kill is permanent (latched) for the rest of the sample —
    the automatic, conviction-free stop-out that removes a human's reluctance to
    cut a losing book.
    """

    derisk_drawdown: float = 0.05
    kill_drawdown: float = 0.075
    derisk_scale: float = 0.5
    relock: int = 0

    def __post_init__(self) -> None:
        if not 0.0 < self.derisk_drawdown < self.kill_drawdown:
            raise ValueError("require 0 < derisk_drawdown < kill_drawdown")
        if not 0.0 <= self.derisk_scale < 1.0:
            raise ValueError("derisk_scale must be in [0, 1)")
        if self.relock < 0:
            raise ValueError("relock must be >= 0 (0 = permanent kill latch)")


# A shared default-limits singleton (avoids a function call in argument defaults).
_DEFAULT_LIMITS = PodRiskLimits()


@dataclass
class AllocationResult:
    """The book and its audit trail.

    ``firm_return`` is the aggregate book return stream (a valid ``run_experiment``
    input); ``weights`` is the per-pod effective capital actually held after the
    stop-out and gross cap; ``stopout`` is the per-pod risk multiplier (for audit).
    """

    firm_return: pd.Series
    weights: pd.DataFrame
    stopout: pd.DataFrame


def pod_stopout(returns: pd.Series, limits: PodRiskLimits = _DEFAULT_LIMITS) -> pd.Series:
    """Causal exposure multiplier for one pod.

    Returns ``1.0`` normally, ``limits.derisk_scale`` while the pod's drawdown sits in
    the de-risk band, and ``0.0`` once the kill threshold is breached. The kill is
    LATCHED — permanent for the rest of the sample (unlike the recoverable de-risk
    band), via a cumulative-max on the breach flag. The decision on day t uses the
    drawdown observed through t-1 (shift one day), so a loss printed on day t cannot
    move day t's own exposure.

    With ``limits.relock > 0`` the kill is no longer permanent: the slot reopens after a
    ``relock``-bar cooldown with the high-water mark reset — a fresh replacement pod taking
    over a terminated one's slot (the pod-replacement lifecycle). ``relock = 0`` (default)
    keeps the permanent latch and the fast vectorized path below, byte-for-byte unchanged.
    """
    if limits.relock == 0:
        dd = drawdown_series(returns)
        killed = (dd <= -limits.kill_drawdown).cummax()  # True from the first kill onward
        derisked = dd <= -limits.derisk_drawdown
        scale = pd.Series(1.0, index=returns.index)
        scale = scale.where(~derisked, limits.derisk_scale)  # de-risk band -> half (recoverable)
        scale = scale.where(~killed, 0.0)  # kill latch overrides -> flat (permanent)
        return scale.shift(1).fillna(1.0)
    return _pod_stopout_relock(returns, limits)


def _pod_stopout_relock(returns: pd.Series, limits: PodRiskLimits) -> pd.Series:
    """Stateful pod stop-out with a finite kill cooldown (the relock>0 path).

    A causal event loop: the multiplier for day t is decided from the pod's drawdown through
    t-1; a kill locks the slot flat for ``limits.relock`` bars, after which the high-water
    mark is reset and a fresh pod resumes from there. Equivalent to the vectorized path up to
    the first kill; only the post-kill behavior (cooldown + replacement vs permanent) differs.
    """
    rets = returns.fillna(0.0).to_numpy(dtype=float)
    n = len(rets)
    mult = np.ones(n, dtype=float)
    equity = 1.0
    peak = 1.0
    locked = 0
    for t in range(n):
        if t > 0:
            if locked > 0:
                mult[t] = 0.0
                locked -= 1
                if locked == 0:
                    peak = equity  # fresh replacement pod: reset the high-water mark
            else:
                dd = equity / peak - 1.0
                if dd <= -limits.kill_drawdown:
                    mult[t] = 0.0
                    locked = limits.relock
                elif dd <= -limits.derisk_drawdown:
                    mult[t] = limits.derisk_scale
        equity *= 1.0 + rets[t]
        if t == 0:
            peak = equity  # seed the high-water mark on the first bar (matches drawdown_series)
        elif locked == 0 and equity > peak:
            peak = equity
    return pd.Series(mult, index=returns.index)


def gross_exposure(weights: pd.DataFrame) -> pd.Series:
    """Per-date gross exposure (sum of absolute weights, the L1 leverage)."""
    return weights.abs().sum(axis=1)


def net_exposure(weights: pd.DataFrame) -> pd.Series:
    """Per-date net exposure (signed sum of weights — directional tilt)."""
    return weights.sum(axis=1)


def cap_gross(weights: pd.DataFrame, *, max_gross: float = 1.0) -> pd.DataFrame:
    """Scale each date's book DOWN so its gross exposure never exceeds ``max_gross``.

    Only ever de-levers: a book already inside the cap is returned untouched (the
    firm pulls risk from over-extended dates, it never forces leverage up). This is
    the firm-aggregate tier sitting above the per-pod stop-outs.
    """
    if max_gross <= 0.0:
        raise ValueError("max_gross must be positive")
    gross = gross_exposure(weights)
    factor = (max_gross / gross.replace(0.0, np.nan)).clip(upper=1.0).fillna(1.0)
    return weights.mul(factor, axis=0)


def rolling_sharpe_weights(
    returns: pd.DataFrame, *, window: int, periods_per_year: int = 252
) -> pd.DataFrame:
    """Causal capital weights proportional to each pod's trailing Sharpe.

    Capital flows to the pods with the strongest recent risk-adjusted return; a pod
    whose trailing Sharpe is <= 0 receives zero capital (no negative allocation). The
    Sharpe at date t is estimated from a trailing ``window`` and lagged one day, so the
    weight on date t uses only returns observed before t. Each row's positive weights
    are normalized to sum to 1 (a fully-invested, long-only allocation across pods);
    a row where every pod has non-positive Sharpe allocates nothing (sums to 0).
    """
    mean = returns.rolling(window, min_periods=window).mean()
    std = returns.rolling(window, min_periods=window).std(ddof=0)
    sharpe = (mean / std.replace(0.0, np.nan)) * np.sqrt(periods_per_year)
    pos = sharpe.clip(lower=0.0)
    total = pos.sum(axis=1, min_count=1)  # NaN during warmup; 0.0 when all Sharpes <= 0
    weights = pos.div(total, axis=0)
    weights[total == 0.0] = 0.0  # valid-but-flat rows -> no allocation (not NaN)
    return weights.shift(1)


def erc_weights(returns: pd.DataFrame, *, window: int) -> pd.DataFrame:
    """Causal equal-risk-contribution (risk-parity) capital weights across pods.

    The Bridgewater-style sibling of :func:`rolling_sharpe_weights`: instead of chasing
    trailing Sharpe, capital is set so every pod contributes the same share of book
    variance — for uncorrelated pods that is inverse-vol; a cluster of pods sharing one
    driver is jointly de-weighted. Each date's covariance is estimated over the trailing
    ``window`` of returns *through t-1* (lagged one day, so a return printed on day t
    cannot move day t's capital) and solved by
    :func:`quant.portfolio.construction.risk_parity` (Spinu cyclical descent) — the
    single-date primitive is reused, this wrapper only adds the causal rolling schedule.

    Conventions mirror ``rolling_sharpe_weights``: warmup rows (before the first full
    window) are NaN — no allocation; valid rows are long-only and normalized to sum to 1.
    A pod with zero (or non-finite) variance over the trailing window has no risk to
    parity-weight and receives 0 — the live pods still normalize to a fully-invested row;
    a row where *every* pod is degenerate allocates nothing (all zeros, like an
    all-non-positive-Sharpe row there).
    """
    cols = returns.columns
    out = np.full((len(returns), len(cols)), np.nan)
    for t in range(window, len(returns)):
        trailing = returns.iloc[t - window : t]  # rows t-window..t-1 — lagged, causal
        cov = trailing.cov()
        # a zero/non-finite-variance pod has no risk to parity-weight and would divide-by-zero
        # in the Spinu descent — NaN its row/column so risk_parity drops it to 0 weight.
        var = np.diag(cov.to_numpy(dtype=float))
        dead = ~np.isfinite(var) | (var <= 0.0)
        if dead.any():
            cov.iloc[dead, :] = np.nan
            cov.iloc[:, dead] = np.nan
        out[t] = risk_parity(cov).to_numpy(dtype=float)
    return pd.DataFrame(out, index=returns.index, columns=cols)


def correlation_penalty(returns: pd.DataFrame, *, window: int) -> pd.DataFrame:
    """Causal per-pod multiplier in [0, 1] that down-weights a pod redundant with the book.

    De-correlation is the product: a pod whose returns mirror the rest of the book adds no
    diversification and is penalized toward 0; an independent pod keeps its full weight (1).
    The penalty on date t is ``1 - mean_j |corr(i, j)|`` over the other pods j, estimated
    from a trailing ``window`` and lagged one day, so it never looks ahead. With fewer than
    two pods there is nothing to de-correlate against and the multiplier is a constant 1.
    """
    cols = returns.columns
    n = len(cols)
    if n < 2:
        return pd.DataFrame(1.0, index=returns.index, columns=cols)
    rc = returns.rolling(window, min_periods=window).corr()
    absc = rc.abs()
    # each (date, pod) row sums |corr| over all pods incl. self (=1); drop the self term and
    # divide by the number of *valid* (non-NaN) peers — a peer whose correlation is undefined
    # (e.g. a zero-variance pod over the window) must not dilute the average. A pod with no
    # valid peers at all yields NaN (it has no measurable redundancy; dropped downstream).
    valid_peers = absc.notna().sum(axis=1) - 1.0  # non-NaN off-diagonal count (self is notna)
    mean_abs = (absc.sum(axis=1) - 1.0) / valid_peers.where(valid_peers > 0)
    panel = mean_abs.unstack().reindex(columns=cols)  # (date x pod) mean abs correlation
    penalty = (1.0 - panel).clip(lower=0.0, upper=1.0)
    return penalty.shift(1)


def allocate(
    pod_returns: dict[str, pd.Series] | pd.DataFrame,
    *,
    window: int,
    limits: PodRiskLimits = _DEFAULT_LIMITS,
    max_gross: float = 1.0,
    periods_per_year: int = 252,
    decorrelate: bool = False,
    max_weight: float | None = None,
) -> AllocationResult:
    """Run a set of pod return streams through the full two-tier book.

    Pipeline (all causal): per-pod drawdown stop-out (tier 1) -> dynamic
    Sharpe-keyed capital weights -> firm-aggregate gross cap (tier 2) -> aggregate
    book return. ``pod_returns`` may be a ``{name: return_series}`` mapping (inner-joined
    on common dates) or an aligned return DataFrame. With ``decorrelate=True`` the capital
    weights are additionally tilted by :func:`correlation_penalty` (capital flows to pods
    that diversify the book, away from redundant ones) before the stop-out and gross cap.
    ``max_weight`` (if set) caps each pod's share of capital via
    :func:`quant.portfolio.construction.cap_weights` — the single-pod concentration limit a
    central risk desk imposes so no one pod owns the book.

    Note: the kill is a permanent latch (a terminated pod never returns), so over a
    long sample a book of volatile pods will steadily lose members — the real platform
    continuously onboards fresh pods to replace killed ones. That pod-replacement
    lifecycle is future work (tracked in ``research/BACKLOG.md``); for a research book,
    raise ``kill_drawdown`` or cap the sample length to study allocation in isolation.
    """
    panel = pod_returns if isinstance(pod_returns, pd.DataFrame) else align_returns(pod_returns)
    panel = panel.sort_index()

    # tier 1 — per-pod drawdown stop-out (causal, latched kill)
    stop = pd.DataFrame(
        {c: pod_stopout(panel[c], limits) for c in panel.columns}, index=panel.index
    )
    # dynamic capital by trailing Sharpe (causal), then cut by the stop-out
    base = rolling_sharpe_weights(panel, window=window, periods_per_year=periods_per_year)
    if decorrelate:
        # tilt capital toward pods that genuinely diversify the book, then renormalize
        weighted = base * correlation_penalty(panel, window=window)
        rs = weighted.sum(axis=1, min_count=1)  # NaN during warmup; 0.0 when nothing scores
        base = weighted.div(rs, axis=0)
        base[rs == 0.0] = 0.0
    if max_weight is not None:
        # per-pod concentration cap: no pod owns more than max_weight of the capital. Cap the
        # *valid* (non-NaN) weights per row — a partial-NaN row (e.g. a dropped zero-variance
        # pod under decorrelate) must still cap its surviving pods, not skip the cap entirely.
        base = base.apply(
            lambda r: (
                cap_weights(r.dropna(), bound=max_weight).reindex(r.index) if r.notna().any() else r
            ),
            axis=1,
        )
    effective = base * stop
    # tier 2 — firm-aggregate gross cap (only ever de-levers)
    effective = cap_gross(effective, max_gross=max_gross)

    firm_return = (effective * panel).sum(axis=1, min_count=1)
    return AllocationResult(firm_return=firm_return, weights=effective, stopout=stop)
