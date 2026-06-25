"""Cross-sectional FX value: long undervalued vs USD, short overvalued.

Economic thesis
---------------
PPP-anchored long-horizon mean reversion in nominal exchange rates. A
currency that has *depreciated* far below its multi-year average tends to
appreciate back toward its long-run anchor on a 1-5 year horizon, and vice
versa. The other side of the trade is structural — pension funds, central
banks and reserve managers rebalancing toward target FX allocations, plus
trade flows that recycle terms-of-trade shocks. Documented in:

  - Asness, Moskowitz, Pedersen (2013), "Value and Momentum Everywhere"
    (JF) — a 5-year reversal sleeve in spot rates earns a Sharpe ~0.5
    pooled across the G10, orthogonal to FX carry and FX momentum.
  - Menkhoff, Sarno, Schmeling, Schrimpf (2017), "Currency value"
    (RFS) — REER- and PPP-anchored value beats spot-only value when CPI
    data is available, but spot-z works adequately when it isn't.
  - Adrian, Etula, Shin (2010) — funding-flow channel explains why
    overshoots are transient.

Why this is genuinely a complement to the existing book
-------------------------------------------------------
Every shippable strategy on ``main`` is procyclical equity exposure
(SMA crossover, Donchian trend, CS momentum, dual momentum, RP, BB
reversion). None trades FX, and none has a mean-reverting horizon on the
order of years. The strategy is therefore:

  - in a market the book has near-zero exposure to,
  - at a horizon nothing else operates on (multi-year),
  - with a sign that is *reversion*, not extension.

Why this is **not** disguised TSMOM
-----------------------------------
TSMOM ranks on **trailing return**; the long sleeve is "what went up
the most recently". This strategy ranks on **z-score of the log price
vs a 5-year mean**: the long sleeve is "what is furthest *below* its
multi-year anchor". For a uniformly trending series the two are exact
opposites in sign. The DONE bookshelf in BACKLOG already has ~16
TSMOM variants; this is the inverse and is documented in the literature
as a distinct factor (AMP 2013 prove correlation < 0 over the 80-year
sample).

Signal
------
For each free-floating currency *i*, with daily close
``spot_i_t = LOCAL_i_t / USD_t`` (the source uses local-per-USD quotes),
define the **USD-per-local log price**::

    p_i_t = -log(spot_i_t)

so that ``p_i`` rises when currency *i* strengthens (more USD per local).
The 5-year rolling z-score is::

    z_i_t = (p_i_t - mean_w(p_i)_t) / std_w(p_i)_t

where ``w`` is the lookback in business days (5y ≈ 1300). All windows are
trailing — today's close enters only the *current* z-score, never a
window it is being compared to. The factor never peeks forward.

Cross-sectional ranking and weighting
-------------------------------------
At each rebalance bar ``t``:

  1. Mask out currencies with < ``lookback`` valid history so freshly-
     joined series (Euro before 1999) can't pollute the ranking.
  2. Rank currencies by ``z_i_t`` cross-sectionally.
  3. **Long sleeve**: bottom ``quantile`` of z-scores (cheap-in-USD,
     undervalued by the PPP anchor).
     **Short sleeve**: top ``quantile`` of z-scores (rich-in-USD,
     overvalued).
  4. Equal-weight within each sleeve. Long sleeve sums to
     ``+gross_exposure/2``; short sleeve sums to ``-gross_exposure/2``.
     Row therefore sums to **0** (dollar-neutral) with **gross =
     gross_exposure**.

Rebalance cadence
-----------------
Monthly (~21 business days) by default. Anchored on the start of the
sample, not on calendar month-ends — so it's deterministic w.r.t. the
input index. Weights between rebalances are carried forward.

Contract divergence vs ``PortfolioStrategy``
--------------------------------------------
The long-only ``PortfolioStrategy`` ABC requires rows to sum to ``[0, 1]``.
This strategy violates that on purpose: a value sleeve must be able to
*short* the rich currencies to be a clean factor (long-only PPP value
collapses to a slow USD bear, drowning the alpha in dollar beta). The
output of ``target_weights`` is therefore signed and dollar-neutral; the
``PortfolioEngine`` cannot consume it directly. The research harness
under ``research/fx_value_backtest.py`` provides a small long-short
return-attribution accounting that respects the sign. Once the repo's
planned long-short engine lands (see BACKLOG infrastructure TODO), this
strategy will plug in without code changes.
"""

