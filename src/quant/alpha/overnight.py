"""Overnight / intraday return decomposition factors.

Economic rationale
------------------
Daily total return decomposes additively (in log-space, near-exactly in pct-space
for small moves) into two non-overlapping legs:

  r_total_t   = r_overnight_t + r_intraday_t
  r_overnight = open_t / close_{t-1} - 1     (close → next open, held overnight)
  r_intraday  = close_t / open_t - 1         (open → close, held during session)

Three well-documented stylized facts on US ETFs and the S&P 500 (Kelley-Tetlock
2013; Lou-Polk-Skouras 2019; Aboody-Even-Tov-Lehavy-Trueman 2018):

  1. The cumulative overnight return on US equities is *positive and large* —
     of the same order as the full close-to-close return — while the cumulative
     intraday return is *flat or slightly negative*.
  2. The wedge is persistent at the firm/ETF level. Names with a large past
     overnight-minus-intraday "tug" tend to keep generating overnight-heavy
     returns and underperform intraday.
  3. The cross-sectional sign of the tug predicts the *next-month total return*
     for the high-tug names (the demand-pressure interpretation of Lou et al.).

The driver candidates are dealer-inventory unwind into the close, retail
buying at the open via market-on-open orders, and the index-arb / overnight
risk premium for bearing tail risk while exchanges are closed.

Why this is a fresh family
--------------------------
The repository has never traded on the open price. Every shipped strategy
(SmaCrossover, TrendFollowing, BBReversion, CSMomentum, RiskParity ...) uses
close-only. Past-momentum / pairs / calendar / vol-managed signals all derive
from the close series; the overnight/intraday wedge is a strictly *new* lens on
the same OHLC data.

Strict causality
----------------
Each factor uses only bars ≤ t (no look-ahead). `OvernightReturn` references
`close.shift(1)` so r_on_t is known at the open of t — but the strategy that
*acts* on this signal still has to shift one more bar (next-bar fill), which the
engine handles. `OvernightTug` is a trailing rolling mean of (r_on - r_id),
fully backward-looking.

What this does NOT do
---------------------
- It does not attempt to literally trade the close→open leg (which would
  require execution at the cash open and a margin/borrowing apparatus the repo
  lacks). The *signal* is informationally distinct from a TSMOM signal even
  when the *fill* is close-to-close; the question is whether trailing tug
  predicts forward total return — the Lou-Polk-Skouras hypothesis.
- It does not winsorize or vol-adjust the legs. Single-name ex-split
  glitches in the free Yahoo panel are well-known (`audit_bars` traps these);
  for the liquid US ETF basket we trade here those glitches don't exist.
"""

from __future__ import annotations

import pandas as pd

from quant.alpha.base import Factor


class OvernightReturn(Factor):
    """Per-bar overnight return r_on_t = open_t / close_{t-1} - 1.

    Defined for t >= 1; NaN at t == 0 (no prior close). Output dtype float64;
    no in-place mutation of inputs.
    """

    def __init__(self) -> None:
        self.name = "overnight_return"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        open_t = bars["open"].astype(float)
        close_prev = bars["close"].astype(float).shift(1)
        return (open_t / close_prev - 1.0).astype(float)


class IntradayReturn(Factor):
    """Per-bar intraday return r_id_t = close_t / open_t - 1.

    Well-defined whenever both legs are present and open > 0.
    """

    def __init__(self) -> None:
        self.name = "intraday_return"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        open_t = bars["open"].astype(float)
        close_t = bars["close"].astype(float)
        return (close_t / open_t - 1.0).astype(float)


class OvernightTug(Factor):
    """Trailing N-bar mean(overnight) - mean(intraday).

    The "tug-of-war" measure: positive values indicate persistent overnight
    outperformance over the recent window — interpreted by Lou-Polk-Skouras
    (2019) as evidence of standing buy-side demand pressure that predicts
    next-period total returns. Negative values indicate intraday-heavy returns,
    often a daytime-seller / risk-off regime.

    The series at bar t uses only bars in (t - window, t] — strictly causal.
    Returns NaN for t < window - 1 (incomplete window).
    """

    def __init__(self, window: int = 21) -> None:
        if window < 2:
            raise ValueError(f"window must be >= 2, got {window}")
        self.window = int(window)
        self.name = f"overnight_tug_{window}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        r_on = OvernightReturn().compute(bars)
        r_id = IntradayReturn().compute(bars)
        # Means over the window: both legs treated symmetrically. Using sum/N
        # rather than `rolling.mean()` on (r_on - r_id) gives identical results
        # but the per-leg means are also useful for diagnostics. Stick with the
        # difference of means; mathematically equivalent, one rolling call.
        wedge = (r_on - r_id).rolling(self.window, min_periods=self.window).mean()
        return wedge.astype(float)
