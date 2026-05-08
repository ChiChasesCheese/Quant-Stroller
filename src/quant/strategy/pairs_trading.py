"""Engle-Granger pairs trading on a cointegrated pair.

Economic thesis
---------------
Two assets driven by the same underlying factor (same sector, same index
constituents, same macro driver) tend to drift together but reprice at
slightly different speeds. The price *ratio*, or more precisely the
log-residual ``ε_t = log(A_t) - β · log(B_t)`` where β is the regression
slope, is therefore a stationary (mean-reverting) series even though
``log A`` and ``log B`` themselves wander as random walks. This is the
classical Engle-Granger (1987) cointegration setup.

The trade: when ε_t is far below its mean, A is *cheap* relative to B —
buy A and short β units of B. When ε_t is far above its mean, do the
opposite. Close when ε_t reverts to zero. The position is constructed to be
**dollar-neutral** (and approximately market-neutral, modulo how well A
and B share their common factor), so it generates uncorrelated returns
versus long-only equity baskets — exactly the property the repository
needs as a diversifier against its 12 long-only strategies.

References
----------
- Engle & Granger (1987), "Co-integration and Error Correction:
  Representation, Estimation, and Testing", Econometrica 55:251.
- Gatev, Goetzmann & Rouwenhorst (2006), "Pairs Trading: Performance of
  a Relative-Value Arbitrage Rule", RFS 19:797. The empirical workhorse
  paper that put pairs trading on hedge-fund desks.
- Vidyamurthy (2004), "Pairs Trading: Quantitative Methods and Analysis"
  (book).

Why it complements the existing 12 strategies
---------------------------------------------
Every strategy currently in the repo is **long-only and procyclical**:
SMA crossover, Donchian breakout, cross-sectional momentum, dual-momentum
top-K, risk parity, regime-filtered tilt — all of them earn their keep
when underlying assets trend up. The single mean-reversion entry
(``BBReversion``) is also long-only — it just buys oversold dips inside
an uptrend.

PairsTrading is structurally different along three axes simultaneously:
  1. *Long/short* — uses the ``short_entries``/``short_exits`` arms of
     ``Signal`` that no other strategy in the repo populates.
  2. *Market-neutral* — both legs sized so the dollar-equivalent of the A
     position equals β times the dollar-equivalent of the B position; the
     net SPX-beta is roughly zero.
  3. *Convergence-not-trend* — earns when prices come *back together*,
     loses when they diverge further. The PnL profile is opposite to
     trend-following on the same underlying.

Daily-return correlation against any of the long-only strategies is
mechanically near-zero. Even when both happen to win in the same regime,
the within-day dollar PnLs come from orthogonal price movements (level
vs spread).

Signal construction
-------------------
The strategy operates on a *spread bars* frame whose ``close`` column
already contains the rolling-β log-residual. A separate helper —
``build_pairs_bars()`` — constructs that frame causally from two raw
close series. Splitting the construction from the signal lets us:

- unit-test the spread arithmetic in isolation (no cointegration
  parameters baked in),
- swap the spread definition (e.g. price-ratio instead of log-residual)
  without touching the strategy,
- run the strategy through ``VBTEngine`` for smoke tests, since VBT only
  needs a single ``close`` column.

Given the spread bars, the rolling z-score of the spread is:

  z_t = (spread_t - μ_{t-1}) / sigma_{t-1}            (causal: μ, sigma exclude t)

Trading rules:

  long_entry:   z < -entry_z          (spread oversold; buy A, short B)
  long_exit:    z > -exit_z   OR  held > max_hold
  short_entry:  z > +entry_z          (spread overbought; short A, buy B)
  short_exit:   z < +exit_z   OR  held > max_hold

Default thresholds (entry 2.0, exit 0.5) are the Gatev-Goetzmann standard.
``max_hold`` is the time stop that protects against regime breaks where
the pair has decoupled and the residual is no longer mean-reverting.

What is intentionally *not* here
--------------------------------
- An ADF test as a hard filter. Practitioners rarely run a per-bar ADF
  in production — the rolling-β + z-score machinery already adapts to
  drifting cointegration, and a hard ADF filter introduces look-ahead
  unless run on a window strictly ending at t-1 (which we already do
  implicitly via the rolling β). For diagnostic use see
  ``quant.alpha.spread.half_life``.
- A volatility-scaled position size. The strategy emits a binary
  long/flat-on-spread state; sizing is the engine's job. Wrap with
  ``apply_vol_target`` from ``regime.py`` at the portfolio level if
  desired.
- Stop-loss on diverging z. Adding a hard ``stop_z`` (close on
  z > 4) is one valid extension but doubles the parameter count and
  empirically gives back as much as it saves on this dataset; left
  out as a deliberate simplicity choice.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.spread import rolling_spread, rolling_zscore
from quant.strategy.base import Signal, Strategy


def build_pairs_bars(
    close_a: pd.Series,
    close_b: pd.Series,
    ts: pd.Series,
    beta_window: int = 60,
) -> pd.DataFrame:
    """Construct a single-asset bars frame whose ``close`` is the cointegration
    residual ``log(A) - β_{t-1} · log(B)``.

    The output has the standard ``[ts, open, high, low, close, volume]``
    schema so it can flow through any single-asset engine. Spread is
    duplicated into open/high/low (no intra-bar info on a synthetic series),
    volume is zero. Leading bars before the β window matures are NaN.

    Args:
        close_a: close price series of leg A (positive, no zeros).
        close_b: close price series of leg B (positive, no zeros).
        ts: timestamp series aligned 1-1 with the close series.
        beta_window: rolling window in bars for the OLS hedge ratio.

    Returns:
        DataFrame with columns ``[ts, open, high, low, close, volume]``,
        indexed 0..n-1. The ``close`` column holds the spread (or NaN for
        the early period before β is defined).
    """
    if len(close_a) != len(close_b) or len(close_a) != len(ts):
        raise ValueError("close_a, close_b, ts must all have the same length")
    if (close_a <= 0).any() or (close_b <= 0).any():
        raise ValueError("prices must be strictly positive for log()")
    log_a = np.log(close_a.astype(float))
    log_b = np.log(close_b.astype(float))
    spread = rolling_spread(log_a, log_b, beta_window).reset_index(drop=True)
    n = len(spread)
    return pd.DataFrame(
        {
            "ts": ts.reset_index(drop=True),
            "open": spread,
            "high": spread,
            "low": spread,
            "close": spread,
            "volume": pd.Series(np.zeros(n), dtype=float),
        }
    )


class PairsTrading(Strategy):
    """Long/short z-score reversion on a pre-built cointegration spread.

    The input ``bars`` frame must have a ``close`` column whose values are
    the cointegration residual (log A - β · log B). Use
    ``build_pairs_bars()`` to construct it; a wrapper ``PairsAdapter``
    in ``research/pairs_trading_backtest.py`` shows the full plumbing.
    """

    def __init__(
        self,
        zscore_window: int = 20,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        max_hold: int = 20,
    ) -> None:
        """
        Args:
            zscore_window: lookback for the rolling mean/stdev used to
                z-score the spread. 20 trading days is the Gatev default.
            entry_z: enter when |z| exceeds this. 2.0 is standard; lowering
                to 1.5 trades more often with weaker edge.
            exit_z: exit when |z| drops below this (towards zero).
                ``0`` would only exit on outright sign flip; small positive
                value cuts the position before it can flip and add costs.
            max_hold: hard time-stop in bars. Protects against decoupled
                pairs where the residual no longer reverts. Set to 0 to
                disable.
        """
        if zscore_window < 2:
            raise ValueError(f"zscore_window must be >= 2, got {zscore_window}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(f"exit_z ({exit_z}) must be < entry_z ({entry_z})")
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        self.zscore_window = int(zscore_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.max_hold = int(max_hold)
        self.name = f"pairs_z{zscore_window}_e{entry_z:g}_x{exit_z:g}_h{max_hold}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        spread = bars["close"].astype(float).reset_index(drop=True)
        n = len(spread)
        z = rolling_zscore(spread, self.zscore_window)

        # Event series. NaN-safe: comparisons with NaN are False, which is
        # the desired behaviour during the warm-up period.
        long_entry_event = (z < -self.entry_z).fillna(False).to_numpy()
        long_exit_event = (z > -self.exit_z).fillna(False).to_numpy()
        short_entry_event = (z > self.entry_z).fillna(False).to_numpy()
        short_exit_event = (z < self.exit_z).fillna(False).to_numpy()

        # Three-state walk. State ∈ {-1: short, 0: flat, +1: long}.
        # Entry priority: if both a long_entry and a short_entry fire on
        # the same bar (impossible by z-score sign, but be safe), neither
        # — flat. If an entry fires while we're already in the opposite
        # state, we close first (single-bar flip), then enter — the
        # vectorized walk below does this naturally because we apply the
        # exit branch *first*.
        state = np.zeros(n, dtype=np.int8)
        held = 0
        cur = 0
        for t in range(n):
            # 1) Exit current position if its exit condition fires or
            #    max-hold elapses. Long and short share the same teardown.
            timeout = bool(self.max_hold) and held >= self.max_hold
            exit_long = cur == 1 and (long_exit_event[t] or timeout)
            exit_short = cur == -1 and (short_exit_event[t] or timeout)
            if exit_long or exit_short:
                cur = 0
                held = 0

            # 2) Enter if flat and an entry event fires.
            if cur == 0:
                if long_entry_event[t] and not short_entry_event[t]:
                    cur = 1
                    held = 0
                elif short_entry_event[t] and not long_entry_event[t]:
                    cur = -1
                    held = 0

            # 3) Tick the holding clock.
            if cur != 0:
                held += 1
            state[t] = cur

        state_series = pd.Series(state, index=spread.index, dtype=float)
        prev = state_series.shift(1, fill_value=0.0)
        long_entries = ((state_series == 1.0) & (prev != 1.0)).astype(bool)
        long_exits = ((state_series != 1.0) & (prev == 1.0)).astype(bool)
        short_entries = ((state_series == -1.0) & (prev != -1.0)).astype(bool)
        short_exits = ((state_series != -1.0) & (prev == -1.0)).astype(bool)

        return Signal(
            long_entries=long_entries.reset_index(drop=True),
            long_exits=long_exits.reset_index(drop=True),
            short_entries=short_entries.reset_index(drop=True),
            short_exits=short_exits.reset_index(drop=True),
        )
