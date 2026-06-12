"""Time-Series Momentum (TSMOM) — Moskowitz, Ooi & Pedersen (2012).

Economic thesis
---------------
For a single asset, the *sign of the trailing N-month total return*
predicts the next month's return with significantly positive expectancy
across decades and across asset classes (equity indices, currencies,
commodities, bonds). Unlike cross-sectional momentum, which compares
assets to each other, TSMOM is an absolute-momentum signal — each asset
is judged only against its own past. References:

  - Moskowitz, Ooi & Pedersen, "Time Series Momentum", *JFE* 104 (2012).
    Long/short the sign of trailing 12-month return; vol-scale to a
    constant 40% portfolio volatility. Sharpe ~1.5 across 58 instruments,
    1965-2009.
  - Hurst, Ooi & Pedersen, "A Century of Evidence on Trend-Following
    Investing", AQR 2017. Same construction extended to 1880-2016 across
    67 markets. Net-of-cost Sharpe ~0.7 for the cross-asset basket; the
    signal survives the deepest equity drawdowns of the 20th century
    (1929, 1973, 2000-2002, 2008).
  - Pedersen, *Efficient Asymmetrically Behaving Markets* (2015) Ch.12 —
    decomposes TSMOM into autocorrelation + vol-scaling and argues the
    autocorrelation half is what survives transaction costs at the
    monthly horizon.

Why this slots in alongside the repo's existing trend strategies
----------------------------------------------------------------
The repo already ships:
  - ``trend_following.py``  — Donchian (N-day high) breakouts. Event-driven,
    asymmetric (long-or-flat), no vol scaling. Fires only on *new* highs.
  - ``sma_crossover.py``    — SMA-fast vs SMA-slow crossover events.
  - ``cs_momentum.py``      — cross-sectional rank over a universe.
  - ``dual_momentum*.py``   — monthly all-in rotation top-K vs safe asset.

TSMOM is mechanically distinct from all four:
  1. Signal is the *sign of cumulative return*, not a price crossover or
     a new-extreme event. So it is always "on" (long *or* short), never
     waits for a breakout.
  2. Symmetric: shorts the asset when its trailing return is negative,
     not just flat. This is the dominant source of differentiated PnL —
     classic 2008-style equity crashes generate negative TSMOM PnL on
     S&P but positive TSMOM PnL on FX (USDJPY trend) and bonds.
  3. Vol-scaled position: size = ``target_vol / realized_vol``. In high-
     vol regimes the position shrinks; in low-vol regimes it grows.
     This is the only strategy in the repo that does *per-asset* inverse-
     vol sizing at the signal level (the ``regime.apply_vol_target``
     wrapper operates only on portfolio aggregates).
  4. Lookback is monthly, not daily. Default 252 trading days follows
     Moskowitz et al. directly.

Construction
------------
At bar t, all stats causal via ``shift(1)``:

  r_t   = close_{t-1} / close_{t-1-L} - 1                  (trailing return)
  s_t   = std(daily_log_returns)_{t-W..t-1} * sqrt(periods) (realized vol)
  pos_t = sign(r_t) * min(target_vol / s_t,  max_leverage)

L = ``lookback`` (default 252), W = ``vol_window`` (default 60),
target_vol = ``target_vol`` (default 0.15 annualized), max_leverage
caps both long and short notional. ``allow_short = False`` clamps
pos_t at 0 when sign(r_t) < 0 (long-only mode).

Output
------
``compute_position(bars) -> Series`` is the canonical interface: a
continuous-valued desired position aligned with the input. Useful for
custom backtests that need the full position size.

``signals(bars) -> Signal`` is the discrete entry/exit interface
expected by the ``Strategy`` ABC and ``VBTEngine``. It threshholds the
continuous position into long_entries / long_exits (and short_entries /
short_exits if ``allow_short`` is True), losing the magnitude. The
backtest in ``research/tsmom_backtest.py`` uses ``compute_position``
directly so the vol-scaling survives end-to-end.

What is intentionally *not* here
--------------------------------
- Cross-asset basket aggregation. TSMOM portfolios usually average a
  vol-scaled per-asset signal across 50+ instruments — the Sharpe
  improvement is the law-of-large-numbers diversification of the
  per-asset signal, not a sharper signal per asset. To do that
  cross-asset aggregation in this repo, wrap multiple ``TSMomentum``
  instances inside a ``PortfolioStrategy`` and equal-weight the
  resulting positions.
- Skip-1-month convention from cross-sectional momentum. TSMOM's
  empirical edge comes precisely *from* the most recent bar's
  continuation (Moskowitz et al. §3.1); skipping it weakens the signal.
- Stop losses. Daily-bar resolution does not support intra-bar stops.
  The vol-scaling acts as a continuous risk control instead.
- Macro regime filters. The signal IS the regime read — it switches
  side at the first sign-change of the trailing return. Adding an
  outer filter is double-counting.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class TSMomentum(Strategy):
    """Per-asset time-series momentum with inverse-volatility position sizing."""

    def __init__(
        self,
        lookback: int = 252,
        vol_window: int = 60,
        target_vol: float = 0.15,
        max_leverage: float = 1.0,
        allow_short: bool = True,
        periods_per_year: int = 252,
    ) -> None:
        """
        Args:
            lookback: bars over which to measure the trailing return that
                sets the signal direction. 252 (≈12 months on a 252-day
                calendar) is the Moskowitz et al. default; common
                robustness-checks use 63, 126, 252.
            vol_window: bars over which to compute realized volatility for
                the inverse-vol sizing. Moskowitz et al. use an exponentially
                weighted estimate with ~60-day centre of mass; we use a
                simple rolling stdev of the same span for transparency.
            target_vol: annualized portfolio volatility target. 0.15 (15%)
                is in the range Moskowitz et al. used for their per-asset
                contributions (they then leveraged the basket back to 40%).
                Keep below ~0.30 for any sane single-asset deployment.
            max_leverage: cap on |position| (both long and short). Default
                1.0 = unlevered. 2.0 means the strategy may hold up to 200%
                notional in either direction when realized vol is very low.
            allow_short: when False, negative sign-of-return events go to
                position 0 rather than short. The long-only mode is a
                strict subset of the long/short mode and is documented
                for use against the existing VBTEngine (which only
                executes long_entries/long_exits).
            periods_per_year: scaling factor used inside the realized-vol
                computation. 252 for equity-day-count, 365 for crypto.
                This *only* affects vol scaling, not the lookback window.

        Raises:
            ValueError: if any window is < 2 or target_vol ≤ 0.
        """
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if vol_window < 2:
            raise ValueError(f"vol_window must be >= 2, got {vol_window}")
        if target_vol <= 0:
            raise ValueError(f"target_vol must be > 0, got {target_vol}")
        if max_leverage <= 0:
            raise ValueError(f"max_leverage must be > 0, got {max_leverage}")
        if periods_per_year < 1:
            raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year}")
        self.lookback = int(lookback)
        self.vol_window = int(vol_window)
        self.target_vol = float(target_vol)
        self.max_leverage = float(max_leverage)
        self.allow_short = bool(allow_short)
        self.periods_per_year = int(periods_per_year)
        side = "ls" if allow_short else "lo"
        self.name = f"tsmom_{lookback}_{vol_window}_tv{target_vol:g}_ml{max_leverage:g}_{side}"

    def compute_position(self, bars: pd.DataFrame) -> pd.Series:
        """Continuous-valued desired position aligned with input bars.

        Range: ``[-max_leverage, +max_leverage]`` when ``allow_short``,
        else ``[0, +max_leverage]``. Leading bars before there is enough
        history for both the lookback and vol_window stats are 0.0.

        The returned series is the *desired* position at bar t, computed
        from data through bar t-1. The backtest engine adds one more
        ``shift(1)`` at execution time, so the realized PnL between bars
        t and t+1 uses the position decided at bar t.
        """
        close = bars["close"].astype(float).reset_index(drop=True)
        n = len(close)
        if n == 0:
            return pd.Series([], dtype=float)

        # ---- Trailing return for signal direction (causal) ----
        # close.pct_change(L) at bar t = close_t/close_{t-L} - 1. We want
        # the value that uses only data through t-1, so shift once.
        trailing_ret = close.pct_change(self.lookback).shift(1)

        # ---- Realized volatility for inverse-vol sizing (causal) ----
        # Use log returns (additive, well-behaved tails) of daily prices.
        # Replace nonpositive/NaN prices defensively before log.
        with np.errstate(divide="ignore", invalid="ignore"):
            logret = np.log(close / close.shift(1))
        # Rolling std of log returns; min_periods = full window so we
        # don't size on a thin sample.
        rolling_std = logret.rolling(self.vol_window, min_periods=self.vol_window).std()
        # Annualize via sqrt(periods_per_year). Then shift(1) so today's
        # vol estimate uses only data through t-1.
        realized_vol = (rolling_std * np.sqrt(self.periods_per_year)).shift(1)

        # ---- Sign ----
        sign = np.sign(trailing_ret)
        if not self.allow_short:
            sign = sign.clip(lower=0.0)

        # ---- Size = target_vol / realized_vol, clipped to [0, max_lev] ----
        # When vol is 0 or NaN, scale falls to 0 (flat). When vol is very
        # small, the cap prevents the position from blowing up.
        with np.errstate(divide="ignore", invalid="ignore"):
            raw_scale = self.target_vol / realized_vol
        scale = raw_scale.replace([np.inf, -np.inf], np.nan)
        scale = scale.clip(lower=0.0, upper=self.max_leverage).fillna(0.0)

        position = (sign * scale).fillna(0.0)
        # Defensive clip — sign·scale is mathematically in range, but a
        # numerical edge case where scale > max_leverage after rounding
        # could push out by an epsilon.
        position = position.clip(
            lower=-self.max_leverage if self.allow_short else 0.0,
            upper=self.max_leverage,
        )
        return position.astype(float)

    def signals(self, bars: pd.DataFrame) -> Signal:
        """Discrete entry/exit events derived from sign-changes of the
        continuous position.

        Loses the position magnitude — for size-aware backtesting use
        ``compute_position`` directly. Provided so the strategy is a
        first-class citizen of the existing ``Strategy`` / ``VBTEngine``
        contract.

        Convention:
          - long_entry  at bar t when position[t] > 0 and position[t-1] ≤ 0
          - long_exit   at bar t when position[t] ≤ 0 and position[t-1] > 0
          - short_entry at bar t when position[t] < 0 and position[t-1] ≥ 0
          - short_exit  at bar t when position[t] ≥ 0 and position[t-1] < 0
        """
        position = self.compute_position(bars)
        prev = position.shift(1, fill_value=0.0)

        long_state = position > 0
        prev_long = prev > 0
        long_entries = (long_state & ~prev_long).fillna(False)
        long_exits = (~long_state & prev_long).fillna(False)

        if self.allow_short:
            short_state = position < 0
            prev_short = prev < 0
            short_entries = (short_state & ~prev_short).fillna(False)
            short_exits = (~short_state & prev_short).fillna(False)
            return Signal(
                long_entries=long_entries.astype(bool).reset_index(drop=True),
                long_exits=long_exits.astype(bool).reset_index(drop=True),
                short_entries=short_entries.astype(bool).reset_index(drop=True),
                short_exits=short_exits.astype(bool).reset_index(drop=True),
            )
        return Signal(
            long_entries=long_entries.astype(bool).reset_index(drop=True),
            long_exits=long_exits.astype(bool).reset_index(drop=True),
        )
