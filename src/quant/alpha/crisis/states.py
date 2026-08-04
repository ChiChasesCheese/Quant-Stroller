"""The thirteen pre-declared crisis/bubble axes.

Every function returns a ``(dates,)`` float series in ``[0, 1]``, contemporaneous
and strictly causal, NaN during warmup. See the package docstring for the
contract and ``research/crisis/METHODOLOGY.md`` for where each axis comes from.

Naming: ``*_state`` functions in the **top** family score 1 when the market looks
like a top; the **bottom** family scores 1 when it looks like a bottom. The
family of each is stated in its docstring — the composite knows the signs, the
functions themselves stay unsigned so they can be inspected on their own terms.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS = 252

#: Default warmup for an expanding percentile: three years of daily data. Below
#: this an "historical extreme" is a statement about a handful of observations.
MIN_HISTORY = 756

#: Percentiles at which an axis starts scoring and reaches 1. Every judgement in
#: the source material is of the form "at a *historical extreme*" — never "above
#: average". A raw percentile rank sits at 0.5 half the time, which would put a
#: permanent 50% de-risk floor under the composite; these cut-offs restore the
#: intended meaning, that a quiet market scores zero.
Q_ON, Q_FULL = 0.80, 0.95


def expanding_rank(series: pd.Series, *, min_periods: int = MIN_HISTORY) -> pd.Series:
    """Causal expanding percentile rank in ``[0, 1]`` of each value in its own past.

    ``pandas`` ranks the *latest* observation of the window, so this is exactly
    "how extreme is today versus everything I have ever seen", with no lookahead.
    """
    ranked = series.expanding(min_periods=min_periods).rank(pct=True)
    return pd.Series(ranked, index=series.index, dtype="float64")


def ramp(values: pd.Series, lo: float, hi: float) -> pd.Series:
    """Linear ramp mapping ``lo -> 0`` and ``hi -> 1``, clipped outside."""
    if hi == lo:
        raise ValueError("ramp needs lo != hi")
    return ((values - lo) / (hi - lo)).clip(0.0, 1.0)


def extremeness(
    series: pd.Series,
    *,
    q_on: float = Q_ON,
    q_full: float = Q_FULL,
    min_periods: int = MIN_HISTORY,
) -> pd.Series:
    """How far into its own historical right tail ``series`` currently sits.

    The single transform every ranked axis goes through, so "extreme" means the
    same thing on a 100-year equity index and on six years of crypto: the top
    ``1 - q_on`` of that series' own past. Distribution-free by construction,
    which is what lets one factor be compared across markets at all.
    """
    return ramp(expanding_rank(series, min_periods=min_periods), q_on, q_full)


def _align_to(series: pd.Series, dates: pd.DatetimeIndex) -> pd.Series:
    """Carry the last known reading onto ``dates`` without inventing future values."""
    return series.reindex(dates.union(series.index)).ffill().reindex(dates)


def gate_on_deterioration(
    level: pd.Series, driver: pd.Series, *, lookback: int = 63, worse: str = "up"
) -> pd.Series:
    """Level times an indicator that ``driver`` has deteriorated over ``lookback``.

    Pre-declared design rule #1: an extreme level is not a signal, an extreme
    level that is *getting worse* is (Druckenmiller — do not short a bubble for
    being expensive, act on the marginal change). ``worse="up"`` means rising
    driver = deterioration; ``worse="down"`` flips it.
    """
    if worse not in {"up", "down"}:
        raise ValueError("worse must be 'up' or 'down'")
    change = driver.reindex(level.index).ffill().diff(lookback)
    deteriorating = (change > 0) if worse == "up" else (change < 0)
    return (level * deteriorating.astype("float64")).where(change.notna())


def _log_returns(close: pd.Series) -> pd.Series:
    return np.log(close.astype("float64")).diff()


def _realized_vol(close: pd.Series, window: int) -> pd.Series:
    return _log_returns(close).rolling(window).std() * np.sqrt(TRADING_DAYS)


def _drawdown(close: pd.Series) -> pd.Series:
    return close / close.cummax() - 1.0


# --------------------------------------------------------------------------- #
# Top family — price-only (universal: works on any market's close series)
# --------------------------------------------------------------------------- #


def complacency_state(
    close: pd.Series,
    *,
    vol_window: int = 21,
    dd_window: int = 126,
    up_window: int = 63,
    min_periods: int = MIN_HISTORY,
) -> pd.Series:
    """**Top family.** Consensus/complacency measured off the price path alone.

    Ken Fisher's third top indicator is "consensus is unanimous" — in 1997-99 no
    national outlet called it a bubble, and the 2000 strategist forecasts had
    collapsed onto a narrow positive range. Soros' version is observable without
    a survey: an uninterrupted, low-volatility advance (the market's famous runs
    of consecutive up days) *is* unanimity, expressed in prices.

    Three complacency measures, averaged:

    * volatility at a historical *low* (compression, not expansion);
    * the trailing worst drawdown unusually *shallow* — nothing has hurt lately;
    * an unusually *high* share of up days.
    """
    vol = _realized_vol(close, vol_window)
    trough = close.rolling(dd_window).apply(lambda w: float(w.min() / w.max() - 1.0), raw=True)
    up_share = (_log_returns(close) > 0).rolling(up_window).mean()

    calm = extremeness(-vol, min_periods=min_periods)  # negated: extremely *low* vol
    unhurt = extremeness(trough, min_periods=min_periods)  # shallowest drawdowns ever
    streaky = extremeness(up_share, min_periods=min_periods)
    return pd.concat([calm, unhurt, streaky], axis=1).mean(axis=1).rename("complacency_state")


def acceleration_state(
    close: pd.Series,
    *,
    short: int = 63,
    long: int = 252,
    min_periods: int = MIN_HISTORY,
) -> pd.Series:
    """**Top family.** Soros' self-reinforcing loop, measured as trend curvature.

    The stated late-bubble symptom is the *doubling time collapsing* — a year to
    double becomes three months to double. That is second-derivative behaviour:
    the annualized short-horizon trend running far above the long-horizon one.
    """
    log_close = np.log(close.astype("float64"))
    fast = (log_close.diff(short) / short) * TRADING_DAYS
    slow = (log_close.diff(long) / long) * TRADING_DAYS
    return extremeness(fast - slow, min_periods=min_periods).rename("acceleration_state")


def fragility_state(
    close: pd.Series,
    *,
    window: int = 63,
    vov_window: int = 252,
    min_periods: int = MIN_HISTORY,
) -> pd.Series:
    """**Top family.** "It breaks more easily now" — asymmetry and vol-of-vol.

    Distinct from :func:`complacency_state`, which is about the *level* of calm.
    This is about the *shape* of risk: when downside volatility starts running
    ahead of upside volatility, and volatility itself becomes unstable, the same
    shock produces a bigger move than it used to. That is the measurable residue
    of the leverage story (a market that used to need a 30% fall to force
    liquidations starts needing only 10%), without needing leverage data.
    """
    rets = _log_returns(close)
    down = rets.where(rets < 0).rolling(window).std()
    up = rets.where(rets > 0).rolling(window).std()
    asymmetry = down / up
    vol_of_vol = _realized_vol(close, 21).rolling(vov_window).std()

    skewed = extremeness(asymmetry, min_periods=min_periods)
    unstable = extremeness(vol_of_vol, min_periods=min_periods)
    return pd.concat([skewed, unstable], axis=1).mean(axis=1).rename("fragility_state")


# --------------------------------------------------------------------------- #
# Top family — exogenous inputs
# --------------------------------------------------------------------------- #


def term_spread_state(
    long_yield: pd.Series,
    short_yield: pd.Series,
    dates: pd.DatetimeIndex,
    *,
    lookback_days: int = 378,
    full_inversion: float = 1.0,
) -> pd.Series:
    """**Top family.** Yield-curve inversion (Fisher's second indicator).

    In 2000 the US 10y sat 1.185% *below* the 1y and the UK curve was inverted
    too. The well-documented property of this signal is that it **leads by
    quarters, not days** — the recession follows the inversion by roughly a year
    to eighteen months. So the state is not "inverted today" but "how deeply has
    the curve been inverted at any point in the trailing ``lookback_days``",
    which is what keeps the signal alive through the top itself.

    ``full_inversion`` is the depth in percentage points scoring 1.0.
    """
    spread = (long_yield - short_yield).reindex(dates.union(long_yield.index)).ffill()
    deepest = (-spread).rolling(lookback_days, min_periods=1).max()
    return ramp(deepest.reindex(dates), 0.0, full_inversion).rename("term_spread_state")


def concentration_state(
    vw_returns: pd.Series,
    ew_returns: pd.Series,
    dates: pd.DatetimeIndex,
    *,
    window: int = 252,
    min_periods: int = MIN_HISTORY,
) -> pd.Series:
    """**Top family.** Breadth collapse (Fisher's fourth indicator).

    In the 1980 energy bubble one sector supplied half the market's entire gain;
    in 1999 technology supplied essentially all of it. The free, century-long way
    to see this without constituent data is the **cap-weighted minus equal-
    weighted** return spread: when the index rises but the average stock does
    not, the advance is concentrated in a handful of mega-caps.

    Inputs are period returns (any frequency), *not* prices.
    """
    spread = (vw_returns - ew_returns).rolling(window).sum()
    ranked = extremeness(spread, min_periods=min_periods)
    return (
        ranked.reindex(dates.union(spread.index))
        .ffill()
        .reindex(dates)
        .rename("concentration_state")
    )


def valuation_spread_state(
    growth_valuation: pd.Series,
    value_valuation: pd.Series,
    dates: pd.DatetimeIndex,
    *,
    min_periods: int = MIN_HISTORY,
) -> pd.Series:
    """**Top family.** Growth-vs-value valuation deviation (Fisher's fifth).

    Note what the 1980-vs-2000 comparison in the source actually says: energy
    traded at 2.6x book against the index's 1.3x, and technology at 13.9x against
    5.6x. The absolute multiples differ by a factor of five — the invariant is
    the **ratio**, roughly 2x the index in both cases. So the state ranks the
    ratio, never the level.
    """
    ratio = growth_valuation / value_valuation
    ranked = extremeness(ratio, min_periods=min_periods)
    return (
        ranked.reindex(dates.union(ratio.index))
        .ffill()
        .reindex(dates)
        .rename("valuation_spread_state")
    )


def leverage_state(
    margin_debt: pd.Series,
    dates: pd.DatetimeIndex,
    *,
    yoy_periods: int = 12,
    min_periods: int = 120,
    publication_lag_days: int = 45,
) -> pd.Series:
    """**Top family.** Leverage growth at a historical extreme (Soros / Dalio).

    ``publication_lag_days`` is not optional decoration: FINRA publishes month
    ``M`` margin debt in the middle of month ``M+1``. Using the observation dated
    ``M`` on any day inside ``M`` is look-ahead, and on this axis it is the whole
    signal. The lag is applied by shifting the index forward before alignment.
    """
    lagged = margin_debt.copy()
    lagged.index = pd.DatetimeIndex(lagged.index) + pd.Timedelta(days=publication_lag_days)
    growth = lagged.pct_change(yoy_periods, fill_method=None)
    ranked = extremeness(growth, min_periods=min_periods)
    return ranked.reindex(dates.union(ranked.index)).ffill().reindex(dates).rename("leverage_state")


def credit_stress_state(
    spread: pd.Series,
    dates: pd.DatetimeIndex,
    *,
    change_window: int = 63,
    min_periods: int = MIN_HISTORY,
) -> pd.Series:
    """**Top family.** Credit conditions tightening — the widening, not the level.

    Dalio's formulation of when a bubble actually breaks is "when someone needs
    cash". Credit spreads are where that shows up first, and the literature is
    consistent that the *change* leads while the *level* is coincident with the
    equity drawdown itself.
    """
    widening = spread.reindex(dates.union(spread.index)).ffill().diff(change_window)
    return (
        extremeness(widening, min_periods=min_periods).reindex(dates).rename("credit_stress_state")
    )


def consensus_state(
    bullish: pd.Series,
    bearish: pd.Series,
    dates: pd.DatetimeIndex,
    *,
    smooth: int = 4,
    min_periods: int = 260,
    publication_lag_days: int = 1,
) -> pd.Series:
    """**Top family.** Survey consensus (Fisher's third indicator, measured directly).

    The bull-minus-bear spread, smoothed, ranked against its own history. This is
    the one axis where we have the actual quantity Fisher described rather than a
    price proxy — worth carrying even though its history is short, because it is
    the control that tells us whether :func:`complacency_state` is a good proxy.
    """
    lagged = (bullish - bearish).rolling(smooth).mean()
    lagged.index = pd.DatetimeIndex(lagged.index) + pd.Timedelta(days=publication_lag_days)
    ranked = extremeness(lagged, min_periods=min_periods)
    return (
        ranked.reindex(dates.union(ranked.index)).ffill().reindex(dates).rename("consensus_state")
    )


# --------------------------------------------------------------------------- #
# Bottom family — 1 means "this looks like a bottom, re-risk"
# --------------------------------------------------------------------------- #


def oversold_state(
    close: pd.Series, *, window: int = 14, min_periods: int = MIN_HISTORY
) -> pd.Series:
    """**Bottom family.** Wilder RSI at a historical extreme (Fisher's 2002 bottom read).

    He cited the S&P's RSI sitting far under 20 in May 2002. An absolute
    threshold does not travel, though: RSI(14) below 20 is a once-a-decade event
    on a large-cap index and an ordinary Tuesday in crypto, so a hard cut-off
    would silently mean two different things in two markets. Scored instead as
    :func:`extremeness` of the negated RSI — "as oversold as this market ever
    gets" — which is the claim he was actually making.
    """
    delta = close.astype("float64").diff()
    gain = delta.clip(lower=0.0).ewm(alpha=1.0 / window, adjust=False).mean()
    loss = (-delta.clip(upper=0.0)).ewm(alpha=1.0 / window, adjust=False).mean()
    rsi = 100.0 - 100.0 / (1.0 + gain / loss.replace(0.0, np.nan))
    return extremeness(-rsi, min_periods=min_periods).rename("oversold_state")


def drawdown_maturity_state(
    close: pd.Series,
    *,
    min_drawdown: float = 0.20,
    ramp_from_months: float = 6.0,
    ramp_to_months: float = 18.0,
) -> pd.Series:
    """**Bottom family.** The bear-duration rule: few bear markets outlast two years.

    The source's claim is that most run 1-18 months. So the state is zero until
    the market is genuinely in a bear (``min_drawdown``), then ramps up with time
    elapsed — an ageing bear is closer to its end than a fresh one. This is
    deliberately a *weak prior*, not a timing signal.
    """
    dd = _drawdown(close)
    in_bear = dd <= -abs(min_drawdown)
    # trading days since the running-max that started the current drawdown
    since_high = pd.Series(np.arange(len(close), dtype="float64"), index=close.index)
    last_high = since_high.where(dd >= -1e-12).ffill()
    months = (since_high - last_high) / (TRADING_DAYS / 12.0)
    state = ramp(months, ramp_from_months, ramp_to_months) * in_bear.astype("float64")
    return state.rename("drawdown_maturity_state")


def liquidity_state(
    money: pd.Series,
    prices: pd.Series,
    dates: pd.DatetimeIndex,
    *,
    yoy_periods: int = 12,
    full_gap: float = 0.03,
    publication_lag_days: int = 30,
) -> pd.Series:
    """**Bottom family.** Real money growth turning positive (Fisher's 2002 signal #2).

    "M2 growth above the inflation rate" — i.e. real liquidity expanding. Both
    inputs are heavily-revised monthly aggregates, so ``publication_lag_days``
    is mandatory and even then this axis should ideally be sourced through the
    ALFRED vintage adapter rather than the latest-revision series.
    """
    money_yoy = money.pct_change(yoy_periods, fill_method=None)
    price_yoy = prices.pct_change(yoy_periods, fill_method=None)
    gap = (money_yoy - price_yoy).dropna()
    gap.index = pd.DatetimeIndex(gap.index) + pd.Timedelta(days=publication_lag_days)
    state = ramp(gap, 0.0, full_gap)
    return state.reindex(dates.union(state.index)).ffill().reindex(dates).rename("liquidity_state")


def nonus_lead_state(
    home_close: pd.Series,
    foreign_close: pd.Series,
    *,
    window: int = 63,
    min_drawdown: float = 0.15,
) -> pd.Series:
    """**Bottom family.** Foreign markets leading the recovery (Fisher's signal #6).

    In 2002 non-US markets turned first and he read it as the US being next. The
    state only arms while the home market is itself still in a drawdown — foreign
    outperformance during a bull market is just relative strength, not a bottom.
    """
    home = np.log(home_close.astype("float64"))
    foreign = np.log(foreign_close.astype("float64")).reindex(home.index).ffill()
    lead = foreign.diff(window) - home.diff(window)
    armed = _drawdown(home_close) <= -abs(min_drawdown)
    return (ramp(lead, 0.0, 0.10) * armed.astype("float64")).rename("nonus_lead_state")


# --------------------------------------------------------------------------- #
# Cross-market resonance — the one family that is NOT a function of one market's
# own price path, and therefore the only candidate that can raise the ceiling
# established by `research/crisis/capacity_ceiling_e2e.py`.
# --------------------------------------------------------------------------- #


def correlation_state(
    panel: pd.DataFrame,
    dates: pd.DatetimeIndex,
    *,
    window: int = 126,
    min_periods: int = MIN_HISTORY,
) -> pd.Series:
    """**Top family.** Average pairwise correlation across markets, at an extreme.

    When markets that normally move independently start moving together, the
    system has lost its diversification exactly when it is needed. This is the
    quantity behind the systemic-risk literature's absorption/coupling measures,
    and it is worth building precisely because it is **not** derivable from any
    single market's own prices — every other axis in this module is, which is why
    they turned out to be near-collinear and hit a low ceiling.

    ``panel`` is a (dates x markets) frame of returns.
    """
    corr = panel.rolling(window, min_periods=window // 2).corr()
    n = panel.shape[1]
    if n < 2:
        return pd.Series(np.nan, index=dates, name="correlation_state")
    # mean of the off-diagonal entries per date
    summed = corr.groupby(level=0).sum().sum(axis=1)
    avg = (summed - n) / (n * (n - 1))
    return _align_to(extremeness(avg, min_periods=min_periods), dates).rename("correlation_state")


def absorption_state(
    panel: pd.DataFrame,
    dates: pd.DatetimeIndex,
    *,
    window: int = 252,
    n_components: int = 1,
    step: int = 5,
    min_periods: int = 500,
) -> pd.Series:
    """**Top family.** Share of total variance absorbed by the leading components.

    The absorption ratio: run an eigen-decomposition of the rolling correlation
    matrix and ask how much of the system's variance the top ``n_components``
    explain. A high reading means the markets have collapsed onto one factor —
    there is effectively one bet on the table, however many tickers are held.
    Rising absorption is the formal statement of "everything is the same trade
    now", which is what makes a shock propagate instead of being absorbed.

    ``step`` recomputes every N bars and forward-fills between, because a daily
    eigen-decomposition over a century of data is not worth its runtime and the
    quantity moves on a scale of weeks.
    """
    if panel.shape[1] < 3:
        return pd.Series(np.nan, index=dates, name="absorption_state")
    values = panel.to_numpy()
    out = np.full(len(panel), np.nan)
    for i in range(window, len(panel), step):
        block = values[i - window : i]
        block = block[~np.isnan(block).any(axis=1)]
        if len(block) < window // 2:
            continue
        corr = np.corrcoef(block, rowvar=False)
        if not np.isfinite(corr).all():
            continue
        eigenvalues = np.sort(np.linalg.eigvalsh(corr))[::-1]
        total = eigenvalues.sum()
        if total > 0:
            out[i] = float(eigenvalues[:n_components].sum() / total)
    ratio = pd.Series(out, index=panel.index).ffill()
    return _align_to(extremeness(ratio, min_periods=min_periods), dates).rename("absorption_state")


def coupling_state(
    returns_a: pd.Series,
    returns_b: pd.Series,
    dates: pd.DatetimeIndex,
    *,
    window: int = 126,
    min_periods: int = MIN_HISTORY,
) -> pd.Series:
    """**Top family.** Rolling correlation between two specific markets, at an extreme.

    The pairwise version of :func:`correlation_state`, for when a particular link
    is the thing being watched — a China/US coupling, say, where the interesting
    regime is not the level of correlation but its arrival at a historical high.
    """
    joined = pd.concat({"a": returns_a, "b": returns_b}, axis=1).dropna()
    rolling = joined["a"].rolling(window, min_periods=window // 2).corr(joined["b"])
    return _align_to(extremeness(rolling, min_periods=min_periods), dates).rename("coupling_state")


def contagion_breadth_state(
    panel_close: pd.DataFrame, dates: pd.DatetimeIndex, *, min_drawdown: float = 0.10
) -> pd.Series:
    """**Top family.** Fraction of markets simultaneously below a drawdown threshold.

    Deliberately a *level*, not a ranked extreme: "two thirds of the world's
    equity markets are down more than 10% from their highs" means the same thing
    in 1974 and in 2020, so ranking it against its own history would throw away
    the one axis here whose units are already interpretable.
    """
    drawdown = panel_close / panel_close.cummax() - 1.0
    share = (drawdown <= -abs(min_drawdown)).sum(axis=1) / panel_close.notna().sum(axis=1).replace(
        0, np.nan
    )
    return _align_to(share.clip(0.0, 1.0), dates).rename("contagion_breadth_state")


def funding_stress_state(
    spread: pd.Series,
    dates: pd.DatetimeIndex,
    *,
    change_window: int = 21,
    min_periods: int = MIN_HISTORY,
) -> pd.Series:
    """**Top family.** Bank funding spread widening — "someone needs cash", measured.

    Distinct from :func:`credit_stress_state`, which prices corporate default risk.
    This one prices the willingness of banks to lend to each other, which is the
    plumbing rather than the credit, and it is the axis closest to Dalio's claim
    that a bubble breaks when somebody has to raise cash rather than when somebody
    turns bearish.
    """
    widening = _align_to(spread, dates).diff(change_window)
    return extremeness(widening, min_periods=min_periods).rename("funding_stress_state")