from __future__ import annotations

from abc import ABC, abstractmethod

import numpy as np
import pandas as pd


class LongShortPortfolioStrategy(ABC):
    """Multi-asset, signed-weight strategy contract.

    Same shape as ``PortfolioStrategy.target_weights`` but each row sums to
    ~0 (dollar-neutral); abs-sum is the gross exposure. The reason we don't
    just relax ``PortfolioStrategy``'s docstring is that the long-only
    engine downstream relies on the [0, 1] invariant to compute cash
    allocation, and silently breaking that would produce wrong PnL.
    """

    name: str = "ls_strategy"

    @abstractmethod
    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        """Signed target weights per (bar, asset). Row sum ≈ 0; |w|.sum ≤ gross.

        Each strategy must guarantee causal computation: ``w_t`` only uses
        ``close[:t+1]`` (no forward fill from later bars, no future leakage
        through pivots).
        """


class FXValue(LongShortPortfolioStrategy):
    """Cross-sectional FX value via 5-year z-score of -log(spot)."""

    def __init__(
        self,
        lookback: int = 1260,
        quantile: float = 0.33,
        rebalance_period: int = 21,
        gross_exposure: float = 1.0,
        min_n_assets: int = 4,
    ) -> None:
        """
        Args:
            lookback: rolling window (business days) for the z-score mean
                and std. 1260 ≈ 5 calendar years on a 252-day basis; this is
                the AMP-2013 / Menkhoff-et-al horizon. Shorter windows
                contaminate the value sleeve with momentum.
            quantile: top/bottom fraction by z-score that enter the short
                and long sleeves respectively. 0.33 = terciles; in a 9-name
                universe that's 3 long + 3 short, 3 flat. Must be in
                ``(0, 0.5)``.
            rebalance_period: business days between weight updates. 21 ≈
                monthly (standard for low-frequency value factors); 5
                would be weekly. Daily rebalance is gratuitous turnover for
                this signal.
            gross_exposure: |w|.sum target. 1.0 means a fully-invested
                long-short portfolio (50% long + 50% short, 0% net).
            min_n_assets: minimum number of currencies that must be eligible
                (have ``lookback`` of valid history) before a rebalance is
                triggered. Below this, the row stays at the previous
                weights (or zero if the strategy has never rebalanced).
        """
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if not 0.0 < quantile < 0.5:
            raise ValueError(f"quantile must be in (0, 0.5), got {quantile}")
        if rebalance_period < 1:
            raise ValueError(f"rebalance_period must be >= 1, got {rebalance_period}")
        if gross_exposure <= 0:
            raise ValueError(f"gross_exposure must be > 0, got {gross_exposure}")
        if min_n_assets < 2:
            raise ValueError(f"min_n_assets must be >= 2, got {min_n_assets}")
        self.lookback = int(lookback)
        self.quantile = float(quantile)
        self.rebalance_period = int(rebalance_period)
        self.gross_exposure = float(gross_exposure)
        self.min_n_assets = int(min_n_assets)
        self.name = f"fx_value_lb{lookback}_q{quantile:g}_r{rebalance_period}_g{gross_exposure:g}"

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        if close.empty:
            return close.copy()

        # USD-per-LOCAL log price. Source is LOCAL/USD, so negate the log:
        # spot rises when local weakens, p rises when local strengthens.
        # log of a non-positive value is NaN — we'll mask non-positive cells
        # rather than let them silently propagate.
        spot = close.astype(float)
        spot = spot.where(spot > 0)
        p = -np.log(spot)

        # 5-year rolling z-score of p. min_periods=lookback so the early
        # warm-up window emits NaN (no peeking, no half-warm signal). std is
        # population (ddof=0) — matches numpy default and is stable when
        # the window has identical values (don't divide-by-zero-then-NaN
        # cascade).
        mu = p.rolling(self.lookback, min_periods=self.lookback).mean()
        sigma = p.rolling(self.lookback, min_periods=self.lookback).std(ddof=0)
        # Where sigma == 0 (constant window, e.g. CHF peg if not masked
        # upstream), the z-score is undefined — treat as NaN, not 0,
        # so the asset is dropped from ranking rather than ranked at 0
        # (which is mid-rank and would put it in neither sleeve).
        sigma_safe = sigma.where(sigma > 0)
        z = (p - mu) / sigma_safe

        # Cross-sectional ranking per bar with quantile-based sleeves.
        weights = pd.DataFrame(0.0, index=close.index, columns=close.columns)

        # Rebalance index: every ``rebalance_period``-th row, anchored at
        # the first row that has at least one valid z-score (warm-up done).
        # Using ``np.arange`` keeps this deterministic w.r.t. the input
        # length (not the calendar) so unit tests are stable.
        first_valid = z.notna().any(axis=1)
        if not first_valid.any():
            return weights  # all NaN — sample too short
        first_valid_idx = int(np.argmax(first_valid.to_numpy()))
        rebalance_rows = np.zeros(len(close), dtype=bool)
        offsets = np.arange(first_valid_idx, len(close), self.rebalance_period)
        rebalance_rows[offsets] = True

        # Compute weights only on rebalance rows; ffill in between.
        rebalance_w = pd.DataFrame(np.nan, index=close.index, columns=close.columns)

        # Iterate only over rebalance rows — keeps the hot loop short
        # (years-of-months in a multi-decade sample). Inside the loop is
        # vectorized across assets.
        for idx in np.where(rebalance_rows)[0]:
            z_row = z.iloc[idx]
            valid = z_row.notna()
            n_valid = int(valid.sum())
            if n_valid < self.min_n_assets:
                continue
            # Number of assets per sleeve. ``ceil`` so a 9-asset tercile
            # still gets 3+3 instead of degenerating to 2+2 with rounding.
            k = max(1, int(np.ceil(n_valid * self.quantile)))
            ranked = z_row.dropna().sort_values()  # ascending: low z first
            long_names = ranked.index[:k]
            short_names = ranked.index[-k:]
            # Symmetric gross: each sleeve = gross/2, equal-weighted within.
            half = self.gross_exposure / 2.0
            row = pd.Series(0.0, index=close.columns)
            row.loc[long_names] = half / k
            row.loc[short_names] = -half / k
            rebalance_w.iloc[idx] = row.values

        # Forward-fill between rebalances; pre-first-rebalance stays at 0.
        weights = rebalance_w.ffill().fillna(0.0)

        return weights


