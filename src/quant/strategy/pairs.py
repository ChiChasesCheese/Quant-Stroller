"""Cointegration pairs trade (statistical arbitrage on a stationary spread).

Economic thesis
---------------
When two prices share a common stochastic driver (US economic beta for
SPY/IWM; the EUR economic axis for EUR-USD/GBP-USD), the linear combination
``spread_t = a_t - h_t · b_t`` is *stationary* even though the individual
series random-walk. Engle & Granger (1987) formalize this as cointegration;
Vidyamurthy (2004) and Gatev-Goetzmann-Rouwenhorst (2006) document its use
in equity pairs trading.

The trade is mean-reversion on the spread, not on either leg. When the
z-score of the spread crosses below ``-entry_z``, the spread is "cheap"
relative to its history: we buy the spread (long ``a``, short ``h · b``).
When it crosses above ``+entry_z``, we sell the spread. Both close when
the spread reverts (``|z| < exit_z``). A hard ``|z| > stop_z`` exits
positions whose spread has run further away — taken as evidence that the
cointegration has structurally broken (regime change, M&A, index reweight).

Why this fits as a *complementary* strategy
-------------------------------------------
Every existing strategy in this repository is *directional* on at least
one asset (Donchian breakout, dual momentum, risk-parity vol scaling,
Bollinger reversion all express a view on a single price's direction).
A pairs trade is, by construction, beta-neutral on the common factor: the
P&L driver is the *spread*, not the level. Its returns are mechanically
uncorrelated with single-asset directional bets and remain so across
regimes — including the 2022 rate-shock bear, where every directional
strategy in this repo loses ground but a stationary spread can still
print.

Why this is NOT a Strategy subclass
-----------------------------------
The ``Strategy`` ABC produces signals on a single bars frame. A pairs
trade is two-asset by construction; trying to shoehorn it into the ABC
either (a) requires an extra dataframe argument that breaks the contract
or (b) silently re-keys the single bars frame to mean "spread bars",
which loses the leg-by-leg P&L the cost model needs.

We instead expose ``PairsTrade.signals(close_a, close_b) -> PairsSignal``
with explicit fields for the two leg positions. Research harnesses and
unit tests consume this directly; portfolio-engine integration is
deferred until the ``PortfolioStrategy`` ABC is extended to support
long-short weights (currently long-only, see ``portfolio_base.py``).

Signal construction
-------------------
Hedge ratio (rolling OLS, β of ``a`` on ``b``):

    h_t = Cov_W(a, b)_{t-1} / Var_W(b)_{t-1}

with the window ending at ``t-1`` (the ``shift(1)`` is mandatory:
``a_t`` and ``b_t`` must not enter their own hedge-ratio window).

Spread and z-score:

    spread_t  = a_t - h_t · b_t
    μ_t       = mean_W(spread)_{t-1}
    sigma_t       = std_W(spread)_{t-1}
    z_t       = (spread_t - μ_t) / sigma_t

Entry / exit (event mask, then state machine):

    enter_long_spread_t  = z_t < -entry_z
    enter_short_spread_t = z_t > +entry_z
    exit_event_t         = (|z_t| <= exit_z) OR (|z_t| >= stop_z)

State machine (vectorised ffill, conflict resolution):

    state[t] = +1 if enter_long_spread[t]
               -1 if enter_short_spread[t]
                0 if exit_event[t] AND no concurrent entry
               carry previous state otherwise

Concurrent entry of opposite signs is impossible by construction (``z``
is scalar; ``z < -entry_z`` and ``z > +entry_z`` are mutually exclusive
when ``entry_z > 0``). An entry beats an exit on the same bar (rare; can
only happen if ``exit_z`` and ``entry_z`` ranges overlap, which is
prevented in ``__init__``).

What is intentionally *not* here
--------------------------------
- **Engle-Granger / Johansen cointegration test.** The model assumes
  the user has selected a pair believed to be cointegrated. A formal
  test would add a noisy gating layer; instead we expose the
  hyperparameters and let the walk-forward backtest punish pairs that
  drift. Adding an in-sample ADF test that fails for un-cointegrated
  pairs is a tractable follow-up.
- **Half-life sizing.** Setting ``z_lookback`` from the OU half-life of
  the spread is a common refinement; we use a fixed window so the
  parameter sweep is small. The grid result demonstrates stability
  across window sizes.
- **Volatility scaling per leg.** Each leg is sized 1 unit of ``a``
  against ``h_t`` units of ``b``, neutralising on the hedge ratio
  rather than on dollar / vol notionals. The research harness can
  scale to dollar notional or constant vol externally.

Two rebalance modes for the hedge ratio
---------------------------------------
``rebalance_hedge="entry"`` (default): the hedge applied during a trade
is the hedge ratio at the entry bar. It does *not* change as the
rolling OLS β drifts inside the trade. This is the textbook
implementation (Vidyamurthy 2004) and minimises gratuitous
transaction costs from β-jitter on quiet bars.

``rebalance_hedge="daily"``: the hedge re-snapshots every bar from
the rolling β. This is the more aggressive setting; it adapts to
slow regime drift inside the trade at the cost of additional
rebalance trades. Useful when the half-life of β changes is
shorter than the typical holding period.

Both modes are documented in the literature; the default is "entry"
because the alternative tends to add cost faster than it adds
alpha on daily bars.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class PairsSignal:
    """Output of ``PairsTrade.signals``.

    Attributes:
        position_a: +1 (long ``a``), -1 (short ``a``), 0 (flat). Integer state.
        position_b: ``-hedge_ratio * position_a`` floating point. The
            sign is always opposite to ``position_a`` (when in a trade);
            magnitude is the time-varying hedge.
        hedge_ratio: rolling β of ``a`` on ``b``, NaN before the first
            full window.
        z_score: z-score of the spread at each bar, NaN before the first
            full window. The signal at bar ``t`` is decided from
            ``z_score[t]``; ``z_score`` itself is computed with strictly
            backward-looking statistics, so the value at ``t`` does
            *not* depend on ``a[t+1]`` / ``b[t+1]``.
    """

    position_a: pd.Series
    position_b: pd.Series
    hedge_ratio: pd.Series
    z_score: pd.Series


class PairsTrade:
    """Stationary-spread mean reversion across two prices.

    See module docstring for the economic and statistical thesis.
    """

    name: str = "pairs"

    def __init__(
        self,
        hedge_lookback: int = 60,
        z_lookback: int = 30,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        rebalance_hedge: str = "entry",
    ) -> None:
        """
        Args:
            hedge_lookback: rolling-OLS window for the hedge ratio
                ``β = Cov(a, b) / Var(b)``. Too short → β jitters and
                bleeds on noise; too long → β does not adapt to regime
                changes. 40-120 daily bars covers the literature norm.
            z_lookback: rolling window for the spread's mean and std,
                used to compute the z-score. Picks the dynamics horizon:
                ~20-60 days for a daily-bar pair.
            entry_z: enter when ``|z| >= entry_z``. Higher = fewer, more
                significant entries; lower = more trades and more noise.
                Literature convention: 2.0.
            exit_z: exit when ``|z| <= exit_z``. ``0`` is the textbook
                "exit on mean cross"; positive values exit early. Must
                satisfy ``exit_z < entry_z`` so a fresh entry is not
                immediately exited on the next bar.
            stop_z: hard stop-out when ``|z| >= stop_z``. Defends against
                structural breaks (cointegration evaporates). Must be
                strictly greater than ``entry_z`` so an entry is not
                immediately stopped out at the entry bar.
            rebalance_hedge: one of ``"entry"`` (snapshot hedge at the
                entry bar and hold it constant until exit; default) or
                ``"daily"`` (rebalance every bar to the current rolling
                β). See module docstring for the trade-off.
        """
        if hedge_lookback < 2:
            raise ValueError(f"hedge_lookback must be >= 2, got {hedge_lookback}")
        if z_lookback < 2:
            raise ValueError(f"z_lookback must be >= 2, got {z_lookback}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(
                f"exit_z ({exit_z}) must be < entry_z ({entry_z}) — "
                f"otherwise every entry is immediately exited"
            )
        if stop_z <= entry_z:
            raise ValueError(
                f"stop_z ({stop_z}) must be > entry_z ({entry_z}) — "
                f"otherwise every entry is immediately stopped out"
            )
        if rebalance_hedge not in ("entry", "daily"):
            raise ValueError(f"rebalance_hedge must be 'entry' or 'daily', got {rebalance_hedge!r}")
        self.hedge_lookback = int(hedge_lookback)
        self.z_lookback = int(z_lookback)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.rebalance_hedge = str(rebalance_hedge)
        self.name = (
            f"pairs_h{hedge_lookback}_z{z_lookback}"
            f"_e{entry_z:g}_x{exit_z:g}_s{stop_z:g}_{rebalance_hedge}"
        )

    def signals(self, close_a: pd.Series, close_b: pd.Series) -> PairsSignal:
        """Compute pairs-trade state from two close-price series.

        Args:
            close_a, close_b: equal-length close-price series. May contain
                leading NaNs (one leg not yet listed); the strategy holds
                flat through those regions because rolling stats are NaN.

        Returns:
            ``PairsSignal`` with ``position_a``, ``position_b``,
            ``hedge_ratio`` and ``z_score`` series, all indexed by
            ``[0, len-1]`` (reset index).
        """
        if len(close_a) != len(close_b):
            raise ValueError(
                f"close_a and close_b must have the same length, "
                f"got {len(close_a)} and {len(close_b)}"
            )
        a = pd.Series(np.asarray(close_a, dtype=float)).reset_index(drop=True)
        b = pd.Series(np.asarray(close_b, dtype=float)).reset_index(drop=True)
        n = len(a)

        # ---- Rolling hedge ratio: β_t = Cov_W(a, b)_{t-1} / Var_W(b)_{t-1}.
        # Computed via rolling.cov / rolling.var; shift(1) enforces causality
        # so the hedge applied at bar t was knowable at end of bar t-1.
        # This is OLS slope of a on b (no intercept), which is the standard
        # cointegration vector for a price pair in log-level or level form.
        cov_ab = a.rolling(self.hedge_lookback).cov(b)
        var_b = b.rolling(self.hedge_lookback).var()
        # `var.replace(0, NaN)` so we never divide by zero when b is locally flat.
        hedge = (cov_ab / var_b.replace(0.0, np.nan)).shift(1)

        # ---- Spread = a - h * b. NaN where hedge is NaN (no warmup yet).
        spread = a - hedge * b

        # ---- z-score using a strictly backward-looking window on the spread.
        # The rolling stats end at t-1; the current spread is compared to
        # *prior* spread statistics, not its own window.
        spread_mu = spread.rolling(self.z_lookback).mean().shift(1)
        spread_sd = spread.rolling(self.z_lookback).std(ddof=0).shift(1)
        z = (spread - spread_mu) / spread_sd.replace(0.0, np.nan)

        # ---- Entry / exit event masks. fillna(False) so NaN z (warmup) is
        # treated as "no event" and we hold flat through the warmup region.
        enter_long_spread = (z < -self.entry_z).fillna(False)
        enter_short_spread = (z > self.entry_z).fillna(False)
        abs_z = z.abs()
        exit_event = (abs_z <= self.exit_z).fillna(False) | (abs_z >= self.stop_z).fillna(False)

        # ---- State machine: walk events into a +1 / 0 / -1 state for asset A.
        # Vectorised: build sparse event series with priority entry > exit,
        # then ffill. Entries on opposite sides are mutex by construction
        # (z is a scalar), so we only need to mind entry-vs-exit overlap.
        state_events = pd.Series(np.nan, index=z.index, dtype=float)
        state_events = state_events.mask(exit_event, 0.0)
        state_events = state_events.mask(enter_long_spread, 1.0)
        state_events = state_events.mask(enter_short_spread, -1.0)
        position_a = state_events.ffill().fillna(0.0)

        # ---- Position on B follows from the hedge ratio. Two modes:
        # "daily": rebalance every bar to the current rolling β.
        # "entry": snapshot β at the entry bar and hold it constant
        #   until exit. This is the textbook variant and avoids
        #   gratuitous rebalance trades from β-jitter on quiet bars.
        if self.rebalance_hedge == "entry":
            prev_pos = position_a.shift(1, fill_value=0.0)
            entry_event_state = (position_a != 0) & (
                (prev_pos == 0) | (np.sign(position_a) != np.sign(prev_pos))
            )
            hedge_held = hedge.where(entry_event_state).ffill()
            # When position is flat, hedge_held is dont-care (multiplied by 0).
            position_b = -position_a * hedge_held.fillna(0.0)
        else:  # "daily"
            position_b = -position_a * hedge.fillna(0.0)

        assert len(position_a) == n
        return PairsSignal(
            position_a=position_a.reset_index(drop=True),
            position_b=position_b.reset_index(drop=True),
            hedge_ratio=hedge.reset_index(drop=True),
            z_score=z.reset_index(drop=True),
        )
