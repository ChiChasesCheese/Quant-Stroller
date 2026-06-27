"""VRP-conditional US-equity timing.

Economic thesis
---------------
The VIX squared (over 100²) is the risk-neutral expected variance of S&P 500
returns over the next ~30 calendar days. A trailing rolling-window realised
variance of S&P log returns is the simplest physical-measure estimate. The
wedge is the Variance Risk Premium (VRP):

    VRP_t = (VIX_t / 100)² - Var_{[t-w, t]}(log r) * 252

Bollerslev-Tauchen-Zhou (RFS 2009) and Carr-Wu (RFS 2009) show forward
1- to 3-month S&P returns are positively predicted by VRP. The interpretation:
when option writers' insurance premium is large relative to the variance that
actually realises, equity holders are being paid extra to bear the underlying
risk. When VRP collapses to zero or goes negative (panic regimes), forward
returns disappoint.

Strategy
--------
A binary, long-only **timing overlay** on broad US equity:

    state_t = 1 (long)  if VRP_{t-lag} > threshold
    state_t = 0 (flat)  otherwise

- ``lag=1`` is the default: decision uses information through end of t-1,
  trade is executed at close of t. This is the conservative convention.
- ``threshold=0.0`` is the literature default — no in-sample tuning. The
  signal is "is the premium positive?". Parameter robustness is reported in
  the research note; the headline run uses the un-tuned threshold.
- The strategy is **long-only**: when out, the portfolio sits in cash.
  This matches the single-asset ``Strategy`` ABC; for short overlays use
  a multi-asset wrapper in ``research/``.

Why this is not just another vol-targeting strategy
---------------------------------------------------
A vol-managed strategy (Moreira-Muir 2017) scales position size by the
*inverse* of realised volatility — get smaller in volatile regimes. The
repo's PR #45 / #28 explored that and was rejected because the OOS edge
came entirely from MaxDD reduction while 2008 and 2022 were strictly worse
than buy-and-hold. VRP timing is different: it compares *implied* vol
(forward-looking, what the option market charges) against *realised*
vol. The signal is the spread, not the level. A market where realised
vol is rising but implied vol is rising even faster is still a "buy"
signal — vol-targeting would say "shrink". This decoupling is the source
of the differentiation from existing trend / vol-overlay strategies.

What is intentionally *not* here
--------------------------------
- Position scaling. The Strategy ABC is binary long/flat. A continuous
  size = clip(VRP / scale, 0, 1) variant lives as a wrapper in research
  but is not the default.
- Shorting on negative VRP. Short-side VRP signals are noisier (Bali &
  Hovakimian 2009) and the single-asset ABC doesn't support it. The
  research harness reports the long-vs-cash version only.
- Vol target. We don't rescale equity exposure to a fixed annualised vol;
  that turns the experiment into "VRP timing * vol-managed sleeve" and
  obscures whether VRP timing itself adds value.
"""

from __future__ import annotations

import pandas as pd

from quant.alpha.vrp import variance_risk_premium
from quant.strategy.base import Signal, Strategy


class VRPTiming(Strategy):
    """Long an equity index when VRP is positive, flat otherwise.

    The VIX series is provided at construction (it is not in the equity
    ``bars`` DataFrame, and reading it inline would force VBTEngine callers
    to re-merge). The strategy reindex+ffills VIX onto the equity timeline.
    """

    def __init__(
        self,
        vix_close: pd.Series,
        rv_window: int = 21,
        threshold: float = 0.0,
        lag: int = 1,
        periods_per_year: int = 252,
    ) -> None:
        """
        Args:
            vix_close: VIX closing levels indexed by date (tz-aware UTC by
                convention but tz-naive is tolerated — the strategy aligns
                by value). VIX is in percent-points (e.g. 18.5 for 18.5 %).
            rv_window: trailing window in bars for realized variance.
                Default 21 ≈ 30 calendar days, matching VIX's horizon.
            threshold: minimum VRP value to be long. ``0.0`` = "premium is
                positive", the canonical literature cutoff. Non-zero values
                are exposed for sensitivity testing, not for production tuning.
            lag: bars of lag between signal computation and execution. ``1``
                = decide at close t-1, trade at close t. Set to ``0`` only
                for tests / ablation where you want same-bar execution.
            periods_per_year: annualization base for realized variance.
                ``252`` (US equity trading days) for daily equity bars.
        """
        if rv_window < 2:
            raise ValueError(f"rv_window must be >= 2, got {rv_window}")
        if lag < 0:
            raise ValueError(f"lag must be >= 0, got {lag}")
        if periods_per_year <= 0:
            raise ValueError(f"periods_per_year must be > 0, got {periods_per_year}")
        if not isinstance(vix_close, pd.Series):
            raise TypeError("vix_close must be a pandas Series")

        self.vix_close = vix_close.astype(float).sort_index()
        self.rv_window = int(rv_window)
        self.threshold = float(threshold)
        self.lag = int(lag)
        self.periods_per_year = int(periods_per_year)
        self.name = f"vrp_timing_{rv_window}_thr{threshold:g}_lag{lag}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        equity_close = bars["close"].astype(float).reset_index(drop=True)
        ts = pd.DatetimeIndex(bars["ts"])

        # Align VIX onto equity calendar. VIX and SPY share the US session, so
        # the reindex is near-lossless. Any rare mismatch ffills (e.g. VIX
        # missing one day).
        vix_aligned_idx = self.vix_close.reindex(ts).ffill()
        # Push back onto the bars' positional index so the rolling math below
        # — which operates on equity_close (RangeIndex) — lines up cleanly.
        vix_aligned = pd.Series(vix_aligned_idx.to_numpy(), index=equity_close.index)

        equity_for_vrp = pd.Series(equity_close.to_numpy(), index=equity_close.index)
        vrp = variance_risk_premium(
            vix_close=vix_aligned,
            equity_close=equity_for_vrp,
            rv_window=self.rv_window,
            periods_per_year=self.periods_per_year,
        )

        signal_raw = (vrp > self.threshold).astype(bool)
        # Shift by ``lag`` to enforce causal execution: the boolean at bar t
        # encodes the decision computed using info up to bar t-lag.
        state = signal_raw.shift(self.lag, fill_value=False).astype(bool)

        prev = state.shift(1, fill_value=False).astype(bool)
        entries = state & ~prev
        exits = ~state & prev

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )
