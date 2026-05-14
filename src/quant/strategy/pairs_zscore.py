"""Z-score mean-reversion strategy on a precomputed spread series.

Economic thesis
---------------
Two financial instruments that share a common economic factor — e.g. two
currencies of commodity-exporting countries, two stocks in the same
industry, or a stock and its ETF — tend to drift together. If we form a
**linear combination** ``S_t = log P_t^A - β · log P_t^B`` whose residual
is stationary (Engle-Granger cointegrated), short-horizon deviations
``S_t`` from its long-run mean are temporary mispricings that statistical
arbitrageurs harvest by going **long the spread** (long A, short B) when
``S_t`` is unusually low and **short the spread** (short A, long B) when
unusually high. The trade closes when ``S_t`` reverts to its mean.

References:

  - Engle & Granger (1987), *Co-integration and error correction*.
  - Gatev, Goetzmann & Rouwenhorst (2006), *Pairs Trading: Performance of
    a Relative-Value Arbitrage Rule*. Reports 11 % annualized excess
    return on stock pairs 1962-2002 — the seminal empirical study.
  - Avellaneda & Lee (2010), *Statistical Arbitrage in the U.S. Equities
    Market*. The z-score / OU half-life framing this strategy uses.

Why "z-score" instead of fitting an Ornstein-Uhlenbeck process explicitly:
on daily data, the rolling mean / std of a cointegrated residual is a
consistent (if slightly biased) estimator of the OU mean / equilibrium
deviation, and the z-score is exactly the OU mean-reversion signal up to
a constant. Half-life estimation is needed for *position sizing* and
*pair selection*; the strategy itself only needs the z-score.

Signal construction
-------------------
Inputs: ``bars["close"]`` is interpreted as the spread series
``S_t`` — log-prices of the cointegrated pair already differenced by the
caller (see ``research/pairs_zscore_backtest.py`` for the construction).

Rolling stats (causal — close[t] is *not* in the window it is being
compared against, courtesy of a one-bar shift on the moments):

    mu_t      = mean(S_{t-w} .. S_{t-1})
    sigma_t   = std (S_{t-w} .. S_{t-1})
    z_t       = (S_t - mu_t) / sigma_t

Entry / exit events (booleans aligned with bars):

  - long_entry_t  : z_t <= -entry_z   (spread too low → expect ↑ reversion)
  - long_exit_t   : z_t >=  exit_z    (back near mean, or crossed)
                    OR held_for_max_hold_bars
                    OR z_t <= -stop_z (hard stop on widening divergence)
  - short_entry_t : z_t >=  entry_z   (spread too high → expect ↓ reversion)
  - short_exit_t  : z_t <= -exit_z
                    OR held_for_max_hold_bars
                    OR z_t >=  stop_z

The asymmetric exit ``z >= exit_z`` for a long (rather than the more
naive ``z >= 0``) lets the position cross the mean before forcibly
closing — this is the convention from Gatev-Goetzmann-Rouwenhorst and
captures the small momentum-overshoot that typically follows
mean-reverting moves. Setting ``exit_z = 0`` recovers strict reversion.

State machine
-------------
The Strategy ABC supports four boolean series (long_entries, long_exits,
short_entries, short_exits). The same bar can fire (long_exit AND
short_entry) when the spread crashes from one extreme to the other — we
emit both events; the engine handles flat-to-short transitions. Conflict
on a single bar (long_entry AND long_exit) is resolved entry-first by
the engine.

The ``max_hold`` time-stop and ``stop_z`` price-stop are applied via a
single O(n) walk per side (long / short), each tracking its own holding
clock. Walking is required because the holding clock at t+1 depends on
the exit at t — path-dependent and not vectorizable without rewriting
the whole flow.

What is intentionally *not* here
--------------------------------
- **Cointegration test**: the strategy assumes the caller has already
  verified that ``bars["close"]`` is a stationary residual. Pair
  selection (Engle-Granger ADF, half-life filtering) lives in the
  research harness — it's a separate concern with its own complexity
  budget.
- **Beta hedge ratio**: the spread series is assumed pre-hedged. The
  strategy emits +1 / -1 / 0 signals on the spread; the *execution* of
  the matched long/short legs at a given β is the harness's job, not
  the Strategy's.
- **Position sizing by half-life**: equal-weight per signal here.
  Variable sizing (inverse-vol, OU-half-life-scaled) is a wrap.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt
import pandas as pd

from quant.strategy.base import Signal, Strategy

_BoolArray = npt.NDArray[np.bool_]


class PairsZScore(Strategy):
    """Z-score mean-reversion on a precomputed (cointegrated) spread series.

    The ``bars["close"]`` column is interpreted as the spread ``S_t``,
    NOT a raw asset price. Construct it upstream as e.g.
    ``log(P_A) - β · log(P_B)`` where β is the cointegration coefficient.
    """

    def __init__(
        self,
        lookback: int = 60,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        max_hold: int = 20,
    ) -> None:
        """
        Args:
            lookback: rolling window for the mean / stdev of the spread.
                Should be ~3-4x the half-life of the OU process governing
                the pair. For daily FX pairs the typical half-life is
                10-30 days → lookback 60-90.
            entry_z: |z| threshold to open a position. Avellaneda-Lee use
                2.0 as the default; lower fires more trades but each is
                lower-edge.
            exit_z: |z| threshold to close. The position is closed when z
                crosses ``±exit_z`` *toward* the mean. Setting this > 0
                allows a slight overshoot through the mean before
                exiting (Gatev-Goetzmann-Rouwenhorst style); ``exit_z=0``
                recovers strict-zero-crossing exits.
            stop_z: hard stop. If the spread widens further to |z| ≥
                stop_z while in a position, exit on cointegration-break
                suspicion. Default 4.0 ≈ "the pair stopped behaving"
                ≈ 1-in-15000 daily move under N(0, 1).
            max_hold: time-stop in bars. 0 disables. Default 20 (≈ one
                trading month for daily data) caps the bleed from a pair
                that has decoupled.
        """
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(
                f"exit_z ({exit_z}) must be < entry_z ({entry_z}); "
                "otherwise we exit immediately on entry"
            )
        if stop_z <= entry_z:
            raise ValueError(f"stop_z ({stop_z}) must be > entry_z ({entry_z})")
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        self.lookback = int(lookback)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.max_hold = int(max_hold)
        self.name = f"pairs_z{lookback}_e{entry_z:g}_x{exit_z:g}_s{stop_z:g}_h{max_hold}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        spread = bars["close"].astype(float).reset_index(drop=True)
        n = len(spread)

        # ---- Causal rolling moments. shift(1) so today's spread isn't
        # ---- inside the window it's being compared against.
        ma = spread.rolling(self.lookback).mean().shift(1)
        sd = spread.rolling(self.lookback).std(ddof=0).shift(1)
        sd_nz = sd.where(sd > 0, other=np.nan)
        z = (spread - ma) / sd_nz

        # ---- Event booleans (no state yet) ----
        long_entry_event = (z <= -self.entry_z).fillna(False)
        # A long exits when z has risen back through -exit_z (toward 0)
        # OR when z keeps falling past -stop_z (divergence stop).
        long_exit_event = (z >= -self.exit_z).fillna(False) | (z <= -self.stop_z).fillna(False)
        short_entry_event = (z >= self.entry_z).fillna(False)
        short_exit_event = (z <= self.exit_z).fillna(False) | (z >= self.stop_z).fillna(False)

        long_entries, long_exits = self._build_side(
            long_entry_event.to_numpy(),
            long_exit_event.to_numpy(),
            n=n,
            max_hold=self.max_hold,
        )
        short_entries, short_exits = self._build_side(
            short_entry_event.to_numpy(),
            short_exit_event.to_numpy(),
            n=n,
            max_hold=self.max_hold,
        )

        return Signal(
            long_entries=pd.Series(long_entries, dtype=bool),
            long_exits=pd.Series(long_exits, dtype=bool),
            short_entries=pd.Series(short_entries, dtype=bool),
            short_exits=pd.Series(short_exits, dtype=bool),
        )

    @staticmethod
    def _build_side(
        entry_event: _BoolArray,
        exit_event: _BoolArray,
        n: int,
        max_hold: int,
    ) -> tuple[_BoolArray, _BoolArray]:
        """Convert one side's entry/exit events into entry/exit booleans
        respecting a single open position and a max-hold time-stop.

        Returns (entries, exits) numpy bool arrays of length n. ``entries[t]``
        means the strategy decided to open a position at bar t (executed at
        t+1 by the engine's shift). ``exits[t]`` means it decided to close.
        Both can be True at different bars; not simultaneously at the same
        bar (entry precedence resolves that internally).
        """
        entries = np.zeros(n, dtype=bool)
        exits = np.zeros(n, dtype=bool)
        in_pos = False
        held = 0
        for t in range(n):
            if in_pos:
                held += 1
                fire_exit = exit_event[t] or (max_hold > 0 and held >= max_hold)
                if fire_exit:
                    exits[t] = True
                    in_pos = False
                    held = 0
                    # Don't allow re-entry on the same bar; wait one bar.
                    continue
            else:
                if entry_event[t]:
                    entries[t] = True
                    in_pos = True
                    held = 0
        return entries, exits
