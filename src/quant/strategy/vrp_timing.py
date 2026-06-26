"""VRP regime timing: long when variance risk premium is rich, flat when it collapses.

Why this is not yet another momentum / mean-reversion strategy
--------------------------------------------------------------
Every standalone strategy already on ``main`` is either procyclical
(``trend_following``, ``sma_crossover``, ``cs_momentum``, ``dual_momentum*``,
``risk_parity``, ``momentum_tilted_rp``, ``topk_momentum_rp``,
``universal_rp``, ``regime``) or short-horizon mean-revert
(``bb_reversion``, ``grid``). None of them trade on an *implied vs realized*
wedge. ``VRPTiming`` is the first signal in the repo that uses VIX as
information (the repo had it in test fixtures but never traded on it).

Mechanism
---------
The Bollerslev-Tauchen-Zhou (2009) result, replicated in dozens of
follow-on papers: when implied variance from index options sits well above
recent realized variance, investors are overpaying for downside insurance
and the seller of that insurance is well compensated. Going long the
equity index during high-VRP regimes captures the premium. When VRP
collapses (realized vol catches up to implied — typically *before*
further drawdowns), the strategy goes flat.

The same wedge is a global risk-regime indicator. Brunnermeier-Nagel-
Pedersen (2009) and Lustig-Roussanov-Verdelhan (2011) show carry and
risk-on FX positions earn their premium in high-VIX/VRP regimes and crash
when VRP collapses. So the same {long, flat} timing rule, with the *same
global signal*, is sensible on procyclical FX legs (AUD, EUR) as on the
US equity index.

Signal pipeline
---------------
The caller passes a pre-computed VRP series (produced by ``VRPFactor`` —
or by any other Factor that yields a real-valued signal). The strategy
itself does three things, all strictly causal:

  1. Reindex the signal onto the bars' timestamps with forward-fill.
  2. Rolling z-score over ``norm_window`` days (default 252) — turns the
     raw variance wedge into a regime-normalized number robust to the
     long secular decline in vol levels.
  3. Hysteresis state machine: enter long when z >= ``entry_z``, exit to
     flat when z <= ``exit_z``. The gap between the two avoids whipsaw
     around the threshold.

The standardized signal is then ``shift(1)``-ed before producing
entry/exit booleans — today's position can only respond to yesterday's
close-time information. (This is the same shift discipline applied in
``bb_reversion`` and ``trend_following``.)

What is intentionally *not* here
--------------------------------
- Continuous position sizing. The repo's ``Strategy`` ABC and the VBT
  engine consume binary long/flat entries. Continuous vol-targeting is
  a portfolio-engine concern, not a strategy concern.
- A short leg. The collapse-VRP regime is *low expected return*, not
  *negative expected return* — going short into a panic is a different
  trade with materially worse skew. We stay flat.
- Asset-specific signal calibration. The same signal series is used
  across all underlyings; the strategy is asset-agnostic and the
  variation between assets comes from their own returns under the
  shared regime call.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class VRPTiming(Strategy):
    """Regime-timed long/flat exposure driven by a variance-risk-premium signal."""

    def __init__(
        self,
        signal: pd.Series,
        norm_window: int = 252,
        entry_z: float = 0.0,
        exit_z: float = -0.5,
    ) -> None:
        """
        Args:
            signal: real-valued signal indexed by UTC timestamps (typically
                the output of ``VRPFactor`` for some VIX + RV combination).
                Higher values must mean "richer insurance premium / more
                risk-on regime."
            norm_window: rolling window (days) for the in-sample z-score
                standardization of the signal. 252 ≈ one trading year.
            entry_z: long entry threshold on the standardized signal.
                Default 0.0 — enter when VRP is above its trailing 1y mean.
            exit_z: exit-to-flat threshold; must be < ``entry_z``. The gap
                is hysteresis: it prevents thrashing when the standardized
                signal oscillates around the entry threshold.
        """
        if norm_window < 2:
            raise ValueError(f"norm_window must be >= 2, got {norm_window}")
        if exit_z >= entry_z:
            raise ValueError(f"exit_z ({exit_z}) must be < entry_z ({entry_z}) for hysteresis")
        if not isinstance(signal, pd.Series):
            raise TypeError(f"signal must be a pd.Series, got {type(signal)}")
        if not isinstance(signal.index, pd.DatetimeIndex):
            raise ValueError("signal must be indexed by DatetimeIndex")
        sig = signal.astype(float).sort_index()
        if sig.index.tz is None:
            sig = sig.tz_localize("UTC")
        self._signal = sig
        self.norm_window = int(norm_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.name = f"vrp_timing_{norm_window}_{entry_z:g}_{exit_z:g}"

    def signals(self, bars: pd.DataFrame) -> Signal:
        if "ts" not in bars.columns:
            raise ValueError("bars DataFrame missing 'ts' column")
        ts = pd.DatetimeIndex(bars["ts"])
        if ts.tz is None:
            ts = ts.tz_localize("UTC")

        sig = self._signal.reindex(ts, method="ffill")
        mu = sig.rolling(self.norm_window).mean()
        sd = sig.rolling(self.norm_window).std(ddof=0).replace(0.0, np.nan)
        z = (sig - mu) / sd
        z_lagged = z.shift(1)

        long_enter = (z_lagged >= self.entry_z).fillna(False)
        long_flat = (z_lagged <= self.exit_z).fillna(False)

        n = len(bars)
        state_events = pd.Series(np.nan, index=range(n), dtype=float)
        enter_arr = long_enter.to_numpy()
        flat_arr = long_flat.to_numpy()
        state_arr = state_events.to_numpy()
        for i in range(n):
            if enter_arr[i]:
                state_arr[i] = 1.0
            elif flat_arr[i]:
                state_arr[i] = 0.0
        state = pd.Series(state_arr, index=range(n)).ffill().fillna(0.0)

        prev = state.shift(1, fill_value=0.0)
        entries = (state >= 0.5) & (prev < 0.5)
        exits = (state < 0.5) & (prev >= 0.5)

        return Signal(
            long_entries=entries.astype(bool).reset_index(drop=True),
            long_exits=exits.astype(bool).reset_index(drop=True),
        )

    def state(self, bars: pd.DataFrame) -> pd.Series:
        """Return the binary {0,1} long-state series — useful for research
        harnesses that compute strategy returns directly rather than going
        through the VBT/BT engines.

        The state at index i is what position is *held over bar i* given
        all information up to and including bar i-1.
        """
        sig_pair = self.signals(bars)
        entries = sig_pair.long_entries.to_numpy()
        exits = sig_pair.long_exits.to_numpy()
        n = len(bars)
        state = np.zeros(n, dtype=float)
        held = 0.0
        for i in range(n):
            if entries[i]:
                held = 1.0
            elif exits[i]:
                held = 0.0
            state[i] = held
        return pd.Series(state, index=bars.index, name=f"{self.name}_state")
