"""Z-score mean reversion on a cointegrated pair spread.

Economic thesis
---------------
A *cointegrated* pair of price series satisfies a long-run linear
relationship: ``log(A) = alpha + beta * log(B) + eps``, where ``eps`` is
stationary (mean-reverting). Pair trading exploits this by going long
the spread when it is far below its mean and short the spread when it
is far above. References:

  - Engle & Granger (1987), "Cointegration and Error Correction".
  - Gatev, Goetzmann & Rouwenhorst (2006), "Pairs Trading: Performance
    of a Relative-Value Arbitrage Rule" — the canonical empirical
    validation, showing 6-12 % annual returns OOS on US equity pairs
    1962-2002 with low correlation to market beta.
  - Caldeira & Moura (2013) — extends GGR to FX, finds AUD/NZD,
    EUR/CHF, NOK/SEK are reliably cointegrated G10 majors.

Why this is mechanically distinct from BBReversion
--------------------------------------------------
BBReversion is single-asset, *long-only*, gated on a long-term trend
filter, and exits at the centre band (asymmetric). It is the right
tool for "buy the dip in an uptrend".

PairsReversion is for a *spread* between two cointegrated assets. It
is symmetric (long when spread is undervalued, short when overvalued),
needs no trend filter (cointegration implies stationarity around a
mean, so directional bias would be wrong), and uses a Z-SCORE
threshold rather than a band breach — these are not interchangeable
because z-score normalizes by trailing dispersion, which is a different
quantity than the band width.

The fundamental alpha source is also different: BBReversion bets on
liquidity-shock decay in a single asset; PairsReversion bets on the
*relative* mispricing between two assets that share a common driver
(commodity-block FX, Eurozone FX, sector-paired equities).

Why this is a fit on G10 FX in particular
-----------------------------------------
Pair trading needs:

  1. A pair whose long-run relationship is economically motivated, not
     curve-fit. AUD/USD and NZD/USD both track risk-currency / commodity
     demand. EUR/USD and CHF/USD both track Eurozone macro plus a SNB
     overlay. NOK and SEK track Scandinavian macro plus oil for NOK.
  2. A market with no aggregate drift between the two legs. G10 FX is
     ideal: when you go long AUD and short NZD in beta-hedged size,
     you have no USD-vs-basket exposure, no equity-beta, no commodity-
     beta — pure mean-reversion alpha.
  3. Daily-frequency execution. FX is open 24/5; spreads on G10 are
     1-3 bps for institutional flow. Our 2 bps round-trip cost
     assumption is realistic.

Signal construction
-------------------
For a spread price series ``s[t]`` (constructed externally — see
``quant.alpha.pairs.build_spread_bars``):

    mu[t]    = SMA(s, z_window)_{t-1}
    sigma[t] = std(s, z_window)_{t-1}
    z[t]     = (s[t] - mu[t]) / sigma[t]

    long_entry_t  = (z[t] < -entry_z) AND (z[t-1] >= -entry_z)
    long_exit_t   = (z[t] >= -exit_z)
    short_entry_t = (z[t] >  +entry_z) AND (z[t-1] <= +entry_z)
    short_exit_t  = (z[t] <= +exit_z)

The shift on mu/sigma is mandatory: today's spread must not be inside
the window it is being compared to. The "previous bar was on the safe
side" edge condition for entries ensures we don't double-fire entries
across consecutive bars while z stays in the entry zone — only the
first crossing counts.

State / max-hold
----------------
Long and short states are mutually exclusive. We translate event
booleans to a -1/0/+1 state via a single forward pass — same pattern
as BBReversion but symmetric. A configurable ``max_hold`` time-stop
flushes positions older than N bars, which guards against
"cointegration broke" regimes where the spread keeps drifting and
classical mean-reversion never triggers an exit.

Default parameters
------------------
- ``z_window = 60``   — three months of daily bars, GGR standard.
- ``entry_z = 2.0``   — GGR threshold.
- ``exit_z = 0.5``    — partial reversion. GGR uses 0; we use 0.5 to
  reduce churn near the mean.
- ``max_hold = 40``   — ~2 months. Caldeira-Moura half-life estimate
  for FX pairs is ~30-40 bars; we exit at one half-life as a hard cap.

These are *not* tuned. They are GGR / Caldeira-Moura defaults.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class PairsReversion(Strategy):
    """Symmetric z-score mean reversion on a synthetic spread series."""

    def __init__(
        self,
        z_window: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        max_hold: int = 40,
    ) -> None:
        """
        Args:
            z_window: rolling window for mean and stdev of the spread
                used in z-score computation.
            entry_z: |z| threshold to open a position (long if z < -threshold,
                short if z > +threshold).
            exit_z: |z| threshold to close a position (long exits when
                z >= -exit_z; short exits when z <= +exit_z). Must satisfy
                ``0 <= exit_z < entry_z``.
            max_hold: maximum bars a position may be held before forced
                exit. 0 disables the time stop.
        """
        if z_window < 5:
            raise ValueError(f"z_window must be >= 5, got {z_window}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(f"exit_z ({exit_z}) must be < entry_z ({entry_z})")
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.max_hold = int(max_hold)
        self.name = f"pairs_rev_w{z_window}_e{entry_z:g}_x{exit_z:g}_h{max_hold}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        s = bars["close"].astype(float).reset_index(drop=True)
        n = len(s)

        # ---- Causal mean / dispersion. shift(1) so today's spread is NOT
        # inside the window it is being compared to. ----
        mu = s.rolling(self.z_window, min_periods=self.z_window).mean().shift(1)
        sigma = s.rolling(self.z_window, min_periods=self.z_window).std(ddof=0).shift(1)
        safe_sigma = sigma.where(sigma > 0)
        z = (s - mu) / safe_sigma

        # First-crossing events — the bar where we transition INTO the
        # entry zone, not every bar we stay there.
        prev_z = z.shift(1)
        long_entry_event = (z < -self.entry_z) & (prev_z >= -self.entry_z)
        long_exit_indicator = z >= -self.exit_z
        short_entry_event = (z > self.entry_z) & (prev_z <= self.entry_z)
        short_exit_indicator = z <= self.exit_z

        long_entry_event = long_entry_event.fillna(False)
        long_exit_indicator = long_exit_indicator.fillna(False)
        short_entry_event = short_entry_event.fillna(False)
        short_exit_indicator = short_exit_indicator.fillna(False)

        # ---- Build mutually-exclusive +1/0/-1 state with priority rules.
        # On a bar where long_entry fires while we are flat -> +1.
        # On a bar where short_entry fires while we are flat -> -1.
        # Long exit indicator at any held-long bar -> 0.
        # Short exit indicator at any held-short bar -> 0.
        # Plus the max-hold time-stop. The state machine is path-dependent
        # so we walk it once. Implementation detail: same pattern as
        # BBReversion's max-hold loop — O(n), small constants.
        state = np.zeros(n, dtype=np.int8)
        cur = 0
        held = 0
        z_arr = z.to_numpy()
        le_arr = long_entry_event.to_numpy()
        lx_arr = long_exit_indicator.to_numpy()
        se_arr = short_entry_event.to_numpy()
        sx_arr = short_exit_indicator.to_numpy()
        for t in range(n):
            # Time-stop first — applies to existing position before
            # we evaluate today's events.
            if cur != 0 and self.max_hold > 0 and held >= self.max_hold:
                cur = 0
                held = 0
            if cur == 0:
                # Look for an entry. Long has priority if (by some bizarre
                # numerical edge) both fire simultaneously — impossible
                # because z can't be both < -entry_z and > +entry_z, but
                # be defensive.
                if le_arr[t]:
                    cur = 1
                    held = 1
                elif se_arr[t]:
                    cur = -1
                    held = 1
                else:
                    held = 0
            elif cur == 1:
                # Held long. Z must be undefined or rising past the exit
                # threshold to flatten.
                if lx_arr[t] or np.isnan(z_arr[t]):
                    cur = 0
                    held = 0
                else:
                    held += 1
            elif cur == -1:
                if sx_arr[t] or np.isnan(z_arr[t]):
                    cur = 0
                    held = 0
                else:
                    held += 1
            state[t] = cur

        # ---- Translate state to entry / exit booleans for the
        # `Strategy` ABC contract. A bar has an entry if state flips
        # from 0 to +/-1; an exit if it flips from +/-1 to 0.
        prev_state = np.r_[0, state[:-1]]
        long_entries = (state == 1) & (prev_state != 1)
        long_exits = (prev_state == 1) & (state != 1)
        short_entries = (state == -1) & (prev_state != -1)
        short_exits = (prev_state == -1) & (state != -1)

        return Signal(
            long_entries=pd.Series(long_entries, name="long_entry").reset_index(drop=True),
            long_exits=pd.Series(long_exits, name="long_exit").reset_index(drop=True),
            short_entries=pd.Series(short_entries, name="short_entry").reset_index(drop=True),
            short_exits=pd.Series(short_exits, name="short_exit").reset_index(drop=True),
        )
