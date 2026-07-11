"""Portfolio construction: map a signal / risk model into position weights.

Every function is a small pure transform on pandas objects and is *causal* where it
spans time (vol targeting, turnover blending look only at past rows). Cross-sectional
helpers (risk parity, mean-variance) act on a single date's covariance / forecast.
Missing names (NaN) are dropped and reported as zero weight rather than crashing.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.trades import trades_from_weights
from quant.portfolio.covariance import ledoit_wolf_cov, sample_cov
from quant.portfolio.sleeves import align_returns


def turnover_blend(target: pd.DataFrame, *, lam: float = 0.5) -> pd.DataFrame:
    """Blend each date's target weights toward the previously held book to cut turnover.

    Applies the causal recursion w_t = lam·w_{t-1} + (1 - lam)·target_t (an exponential
    smoother on the *held* weights, not on the raw target). `lam = 0` passes the target
    through unchanged; `lam -> 1` makes the book very sticky, trading a slower response to
    the signal for much lower turnover and the transaction costs that come with it. Only
    past targets feed each weight, so it never looks ahead. NaNs (a name absent from the
    universe on some dates) are treated as a flat 0 position.
    """
    filled = target.fillna(0.0).to_numpy(dtype=float)
    out = np.empty_like(filled)
    for i in range(filled.shape[0]):
        out[i] = filled[i] if i == 0 else lam * out[i - 1] + (1.0 - lam) * filled[i]
    return pd.DataFrame(out, index=target.index, columns=target.columns)


def cap_weights(weights: pd.Series, *, bound: float) -> pd.Series:
    """Enforce a per-name weight cap, redistributing the excess and preserving the total.

    Caps any weight above `bound` and spreads the removed mass *equally* across the names
    still below the cap, iterating until every weight is within `bound` (so a name that was
    pushed over by a redistribution is capped on the next pass). The sum of the weights is
    preserved. This is the 'bound each alpha's contribution' step from combining alphas via
    bounded regression, and the single-name/single-pod concentration limit a central risk
    desk imposes — it stops one dominant alpha or pod from owning the book.

    Assumes non-negative weights. If the cap is infeasible (`bound * n < total`, i.e. you
    cannot keep every name within `bound` at this total), it returns the closest feasible
    vector: equal weights. An all-zero (or empty) input is returned unchanged.
    """
    if bound <= 0.0:
        raise ValueError("bound must be positive")
    w = weights.astype(float).copy()
    total = float(w.sum())
    n = len(w)
    if n == 0 or total <= 0.0:
        return w
    if bound * n < total:  # cannot keep all <= bound at this total -> equal is the closest
        return pd.Series(total / n, index=w.index)
    for _ in range(1000):
        over = w > bound + 1e-12
        if not over.any():
            break
        excess = float((w[over] - bound).sum())
        w[over] = bound
        under_idx = w.index[w < bound - 1e-12]
        if len(under_idx) == 0:
            break
        w.loc[under_idx] = w.loc[under_idx] + excess / len(under_idx)
    return w


def vol_target(
    weights: pd.DataFrame,
    returns: pd.DataFrame,
    *,
    target_vol: float = 0.1,
    window: int = 63,
    periods_per_year: int = 252,
) -> pd.DataFrame:
    """Scale each date's weights so trailing realized portfolio vol tracks `target_vol`.

    Vol targeting stabilises a strategy's risk: when realized volatility runs hot the book
    is shrunk, when it is quiet the book is levered up, so the equity curve's vol stays near
    `target_vol` (annualized) instead of swinging with the regime. This is the lever that
    often decides whether a raw signal is investable.

    Strictly CAUSAL. The scale applied at date t is target_vol / realized_vol estimated from
    portfolio returns observed *before* t: the unscaled book's returns are formed with the
    prior day's weights, rolled into a `window`-day vol, annualized, and lagged one day. A
    return printed on day t therefore cannot move day t's position — only day t+1 onward.
    """
    cols = weights.columns
    r = returns.reindex(index=weights.index, columns=cols)

    # return of the unscaled target book: yesterday's weights earn today's return (causal)
    port_ret = (weights.shift(1) * r).sum(axis=1, min_count=1)
    realized = port_ret.rolling(window, min_periods=window).std(ddof=0)
    realized_ann = realized * np.sqrt(periods_per_year)

    # scale known at t uses vol through t-1 only (rolling estimate lagged a day)
    scale = (target_vol / realized_ann).shift(1)
    return weights.mul(scale, axis=0)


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
    (via :func:`quant.backtest.trades.trades_from_weights`) whose ``exit_date`` is strictly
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


def risk_parity(cov: pd.DataFrame, *, max_iter: int = 1000, tol: float = 1e-12) -> pd.Series:
    """Equal-risk-contribution (risk-parity) long-only weights from a covariance matrix.

    Finds weights where every asset contributes the same share of portfolio variance,
    w_i·(Σw)_i equal across i. When assets are uncorrelated this reduces to inverse-vol
    weighting (the calmer name gets more capital); with correlation it also de-weights
    names that are redundant with the rest of the book. Solved by Spinu's cyclical
    coordinate descent — each pass updates one weight via the positive root of a scalar
    quadratic — which converges monotonically for a PSD matrix. Weights are positive and
    sum to 1. Names with a NaN row/column are dropped and returned as 0 weight.
    """
    clean = cov.dropna(axis=1, how="all").dropna(axis=0, how="all")
    names = clean.index.intersection(clean.columns)
    sigma = clean.loc[names, names].to_numpy(dtype=float)
    n = sigma.shape[0]
    if n == 0:
        return pd.Series(0.0, index=cov.index)

    x = 1.0 / np.sqrt(np.diag(sigma))  # inverse-vol warm start
    for _ in range(max_iter):
        x_prev = x.copy()
        for i in range(n):
            a = sigma[i, i]
            b = float(sigma[i, :] @ x) - a * x[i]  # sum_{j != i} sigma_ij x_j
            x[i] = (-b + np.sqrt(b * b + 4.0 * a)) / (2.0 * a)  # positive root, RC_i = 1
        if np.abs(x - x_prev).max() < tol:
            break

    weights = pd.Series(x / x.sum(), index=names)
    return weights.reindex(cov.index).fillna(0.0)


def risk_budget(
    cov: pd.DataFrame, budget: pd.Series, *, max_iter: int = 1000, tol: float = 1e-12
) -> pd.Series:
    """Risk-budgeting long-only weights — each name carries a *chosen* share of portfolio risk.

    The general case of :func:`risk_parity` (Roncalli): instead of equal risk contributions, the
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


