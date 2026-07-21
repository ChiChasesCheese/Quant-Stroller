"""Central two-tier risk + dynamic capital allocation — the "pod book".

This is the missing pillar identified in ``docs/architecture/citadel-framework-prd.md``:
the layer that turns a pile of independent alpha *pods* (return streams) into a
Citadel-style book. It is *superordinate* to any single pod and runs two tiers of
control at once — per-pod drawdown stop-outs (the documented Millennium
5%->de-risk / 7.5%->kill pattern) and a firm-aggregate gross cap — on top of
dynamic, Sharpe-keyed capital allocation (capital flows to the high-Sharpe
survivors, away from the limit-breachers). Optional F4 ``capacity_usd`` /
``firm_nav`` scale weights by deployability upper bounds (CIO waterfall) — never a
kill latch and never a book-level REJECT.

Every decision is strictly CAUSAL: the capital/risk applied on day t is a function
of returns observed only through t-1 (mirrors ``portfolio.construction.vol_target``
and ``portfolio.risk_overlay.drawdown_guard``). The output is a plain return/weight
panel, so a book composed here flows straight into ``experiment.run_experiment``'s
gates — a leaky allocator fails the truncation gate exactly like a leaky signal does.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
import pandas as pd

from quant.portfolio.construction import cap_weights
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


def erc_from_cov(cov: pd.DataFrame, *, max_iter: int = 500, tol: float = 1e-10) -> pd.Series:
    """Equal-risk-contribution weights for one covariance matrix (long-only, sum to 1).

    ERC sizes each pod so its contribution to book risk ``RC_i = w_i * (Sw)_i`` is equal --
    the risk-parity answer to "how much capital per pod" that needs no expected-return
    estimate (Maillard-Roncalli 2010). Solved by cyclical coordinate descent
    (Griveau-Billion et al. 2013): each pass minimizes the convex log-barrier objective
    exactly in one coordinate, whose optimum is the positive root of a quadratic --
    guaranteed to converge to the unique interior solution for a PD covariance (naive
    fixed-point schemes oscillate or escape to the boundary on windows with negative
    sampled cross-covariances). Uncorrelated assets => inverse-vol; symmetric => equal.
    Any non-positive diagonal (a zero-variance pod) falls back to equal weight.
    """
    sigma = cov.to_numpy(dtype=float)
    n = sigma.shape[0]
    diag = np.diag(sigma)
    if not np.all(diag > 0):
        return pd.Series(np.full(n, 1.0 / n), index=cov.index)
    w = (1.0 / np.sqrt(diag)) / (1.0 / np.sqrt(diag)).sum()  # inverse-vol start
    for _ in range(max_iter):
        prev = w.copy()
        lam = float(w @ sigma @ w) / n  # current per-pod risk-contribution target
        for i in range(n):
            b = float(sigma[i] @ w) - sigma[i, i] * w[i]  # cross term sum_{j!=i} s_ij w_j
            w[i] = (-b + np.sqrt(b * b + 4.0 * sigma[i, i] * lam)) / (2.0 * sigma[i, i])
        w = w / w.sum()
        if float(np.max(np.abs(w - prev))) < tol:
            break
    return pd.Series(w, index=cov.index)


def erc_weights(returns: pd.DataFrame, *, window: int) -> pd.DataFrame:
    """Causal ERC capital weights per date from a trailing-``window`` covariance.

    The weight on date t solves ERC on the covariance of the previous ``window`` returns
    and is lagged one day (uses only information before t), mirroring
    :func:`rolling_sharpe_weights`'s causality contract. Warmup rows are NaN.
    """
    cols = returns.columns
    out = pd.DataFrame(np.nan, index=returns.index, columns=cols)
    values = returns.to_numpy(dtype=float)
    for i in range(window, len(returns) + 1):
        chunk = values[i - window : i]
        if not np.isfinite(chunk).all():
            continue
        cov = pd.DataFrame(np.cov(chunk, rowvar=False, ddof=0), index=cols, columns=cols)
        out.iloc[i - 1] = erc_from_cov(cov).to_numpy()
    return out.shift(1)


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


def apply_capacity_bounds(
    weights: pd.DataFrame,
    capacity_usd: Mapping[str, float],
    *,
    firm_nav: float,
) -> pd.DataFrame:
    """Scale pod capital weights by F4 capacity upper bounds (CIO waterfall, not a kill).

    Each pod's weight is capped at ``capacity_usd[pod] / firm_nav``. Residual capital from
    caps is redistributed to pods with remaining headroom, proportional to that headroom
    (iterate until stable). A pod missing from ``capacity_usd`` is treated as unbounded
    (``+inf``) — never silently zeroed. This is an *upper-bound scaler*: it never latches a
    pod flat the way :func:`pod_stopout` does, and it never rejects a book.

    Rows that are entirely NaN (warmup) pass through unchanged. If the sum of all capacity
    fractions is less than the row's invested weight, leftover capital stays undeployed
    (under-invest) rather than forcing leverage into capacity-bound pods.
    """
    if firm_nav <= 0.0:
        raise ValueError("firm_nav must be positive")
    caps = pd.Series(
        {
            str(c): float(capacity_usd[c]) / firm_nav if c in capacity_usd else float("inf")
            for c in weights.columns
        },
        dtype=float,
    )
    if (caps < 0.0).any():
        raise ValueError("capacity_usd values must be non-negative")

    out = weights.astype(float).copy()
    for idx, row in out.iterrows():
        valid = row.notna()
        if not valid.any():
            continue  # warmup / all-NaN row — leave untouched
        cols = row.index[valid]
        w = row.loc[cols].to_numpy(dtype=float)
        target = float(w.sum())  # preserve this row's invested gross
        if target <= 0.0:
            out.loc[idx, cols] = 0.0
            continue
        # Clip +inf capacity to the row's invested gross: no pod needs more than 100% of
        # the book, and finite maths avoid inf/inf → NaN when redistributing residual.
        cap = np.minimum(caps.reindex(cols).to_numpy(dtype=float), target)
        for _ in range(len(w) + 2):
            capped = np.minimum(w, cap)
            residual = target - float(capped.sum())
            if residual <= 1e-12:
                w = capped
                break
            headroom = np.maximum(cap - capped, 0.0)
            headroom_sum = float(headroom.sum())
            if headroom_sum <= 1e-12:
                w = capped  # no room left — leave residual undeployed
                break
            w = capped + residual * (headroom / headroom_sum)
        out.loc[idx, cols] = w
    return out


def allocate(
    pod_returns: dict[str, pd.Series] | pd.DataFrame,
    *,
    window: int,
    limits: PodRiskLimits = _DEFAULT_LIMITS,
    max_gross: float = 1.0,
    periods_per_year: int = 252,
    decorrelate: bool = False,
    max_weight: float | None = None,
    scheme: str = "rolling_sharpe",
    capacity_usd: Mapping[str, float] | None = None,
    firm_nav: float | None = None,
) -> AllocationResult:
    """Run a set of pod return streams through the full two-tier book.

    Pipeline (all causal): per-pod drawdown stop-out (tier 1) -> dynamic
    Sharpe-keyed capital weights -> optional F4 capacity upper-bound scale ->
    firm-aggregate gross cap (tier 2) -> aggregate book return. ``pod_returns`` may be a
    ``{name: return_series}`` mapping (inner-joined on common dates) or an aligned return
    DataFrame. With ``decorrelate=True`` the capital weights are additionally tilted by
    :func:`correlation_penalty` (capital flows to pods that diversify the book, away from
    redundant ones) before the stop-out and gross cap. ``max_weight`` (if set) caps each
    pod's share of capital via :func:`quant.portfolio.construction.cap_weights` — the
    single-pod concentration limit a central risk desk imposes so no one pod owns the book.

    ``capacity_usd`` + ``firm_nav`` (optional) apply :func:`apply_capacity_bounds` after
    Sharpe/ERC (+ decorrelate / max_weight): each pod's weight is capped at
    ``capacity / firm_nav`` and residual capital waterfalls to pods with headroom. Capacity
    is an **upper-bound scaler**, never a kill latch and never a book-level REJECT gate
    (propshop: F4 reports the ceiling; capital still follows performance within it).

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
    # dynamic capital (causal), then cut by the stop-out. Two schemes:
    #   rolling_sharpe — capital chases trailing risk-adjusted performance (the default);
    #   erc            — equal risk contribution (risk parity across pods): robust to
    #                    expected-return estimation error, needs only the covariance.
    if scheme == "rolling_sharpe":
        base = rolling_sharpe_weights(panel, window=window, periods_per_year=periods_per_year)
    elif scheme == "erc":
        base = erc_weights(panel, window=window)
    else:
        raise ValueError(f"unknown scheme {scheme!r} (use 'rolling_sharpe' or 'erc')")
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
    if capacity_usd is not None:
        if firm_nav is None:
            raise ValueError("firm_nav required when capacity_usd is set")
        base = apply_capacity_bounds(base, capacity_usd, firm_nav=firm_nav)
    effective = base * stop
    # tier 2 — firm-aggregate gross cap (only ever de-levers)
    effective = cap_gross(effective, max_gross=max_gross)

    firm_return = (effective * panel).sum(axis=1, min_count=1)
    return AllocationResult(firm_return=firm_return, weights=effective, stopout=stop)
