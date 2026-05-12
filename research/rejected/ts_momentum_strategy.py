"""Time-Series Momentum (TSMOM) — sign-of-own-past-return long/short.

REJECTED — see ``research/rejected/ts_momentum.md`` for the full empirical
analysis. This file is kept under ``research/rejected/`` as a reproducible
reference implementation; it is intentionally **not** in ``src/quant/strategy``
because the strategy did not meet the project's acceptance criteria on
post-2010 FX (USD-quote pairs) and the project convention is to ship only
accepted strategies into ``src/``.


Economic thesis
---------------
The single most-replicated cross-asset anomaly in the academic finance
literature is *time-series* momentum: assets that went up over the past
N months tend to keep going up over the next month, and assets that
went down tend to keep going down. The canonical reference is

  - Moskowitz, Ooi, Pedersen (2012), "Time Series Momentum",
    J. Financial Economics 104, 228-250.

The MOP paper documents a 12-month lookback / 1-month holding TSMOM
edge that is significant across **58 liquid instruments spanning four
asset classes (equity indices, FX, commodities, bond futures) and 25
years** — and crucially, in *each* class individually. Subsequent
out-of-sample tests pushed the window back to 1880 (Hurst-Ooi-Pedersen
2017) and the effect survives.

Why TSMOM is a *complement* to existing strategies in this repository
---------------------------------------------------------------------
The repo already ships several procyclical / trend-following objects,
but each has a different mechanic:

  - ``trend_following.py``    Donchian *breakout*, single asset, long-only.
                              Triggers on hitting a new N-day high.
  - ``cs_momentum.py``        *Cross-sectional* rank: longs winners
                              vs losers within a basket. Edge comes
                              from dispersion, not direction.
  - ``dual_momentum*.py``     Rank-based *winner-take-all* with a
                              safe-asset gate; long-only.
  - ``topk_momentum_rp.py``   Top-K by past return, risk-parity weights;
                              long-only.

TSMOM is mechanically different:

  1. **Sign-based, not rank-based.** Each asset's signal depends only
     on *its own* past return sign — no cross-sectional comparison.
     This means TSMOM works on a single instrument and on heterogeneous
     baskets (the FX universe has no shared "winner" the way an equity
     universe does — every currency pair is its own ecosystem).
  2. **Long AND short.** None of the existing strategies short. TSMOM
     uses symmetric long-when-up / short-when-down positions. This is
     critical for FX, where each pair is roughly symmetric over the long
     run (no equity-style drift) and a long-only mandate would mean
     sitting out half the trading opportunities.
  3. **Trade-on-flip, not trade-on-breakout.** Position state changes
     only when the sign of the lookback return flips. This gives the
     strategy ~1-4 turnovers per asset per year on a 12-month lookback,
     versus Donchian breakouts which can fire repeatedly inside the
     same regime.

The empirical implication is that TSMOM's per-bar return series is
positively but weakly correlated with breakout-trend systems on the
same asset (they both like trending regimes), and *uncorrelated* with
cross-sectional momentum (which trades dispersion, not direction).

Signal construction
-------------------
For a price series ``close[t]``:

  ``lookback_return[t]  =  close[t] / close[t - lookback]  -  1``
  ``raw_state[t]        =  +1  if lookback_return[t] > 0``
  ``                  =   -1  if lookback_return[t] < 0``
  ``                  =    0  otherwise``

  ``state[t]  =  raw_state[t-1]``                     # causal shift

The ``shift(1)`` is the same discipline the rest of the repo uses
(see ``bb_reversion.py``, ``trend_following.py``): the decision made
on close-of-day-t is filled at close-of-day-(t+1).

Optional smoothing (``smooth_window``, default 0 = off) takes a rolling
mean of the lookback return before taking its sign. This eliminates
the chattering whipsaw when the lookback return wobbles around zero
for several days in a row. Set to ``5`` for a 5-day EMA-like effect.

Optional volatility filter (``vol_floor_pct``, default 0 = off) zeros
the signal when realized vol falls below the ``vol_floor_pct`` quantile
of the asset's historical realized vol. The economic story: TSMOM
relies on directional drift; in extremely-quiet regimes (think pegged
FX, summer carry) directional drift is absent and we are just paying
fees. This is a textbook "trade only when the regime supports it"
filter; the default-off version is the pure MOP signal.

Position sizing is **outside** the Strategy contract
----------------------------------------------------
The ``Strategy`` ABC emits booleans (entry / exit events), not weights.
Volatility-targeted position sizing — which is essential for MOP-style
TSMOM, where each asset is scaled to a constant ``target_vol`` so the
portfolio is roughly equal-risk-contribution across instruments — is a
*portfolio-level* concern handled by the backtest harness in
``research/rejected/ts_momentum_backtest.py`` (see ``signed_state_returns``).

This separation lets the strategy be unit-tested in isolation and
re-used in any single-asset engine (``VBTEngine``, ``BTEngine``) for
sanity checks, while the multi-asset portfolio backtest is reproducible
from a single script.

What is intentionally *not* here
--------------------------------
- **Cross-sectional ranking.** That is ``cs_momentum``; the whole point
  of TSMOM is to be sign-based per asset.
- **Multi-lookback ensemble.** That is the ``dual_momentum_v2`` upgrade.
  We keep the single-lookback MOP form because (a) the literature
  uses 12 months as a fixed prior, not a hyperparameter, and (b) the
  ensemble adds three knobs to the surface.
- **Stop losses / max-hold.** TSMOM is "always-on, flip-on-sign"
  by construction. Adding a max-hold contradicts the held-until-flip
  thesis.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

# Strategy ABC lives in src/quant — make it importable from inside research/
_ROOT = Path(__file__).resolve().parents[2]
if str(_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(_ROOT / "src"))

from quant.strategy.base import Signal, Strategy  # noqa: E402


class TSMomentum(Strategy):
    """Sign-of-past-return time-series momentum (Moskowitz-Ooi-Pedersen 2012).

    The strategy is naturally long/short. Entry events fire on the bar
    where the signed state changes from non-positive to +1 (long_entry)
    or from non-negative to -1 (short_entry). Exit events fire when the
    state changes *away* from a side. A continuous always-in-market
    variant follows the canonical MOP construction (no flat state
    between flips); a ``zero_band`` parameter introduces a small
    deadband around zero so we sit flat when the lookback return is
    inside ``[-zero_band, +zero_band]``.
    """

    def __init__(
        self,
        lookback: int = 252,
        smooth_window: int = 0,
        zero_band: float = 0.0,
        vol_window: int = 60,
        vol_floor_pct: float = 0.0,
    ) -> None:
        """
        Args:
            lookback: trailing window (bars) for the momentum return.
                MOP uses 252 trading days (~12 months) as the
                literature-fixed prior. Shorter windows (63 / 126)
                give faster but noisier signals.
            smooth_window: rolling mean applied to the lookback return
                before taking sign. ``0`` disables. Useful when the
                lookback return is hovering near zero and a one-day
                wobble would flip the state spuriously.
            zero_band: deadband around zero, expressed as a fraction
                of price (e.g. 0.01 = 1 % return band). When the
                lookback return's magnitude is inside this band the
                state is zero (flat). ``0`` disables the deadband
                and yields a strict long-or-short state.
            vol_window: trailing window for realized-vol computation.
                Used only by the optional vol-floor filter.
            vol_floor_pct: quantile (0..1) of realized vol below which
                the signal is suppressed. ``0`` disables.
        """
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if smooth_window < 0:
            raise ValueError(f"smooth_window must be >= 0, got {smooth_window}")
        if zero_band < 0:
            raise ValueError(f"zero_band must be >= 0, got {zero_band}")
        if vol_window < 2:
            raise ValueError(f"vol_window must be >= 2, got {vol_window}")
        if not 0.0 <= vol_floor_pct < 1.0:
            raise ValueError(f"vol_floor_pct must be in [0, 1), got {vol_floor_pct}")

        self.lookback = int(lookback)
        self.smooth_window = int(smooth_window)
        self.zero_band = float(zero_band)
        self.vol_window = int(vol_window)
        self.vol_floor_pct = float(vol_floor_pct)

        parts = [f"tsmom_L{self.lookback}"]
        if self.smooth_window > 0:
            parts.append(f"s{self.smooth_window}")
        if self.zero_band > 0:
            parts.append(f"z{self.zero_band:g}")
        if self.vol_floor_pct > 0:
            parts.append(f"vf{self.vol_floor_pct:g}")
        self.name = "_".join(parts)

    def state(self, bars: pd.DataFrame) -> pd.Series:
        """Compute the signed state series ``{-1, 0, +1}`` aligned to bars.

        Public to support the portfolio-level vol scaler in the research
        harness — that needs the signed state, not the entry/exit events.
        The state at bar t is *causal* (uses only bars[:t]).
        """
        close = bars["close"].astype(float).reset_index(drop=True)

        # ---- Trailing return ----
        ret = close.pct_change(self.lookback)
        if self.smooth_window > 0:
            ret = ret.rolling(self.smooth_window).mean()
        # Shift one bar: the value computed at bar t is acted on at t+1.
        ret = ret.shift(1)

        # ---- Sign with optional deadband ----
        if self.zero_band > 0:
            state = pd.Series(0.0, index=close.index, dtype=float)
            state = state.mask(ret > self.zero_band, 1.0)
            state = state.mask(ret < -self.zero_band, -1.0)
        else:
            state = np.sign(ret).fillna(0.0).astype(float)

        # ---- Optional vol-floor filter ----
        if self.vol_floor_pct > 0:
            logret = np.log(close / close.shift(1))
            rv = logret.rolling(self.vol_window).std().shift(1)
            # Expanding quantile so the threshold itself is causal.
            threshold = rv.expanding(min_periods=self.vol_window).quantile(self.vol_floor_pct)
            state = state.where(rv >= threshold, 0.0)

        return state.fillna(0.0)

    def signals(self, bars: pd.DataFrame) -> Signal:
        state = self.state(bars)
        prev = state.shift(1, fill_value=0.0)

        long_now = state >= 0.5
        long_prev = prev >= 0.5
        short_now = state <= -0.5
        short_prev = prev <= -0.5

        long_entries = long_now & (~long_prev)
        long_exits = (~long_now) & long_prev
        short_entries = short_now & (~short_prev)
        short_exits = (~short_now) & short_prev

        return Signal(
            long_entries=long_entries.astype(bool).reset_index(drop=True),
            long_exits=long_exits.astype(bool).reset_index(drop=True),
            short_entries=short_entries.astype(bool).reset_index(drop=True),
            short_exits=short_exits.astype(bool).reset_index(drop=True),
        )
