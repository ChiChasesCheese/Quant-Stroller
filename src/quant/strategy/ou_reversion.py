"""Ornstein-Uhlenbeck / z-score mean reversion on a stationary series.

Economic thesis
---------------
Some price series are *stationary* (mean-reverting) rather than trending:
the canonical example is the residual spread of two cointegrated assets
(Engle-Granger 1987). If ``A`` and ``B`` share a common stochastic trend,
the combination ``log A - beta * log B`` has no unit root — it wanders
around a constant mean and is pulled back whenever it strays. Modelling
that pull as an Ornstein-Uhlenbeck process,

    d x_t = theta (mu - x_t) dt + sigma dW_t   (theta > 0),

the optimal contrarian rule is mechanical: fade large deviations from the
mean and unwind as they decay. The discrete, model-free proxy used here is
the rolling z-score

    z_t = (x_t - mean_w(x)_{t-1}) / std_w(x)_{t-1},

short the series when ``z`` is high, go long when it is low, and flatten as
``z`` reverts toward zero. References: Avellaneda & Lee (2010), "Statistical
Arbitrage in the US Equities Market"; Gatev, Goetzmann & Rouwenhorst (2006),
"Pairs Trading: Performance of a Relative-Value Arbitrage Rule".

Why this is a complement, not a duplicate
-----------------------------------------
``bb_reversion`` is *long-only* Bollinger reversion on a raw price with a
trend filter — it harvests the bounce after a dip inside an uptrend. This
strategy is *symmetric long/short* on an arbitrary (typically detrended /
stationary) series with no directional bias: it is built to trade a
cointegration spread, where both the rich side (short) and the cheap side
(long) carry edge, and where there is no "trend" to filter on. The two share
the word "reversion" and nothing else; on a market-neutral spread this
strategy's returns are close to orthogonal to every trend/momentum book in
the repo.

Signal construction (all causal)
--------------------------------
``mean`` and ``std`` are rolling over ``z_window`` and ``shift(1)``-ed so the
statistics at bar ``t`` never see ``x_t``. The current value ``x_t`` is then
compared against the *past* mean/std — the standard causal z-score. A bar's
signal therefore depends only on ``x[:t+1]``: truncating the series after
``t`` leaves it unchanged (verified by ``test_ou_reversion``).

State machine (events -> long/short/flat state)
-----------------------------------------------
The thresholds describe *states*, not edge-triggered events, and the exit is
path-dependent (a stop or time-out at ``t`` resets the clock used at
``t+1``), so we resolve them with a single O(n) forward scan, then translate
state changes back into the four boolean event series the ``Strategy`` ABC
promises:

  - enter short when ``z >=  entry_z``  (series is rich)
  - enter long  when ``z <= -entry_z``  (series is cheap)
  - exit when ``|z| <= exit_z``          (reverted toward the mean)
  - hard stop when ``|z| >= stop_z``     (deviation kept widening -> the
        mean-reversion assumption is breaking; cut the position). ``0``
        disables the stop.
  - time stop after ``max_hold`` bars     (the spread is drifting, not
        reverting). ``0`` disables it.

The VBT engine in this repo is long-only and will trade only the long leg;
the short series is consumed by the research pairs harness, which runs a
proper dollar-neutral long/short book. Emitting both is still correct per the
``Signal`` contract.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class OUReversion(Strategy):
    """Symmetric z-score (OU) mean reversion for stationary / spread series."""

    def __init__(
        self,
        z_window: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        max_hold: int = 0,
    ) -> None:
        """
        Args:
            z_window: rolling window for the mean and stdev of the series.
            entry_z: absolute z-score at which to open a fade position.
            exit_z: absolute z-score at which to unwind toward flat. Must be
                ``< entry_z`` (otherwise entries would immediately exit).
            stop_z: absolute z-score beyond which an open position is cut
                (the deviation is widening, not reverting). ``0`` disables.
                Must be ``> entry_z`` when enabled.
            max_hold: maximum bars a position may be held before a forced
                flat. ``0`` disables the time stop.
        """
        if z_window < 2:
            raise ValueError(f"z_window must be >= 2, got {z_window}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(f"exit_z ({exit_z}) must be < entry_z ({entry_z})")
        if stop_z < 0:
            raise ValueError(f"stop_z must be >= 0, got {stop_z}")
        if stop_z != 0 and stop_z <= entry_z:
            raise ValueError(f"stop_z ({stop_z}) must be > entry_z ({entry_z}) or 0")
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.max_hold = int(max_hold)
        self.name = f"ou_rev_w{z_window}_e{entry_z:g}_x{exit_z:g}_s{stop_z:g}_h{max_hold}"

    def zscore(self, bars: pd.DataFrame) -> pd.Series:
        """Causal rolling z-score of the close series. Public for the harness."""
        s = bars["close"].astype(float).reset_index(drop=True)
        mean = s.rolling(self.z_window).mean().shift(1)
        std = s.rolling(self.z_window).std(ddof=0).shift(1)
        z = (s - mean) / std
        # Non-finite (std == 0, or still inside the warm-up window) -> no signal.
        return z.replace([np.inf, -np.inf], np.nan)

    def target_state(self, bars: pd.DataFrame) -> pd.Series:
        """Desired position per bar in ``{-1, 0, +1}`` (short / flat / long).

        ``+1`` longs the series (it is cheap, ``z`` low); ``-1`` shorts it.
        This is the quantity the pairs harness sizes its two legs from.

        Hysteresis: a position opens at ``|z| >= entry_z`` and closes only when
        ``z`` reverts back inside ``|z| <= exit_z`` (or flips straight to the
        opposite extreme). Between ``exit_z`` and ``entry_z`` the prior position
        is carried. A stop (``|z| >= stop_z`` on the *adverse* side) or a
        ``max_hold`` time-out cuts the position and *locks out* re-entry until
        ``z`` has fully reverted — so the book stops doubling down while a
        deviation is still widening.
        """
        z = self.zscore(bars).to_numpy()
        n = z.shape[0]
        state = np.zeros(n, dtype=np.int8)
        pos = 0
        held = 0
        locked = False
        for t in range(n):
            zt = z[t]
            if np.isnan(zt):
                # Warm-up / degenerate bar: hold the prior position, no new info.
                state[t] = pos
                if pos != 0:
                    held += 1
                continue

            # --- path-dependent exits on the open position (evaluated first) ---
            if pos == 1:
                held += 1
                stopped = self.stop_z != 0 and zt <= -self.stop_z
                timed_out = self.max_hold != 0 and held > self.max_hold
                if stopped or timed_out:
                    pos, held, locked = 0, 0, True
            elif pos == -1:
                held += 1
                stopped = self.stop_z != 0 and zt >= self.stop_z
                timed_out = self.max_hold != 0 and held > self.max_hold
                if stopped or timed_out:
                    pos, held, locked = 0, 0, True

            # --- clear the lockout once the series is back near the mean ---
            if locked and abs(zt) <= self.exit_z:
                locked = False

            # --- threshold state machine (hysteresis). A lockout blocks new
            # risk but still allows the reversion close below. ---
            if zt >= self.entry_z:
                if not locked and pos != -1:
                    pos, held = -1, 0
            elif zt <= -self.entry_z:
                if not locked and pos != 1:
                    pos, held = 1, 0
            elif abs(zt) <= self.exit_z and pos != 0:
                pos, held = 0, 0
            # else: exit_z < |z| < entry_z -> carry the prior position.

            state[t] = pos
        return pd.Series(state, dtype=float)

    def signals(self, bars: pd.DataFrame) -> Signal:
        state = self.target_state(bars)
        prev = state.shift(1, fill_value=0.0)
        long_entries = (state > 0.5) & (prev <= 0.5)
        long_exits = (state <= 0.5) & (prev > 0.5)
        short_entries = (state < -0.5) & (prev >= -0.5)
        short_exits = (state >= -0.5) & (prev < -0.5)
        return Signal(
            long_entries=long_entries.astype(bool).reset_index(drop=True),
            long_exits=long_exits.astype(bool).reset_index(drop=True),
            short_entries=short_entries.astype(bool).reset_index(drop=True),
            short_exits=short_exits.astype(bool).reset_index(drop=True),
        )
