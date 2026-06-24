"""Variance-Risk-Premium-timed long/flat equity exposure.

Thesis
------
The variance risk premium (implied variance minus realized variance) is
both an *insurance fee* (positive on average — option buyers overpay)
and a *risk-aversion barometer*. Two empirical regularities power this
strategy:

1.  A large positive VRP forecasts positive forward equity returns at
    horizons of one week to three months. Investors are paying you to
    bear the variance risk they are dumping.
2.  A *collapse* in VRP (or a turn negative) is a "realized vol has
    caught up with implied" signal — it tends to precede or coincide
    with the meat of a drawdown rather than its end.

So the rule is symmetric and economically transparent:

    long the underlying when VRP_{t-1} > threshold,
    flat otherwise.

The signal is strictly causal (uses VRP through t-1 to choose exposure
at t) and is *not* dependent on observing the contemporaneous bar.

What this strategy is NOT
-------------------------
- It is not "buy when VIX is low" or "buy when VIX is high." Both are
  one-legged variants of vol timing that the literature (Moreira-Muir
  and the volatility-managed-portfolio retread, repo PR #28 / #45)
  has shown to *underperform* in the post-2008 sample. The wedge
  IV^2 - RV is the salient quantity, not IV in isolation.
- It is not a momentum or pairs strategy. There is no past-return
  ranking and no spread between two underlyings.

Distinct from existing repo strategies
--------------------------------------
The 12 strategies on ``main`` are essentially all procyclical (trend,
cross-sectional momentum, RP variants) plus one mean-reversion
(``BBReversion``). None reads VIX or implied volatility at all —
the VIX adapter / RV-from-implied wedge has been completely unused.

Threshold styles
----------------
Two threshold styles are supported:

- ``threshold_mode="raw"``: long if ``VRP > raw_threshold`` (units of
  annualized variance; the natural neutral value is 0).
- ``threshold_mode="quantile"``: long if VRP exceeds the
  ``quantile_threshold``-th rolling quantile over the last
  ``threshold_window`` bars. Quantile mode is more robust across
  regimes because the level of VRP drifts with the vol regime.

Both are causal (the quantile is a rolling lookback only).

Conflicts and warm-up
---------------------
During the warm-up where VRP is NaN (first ``rv_window`` bars) and
during the quantile warm-up, the strategy is flat by construction —
NaN comparisons become False which we explicitly fill.
"""

from __future__ import annotations

from typing import Literal

import pandas as pd

from quant.alpha.vrp import VRPFactor
from quant.strategy.base import Signal, Strategy


class VRPTimingStrategy(Strategy):
    """Long the underlying when VRP_{t-1} exceeds threshold, else flat."""

    def __init__(
        self,
        rv_window: int = 21,
        threshold_mode: Literal["raw", "quantile"] = "quantile",
        raw_threshold: float = 0.0,
        quantile_threshold: float = 0.25,
        threshold_window: int = 252,
        periods_per_year: int = 252,
        vix_column: str = "vix_close",
    ) -> None:
        """
        Args:
            rv_window: trailing realized-variance window for the VRP factor.
            threshold_mode: ``"raw"`` compares VRP against a fixed constant
                (annualized-variance units); ``"quantile"`` against its own
                rolling distribution. Default is quantile — VRP drifts with
                regime and a fixed raw threshold overfits to one era.
            raw_threshold: cutoff used when ``threshold_mode="raw"``.
                Long when ``VRP_{t-1} > raw_threshold``. The economic
                neutral value is 0 (IV² == RV).
            quantile_threshold: cutoff used when ``threshold_mode="quantile"``,
                in [0, 1]. Long when ``VRP_{t-1}`` exceeds its own
                rolling-window quantile. ``0.25`` means "flat in the
                worst quartile of trailing VRP" — i.e. defensive only
                in the regimes where implied has *least* premium over
                realized, which is exactly the crisis-acceleration
                regime VRP-as-risk-aversion-barometer flags.
            threshold_window: rolling window for the quantile (252 ≈ 1y).
            periods_per_year: annualization factor.
            vix_column: name of the VIX column on the bars DataFrame.
        """
        if threshold_mode not in ("raw", "quantile"):
            raise ValueError(f"threshold_mode must be 'raw' or 'quantile', got {threshold_mode!r}")
        if threshold_mode == "quantile" and not 0.0 <= quantile_threshold <= 1.0:
            raise ValueError(f"quantile_threshold must be in [0, 1], got {quantile_threshold}")
        if threshold_window < 10:
            raise ValueError(f"threshold_window must be >= 10, got {threshold_window}")

        self.rv_window = int(rv_window)
        self.threshold_mode = threshold_mode
        self.raw_threshold = float(raw_threshold)
        self.quantile_threshold = float(quantile_threshold)
        self.threshold_window = int(threshold_window)
        self.periods_per_year = int(periods_per_year)
        self.vix_column = str(vix_column)

        # Re-use the canonical factor for VRP computation.
        self._factor = VRPFactor(
            rv_window=rv_window,
            periods_per_year=periods_per_year,
            vix_column=vix_column,
        )

        if threshold_mode == "raw":
            self.name = f"vrp_timing_raw_{rv_window}_th{raw_threshold:g}"
        else:
            self.name = f"vrp_timing_q{quantile_threshold:g}_rv{rv_window}_w{threshold_window}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        vrp = self._factor.compute(bars)

        # Decide exposure based on VRP through t-1.
        vrp_lag = vrp.shift(1)

        if self.threshold_mode == "raw":
            long_state = vrp_lag > self.raw_threshold
        else:
            rolling_q = vrp_lag.rolling(
                self.threshold_window, min_periods=self.threshold_window
            ).quantile(self.quantile_threshold)
            long_state = vrp_lag > rolling_q

        # NaN warm-up → flat.
        long_state = long_state.fillna(False).astype(bool)

        # Translate the state series into entry/exit events.
        prev = long_state.shift(1, fill_value=False).astype(bool)
        entries = long_state & ~prev
        exits = ~long_state & prev

        return Signal(
            long_entries=entries.reset_index(drop=True),
            long_exits=exits.reset_index(drop=True),
        )