def risk_contributions(weights: pd.Series, cov: pd.DataFrame) -> pd.Series:
    """Percent contribution of each position to total portfolio variance (sums to 1).

    The central-risk decomposition — which positions actually drive the book's risk. The risk
    contribution of asset i is ``w_i · (Σw)_i``; normalized by the portfolio variance ``wᵀΣw``
    it gives the share each name contributes, and the shares sum to 1. A risk-parity book has
    equal contributions by construction; a concentrated or high-vol position shows up as a
    large share. ``weights`` is aligned to ``cov``'s columns by label (missing → 0); a
    zero-variance (degenerate) book returns all zeros rather than dividing by zero.

    The shares are a convex partition (each in ``[0, 1]``) only for a same-sign (e.g. long-only)
    book. For a long/short book a marginal contribution can be negative and individual shares
    can fall outside ``[0, 1]`` — they still sum to 1, but the "share of risk" reading no longer
    holds, since a hedge leg can *reduce* total variance.
    """
    cols = cov.columns
    w = weights.reindex(cols).fillna(0.0).to_numpy(dtype=float)
    sigma = cov.to_numpy(dtype=float)
    portfolio_var = float(w @ sigma @ w)
    if portfolio_var <= 0.0:
        return pd.Series(0.0, index=cols)
    contrib = w * (sigma @ w)  # risk contribution per asset (sums to the portfolio variance)
    return pd.Series(contrib / portfolio_var, index=cols)


