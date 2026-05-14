"""Engle-Granger pairs-trading strategy with OU-style z-score reversion.

Economic thesis
---------------
Two assets whose log-prices share a common stochastic trend (cointegrated)
generate a *stationary* linear combination — the cointegration residual.
That residual oscillates around its long-run mean, so a trader who buys
the residual when it dips below the mean and sells when it overshoots
captures convergence with no net directional exposure to the common
trend. Beta-hedging makes the strategy approximately market-neutral.

The trade survives a long literature:
  - Engle & Granger (1987) — the original cointegration framework.
  - Vidyamurthy (2004) — practical pairs implementation for equities.
  - Gatev, Goetzmann & Rouwenhorst (2006) — RFS, 40-year US equity OOS
    documentation of mid-single-digit Sharpe before costs.
  - Burnside, Eichenbaum, Kleshchelski & Rebelo (2011) — extensions to
    FX, where cross-currency mean reversion (e.g. EUR/GBP) is documented
    independently of the rate-differential carry story.

Where it complements existing strategies in this repo
-----------------------------------------------------
Every strategy currently shipped (sma_crossover, trend_following,
cs_momentum, dual_momentum, dual_momentum_v2, risk_parity, universal_rp,
topk_momentum_rp, momentum_tilted_rp, regime, grid, bb_reversion) trades
**outright price direction**. The first eight are procyclical (trend);
bb_reversion is counter-trend on a *single* asset; grid is a range
scalper on a *single* asset. None of them is market-neutral, and none
captures the spread between two co-moving assets.

Pairs trading is structurally orthogonal: when the broad market trends,
the spread typically does not. Realized equity-curve correlation
against the existing directional book is therefore mechanically low —
the diversification value is the whole point.

Signal construction
-------------------
For a bars frame with two close columns ``close`` (leg A) and a hedge
leg column (default ``close_b``):

  - Compute :math:`\\beta_t` via causal rolling-OLS over ``beta_window``
    past bars (Engle-Granger 1st-stage residual estimate).
  - Form log spread :math:`s_t = \\ln P^A_t - \\beta_t \\ln P^B_t`.
  - Rolling z-score using mean/std over ``zscore_window`` past bars
    (both windows shifted by 1).

Event predicates (Strategy ABC's 4-channel ``Signal``):

  - Long-spread entry  : state==flat AND z < -entry_z
  - Short-spread entry : state==flat AND z >  entry_z
  - Long-spread exit   : state==long AND
       (z >= -exit_z OR z <= -stop_z OR held >= max_hold)
  - Short-spread exit  : state==short AND
       (z <=  exit_z OR z >=  stop_z OR held >= max_hold)

The ``long_*`` channels of ``Signal`` carry the long-spread side and the
``short_*`` channels carry the short-spread side. A pairs-aware backtest
(see ``research/pairs_trading_backtest.py``) reads all four channels.
The default single-asset VBT/BT engines, which only consume the long
channels, give a *partial* (long-spread-only) result — still well-
defined, but not the full strategy.

Risk knobs
----------
- ``entry_z`` ≥ 2.0 — standard practical threshold; rarely tuned because
  the cost of trading flips dominates below ~1.5.
- ``exit_z`` ∈ [0.0, 1.0] — exit near the mean; 0.5 balances time-in-
  trade vs round-trip distance.
- ``stop_z`` ≥ entry_z + 1 — outer breach indicates a regime break in the
  cointegrating relationship (e.g. SNB euro-cap removal 2015,
  Brexit-vote week 2016) where convergence may not happen. We bail.
- ``max_hold`` (bars) — guards against indefinite holding when the spread
  drifts sideways without reverting. Setting 0 disables.

What is intentionally *not* here
--------------------------------
- Kalman-filter beta update. A rolling OLS captures slow drift well; the
  Kalman variant adds parameters with little proven OOS gain for daily
  bars. Defer.
- Asymmetric thresholds for the long-spread and short-spread sides. They
  can differ on heavily-skewed pairs (e.g. oil-currency), but
  documenting the symmetric case first is cleaner.
- Beta-stability cointegration test (ADF / Johansen) at every refit. The
  rolling-OLS / z-score discipline already absorbs slow drift; a hard
  cointegration filter is a portfolio-construction concern, not a
  strategy-internal one. Add at the pair-selection layer.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.spread_zscore import SpreadZScore
from quant.strategy.base import Signal, Strategy


class PairsTrading(Strategy):
    """Engle-Granger pairs-trading state machine on a two-leg bars frame."""

    def __init__(
        self,
        beta_window: int = 60,
        zscore_window: int = 30,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        max_hold: int = 30,
        leg_b_col: str = "close_b",
    ) -> None:
        """
        Args:
            beta_window: rolling-OLS lookback for the hedge ratio (bars).
            zscore_window: rolling mean/std window for the z-score (bars).
            entry_z: |z| threshold to open a position. Must be > exit_z so
                that opening and closing form an envelope, not a flicker.
            exit_z: |z| threshold to close back toward the mean. Setting
                to 0 means "exit at the mean exactly" — rarely fills in
                practice because z is continuous; 0.3-0.7 is typical.
            stop_z: outer |z| breach where we bail rather than wait for
                convergence. Must be ≥ entry_z. Setting infinitely large
                disables it.
            max_hold: maximum bars to hold a position. 0 disables. Daily
                literature uses 20-60.
            leg_b_col: name of the leg-B close column in the bars frame.
        """
        if beta_window < 2:
            raise ValueError(f"beta_window must be >= 2, got {beta_window}")
        if zscore_window < 2:
            raise ValueError(f"zscore_window must be >= 2, got {zscore_window}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if entry_z <= exit_z:
            raise ValueError(
                f"entry_z ({entry_z}) must be > exit_z ({exit_z}); "
                f"otherwise the entry and exit bands overlap and the state "
                f"machine flickers between long-spread and flat"
            )
        if stop_z < entry_z:
            raise ValueError(
                f"stop_z ({stop_z}) must be >= entry_z ({entry_z}); "
                f"a stop tighter than entry trivially closes us out"
            )
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        self.beta_window = int(beta_window)
        self.zscore_window = int(zscore_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.max_hold = int(max_hold)
        self.leg_b_col = str(leg_b_col)
        self.name = (
            f"pairs_{beta_window}_{zscore_window}_e{entry_z:g}_x{exit_z:g}_s{stop_z:g}_h{max_hold}"
        )

    def _z(self, bars: pd.DataFrame) -> pd.Series:
        factor = SpreadZScore(
            beta_window=self.beta_window,
            zscore_window=self.zscore_window,
            leg_b_col=self.leg_b_col,
        )
        return factor(bars)

    def signals(self, bars: pd.DataFrame) -> Signal:
        if self.leg_b_col not in bars.columns:
            raise ValueError(
                f"PairsTrading requires column {self.leg_b_col!r} in bars; "
                f"got columns {list(bars.columns)}"
            )
        z = self._z(bars).reset_index(drop=True).to_numpy(dtype=float)
        n = z.shape[0]

        # State machine: +1 = long spread, -1 = short spread, 0 = flat.
        # All transitions evaluated on z at bar t (which was computed
        # from rolling stats ending at t-1, so causal).
        state = np.zeros(n, dtype=np.int8)
        held = 0
        cur = 0
        for t in range(n):
            zt = z[t]
            if not np.isfinite(zt):
                # Stay flat in the warm-up region. Any open position we
                # somehow inherit cannot transition on a NaN — flush.
                cur = 0
                held = 0
                state[t] = 0
                continue

            if cur == 0:
                if zt < -self.entry_z:
                    cur = 1
                    held = 1
                elif zt > self.entry_z:
                    cur = -1
                    held = 1
                else:
                    held = 0
            elif cur == 1:  # long spread
                held += 1
                revert = zt >= -self.exit_z
                blowout = zt <= -self.stop_z
                timestop = self.max_hold > 0 and held > self.max_hold
                if revert or blowout or timestop:
                    cur = 0
                    held = 0
            else:  # cur == -1, short spread
                held += 1
                revert = zt <= self.exit_z
                blowout = zt >= self.stop_z
                timestop = self.max_hold > 0 and held > self.max_hold
                if revert or blowout or timestop:
                    cur = 0
                    held = 0
            state[t] = cur

        # Translate state into event booleans aligned with bars.
        prev = np.concatenate([[0], state[:-1]])
        long_entries = (state == 1) & (prev != 1)
        long_exits = (state != 1) & (prev == 1)
        short_entries = (state == -1) & (prev != -1)
        short_exits = (state != -1) & (prev == -1)

        idx = pd.RangeIndex(n)
        return Signal(
            long_entries=pd.Series(long_entries, index=idx, dtype=bool),
            long_exits=pd.Series(long_exits, index=idx, dtype=bool),
            short_entries=pd.Series(short_entries, index=idx, dtype=bool),
            short_exits=pd.Series(short_exits, index=idx, dtype=bool),
        )
