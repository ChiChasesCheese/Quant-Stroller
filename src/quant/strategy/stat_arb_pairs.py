"""Cointegration-filtered pairs trading (long-only adaptation).

Economic thesis
---------------
Two assets that share a common stochastic factor — same industry, same
factor exposures, same supply/demand drivers — have prices that wander
individually but maintain a stationary *spread*. When the spread blows
out, both names eventually pull back together, and the relative-value
return is captured by the side that has underperformed (it bounces) and
forfeited by the side that has outperformed (it fades).

References that anchor the design:

  - Engle & Granger (1987), "Co-integration and Error Correction:
    Representation, Estimation, and Testing." The 2-step OLS + ADF test
    is the standard cointegration screen.
  - Gatev, Goetzmann & Rouwenhorst (2006), "Pairs Trading: Performance
    of a Relative-Value Arbitrage Rule." The seminal long/short empirical
    study; we degrade their dollar-neutral construction to long-only
    (more on that below).
  - Vidyamurthy (2004), *Pairs Trading: Quantitative Methods and Analysis*.
    OU-process half-life filter for distinguishing fast-reverting from
    persistent spreads.

Why this is a complement to everything already in the repository
----------------------------------------------------------------
Every existing strategy is directional: SMA / Donchian / cross-sectional
momentum / dual momentum / risk parity / regime — all bet on the
*direction* of underlying prices. ``bb_reversion`` is the lone mean-
reversion entry but is single-asset; it has no notion of relative value
between names. Pairs trading earns its keep when *both* assets in a pair
are roughly flat in absolute terms but the spread between them oscillates —
precisely the regime where every other strategy in the book whipsaws.
That is the diversification slot this fills.

Long-only adaptation under the project's no-short constraint
-----------------------------------------------------------
The portfolio engine (``portfolio_engine.PortfolioEngine``) is long-only:
target weights must sum to ≤ 1.0 with no negative components. Classical
pairs trading is dollar-neutral (long one leg, short the other). We
implement a *relative-value rotation*:

  - Per pair, compute the log-price spread ``s_t = log(P_A) - beta · log(P_B)``,
    where beta is the cointegration coefficient fitted on a rolling window.
  - Standardize: ``z_t = (s_t - mu_w(s)) / sigma_w(s)``.
  - When ``z_t ≤ -entry_z``: spread is unusually negative, meaning A is
    cheap vs B. Allocate the pair's capital to **A** (the cheap side).
    Hold until ``|z_t| ≤ exit_z`` (the spread has reverted) or
    ``max_hold`` bars elapse.
  - When ``z_t ≥ +entry_z``: spread is unusually positive, meaning B is
    cheap vs A. Allocate to **B**.
  - Otherwise: pair sits in cash.

This recovers most of the cointegration alpha (we are always on the
mean-reverting side of the trade), at the cost of carrying *some*
directional beta (we are net long whichever side we picked). The
expected directional beta is small if the pair is truly cointegrated:
when the spread blows out, neither name has secularly outperformed —
they are at a temporary local imbalance.

Pair pre-qualification & beta estimation
-------------------------------------
``pairs`` is an iterable of ``(A, B)`` column-name tuples. The
cointegration screen lives in the research script, not the strategy
class — running ADF on the trading window itself is a multiple-testing
trap (Hsu, Kuan & Yu, 2010) and uses the same data for selection and
backtest, which is a subtle form of look-ahead.

The cointegration coefficient beta can be supplied two ways:

  - **Fixed beta** (recommended): pass a ``betas`` dict mapping each
    ``(A, B)`` tuple to a single float. This beta was estimated on a
    calibration window that is strictly before the trading window, in
    the research harness. This is how Gatev-Goetzmann-Rouwenhorst run
    their experiment — beta is structural, not a knob the strategy keeps
    re-tuning.

  - **Rolling beta** (fallback): if ``betas`` is None, beta is fitted with a
    causal rolling OLS over ``beta_window`` bars. This adapts to slow
    structural drift but introduces a known pathology: when a single
    large dislocation enters the window, beta shifts to absorb it,
    flattening the apparent spread and reducing the signal magnitude.
    A long ``beta_window`` (≥ 250 bars on daily data) damps this enough
    to be useful in production.

If a pair stops cointegrating mid-OOS, the z-score threshold simply
stops firing entries (because the residual no longer mean-reverts to
zero on a useful timescale), which is the correct degradation mode.

State machine
-------------
For each pair, an O(n) walk maintains:
  - ``in_trade``: which leg (None / 'A' / 'B') is held
  - ``bars_held``: counter for the time stop

We cannot vectorize this because the time-stop reset is path-dependent.
Across pairs the loop is independent — the per-pair O(n) walk is the
hot path. Total cost is O(P · n) for P pairs.

Capital allocation across pairs
-------------------------------
At each bar, count the number of pairs with an active position. Split
the gross capital equally across them. A pair with no active position
contributes zero weight. This gives a smooth, self-balancing portfolio
where capital migrates to wherever the dislocations are.

What is intentionally not here
------------------------------
- **In-class cointegration screen.** Lives in the research harness so
  the strategy is engine-agnostic and free of look-ahead.
- **Dollar-neutral short leg.** Requires shorting infra not in this repo.
  Recovered as a future enhancement once a margin broker is wired.
- **Beta-neutral residual.** beta here is the rolling cointegration slope;
  we do not separately fit a market-beta neutralization. Fine for
  same-sector pairs where the residual market beta of the relative
  trade is naturally small.
- **Stop-loss on spread.** A blown spread can keep blowing — but the
  ``max_hold`` time-stop already bounds tail risk. Adding a hard z-score
  stop would add a tunable knob without changing the geometry.
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy


class StatArbPairs(PortfolioStrategy):
    """Cointegration-filtered pairs trading, long-only relative-value rotation."""

    name = "stat_arb_pairs"

    def __init__(
        self,
        pairs: Iterable[tuple[str, str]],
        betas: dict[tuple[str, str], float] | None = None,
        beta_window: int = 252,
        z_window: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        max_hold: int = 20,
        regime_window: int = 100,
    ) -> None:
        """
        Args:
            pairs: iterable of ``(A, B)`` column tuples. Each pair is traded
                independently and combined equal-weight across active pairs.
                Pairs *should* be pre-qualified for cointegration outside this
                class (Engle-Granger + OU half-life) on a window strictly
                before the trading window — see ``research/stat_arb_pairs.md``.
            betas: optional dict mapping each ``(A, B)`` tuple to a fixed
                cointegration coefficient beta estimated on a prior calibration
                window. If provided, every pair in ``pairs`` must have an
                entry. This is the recommended workflow because it removes
                an in-sample dependency from the strategy. If None, falls
                back to rolling-window beta (see ``beta_window``).
            beta_window: rolling window for the cointegration coefficient beta
                when ``betas`` is None. Longer = more stable but slower to
                adapt; 252 bars (≈ 1 yr daily) keeps beta from over-reacting
                to single dislocations. Ignored when ``betas`` is given.
            z_window: rolling window for spread mean and stdev used to
                standardize. 60 bars is the Gatev-Goetzmann-Rouwenhorst
                centre. Shorter = more sensitive to recent dislocations
                (good for fast-reverting spreads), longer = more stable
                (good for slow-reverting spreads).
            entry_z: |z| at which to open a long on the under-priced leg.
                2.0 is the canonical Gatev-Goetzmann-Rouwenhorst threshold.
            exit_z: |z| at which to flatten the pair on reversion. Smaller
                than ``entry_z`` for a clear hysteresis band; 0.5 is typical.
            max_hold: bars after which a stale position is force-closed
                regardless of z. Caps tail risk if the spread keeps drifting.
                Set to 0 to disable.
            regime_window: SMA window applied per-pair to gate entries and
                holds against the underlying basket trend. For a pair (A,B)
                the basket level is the arithmetic mean of P_A and P_B; if
                the basket is below its SMA the pair sits in cash regardless
                of z-score. This is the Connors regime filter — pairs traders
                consistently report that cointegration breaks down in market
                stress (Avellaneda-Lee 2010 documents this on US equities),
                and a basket-trend filter sidesteps that failure mode by
                refusing to allocate into a falling tape. The default 100
                is shorter than the textbook 200-day SMA because empirical
                cointegration breaks in US-equity sectors (2018 Volmageddon,
                2020 COVID, 2022 rate hike) develop over ~50-100 trading
                days; a 200-day filter is too slow to flatten in time.
                Set to 0 to disable the filter entirely (classical pairs).
        """
        self.pairs: list[tuple[str, str]] = list(pairs)
        if not self.pairs:
            raise ValueError("StatArbPairs requires at least one pair")
        for a, b in self.pairs:
            if a == b:
                raise ValueError(f"pair has identical legs: ({a!r}, {b!r})")
        if beta_window < 10:
            raise ValueError(f"beta_window must be >= 10, got {beta_window}")
        if z_window < 10:
            raise ValueError(f"z_window must be >= 10, got {z_window}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(f"exit_z ({exit_z}) must be < entry_z ({entry_z}) for hysteresis")
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        if regime_window < 0:
            raise ValueError(f"regime_window must be >= 0, got {regime_window}")
        if betas is not None:
            missing = [p for p in self.pairs if p not in betas]
            if missing:
                raise ValueError(f"`betas` provided but missing entries for: {missing}")
            self.betas: dict[tuple[str, str], float] | None = {
                p: float(betas[p]) for p in self.pairs
            }
        else:
            self.betas = None
        self.beta_window = int(beta_window)
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.max_hold = int(max_hold)
        self.regime_window = int(regime_window)

    # ------------------------------------------------------------------
    # Causal rolling OLS beta: beta_t = Cov_w(x, y) / Var_w(y), all shifted
    # so the value at t uses only data ≤ t-1. We do *not* compute alpha
    # because the spread's mean is then absorbed into mu_w(spread) at
    # the standardization step — alpha drops out.
    # ------------------------------------------------------------------
    @staticmethod
    def _rolling_beta(
        x: pd.Series,
        y: pd.Series,
        window: int,
    ) -> pd.Series:
        """OLS slope of x on y over a rolling window, causally shifted by 1.

        Mathematically equivalent to:
            beta_t = sum_{k=t-w+1..t-1} (x_k - x_bar)(y_k - y_bar)
                  / sum_{k=t-w+1..t-1} (y_k - y_bar)^2
        Implemented vectorized with pandas rolling cov/var; the shift(1)
        guarantees that the beta used at bar t was estimable by close of t-1.
        """
        cov = x.rolling(window).cov(y)
        var = y.rolling(window).var(ddof=0)
        beta = cov / var.replace(0.0, np.nan)
        return beta.shift(1)

    def _pair_state(
        self,
        log_a: pd.Series,
        log_b: pd.Series,
        beta_fixed: float | None = None,
        regime_ok: pd.Series | None = None,
    ) -> pd.Series:
        """Compute per-bar state for one pair.

        State encoding (used downstream to derive weights):
              +1 = long leg A
              -1 = long leg B  (note: '-1' here is just an int label,
                                NOT a short position — the engine never
                                sees a negative weight)
               0 = flat (in cash)

        Causality discipline: every signal used at bar t comes from
        data available by close of t-1. The beta, the spread mean, the
        spread stdev, and the spread itself are all shift(1)-ed.
        """
        # Cointegration coefficient beta. Fixed (calibrated out of sample)
        # or rolling (causal, shift(1)).
        if beta_fixed is not None:
            spread = log_a - beta_fixed * log_b
        else:
            beta = self._rolling_beta(log_a, log_b, self.beta_window)
            # Spread, computed bar-by-bar using the *most recent estimable* beta.
            # Note: beta is shift(1); the spread at t uses beta fitted through t-1
            # and log prices at t. This is the standard cointegration trading
            # convention — the relationship is estimated, then applied forward.
            spread = log_a - beta * log_b

        # Standardize on a rolling window. Both mu and sigma are shifted by 1
        # so that the z-score at t does not contain the spread at t itself
        # (which would always pull z toward 0).
        mu = spread.rolling(self.z_window).mean().shift(1)
        sd = spread.rolling(self.z_window).std(ddof=0).shift(1)
        z = (spread - mu) / sd.replace(0.0, np.nan)

        # ---- State machine.
        # We treat z[t] as the decision input at bar t. The portfolio
        # engine separately shifts target weights by 1 for execution, so
        # there's no double-shift / look-ahead.
        z_arr = z.to_numpy()
        n = len(z_arr)
        # Regime gate. True at bar t means "basket trend permits exposure";
        # False forces flat regardless of z. NaN (insufficient history) is
        # treated as "permit" — otherwise the first ``regime_window`` bars
        # would never trade in any pair, which is too conservative.
        if regime_ok is None:
            ok_arr = np.ones(n, dtype=bool)
        else:
            ok_arr = regime_ok.fillna(True).to_numpy().astype(bool)
        state = np.zeros(n, dtype=np.int8)
        cur = 0  # 0 flat / +1 long A / -1 long B
        held = 0
        for t in range(n):
            zt = z_arr[t]
            permit = bool(ok_arr[t])
            if np.isnan(zt):
                state[t] = cur
                if cur != 0:
                    held += 1
                    if self.max_hold > 0 and held > self.max_hold:
                        cur = 0
                        held = 0
                continue

            if cur == 0:
                # New entries gated by the regime filter — no allocation
                # into a falling basket.
                if not permit:
                    pass
                elif zt <= -self.entry_z:
                    cur = +1
                    held = 1
                elif zt >= +self.entry_z:
                    cur = -1
                    held = 1
            else:
                # In a position. Exit conditions (any one triggers flatten):
                #   - z has reverted into the |z| <= exit_z band, OR
                #   - max_hold reached, OR
                #   - z has swung to the opposite extreme, invalidating the
                #     mean-reversion hypothesis (we do NOT flip in one bar;
                #     a double-turnover on a single noisy z would bleed cost), OR
                #   - regime filter flipped to "deny" while we were holding —
                #     force flat to dodge a tape break-down.
                held += 1
                reverted = abs(zt) <= self.exit_z
                timed_out = self.max_hold > 0 and held > self.max_hold
                opposite_extreme = (cur == +1 and zt >= +self.entry_z) or (
                    cur == -1 and zt <= -self.entry_z
                )
                regime_kicked = not permit
                if reverted or timed_out or opposite_extreme or regime_kicked:
                    cur = 0
                    held = 0
            state[t] = cur

        return pd.Series(state, index=log_a.index, dtype=np.int8)

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        # Identify legs that are actually in the close panel. Pairs whose
        # legs are missing are silently skipped (lets the strategy run on
        # subsets of its declared universe).
        missing = {a for a, _ in self.pairs} | {b for _, b in self.pairs}
        missing = {c for c in missing if c not in close.columns}
        if missing:
            raise KeyError(f"close panel is missing required columns: {sorted(missing)}")

        # Use log of forward-filled close. Forward-fill addresses occasional
        # missing bars (holidays / data gaps) without introducing future
        # information. log() turns the multiplicative price process into an
        # additive one — the relationship cointegration tests assume.
        log_close = np.log(close.ffill())

        # Compute per-pair state matrices. Each is a length-n int8 series
        # with +1 (long A), -1 (long B), or 0 (flat).
        per_pair_state: dict[tuple[str, str], pd.Series] = {}
        # Pre-compute per-pair regime gates (basket SMA filter). Causal:
        # the SMA at bar t uses prices through t-1, so we shift(1).
        close_ff = close.ffill()
        for a, b in self.pairs:
            beta_fixed = self.betas[(a, b)] if self.betas is not None else None
            regime_ok: pd.Series | None = None
            if self.regime_window > 0:
                basket = (close_ff[a] + close_ff[b]) / 2.0
                basket_sma = basket.rolling(self.regime_window).mean().shift(1)
                # NaN where SMA can't be computed yet → treat as "permit"
                # in the state machine.
                regime_ok = basket > basket_sma
            per_pair_state[(a, b)] = self._pair_state(
                log_close[a].astype(float),
                log_close[b].astype(float),
                beta_fixed=beta_fixed,
                regime_ok=regime_ok,
            )

        # Translate per-pair states into per-leg gross weights. Each pair
        # gets unit gross exposure when active (held on one of its legs).
        gross = pd.DataFrame(0.0, index=close.index, columns=close.columns)
        for (a, b), st in per_pair_state.items():
            # st == +1 → long A; st == -1 → long B; st == 0 → cash.
            long_a = (st == +1).astype(float)
            long_b = (st == -1).astype(float)
            gross[a] = gross[a].add(long_a, fill_value=0.0)
            gross[b] = gross[b].add(long_b, fill_value=0.0)

        # Normalize across pairs so total gross ≤ 1.0. If k pairs are active,
        # each gets 1/k of capital. If zero pairs are active, the portfolio
        # is 100% cash.
        active = pd.Series(0, index=close.index, dtype=int)
        for st in per_pair_state.values():
            active = active + (st != 0).astype(int)
        # Avoid division by zero by replacing zero counts with NaN → fillna(0).
        denom = active.replace(0, np.nan).astype(float)
        weights = gross.div(denom, axis=0).fillna(0.0)

        return weights
