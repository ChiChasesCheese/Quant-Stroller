"""Time-series momentum (TSMOM) — Moskowitz, Ooi & Pedersen (2012).

Economic thesis
---------------
For any single asset, the **sign** of its own trailing 12-month excess return
predicts the next month's excess return. This is "time series" momentum
(direction-of-self) as opposed to "cross sectional" momentum (rank vs peers).
The canonical reference is Moskowitz, Ooi, Pedersen, "Time Series Momentum"
(JFE 2012): pooled across 58 liquid futures markets the equal-risk-weighted
TSMOM portfolio earned a Sharpe ~1.5 over 1985-2009, with the alpha surviving
Fama-French / Carhart and a long list of robustness checks.

The behavioural story is initial under-reaction followed by delayed over-
reaction (Hong-Stein 1999; Daniel-Hirshleifer-Subrahmanyam 1998): news
diffuses slowly into prices, so trends persist at the 1-12 month horizon and
fade beyond. The risk-based story is time-varying expected returns / risk
premia (Cochrane 2011). Both stories are consistent with the empirical
sign-of-own-return effect.

Why this is a complement, not a substitute, to what's in the repo
-----------------------------------------------------------------
All 12 existing strategies are long-only, and most are either cross-sectional
or rotation-based:

  - ``cs_momentum``        cross-sectional rank, top-K, equal weight
  - ``dual_momentum``       12M lookback, *one* winner, rotation
  - ``dual_momentum_v2``    multi-lookback rank ensemble, rotation
  - ``trend_following``     Donchian price-extreme breakout, long-or-flat
  - ``bb_reversion``        regime-conditioned mean reversion
  - ``risk_parity`` /``universal_rp``/``topk_momentum_rp`` — inverse-vol weighted

TSMOM is structurally orthogonal:

1. **Signal is the sign of an asset's own return**, not its rank vs peers.
   Two simultaneously up-trending assets are *both* held long — there is no
   winner-take-all. A down-trending asset is *shorted*, not skipped.
2. **Sizing is inverse to the asset's own ex-ante vol**, so each asset
   contributes a similar dollar-volatility budget to the portfolio. This is
   risk-parity-style, but applied *to a directional signal*, not to a static
   long position.
3. **Net portfolio direction floats** with the share of assets trending up.
   In a broad bull (everything trending up) it is ~long the basket; in a
   broad bear (everything trending down) it is ~short the basket; in a
   choppy mixed regime it is roughly market-neutral. This is the property
   that makes TSMOM the canonical "crisis alpha" — long-only momentum cannot
   profit from a market-wide collapse, TSMOM can.

The orthogonality is mechanical: a long-only momentum strategy and a
long-short TSMOM share the *winners* but differ on the *losers* (the
former holds cash, the latter goes short). In bull markets they correlate;
in bear / choppy markets they decorrelate sharply. Equity-curve correlation
in regime-aware backtests is the key acceptance criterion below.

Signal construction
-------------------
For each asset i and bar t, all quantities are strictly causal (use only
data observable at the *close* of t-1):

  - 21-bar return:   R21_{i,t-1} = close_{i,t-1} / close_{i,t-22} - 1
  - 63-bar return:   R63_{i,t-1}
  - 126-bar return:  R126_{i,t-1}
  - 252-bar return:  R252_{i,t-1}

The multi-lookback signal is the mean of *signs*:

  s_{i,t} = mean( sign(R21), sign(R63), sign(R126), sign(R252) ) ∈ {-1, -0.5, 0, 0.5, 1}

We take the **sign of this mean** as the direction (+1, 0, or -1). Averaging
signs (not returns) is the AQR-recommended fix for windows of wildly
different magnitudes — a single huge 252-day rally won't dominate the 21-day
signal that says "this is now reversing".

A neutral state (s=0) requires *exactly* one sign in each direction, which
only happens with an even-numbered lookback set (4 here); we treat 0 as
flat. Optionally, ``min_abs_signal`` lets the caller require |s| ≥ τ
before taking a side (the AQR ensemble version uses τ=0; a value of 0.5
requires 3-of-4 lookbacks to agree, which materially reduces turnover at
some cost to capture).

Position sizing
---------------
The discrete Strategy ABC emits {-1, 0, +1} state, not continuous sizes. We
therefore emit the *direction* here (entries/exits) and document that the
canonical TSMOM pairs this signal with an **inverse-vol sizing** layer:

  w_{i,t} = sign(s_{i,t}) * (target_vol / sigma_{i,t-1})

where sigma is e.g. a 60-day ex-ante annualized stdev of log returns. The
sizing layer is portfolio-level (it depends on the target portfolio vol and
the number of assets) and so lives in the research backtester rather than
the per-asset Strategy. The Strategy on its own is the cleanest, most
testable expression of the *signal*.

State machine
-------------
The Signal ABC accepts independent long_entries / long_exits and
short_entries / short_exits. We translate the {-1, 0, +1} state path:

   prev=0,  new=+1  → long_entry
   prev=0,  new=-1  → short_entry
   prev=+1, new=0   → long_exit
   prev=+1, new=-1  → long_exit  AND  short_entry  (flip)
   prev=-1, new=0   → short_exit
   prev=-1, new=+1  → short_exit AND  long_entry   (flip)

When entries and exits coincide on the same bar (regime flip), the engine
processes exits first so we don't end up double-positioned.

What is intentionally NOT here
------------------------------
- **The vol-target sizing**: per the Strategy/Signal ABC, sizes are not
  part of the signal interface. Apply at portfolio composition time.
- **Stop-losses**: TSMOM exits are already vol-aware (a regime flip flips
  the sign). Adding an ATR stop on top of the signal flip would double-
  count the same risk.
- **Single-lookback variants**: literature consistently shows multi-window
  ensembles dominate single windows out-of-sample. We do not expose
  ``lookbacks`` defaulting to a single value.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class TSMomentum(Strategy):
    """Per-asset long-short TSMOM (Moskowitz-Ooi-Pedersen 2012).

    Args:
        lookbacks: trailing windows (in bars) over which to take return
            signs. Default ``(21, 63, 126, 252)`` covers 1M / 3M / 6M / 12M
            on a US equity calendar. For a 365-day crypto market, scale
            proportionally (``(30, 90, 180, 365)``).
        min_abs_signal: minimum |sign average| to take a position. ``0.0``
            (default) acts on any non-zero signal; ``0.5`` requires at least
            3 of 4 lookbacks to agree on direction (much lower turnover);
            ``1.0`` requires unanimity.
        rebalance_days: hold the direction decision for this many bars
            between resignings. ``1`` (the literal default) recomputes the
            signal every bar — high-turnover regime; ``21`` mirrors MOP's
            monthly cadence and is the AQR reference setting. The value
            must divide cleanly into trading-day expectations; otherwise
            choose the closest multiple of 5.
        allow_short: if False, the strategy degrades to long-or-flat (negative
            signal → flat instead of short). Exposed so practitioners with a
            spot-only mandate can still benefit from the regime detection.
    """

    def __init__(
        self,
        lookbacks: Sequence[int] = (21, 63, 126, 252),
        min_abs_signal: float = 0.0,
        rebalance_days: int = 1,
        allow_short: bool = True,
    ) -> None:
        if len(lookbacks) == 0:
            raise ValueError("lookbacks must be non-empty")
        if min(lookbacks) < 2:
            raise ValueError(f"lookbacks must all be >= 2, got {lookbacks}")
        if not 0.0 <= min_abs_signal <= 1.0:
            raise ValueError(f"min_abs_signal must be in [0, 1], got {min_abs_signal}")
        if rebalance_days < 1:
            raise ValueError(f"rebalance_days must be >= 1, got {rebalance_days}")
        self.lookbacks = tuple(int(L) for L in lookbacks)
        self.min_abs_signal = float(min_abs_signal)
        self.rebalance_days = int(rebalance_days)
        self.allow_short = bool(allow_short)
        short_tag = "ls" if allow_short else "lo"
        lb_tag = "_".join(str(L) for L in self.lookbacks)
        self.name = f"tsmom_{lb_tag}_t{min_abs_signal:g}_r{rebalance_days}_{short_tag}"

    # ------------------------------------------------------------------
    def _signed_signal(self, close: pd.Series) -> pd.Series:
        """Mean of sign(pct_change(L)) across lookbacks, shifted for causality.

        Output range is ``[-1, +1]`` with values on a 1/len(lookbacks) grid.
        Bars with insufficient history (any lookback NaN) get NaN here, which
        downstream is treated as "no position" (flat).
        """
        signs = []
        for lb in self.lookbacks:
            r = close.pct_change(lb)
            # sign returns 0 for NaN under numpy, but we want NaN to propagate
            # so the downstream "all lookbacks valid" check is honest.
            sign = np.sign(r)
            signs.append(sign)
        avg = pd.concat(signs, axis=1).mean(axis=1, skipna=False)
        # Causality: signal at bar t is built only from data through t-1.
        return avg.shift(1)

    def _state(self, close: pd.Series) -> pd.Series:
        """Translate the signed signal into a discrete {-1, 0, +1} state.

        If ``rebalance_days > 1``, the per-bar raw state is sampled every
        ``rebalance_days`` bars (at positions 0, R, 2R, …) and held flat
        between sampling points. The forward-fill is causal — between
        sampling at bar k and the next at k+R, the position carries the
        decision made at k, which already shifts by 1 inside the signal.
        """
        sig = self._signed_signal(close)
        abs_sig = sig.abs()
        # We pass the gate when |signal| >= threshold AND signal is not NaN.
        passes = (abs_sig >= self.min_abs_signal) & sig.notna()
        # Edge case: with min_abs_signal=0, any non-zero signal passes; a
        # signal of exactly 0 (rare with len(lookbacks) even) is flat.
        if self.min_abs_signal == 0.0:
            passes = passes & (sig != 0)

        raw = pd.Series(0.0, index=close.index, dtype=float)
        raw = raw.mask(passes & (sig > 0), 1.0)
        if self.allow_short:
            raw = raw.mask(passes & (sig < 0), -1.0)

        if self.rebalance_days <= 1:
            return raw
        n = len(raw)
        mask = np.arange(n) % self.rebalance_days == 0
        sampled = raw.where(pd.Series(mask, index=raw.index), other=np.nan)
        return sampled.ffill().fillna(0.0)

    # ------------------------------------------------------------------
    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"].astype(float).reset_index(drop=True)
        state = self._state(close)
        prev = state.shift(1, fill_value=0.0)

        long_entries = (state > 0.5) & (prev <= 0.5)
        long_exits = (prev > 0.5) & (state <= 0.5)
        short_entries = (state < -0.5) & (prev >= -0.5)
        short_exits = (prev < -0.5) & (state >= -0.5)

        return Signal(
            long_entries=long_entries.astype(bool).reset_index(drop=True),
            long_exits=long_exits.astype(bool).reset_index(drop=True),
            short_entries=short_entries.astype(bool).reset_index(drop=True),
            short_exits=short_exits.astype(bool).reset_index(drop=True),
        )
