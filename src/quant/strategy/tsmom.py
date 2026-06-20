"""Time-Series Momentum (TSMOM), Moskowitz-Ooi-Pedersen (2012).

Economic thesis
---------------
A simple, brutally robust pattern: assets that have risen over the past
N months tend to keep rising, and assets that have fallen tend to keep
falling. The signal is *per asset, on itself*; no cross-sectional ranking.
A long position is taken whenever the trailing N-month return is
positive, a short position whenever it is negative. The famed result of
Moskowitz, Ooi & Pedersen (2012) "Time Series Momentum" is that this
single rule — applied independently across 58 futures markets covering
equities, bonds, FX, and commodities — delivers a Sharpe near 1 with
positive returns in 49 of 58 instruments and a strong negative
correlation to standard risk premia, especially during crisis periods.

Why this is a complement, not a substitute, to the existing roster
------------------------------------------------------------------
The repository already carries:

  - ``trend_following``: Donchian breakout — *event-based* (an N-day
    high breach), long-only, asymmetric (no shorting), entries only
    when a new extreme is set.
  - ``cs_momentum``: *cross-sectional* ranking — long the top-K winners
    inside a single panel, irrespective of whether their absolute return
    is positive.
  - ``dual_momentum``: monthly top-K rotation with a safe-asset gate
    — long-only, single-name concentration.
  - ``sma_crossover``: two-MA crossing — close to TSMOM in spirit on a
    single asset but uses two windows rather than the sign-of-return
    construction and is long-only.

TSMOM is *position-based* (the sign of the trailing return), symmetric
(long and short with identical mechanics), and parameter-light (a single
lookback). On the same FX panel it earns money in months when both a
long-only breakout and a cross-sectional ranker can underperform — in
particular during sustained downtrends, where the short leg supplies
the only positive return.

Signal construction
-------------------
At each bar t (after the warmup), we compute the trailing log-return
window

    r_t = ln(close_{t-1}) - ln(close_{t-1-L})

The ``shift(1)`` on the close that ends the lookback window is the
standard causal discipline: today's close is not used to *decide*
today's position; it can only be used to *execute* a position decided
on data up to and including yesterday. The same convention is followed
in ``bb_reversion`` and ``trend_following`` so that strategies in the
roster combine sensibly into a portfolio.

The target state is

    state_t = sign(r_t)   ∈ {-1, 0, +1}

A neutral zone of one bar is added: when ``|r_t|`` is below a small
``deadband_bps`` threshold expressed in basis points, the signal is
forced flat instead of taking a random ±1 from numeric noise. This is
important in FX, where carry-pegged crosses spend many days within
±0.05% of zero and a strict sign-only rule would otherwise generate
churn without information content. ``deadband_bps = 0`` recovers the
pure Moskowitz-Ooi-Pedersen rule.

Position events
---------------
The Strategy ABC consumes four boolean event series (long/short
entry/exit). We compute them by comparing today's target state to
yesterday's:

  - long_entry_t  = (state_t == +1)  AND (state_{t-1} != +1)
  - long_exit_t   = (state_t != +1)  AND (state_{t-1} == +1)
  - short_entry_t = (state_t == -1)  AND (state_{t-1} != -1)
  - short_exit_t  = (state_t != -1)  AND (state_{t-1} == -1)

In particular a flip from long → short fires both a long_exit and a
short_entry on the same bar. The execution engine is responsible for
the actual unwind / re-establish sequence.

What is intentionally *not* here
--------------------------------
- Volatility-targeted position *sizing*. The Strategy ABC is signal-only;
  it has no notion of weight magnitude. The classical TSMOM scales each
  asset's position by ``vol_target / vol_realized`` (Moskowitz section 3).
  For a portfolio of independent TSMOM legs, that scaling lives at the
  portfolio layer — see ``research/tsmom_backtest.py`` for the explicit
  vol-target implementation used in the validation harness.
- Multi-horizon ensembling. AQR's production TSMOM averages 1m / 3m /
  12m signals to dampen single-window noise. Implementing it correctly
  requires a multi-signal aggregator that doesn't fit the single-signal
  Strategy ABC; this strategy uses one canonical lookback and leaves
  ensembling to the portfolio layer.
- Hard stops. Daily bars give us no intra-bar precision, so any percent
  stop is a fiction without intra-day data. The trailing return rule is
  itself the stop: a sustained reversal flips state to the opposite
  sign and unwinds the position.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class TSMomentum(Strategy):
    """Time-series momentum: position = sign(trailing N-bar return).

    The standard Moskowitz-Ooi-Pedersen (2012) "Time Series Momentum"
    rule, implemented as a single-asset Strategy. Symmetric long/short
    with a single lookback parameter. A small deadband around zero
    suppresses sign-flip churn in low-volatility regimes.
    """

    def __init__(
        self,
        lookback: int = 252,
        deadband_bps: float = 0.0,
        allow_short: bool = True,
    ) -> None:
        """
        Args:
            lookback: bars over which the trailing return is computed.
                252 ≈ 12 months of daily data, the canonical horizon in
                the Moskowitz-Ooi-Pedersen study. Shorter horizons
                (63 ≈ 3M, 126 ≈ 6M) emphasise faster signals; the 12M
                window is the most studied and the least overfittable.
            deadband_bps: trailing returns whose absolute value is below
                this threshold (basis points) are treated as flat rather
                than as a ±1 sign. Default 0 reproduces the strict
                Moskowitz rule. 25-50 bps is a reasonable choice for FX,
                where small drifts accumulate near zero. Must be ≥ 0.
            allow_short: if False, the strategy stays flat instead of
                going short when the trailing return turns negative.
                The Moskowitz study uses symmetric long/short. The
                long-only variant exists for venues where shorting is
                unavailable (spot crypto, IRA-rules equity); it captures
                roughly half the rule's edge.
        """
        if lookback < 2:
            raise ValueError(f"lookback must be >= 2, got {lookback}")
        if deadband_bps < 0:
            raise ValueError(f"deadband_bps must be >= 0, got {deadband_bps}")
        self.lookback = int(lookback)
        self.deadband_bps = float(deadband_bps)
        self.allow_short = bool(allow_short)
        suffix = "" if allow_short else "_LONLY"
        self.name = f"tsmom_{self.lookback}_db{int(self.deadband_bps)}{suffix}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        close = bars["close"].astype(float).reset_index(drop=True)

        # Trailing log-return over the lookback window, ending at bar t-1.
        # Using log returns keeps the symmetry: sign(log(P_{t-1}/P_{t-1-L}))
        # equals sign(P_{t-1} / P_{t-1-L} - 1) exactly, but the log form
        # is numerically nicer when chaining across multi-asset legs.
        log_close = np.log(close.where(close > 0))
        # Shift(1) so the *end* of the lookback window is yesterday, never
        # today. The lookback covers bars [t-1-L, t-1].
        trailing = (log_close.shift(1) - log_close.shift(1 + self.lookback)).fillna(np.nan)

        # Convert the trailing return to a target state in {-1, 0, +1}.
        # Bars before the warmup completes (NaN trailing) are forced flat.
        deadband_frac = self.deadband_bps / 1e4
        target = pd.Series(0.0, index=close.index, dtype=float)
        target = target.mask(trailing > deadband_frac, 1.0)
        if self.allow_short:
            target = target.mask(trailing < -deadband_frac, -1.0)
        # Where trailing is NaN (warmup), force flat — explicit fill so a
        # later .mask comparison never sees a NaN.
        target = target.where(trailing.notna(), 0.0)

        # Translate state into the four event booleans. ``shift(1)`` of
        # the previous state with fill_value=0 means the first bar is
        # treated as transitioning out of "flat", so a long start would
        # fire long_entry on bar 0 — but bar 0 always has NaN trailing
        # and so target is always 0 there, so this is benign.
        prev = target.shift(1, fill_value=0.0)
        long_entries = (target > 0.5) & (prev <= 0.5)
        long_exits = (target <= 0.5) & (prev > 0.5)
        if self.allow_short:
            short_entries = (target < -0.5) & (prev >= -0.5)
            short_exits = (target >= -0.5) & (prev < -0.5)
        else:
            short_entries = pd.Series(False, index=close.index)
            short_exits = pd.Series(False, index=close.index)

        return Signal(
            long_entries=long_entries.astype(bool).reset_index(drop=True),
            long_exits=long_exits.astype(bool).reset_index(drop=True),
            short_entries=short_entries.astype(bool).reset_index(drop=True),
            short_exits=short_exits.astype(bool).reset_index(drop=True),
        )

    def target_state(self, bars: pd.DataFrame) -> pd.Series:
        """Expose the underlying {-1, 0, +1} state series.

        Convenience for portfolio-level harnesses that want to compose
        TSMOM positions with vol-targeted sizing across many legs without
        re-deriving them from the four event booleans.
        """
        close = bars["close"].astype(float).reset_index(drop=True)
        log_close = np.log(close.where(close > 0))
        trailing = log_close.shift(1) - log_close.shift(1 + self.lookback)
        deadband_frac = self.deadband_bps / 1e4
        state = pd.Series(0.0, index=close.index, dtype=float)
        state = state.mask(trailing > deadband_frac, 1.0)
        if self.allow_short:
            state = state.mask(trailing < -deadband_frac, -1.0)
        state = state.where(trailing.notna(), 0.0)
        state.name = self.name
        return state
