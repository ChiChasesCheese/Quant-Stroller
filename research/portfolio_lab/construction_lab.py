"""Retired portfolio-construction zoo (qs-6yyk.15): HRP, min-variance, max-diversification,
risk-budget, bounded-max-Sharpe alpha blend, Edge-style expectancy weighting.

Moved out of ``quant.portfolio.construction`` — 0 src callers beyond the package's own
``__init__.py`` re-export, 0 research callers at the time of the move. Untested by research
convention (see ``research/README.md``); kept helpers this module still depends on
(``mean_variance``, ``cap_weights``, ``ledoit_wolf_cov``, ``sample_cov``, ``align_returns``,
``trades_from_weights``) stay in ``quant.portfolio`` — import them from there as usual.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.portfolio.construction import cap_weights, mean_variance
from quant.portfolio.core import trades_from_weights
from quant.portfolio.covariance import ledoit_wolf_cov, sample_cov
from quant.portfolio.sleeves import align_returns


def expectancy_weight(
    weights: pd.DataFrame,
    returns: pd.DataFrame,
    *,
    window: int = 252,
    min_trades: int = 5,
    floor: float = 0.0,
    cap: float = 2.0,
) -> pd.DataFrame:
    """Edge-style sizing (freqtrade's ``edge`` module): scale each name's raw signal weight
    by its OWN trailing per-trade edge, rather than treating every name the signal touches
    as equally trustworthy — "the signal says who, this says how much"
    (freqtrade-full-comparison.md §12).

    Strictly CAUSAL: a ticker's scale on date t is derived only from that ticker's trades
    (via :func:`quant.portfolio.core.trades_from_weights`) whose ``exit_date`` is strictly
    before t, within the trailing `window` bars — an in-flight or future trade cannot inform
    today's size. A ticker with fewer than `min_trades` such closed trades keeps `floor` (not
    enough history to trust an edge estimate yet — freqtrade's Edge module likewise refuses to
    size a pair it hasn't got enough closed trades on).

    The per-window edge score is freqtrade's Edge formula, ``risk_reward_ratio * win_rate -
    (1 - win_rate)`` where ``risk_reward_ratio = avg_win / avg_loss`` — positive only when the
    reward-weighted win rate beats the loss side. It needs at least one win AND one loss to be
    defined; otherwise (or when score <= 0) the ticker scales to `floor`. A positive score is
    clipped to [0, 1] and remapped linearly onto [`floor`, `cap`], so a maxed-out edge scales
    the raw weight up to `cap` and a zero/negative edge scales it down to `floor` — direction
    is never touched (only magnitude), the sign already came from the raw signal.
    """
    w = weights.fillna(0.0)
    trades = trades_from_weights(w, returns)
    idx = w.index
    scale = pd.DataFrame(floor, index=idx, columns=w.columns, dtype=float)
    if trades.empty:
        return w * floor

    for ticker, grp in trades.groupby("ticker"):
        if ticker not in w.columns:
            continue
        grp = grp.sort_values("exit_date")
        exits = grp["exit_date"].to_numpy()
        pnl = grp["pnl"].to_numpy(dtype=float)
        col_scale = np.full(len(idx), floor, dtype=float)
        for i, t in enumerate(idx):
            window_start_pos = max(0, i - window)
            window_start = idx[window_start_pos]
            lo = int(np.searchsorted(exits, window_start, side="left"))
            hi = int(np.searchsorted(exits, t, side="left"))  # strictly before t
            closed = pnl[lo:hi]
            if len(closed) < min_trades:
                continue
            wins = closed[closed > 0]
            losses = closed[closed < 0]
            if len(wins) == 0 or len(losses) == 0:
                continue
            win_rate = len(wins) / len(closed)
            risk_reward = float(wins.mean()) / float(-losses.mean())
            score = risk_reward * win_rate - (1.0 - win_rate)
            score = min(max(score, 0.0), 1.0)
            col_scale[i] = floor + score * (cap - floor)
        scale[ticker] = col_scale
    return w * scale


def risk_budget(
    cov: pd.DataFrame, budget: pd.Series, *, max_iter: int = 1000, tol: float = 1e-12
) -> pd.Series:
    """Risk-budgeting long-only weights — each name carries a *chosen* share of portfolio risk.

    The general case of ``risk_parity`` (Roncalli): instead of equal risk contributions, the
    risk contribution of asset i is made proportional to its ``budget`` ``b_i`` (the budget is
    normalized to shares, so its scale doesn't matter). An equal budget reproduces risk parity;
    a doubled budget gives a name ~twice the share of portfolio variance. Solved by the same
    Spinu cyclical descent with ``b_i`` in the per-asset budget term. Weights are positive and
    sum to 1; names with a NaN row/column are dropped and returned as 0 weight. ``budget`` entries
    must be non-negative (a negative risk share is undefined) — a negative entry raises."""
    if (budget.dropna() < 0.0).any():
        raise ValueError("risk budget entries must be non-negative")
    clean = cov.dropna(axis=1, how="all").dropna(axis=0, how="all")
    names = clean.index.intersection(clean.columns)
    sigma = clean.loc[names, names].to_numpy(dtype=float)
    n = sigma.shape[0]
    if n == 0:
        return pd.Series(0.0, index=cov.index)

    b = budget.reindex(names).fillna(0.0).to_numpy(dtype=float)
    b = b / b.sum() if b.sum() > 0.0 else np.full(n, 1.0 / n)
    x = 1.0 / np.sqrt(np.diag(sigma))  # inverse-vol warm start
    for _ in range(max_iter):
        x_prev = x.copy()
        for i in range(n):
            a = sigma[i, i]
            off = float(sigma[i, :] @ x) - a * x[i]  # sum_{j != i} sigma_ij x_j
            x[i] = (-off + np.sqrt(off * off + 4.0 * a * b[i])) / (2.0 * a)  # RC_i ∝ b_i
        if np.abs(x - x_prev).max() < tol:
            break

    weights = pd.Series(x / x.sum(), index=names)
    return weights.reindex(cov.index).fillna(0.0)


def _solve(sigma: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Solve ``sigma x = b``, falling back to the pseudo-inverse on a singular matrix."""
    try:
        return np.asarray(np.linalg.solve(sigma, b), dtype=float)
    except np.linalg.LinAlgError:
        return np.asarray(np.linalg.pinv(sigma) @ b, dtype=float)


def minimum_variance(cov: pd.DataFrame) -> pd.Series:
    """Global minimum-variance portfolio ``w ∝ Σ⁻¹ 1``, normalized to sum to 1.

    The leftmost point of the efficient frontier — the fully-invested book with the lowest
    possible variance. It needs *no* expected-return forecast (only the covariance), which is
    why it is the robust default: expected returns are the hardest thing to estimate, and a
    mean-variance optimizer amplifies their error. For uncorrelated assets it reduces to
    inverse-variance weights. Names with a NaN row/column are dropped and returned as 0 weight;
    falls back to the pseudo-inverse on a singular covariance."""
    names = cov.dropna(axis=1, how="all").dropna(axis=0, how="all").index.intersection(cov.columns)
    n = len(names)
    if n == 0:
        return pd.Series(0.0, index=cov.index)
    sigma = cov.loc[names, names].to_numpy(dtype=float)
    ones = np.ones(n)
    raw = _solve(sigma, ones)
    total = float(raw.sum())
    w = raw / total if abs(total) > 1e-12 else ones / n
    return pd.Series(w, index=names).reindex(cov.index).fillna(0.0)


def maximum_diversification(cov: pd.DataFrame) -> pd.Series:
    """Maximum-diversification portfolio ``w ∝ Σ⁻¹ sigma`` (Choueifaty-Coignard), normalized to 1.

    The fully-invested book that maximizes the (signed) diversification ratio ``w'sigma /
    sqrt(w'Σw)`` — the construction counterpart to ``diversification_ratio``. ``sigma`` is the
    vector of asset volatilities; for uncorrelated assets it reduces to inverse-*volatility*
    weights (vs minimum-variance's inverse-*variance*). The analytical solution can carry small
    shorts; the ``diversification_ratio`` *metric* uses ``|w|`` (so it matches this objective
    only for a long-only book — add a long-only constraint for the classic long-only MDP). Names
    with a NaN row/column are dropped and returned as 0 weight; falls back to the pseudo-inverse
    on a singular covariance."""
    names = cov.dropna(axis=1, how="all").dropna(axis=0, how="all").index.intersection(cov.columns)
    n = len(names)
    if n == 0:
        return pd.Series(0.0, index=cov.index)
    sigma = cov.loc[names, names].to_numpy(dtype=float)
    vols = np.sqrt(np.diag(sigma))
    raw = _solve(sigma, vols)
    total = float(raw.sum())
    w = raw / total if abs(total) > 1e-12 else np.ones(n) / n
    return pd.Series(w, index=names).reindex(cov.index).fillna(0.0)


def _cluster_var(cov: pd.DataFrame, items: list[str]) -> float:
    """Variance of an inverse-variance-weighted sub-portfolio (the HRP cluster proxy)."""
    sub = cov.loc[items, items].to_numpy(dtype=float)
    diag = np.diag(sub)
    # inverse-variance weights, but a zero/non-finite-variance name gets no weight rather than
    # an infinite one (it would otherwise dominate and NaN the cluster variance).
    ivp = np.where(diag > 0.0, 1.0 / np.where(diag > 0.0, diag, 1.0), 0.0)
    total = ivp.sum()
    if total <= 0.0:
        return 0.0
    ivp = ivp / total
    return float(ivp @ sub @ ivp)


def hierarchical_risk_parity(cov: pd.DataFrame) -> pd.Series:
    """Hierarchical Risk Parity weights (Lopez de Prado 2016).

    A graph-based alternative to Markowitz mean-variance that does NOT invert the covariance,
    so it is stable on ill-conditioned or singular matrices where the quadratic optimizer
    blows up. Three steps: (1) tree-cluster the correlation matrix on the distance
    ``sqrt((1 - corr) / 2)``; (2) quasi-diagonalize — reorder so similar assets sit adjacent;
    (3) recursive bisection — split the ordered list and split capital between the two halves
    inversely to each half's cluster variance, recursing down to single names. Weights are
    long-only and sum to 1. NaN rows/cols and degenerate (zero / non-finite variance, e.g. a
    halted or constant name) columns are dropped to zero weight; a single name gets weight 1.
    """
    from scipy.cluster.hierarchy import linkage
    from scipy.spatial.distance import squareform

    clean = cov.dropna(axis=1, how="all").dropna(axis=0, how="all")
    names = list(clean.index.intersection(clean.columns))
    if names:
        # a zero / non-finite-variance name has no risk to parity-weight and would divide-by-zero
        # in the correlation / inverse-variance steps — drop it (it returns weight 0 via reindex).
        var = pd.Series(np.diag(clean.loc[names, names].to_numpy(dtype=float)), index=names)
        names = [m for m in names if np.isfinite(var[m]) and var[m] > 0.0]
    n = len(names)
    if n == 0:
        return pd.Series(0.0, index=cov.index)
    if n == 1:
        return pd.Series([1.0], index=names).reindex(cov.index).fillna(0.0)

    sigma = clean.loc[names, names]
    std = np.sqrt(np.diag(sigma.to_numpy(dtype=float)))
    corr = sigma.to_numpy(dtype=float) / np.outer(std, std)
    corr = np.clip(corr, -1.0, 1.0)
    dist = np.sqrt((1.0 - corr) / 2.0)
    np.fill_diagonal(dist, 0.0)

    link = linkage(squareform(dist, checks=False), method="single").astype(int)
    # quasi-diagonal leaf order: expand each merged cluster id (>= n) into its two children
    order = pd.Series([link[-1, 0], link[-1, 1]])
    while order.max() >= n:
        order.index = range(0, order.shape[0] * 2, 2)  # make room between items
        clusters = order[order >= n]
        rows = clusters.index
        merged = clusters.to_numpy() - n
        order[rows] = link[merged, 0]
        order = pd.concat([order, pd.Series(link[merged, 1], index=rows + 1)]).sort_index()
        order = order.reset_index(drop=True)
    sorted_names = [names[i] for i in order.tolist()]

    # recursive bisection
    weights = pd.Series(1.0, index=sorted_names)
    clusters_list: list[list[str]] = [sorted_names]
    while clusters_list:
        nxt: list[list[str]] = []
        for c in clusters_list:
            if len(c) <= 1:
                continue
            half = len(c) // 2
            left, right = c[:half], c[half:]
            v_left, v_right = _cluster_var(sigma, left), _cluster_var(sigma, right)
            alpha = 1.0 - v_left / (v_left + v_right)
            weights[left] *= alpha
            weights[right] *= 1.0 - alpha
            nxt.append(left)
            nxt.append(right)
        clusters_list = nxt
    return weights.reindex(cov.index).fillna(0.0)


def bounded_max_sharpe(
    expected_returns: pd.Series,
    cov: pd.DataFrame,
    *,
    max_weight: float = 1.0,
    long_only: bool = True,
) -> pd.Series:
    """Bounded-regression alpha blend: max-Sharpe alpha weights with a per-alpha cap.

    Combines many alpha signals into one. The unconstrained max-Sharpe direction is
    w ∝ Σ⁻¹μ (``mean_variance``), but over many alphas that is unstable and concentrated, so
    this bounds each alpha's weight (``cap_weights``) and — by default — floors negative
    weights to zero: each alpha is a standalone positive edge, so we hold the long side
    rather than shorting a low-mean one (``long_only=False`` keeps the full long/short
    tangency). The result is normalized to sum to 1 (a fully-invested blend across alphas).

    Pair the covariance with ``ledoit_wolf_cov``: there is rarely enough history to estimate a
    raw sample covariance over many alphas, which is exactly when the unconstrained optimizer
    blows up. Pure and cross-sectional like ``mean_variance``/``risk_parity`` — pass a trailing
    slice of the alpha returns to keep a backtest causal. A degenerate input returns zeros.
    """
    try:
        w = mean_variance(expected_returns, cov, gross=1.0)
    except np.linalg.LinAlgError:
        # singular covariance (perfectly redundant alphas) — the case shrinkage exists to
        # avoid. Degrade to inverse-variance weights instead of crashing.
        diag = pd.Series(np.diag(cov.to_numpy(dtype=float)), index=cov.columns)
        w = (1.0 / diag.replace(0.0, np.nan)).reindex(expected_returns.index).fillna(0.0)
    if long_only:
        w = w.clip(lower=0.0)
        total = float(w.sum())
        if total <= 0.0:
            return pd.Series(0.0, index=expected_returns.index)
        return cap_weights(w / total, bound=max_weight)
    # long/short: cap_weights assumes non-negative weights, so cap the *magnitudes* (gross-1
    # normalized) and re-apply the sign — this bounds each |weight| at max_weight without
    # redistributing the cap excess into (and destroying) a short leg.
    gross = float(w.abs().sum())
    if gross <= 0.0:
        return pd.Series(0.0, index=expected_returns.index)
    capped = cap_weights(w.abs() / gross, bound=max_weight)
    return capped * np.sign(w)


def rolling_alpha_blend(
    returns: dict[str, pd.Series],
    *,
    window: int,
    max_weight: float = 1.0,
    long_only: bool = True,
    shrinkage: bool = True,
    rebalance: int = 21,
) -> pd.Series:
    """Deployable (causal) bounded-regression alpha blend on a trailing window.

    The causal counterpart to ``bounded_max_sharpe``: every ``rebalance`` bars it
    re-estimates the bounded max-Sharpe weights from the trailing ``window`` of alpha returns
    (excluding the current bar) and holds them between rebalances, so the weight applied on
    date t uses only returns observed before t — no look-ahead, no hand-slicing. ``shrinkage``
    picks Ledoit-Wolf vs the raw sample covariance (shrinkage is the right default over many
    alphas with limited history). Returns the blended daily return series; the warmup before
    the first full ``window`` is flat (no weights estimated yet).
    """
    panel = align_returns(returns)
    cols = panel.columns
    weights = np.zeros((len(panel), len(cols)), dtype=float)
    last_w = np.zeros(len(cols), dtype=float)
    for i in range(len(panel)):
        if i >= window and (i - window) % rebalance == 0:
            trailing = panel.iloc[i - window : i]  # rows i-window..i-1 -> excludes today
            cov = ledoit_wolf_cov(trailing) if shrinkage else sample_cov(trailing)
            w = bounded_max_sharpe(trailing.mean(), cov, max_weight=max_weight, long_only=long_only)
            last_w = w.reindex(cols).fillna(0.0).to_numpy(dtype=float)
        weights[i] = last_w
    blended = (panel.to_numpy(dtype=float) * weights).sum(axis=1)
    return pd.Series(blended, index=panel.index)