def effective_number_of_bets(weights: pd.Series, cov: pd.DataFrame) -> float:
    """Effective number of independent risk bets = ``1 / Σ (risk_contribution_i)²``.

    The inverse-Herfindahl of the risk contributions: a perfectly risk-balanced N-asset book
    scores ~N, a book whose risk is concentrated in one position scores ~1. This is
    'diversification is the product' as a single number — how many genuinely independent bets
    the book is really making. A degenerate (zero-variance) book scores 0.

    The ``1..N`` reading assumes a same-sign (e.g. long-only) book, where the risk
    contributions form a convex partition. For a long/short book the squared contributions can
    sum to more than 1 (negative shares squared still add), so the score can dip below 1 —
    a signal that hedging has made the book's risk *less*, not more, independent.
    """
    rc = risk_contributions(weights, cov)
    denom = float((rc**2).sum())
    return 1.0 / denom if denom > 0.0 else 0.0


def diversification_ratio(weights: pd.Series, cov: pd.DataFrame) -> float:
    """Weighted-average standalone vol / portfolio vol (>= 1; higher = more diversification).

    When the names are uncorrelated the portfolio vol falls well below the weighted average of
    the standalone vols, so the ratio is large; for perfectly correlated names it collapses to
    1 (no diversification benefit). Choueifaty-Coignard's 'most-diversified portfolio' is the
    one that maximizes this. ``weights`` is aligned to ``cov`` by label; a zero-vol book → 0.
    """
    cols = cov.columns
    w = weights.reindex(cols).fillna(0.0).to_numpy(dtype=float)
    sigma = cov.to_numpy(dtype=float)
    weighted_avg_vol = float(np.abs(w) @ np.sqrt(np.diag(sigma)))
    port_vol = float(np.sqrt(max(w @ sigma @ w, 0.0)))
    return weighted_avg_vol / port_vol if port_vol > 0.0 else 0.0


def mean_variance(
    expected_returns: pd.Series, cov: pd.DataFrame, *, gross: float = 1.0
) -> pd.Series:
    """Analytic max-Sharpe (tangency) weights w ∝ Σ⁻¹ μ, normalized to `gross`.

    Solves the unconstrained mean-variance problem with a plain `np.linalg.solve` (no
    cvxpy): the direction Σ⁻¹μ is the maximum-Sharpe portfolio. Weights are then scaled
    so their gross exposure (sum of absolute values, L1) equals `gross` — this admits
    short legs when an expected return is negative. Names with a NaN forecast are dropped
    and returned as 0 weight; the result is reindexed to `expected_returns`'s index.
    """
    valid = expected_returns.dropna().index.intersection(cov.columns)
    mu = expected_returns.reindex(valid).to_numpy(dtype=float)
    sigma = cov.loc[valid, valid].to_numpy(dtype=float)

    raw = np.linalg.solve(sigma, mu)
    l1 = float(np.abs(raw).sum())
    scaled = gross * raw / l1 if l1 > 0.0 else np.zeros_like(raw)

    weights = pd.Series(scaled, index=valid)
    return weights.reindex(expected_returns.index).fillna(0.0)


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
    sqrt(w'Σw)`` — the construction counterpart to :func:`diversification_ratio`. ``sigma`` is the
    vector of asset volatilities; for uncorrelated assets it reduces to inverse-*volatility*
    weights (vs minimum-variance's inverse-*variance*). The analytical solution can carry small
    shorts; the :func:`diversification_ratio` *metric* uses ``|w|`` (so it matches this objective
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


def _solve(sigma: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Solve ``sigma x = b``, falling back to the pseudo-inverse on a singular matrix."""
    try:
        return np.asarray(np.linalg.solve(sigma, b), dtype=float)
    except np.linalg.LinAlgError:
        return np.asarray(np.linalg.pinv(sigma) @ b, dtype=float)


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
    w ∝ Σ⁻¹μ (`mean_variance`), but over many alphas that is unstable and concentrated, so
    this bounds each alpha's weight (`cap_weights`) and — by default — floors negative
    weights to zero: each alpha is a standalone positive edge, so we hold the long side
    rather than shorting a low-mean one (`long_only=False` keeps the full long/short
    tangency). The result is normalized to sum to 1 (a fully-invested blend across alphas).

    Pair the covariance with `ledoit_wolf_cov`: there is rarely enough history to estimate a
    raw sample covariance over many alphas, which is exactly when the unconstrained optimizer
    blows up. Pure and cross-sectional like `mean_variance`/`risk_parity` — pass a trailing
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

    The causal counterpart to :func:`bounded_max_sharpe`: every ``rebalance`` bars it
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