def fx_long_short_returns(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    cost_bps_per_leg: float = 2.0,
) -> pd.DataFrame:
    """Daily long-short PnL accounting for an FX value sleeve.

    Conventions (must match ``FXValue``):
      - ``close[c]`` = LOCAL/USD spot for country c (source quote).
      - Going long currency c pays the daily return of USD-per-LOCAL,
        i.e., ``r_c = -d_log(close[c])``.
      - ``weights[c]`` is signed (positive = long c, negative = short c).
        ``weights_t`` is interpreted as "decided at close of t-1, held
        from close of t-1 to close of t" — so the engine shifts by 1 here
        to apply yesterday's decision to today's bar return.
      - Transaction cost ``cost_bps_per_leg`` is applied to the *L1*
        change in weights when a rebalance happens (per-leg one-sided
        cost; FX major bid-ask is ~1-2 bps, see Mancini-Roli-Sarno 2013).

    Returns a DataFrame with columns ``gross``, ``cost``, ``net``, and
    ``equity`` (equity = (1 + net).cumprod()), indexed like ``close``.
    """
    if not close.index.equals(weights.index):
        raise ValueError("close and weights must share the same index")
    if not close.columns.equals(weights.columns):
        raise ValueError("close and weights must have matching columns")

    log_spot = np.log(close.where(close > 0).astype(float))
    daily_long_return = -log_spot.diff()  # r per currency, going long it

    # Causal execution: use yesterday's decision for today's bar return.
    weights_exec = weights.shift(1).fillna(0.0)

    gross = (weights_exec * daily_long_return).sum(axis=1, min_count=1).fillna(0.0)

    # Cost on rebalance: |Δw|.sum * bps. The ``diff`` is on executable
    # weights, so a rebalance at row t hits the cost on row t (when the
    # trade actually fires), not on row t-1 (when the decision was made).
    delta = weights_exec.diff().abs().sum(axis=1).fillna(0.0)
    cost = delta * (cost_bps_per_leg / 10_000.0)

    net = gross - cost
    equity = (1.0 + net).cumprod()
    return pd.DataFrame(
        {
            "gross": gross,
            "cost": cost,
            "net": net,
            "equity": equity,
        }
    )
