"""Volatility-Risk-Premium-conditioned long/flat strategy.

Economic thesis
---------------
The Volatility Risk Premium (VRP) is the wedge between the option-implied
forward-looking volatility (e.g., the CBOE VIX as a 30-day risk-neutral
expectation for S&P 500 returns) and the contemporaneous realized
volatility of the underlying. Across decades of equity data the implied
side trades at a persistent positive premium to realized — option sellers
collect this premium as compensation for bearing the tail risk that buyers
of insurance are paying to offload.

Two well-cited results motivate trading the long-equity side conditional
on a wide VRP:

  - Bollerslev, Tauchen & Zhou (2009), "Expected Stock Returns and
    Variance Risk Premia." Shows VRP is a robust positive predictor of
    aggregate stock-market returns at quarterly horizons (in-sample R²
    of 5-8% on a single regressor).
  - Bekaert & Hoerova (2014), "The VIX, the Variance Premium and Stock
    Market Volatility." Decomposes VIX² into expected variance + VRP and
    confirms only the VRP component carries the equity-return forecast.

The "harvest" framing: when the market is paying up for insurance
(IV >> RV), forward returns are statistically elevated because the
equity risk premium itself is elevated when volatility risk is dear.
Conversely, when IV-RV compresses, the market is complacent, the
embedded risk premium is thin, and the expected forward return is low —
so we step aside.

Why this is a complement to the existing strategies
---------------------------------------------------
Existing strategies key off **price** (trend lines, breakouts, oscillator
bands, return-sign). None use **volatility** as a stand-alone state
variable. VRP harvesting is structurally orthogonal: it can hold long
during a flat-but-fearful tape (high IV, low RV) and step aside during
a calm-but-overpriced one (low IV, low RV but compressed VRP). The
correlation against trend / mean-reversion strategies is mechanically low
because the entry/exit timing is driven by the option market's risk
appetite, not by the underlying's own price path.

Signal construction
-------------------
Inputs:

  - ``bars``         : single-asset OHLCV bars (the asset we trade)
  - ``ref_vol``      : annualized "expected" vol of the same asset, as a
                       pd.Series indexed by tz-aware date. For SPY we pass
                       VIX/100; for an asset without options data we pass a
                       long-horizon rolling realized vol of the asset itself
                       — the strategy becomes a vol-contraction signal in
                       that case (short-term vol below its own long-term
                       average), which is the natural generalization of VRP
                       when no implied benchmark exists.

Causal indicators (all rolling, all backward-looking):

  - rv_t   = stdev_w(log_returns)_t * sqrt(periods_per_year)
  - vrp_t  = ref_vol_t - rv_t
  - sig_t  = SMA_smooth(vrp).shift(1)

Entry / exit *events* (Booleans aligned with bars):

  - long_entry_t = (sig_t > entry_threshold) AND (close_t > trend_t)
  - long_exit_t  = (sig_t < exit_threshold) OR (held_for_max_hold_bars)

where ``trend_t = SMA_trend(close)_{t-1}`` is the optional trend filter.

The ``shift(1)`` on the smoothed VRP is mandatory: today's close (and
therefore today's RV update) must not be in the window that gates today's
entry — otherwise the system reads the future.

Position state
--------------
Donchian-style: events → long/flat state via vectorized ffill. A separate
O(n) walk applies the ``max_hold`` time-stop (path-dependent because the
exit resets the holding clock for subsequent bars). This is the same
state-machine pattern as ``bb_reversion.py`` — it keeps the strategy
predictable on chop and clamps tail risk if VRP stays wide for an
extended cluster (which itself is a regime warning).

What is intentionally *not* here
--------------------------------
- Continuous position sizing on |VRP|. Treats the signal as a regime
  gate, not a magnitude bet. Continuous sizing on a noisy estimator
  empirically overfits more than it helps; binary in/out is the AQR
  Moskowitz-Ooi-Pedersen recommendation for single-asset deployments.
- Shorting on negative VRP. Short equity on a low-VRP signal is a
  documented but much weaker effect (skew & funding costs eat the edge);
  staying flat is more honest.
- Multi-asset extension. Trivial to wrap in PortfolioStrategy with a
  per-asset ref_vol map, but kept single-asset here to mirror BB-Reversion
  and let the existing research harness pattern cover validation.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class VRPHarvester(Strategy):
    """Long the asset when implied/expected vol > realized vol by a margin."""

    def __init__(
        self,
        ref_vol: pd.Series,
        rv_window: int = 21,
        smooth_window: int = 5,
        entry_threshold: float = 0.0,
        exit_threshold: float = 0.0,
        trend_window: int | None = 200,
        max_hold: int = 0,
        periods_per_year: int = 252,
    ) -> None:
        """
        Args:
            ref_vol: tz-aware ``pd.Series`` of annualized expected vol indexed
                by date (e.g., ``vix["close"] / 100`` aligned on ``vix["ts"]``).
                Must overlap with the bars passed to ``signals``. Gaps inside
                the overlap are forward-filled.
            rv_window: rolling window (bars) for realized-vol estimation.
                21 = one trading month, matches VIX's 30-calendar-day horizon.
            smooth_window: bars to smooth the raw ``ref_vol - rv`` series
                before thresholding. Suppresses single-day spikes from the
                IV print (VIX prints can swing 5+ vol points intraday on
                otherwise unremarkable sessions).
            entry_threshold: enter when smoothed VRP > this. Default 0.0:
                any positive premium is a long. Pushing this higher requires
                a fatter premium before risking capital.
            exit_threshold: exit when smoothed VRP < this. With entry_th=0
                and exit_th=0 the strategy whipsaws around the zero line;
                set exit_th < entry_th for a hysteretic band.
            trend_window: if not None, gate entries on
                ``close > SMA(trend_window)``. Stops the strategy from
                buying into a confirmed downtrend (similar to the
                Connors-style trend filter in BBReversion). Set ``None``
                to disable.
            max_hold: maximum bars a long may be held. 0 = no time stop.
            periods_per_year: annualization factor for RV. 252 for equities,
                365 for crypto, 252 for FX (FX trades ~252 weekday sessions
                in this dataset).
        """
        if rv_window < 2:
            raise ValueError(f"rv_window must be >= 2, got {rv_window}")
        if smooth_window < 1:
            raise ValueError(f"smooth_window must be >= 1, got {smooth_window}")
        if exit_threshold > entry_threshold:
            raise ValueError(
                f"exit_threshold ({exit_threshold}) must be <= "
                f"entry_threshold ({entry_threshold}) for a sane hysteresis band"
            )
        if trend_window is not None and trend_window < 2:
            raise ValueError(f"trend_window must be >= 2 or None, got {trend_window}")
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        if periods_per_year <= 0:
            raise ValueError(f"periods_per_year must be > 0, got {periods_per_year}")

        if not isinstance(ref_vol, pd.Series):
            raise TypeError("ref_vol must be a pandas Series indexed by date")
        if not isinstance(ref_vol.index, pd.DatetimeIndex):
            raise TypeError("ref_vol index must be a DatetimeIndex")
        if ref_vol.index.tz is None:
            raise ValueError("ref_vol index must be tz-aware (UTC)")

        self.ref_vol = ref_vol.sort_index().astype(float)
        self.rv_window = int(rv_window)
        self.smooth_window = int(smooth_window)
        self.entry_threshold = float(entry_threshold)
        self.exit_threshold = float(exit_threshold)
        self.trend_window = None if trend_window is None else int(trend_window)
        self.max_hold = int(max_hold)
        self.periods_per_year = int(periods_per_year)
        self.name = (
            f"vrp_rv{rv_window}_s{smooth_window}"
            f"_e{entry_threshold:g}_x{exit_threshold:g}"
            f"_t{trend_window or 'NA'}_h{max_hold}"
        )

    def _align_ref_vol(self, ts: pd.Series) -> pd.Series:
        """Asof-merge ref_vol onto the bars' ts index (backward fill within
        a 5-day tolerance to bridge weekends/holidays — beyond 5 calendar
        days we treat the reference as unknown and emit NaN, which the
        threshold check below converts to "no signal")."""
        left = pd.DataFrame({"ts": ts.reset_index(drop=True)})
        right = pd.DataFrame(
            {"ts": self.ref_vol.index, "ref_vol": self.ref_vol.to_numpy()}
        ).sort_values("ts")
        merged = pd.merge_asof(
            left.sort_values("ts"),
            right,
            on="ts",
            direction="backward",
            tolerance=pd.Timedelta("5D"),
        )
        return merged["ref_vol"].reset_index(drop=True)

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"].astype(float).reset_index(drop=True)
        ts = pd.to_datetime(bars["ts"]).reset_index(drop=True)
        if ts.dt.tz is None:
            ts = ts.dt.tz_localize("UTC")
        n = len(close)

        # ---- Realized vol from log returns. ddof=0 to match VIX convention
        # (CBOE uses population variance via VIX formula's continuum).
        # NaN-safe: NaN log-returns leave the rolling stdev NaN until the
        # window fills with real data, which downstream comparisons handle.
        logret = np.log(close / close.shift(1))
        rv = logret.rolling(self.rv_window).std(ddof=0) * np.sqrt(self.periods_per_year)

        # ---- Implied / expected vol aligned to the bars' ts.
        ref = self._align_ref_vol(ts)

        # ---- VRP signal: smooth and shift to be strictly causal.
        vrp_raw = ref - rv
        vrp_smoothed = vrp_raw.rolling(self.smooth_window).mean().shift(1)

        # ---- Trend filter (optional, causal).
        if self.trend_window is not None:
            trend = close.rolling(self.trend_window).mean().shift(1)
            in_uptrend = (close > trend).fillna(False)
        else:
            in_uptrend = pd.Series(True, index=close.index)

        # ---- Indicator-based events. fillna(False) keeps NaN regions inert.
        entry_event = (vrp_smoothed > self.entry_threshold).fillna(False) & in_uptrend
        exit_event = (vrp_smoothed < self.exit_threshold).fillna(False)

        # ---- Events → state. Entry priority on the rare same-bar conflict
        # (impossible when entry_th >= exit_th, but the mask order makes
        # entry win regardless).
        state_events = pd.Series(np.nan, index=close.index, dtype=float)
        state_events = state_events.mask(exit_event, 0.0)
        state_events = state_events.mask(entry_event, 1.0)
        state_no_timeout = state_events.ffill().fillna(0.0)

        # ---- Time-stop. Walk forward once; the max-hold reset is
        # path-dependent so we cannot vectorize.
        if self.max_hold > 0:
            state_arr = state_no_timeout.to_numpy().copy()
            held_bars = 0
            for t in range(n):
                if state_arr[t] >= 0.5:
                    held_bars += 1
                    if held_bars > self.max_hold:
                        state_arr[t] = 0.0
                        held_bars = 0
                else:
                    held_bars = 0
            state = pd.Series(state_arr, index=close.index)
        else:
            state = state_no_timeout

        # ---- State → entry/exit booleans for the engine.
        prev = state.shift(1, fill_value=0.0)
        entries = (state >= 0.5) & (prev < 0.5)
        exits = (state < 0.5) & (prev >= 0.5)

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )
