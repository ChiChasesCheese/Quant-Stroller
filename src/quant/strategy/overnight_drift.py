"""Overnight-drift basket: capture the close-to-open premium with a trend gate.

Economic thesis
---------------
A large literature documents that the US equity premium is overwhelmingly
*overnight*: holding the index from close to next-open has historically earned
a substantial Sharpe while holding *intraday* (open to close) has earned
roughly zero.  Representative references:

  - Cliff, Cooper & Gulen (2008), "Return Differences between Trading and
    Non-Trading Hours" — first systematic decomposition; for the major US
    indices the close-to-open leg dominates the unconditional premium.
  - Lou, Polk & Skouras (2019), "A Tug of War: Overnight versus Intraday
    Expected Returns" — confirms the result in a cross-section of stocks,
    documents persistence (overnight winners stay overnight winners) and
    proposes attention-based explanations.
  - Bondarenko & Muravyev (2023) and Akbas, Boehmer, Jiang, Koch (2019) —
    recent OOS extensions through 2018 and analyses of trade-cost frictions.

The mechanism most consistent with the evidence is *retail attention plus
institutional inventory management*: end-of-day liquidity-driven sellers
push the closing print below fundamental value; institutional buyers absorb
the displaced shares before the open at favorable prices; the open re-prices
toward fair.  This is a structural inventory premium, not a forecast of
fundamentals, which is why it survives across decades despite being "well-
known": liquidity provision at the close has a real cost and is paid for.

Why this is not just another long-bias overlay
----------------------------------------------
A naive "always long overnight" rule is fragile because it still gaps down
in bear regimes and its costs (one round-trip per night per asset) bleed
substantially when realised gross alpha is modest.  Two design choices
make this a defensible *complement* to the trend/momentum sleeves the
project already ships:

  1. **Basket** (SPY + QQQ + IWM + DIA, equal-weight) rather than a single
     index — diversifies the inventory premium across four distinct
     constituent populations (large-cap, large-cap tech, small-cap, blue
     chip) and avoids single-name idiosyncratic risk.
  2. **Trend gate** (close > 200-day SMA on each ETF, evaluated bar-by-bar)
     — historical overnight gaps are bimodal: positive on average during
     bull regimes, mean-negative during bear regimes when overnight
     downgrades and forced-selling cascades dominate.  Gating by the long
     SMA keeps us flat during regimes where the *expected* overnight gap
     turns negative, at the cost of missing some V-shaped rebounds.  The
     gate is the same Buffett/Faber idea used in ``regime.py``, applied
     here per-asset rather than to a single risk reference.

Signal construction (strictly causal)
-------------------------------------
For each ETF independently:

  - At the close of day t, observe ``close[t]`` and the rolling 200-day SMA
    ``sma_200[t]`` (computed on closes up to and including t).
  - If ``close[t] > sma_200[t]``, mark ``hold_overnight[t] = 1`` (we will
    hold this asset from close[t] to open[t+1]).
  - Otherwise ``hold_overnight[t] = 0`` (stay flat overnight).

When ``use_trend_filter=False``, the gate degrades to the unconditional
overnight basket — exposed only as a research ablation, not a running
configuration.

The signal at bar t encodes the position held *over the night ending at
the open of t+1*.  Backtest harnesses that pair signal[t-1] with the
overnight return realised between close[t-1] and open[t] (i.e. apply a
one-bar lag to the signal) will respect causality automatically.

What is intentionally not here
------------------------------
- A short leg.  The literature finds that even the intraday leg is weakly
  negative *on average* but cross-sectionally noisy; shorting overnight
  during bear regimes is a different anomaly (short-volatility into the
  open) with very different risk and is left out of scope.
- Per-asset weight optimization.  Equal-weight (1/N per active asset) is
  the standard non-overfit choice for a small ETF basket; risk-parity or
  vol-weighting would couple this sleeve to a covariance estimator that
  is itself a multi-trial decision.
- Intraday exit refinement.  Exit is at the *open* print on day t+1;
  intra-bar timing (limit at VWAP, etc.) is an execution decision that
  belongs in the broker layer, not the Strategy ABC.

Test contract (see ``tests/test_overnight_drift.py``)
-----------------------------------------------------
- Empty / very short bars do not crash.
- Leading-NaN closes (asset not yet listed) yield no signals in the NaN
  region.
- ``signal[:k]`` is byte-identical for ``signals(bars[:n])`` vs
  ``signals(bars[:n+m])`` for any prefix length — the no-lookahead audit.
- A constant-price input produces no signals (200-DMA equals price and
  the ``>`` is strict).
"""

from __future__ import annotations

import pandas as pd

from quant.strategy.base import Signal, Strategy


class OvernightDrift(Strategy):
    """Hold the basket overnight when above the long-term trend filter.

    Single-asset interpretation of the rule (the basket is built by running
    this independently per asset and equal-weighting active legs at the
    portfolio layer — see ``research/overnight_drift_e2e.py``).

    Args:
        trend_window: rolling window for the long-term trend SMA.  Default
            200, the Faber / Buffett convention; ``trend_window >= 2``.
        use_trend_filter: if ``False``, hold overnight every bar (the naive
            unconditional overnight strategy).  Exposed here only as the
            ablation baseline — production calls leave this ``True``.
    """

    def __init__(self, trend_window: int = 200, use_trend_filter: bool = True) -> None:
        if trend_window < 2:
            raise ValueError(f"trend_window must be >= 2, got {trend_window}")
        self.trend_window = int(trend_window)
        self.use_trend_filter = bool(use_trend_filter)
        self.name = (
            f"overnight_drift_t{trend_window}"
            if use_trend_filter
            else f"overnight_drift_t{trend_window}_NOFILTER"
        )

    def signals(self, bars: pd.DataFrame) -> Signal:
        """Long entry on the first bar inside the trend regime; exit on first
        bar that drops out.  Entry/exit events are *boolean*; the engine
        translates them into a held-state at execution.

        ``Signal`` is single-asset by contract; the basket is constructed at
        the portfolio layer in the e2e script.
        """
        close = bars["close"].astype(float).reset_index(drop=True)
        if self.use_trend_filter:
            sma = close.rolling(self.trend_window, min_periods=self.trend_window).mean()
            in_regime = (close > sma).fillna(False)
        else:
            in_regime = pd.Series(True, index=close.index)

        # Events: enter on the first bar that turns the regime on, exit on the
        # first bar that turns it off. The engine carries state between them.
        prev = in_regime.shift(1, fill_value=False)
        entries = in_regime & ~prev
        exits = ~in_regime & prev

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )


def overnight_returns(bars: pd.DataFrame) -> pd.Series:
    """Per-bar overnight return: ``open[t] / close[t-1] - 1``.

    Bar t's overnight return is the gap from the previous bar's close to
    today's open.  The first bar's value is NaN (no prior close).  All
    inputs are causal: the value at index t depends only on data observed
    by the open of bar t, never the close of t.

    Returned as a Series indexed identically to ``bars``.
    """
    op = bars["open"].astype(float).reset_index(drop=True)
    cl = bars["close"].astype(float).reset_index(drop=True)
    return (op / cl.shift(1) - 1.0).rename("overnight_return")


def intraday_returns(bars: pd.DataFrame) -> pd.Series:
    """Per-bar intraday return: ``close[t] / open[t] - 1``.

    The complement of :func:`overnight_returns`.  Useful for the
    decomposition diagnostic (overnight vs intraday share of total).
    Returned as a Series indexed identically to ``bars``.
    """
    op = bars["open"].astype(float).reset_index(drop=True)
    cl = bars["close"].astype(float).reset_index(drop=True)
    return (cl / op - 1.0).rename("intraday_return")
