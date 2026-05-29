"""Time-Series Momentum (TSMOM) — per-asset long/short trend signal.

Economic thesis
---------------
For any asset, the *sign* of its trailing 12-month return tends to predict
the sign of its forward 1-month return. Unlike cross-sectional momentum —
which ranks assets against each other — time-series momentum is an
*absolute* statement: each asset is its own benchmark. The signal exists
across every asset class examined (equity indices, fixed income, FX,
commodities) and every developed market with daily data going back to the
1900s.

References
~~~~~~~~~~

  - Moskowitz, Ooi, Pedersen (2012), "Time Series Momentum",
    *Journal of Financial Economics* 104(2), 228-250.  Documents the
    effect across 58 instruments from 1965; defines the canonical
    12-month-look-back, vol-scaled, monthly-rebalanced specification.
  - Hurst, Ooi, Pedersen (2017), "A Century of Evidence on Trend-Following
    Investing".  Replicates the effect on 1880-2016 data across 67
    markets.  Important because it kills the survivorship-of-the-anomaly
    argument: TSMOM was profitable in the 1930s, 1970s, and 2000s — three
    of the worst periods for buy-and-hold equity.
  - Asness, Frazzini, Pedersen (2014), "Fact, Fiction, and Momentum
    Investing".  Cross-sectional and time-series momentum are *both*
    distinct anomalies; combining them improves Sharpe.

Why this is a complement, not a substitute, to repo's existing strategies
-------------------------------------------------------------------------
The repository already ships seven momentum/trend variants — all of them
long-only:

  - cs_momentum, topk_momentum_rp:  cross-sectional ranking, long-only.
  - dual_momentum, dual_momentum_v2:  pick best vs safe asset, long-only.
  - momentum_tilted_rp, universal_rp:  risk-parity + momentum tilt.
  - trend_following:  Donchian breakout, long-only.

TSMOM differs from every one of them on three dimensions:

  1. **Per-asset, time-series signal** (sign of own past return) — not a
     ranking against other assets. Decouples from cross-sectional flow.
  2. **Long AND short** — the only strategy in the repo to short the
     downside. This is the *headline* differentiator: in regimes where
     every long-only strategy is forced into cash, TSMOM gets paid for
     the trend.
  3. **Vol-target sizing** is the natural output (signal x inverse-vol),
     not bolted on. Sized into a single-asset Strategy via a binary
     long/short signal here; portfolio-level vol-scaling is done by the
     research harness.

Signal construction
-------------------

Indicators (all rolling, all causal, never peek at future bars):

  - trailing_return  R_t = close_t / close_{t-L} - 1
  - skip-the-last-month variant:  R_t = close_{t-S} / close_{t-L-S} - 1
    (set ``skip > 0`` to recover Jegadeesh-Titman 12-1 style)
  - vol estimate (optional dead-zone):
        sigma_t = std(daily_return, window=vol_lookback)_t
  - dead-zone:
        if |R_t| < vol_threshold * sigma_t * sqrt(L), set signal = 0
    With ``vol_threshold = 0`` (default) the dead-zone is disabled and
    the signal is pure ±1.

State (sparse, ffilled between rebalance points):

  - sig_t  =  +1   if R_t > +dead-zone
              -1   if R_t < -dead-zone
               0   otherwise (or before lookback fills)
  - On non-rebalance bars the signal is held at the most recent
    rebalance value (default rebalance every 21 bars = monthly).

Events (what the Strategy ABC returns):

  - long_entries_t   = sig_t > 0  AND  sig_{t-1} <= 0
  - long_exits_t     = sig_{t-1} > 0  AND  sig_t <= 0
  - short_entries_t  = sig_t < 0  AND  sig_{t-1} >= 0  (if allow_short)
  - short_exits_t    = sig_{t-1} < 0  AND  sig_t >= 0

The engine adds ``shift(1)`` on execution so the long/short decision at
end-of-day t fills at the close of t+1.

What is intentionally *not* here
--------------------------------

- **Per-bar volatility scaling of position size.**  The Strategy ABC is
  binary (long / short / flat).  AQR's canonical TSMOM rescales the
  position by ``vol_target / realized_vol`` per bar.  We expose the
  binary signal here; the research backtest harness applies the
  inverse-vol scaling at the portfolio level, which keeps the strategy
  module engine-agnostic.
- **Cross-asset signal aggregation.**  TSMOM is per-asset by design;
  multi-asset is done by running the same instance on each asset and
  combining at the portfolio layer.  No basket logic lives here.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class TimeSeriesMomentum(Strategy):
    """AQR-style time-series momentum (per-asset long/short trend signal).

    Args:
        lookback: bars in the trailing-return window. Default 252 (12 months
            of daily data). 126 is "6-month" momentum (faster, noisier).
        skip: bars to drop from the recent end before computing the return.
            Default 0 = pure 12-month look-back. Set ``21`` for "12-1"
            (Jegadeesh-Titman style: skip the latest month to avoid the
            short-horizon reversal contamination).
        rebalance: re-evaluate the signal every K bars; carry the previous
            decision in between. Default 21 = monthly rebalance, matching
            Moskowitz-Ooi-Pedersen. Set to 1 for daily, but expect ~5x
            higher turnover with marginal Sharpe improvement.
        allow_short: emit short entries/exits when the trailing return is
            negative. Default True; the asymmetry between TSMOM and the
            repo's long-only strategies is the headline differentiator.
            Set False to ablate (long-only TSMOM still works, just gives
            up the bear-regime alpha).
        vol_threshold: dead-zone width in units of the lookback-horizon
            volatility. If ``|R_t| < vol_threshold * sigma_t * sqrt(L)``
            the signal is forced to 0. Default 0.0 = no dead-zone (pure
            ±1 sign function). Larger values reduce whipsaw in low-vol
            trendless markets at the cost of late entries.
        vol_lookback: bars for the rolling daily-return std used in the
            dead-zone test. Ignored when ``vol_threshold = 0``. Default 60.
    """

    def __init__(
        self,
        lookback: int = 252,
        skip: int = 0,
        rebalance: int = 21,
        allow_short: bool = True,
        vol_threshold: float = 0.0,
        vol_lookback: int = 60,
    ) -> None:
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if skip < 0:
            raise ValueError(f"skip must be >= 0, got {skip}")
        if rebalance < 1:
            raise ValueError(f"rebalance must be >= 1, got {rebalance}")
        if vol_threshold < 0:
            raise ValueError(f"vol_threshold must be >= 0, got {vol_threshold}")
        if vol_lookback < 2:
            raise ValueError(f"vol_lookback must be >= 2, got {vol_lookback}")
        self.lookback = int(lookback)
        self.skip = int(skip)
        self.rebalance = int(rebalance)
        self.allow_short = bool(allow_short)
        self.vol_threshold = float(vol_threshold)
        self.vol_lookback = int(vol_lookback)
        side = "ls" if allow_short else "lo"
        self.name = f"tsmom_L{lookback}_s{skip}_r{rebalance}_{side}_dz{vol_threshold:g}"

    def _signed_state(self, close: pd.Series) -> pd.Series:
        """Return per-bar held signal in {-1, 0, +1}.

        Causality: ``close.pct_change(lookback)`` at bar ``t`` uses prices
        ``close[t-lookback : t+1]`` — strictly backward-looking. The engine
        adds one ``shift(1)`` at execution, so the position decided at the
        close of bar ``t`` is filled at close of ``t+1``.
        """
        n = len(close)
        if n == 0:
            return pd.Series(dtype=float)

        # Trailing return over [t-lookback-skip, t-skip]. ``shift(skip)``
        # rolls the entire pct_change window back by ``skip`` bars; for the
        # default skip=0 this is a no-op.
        trailing_ret = close.pct_change(self.lookback, fill_method=None)
        if self.skip > 0:
            trailing_ret = trailing_ret.shift(self.skip)

        raw_sign = np.sign(trailing_ret).fillna(0.0)

        # Optional dead-zone. ``vol_threshold = 0`` skips this entirely so
        # the strategy degenerates to the pure-sign Moskowitz-Ooi-Pedersen
        # specification.
        if self.vol_threshold > 0:
            daily_ret = close.pct_change(fill_method=None)
            sigma = daily_ret.rolling(self.vol_lookback).std(ddof=0)
            band = self.vol_threshold * sigma * np.sqrt(self.lookback)
            inside_band = trailing_ret.abs() < band.fillna(np.inf)
            raw_sign = raw_sign.where(~inside_band.fillna(False), 0.0)

        # Rebalance throttle: keep the sign only on rebalance bars
        # (every K from the start of the series), forward-fill in between.
        # This is the canonical AQR monthly rebalance.
        if self.rebalance > 1:
            indices = np.arange(n)
            on_rebalance = (indices % self.rebalance) == 0
            sparse = raw_sign.where(pd.Series(on_rebalance, index=close.index))
            held = sparse.ffill().fillna(0.0)
        else:
            held = raw_sign

        if not self.allow_short:
            held = held.clip(lower=0.0)

        return held

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"].astype(float).reset_index(drop=True)
        n = len(close)

        state = self._signed_state(close)
        # Defensive: state must be aligned to the input bars.
        state = state.reset_index(drop=True)

        prev = state.shift(1, fill_value=0.0)

        long_entries = ((state > 0) & (prev <= 0)).astype(bool)
        long_exits = ((prev > 0) & (state <= 0)).astype(bool)

        if self.allow_short:
            short_entries: pd.Series | None = (
                ((state < 0) & (prev >= 0)).astype(bool).reset_index(drop=True)
            )
            short_exits: pd.Series | None = (
                ((prev < 0) & (state >= 0)).astype(bool).reset_index(drop=True)
            )
        else:
            short_entries = None
            short_exits = None

        # Safety: a length-0 frame must still return length-0 series of the
        # correct dtype so downstream engines don't crash.
        if n == 0:
            empty = pd.Series([], dtype=bool)
            return Signal(
                long_entries=empty,
                long_exits=empty,
                short_entries=empty if self.allow_short else None,
                short_exits=empty if self.allow_short else None,
            )

        return Signal(
            long_entries=long_entries.reset_index(drop=True),
            long_exits=long_exits.reset_index(drop=True),
            short_entries=short_entries,
            short_exits=short_exits,
        )
