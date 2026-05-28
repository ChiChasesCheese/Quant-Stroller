"""Cointegration pairs trading — a market-neutral statistical-arbitrage strategy.

Economic thesis
---------------
Two securities driven by the same economic factor (same sector, same supply
chain, same demand shock) tend to move together. Their *price ratio* — or,
more precisely, the residual of one regressed on the other — is mean
reverting even though each leg individually random-walks. When the residual
(the "spread") stretches far from its recent mean we short the rich leg and
buy the cheap leg; when it snaps back we close. The position is constructed
dollar-neutral (long ~$1 of one leg, short ~$beta of the other), so the
common factor cancels and what is left is the idiosyncratic convergence.

References:

  - Gatev, Goetzmann & Rouwenhorst (2006), "Pairs Trading: Performance of a
    Relative-Value Arbitrage Rule." The canonical empirical study; documents
    a robust, low-market-beta excess return on US equities 1962-2002 using a
    distance rule on normalized prices.
  - Engle & Granger (1987), "Co-integration and Error Correction." The spread
    of a cointegrated pair is stationary by construction; trading it is a bet
    on the error-correction term reverting.
  - Avellaneda & Lee (2010), "Statistical Arbitrage in the US Equities
    Market." Formalizes the residual as an Ornstein-Uhlenbeck process and
    trades its z-score, which is exactly the rule implemented here.

Why this complements the existing book
--------------------------------------
Every strategy already in the repository — SMA crossover, Donchian trend,
cross-sectional / dual / risk-parity momentum, and even the regime-conditioned
Bollinger reversion — is *directional*: it is net long an asset and earns the
asset's risk premium plus timing. A dollar-neutral pair has, by construction,
near-zero exposure to the common factor (the market). Its return stream is
mechanically close to uncorrelated with a long book, so even a modest
stand-alone Sharpe earns a slot through diversification. This is the classic
hedge-fund use of stat-arb: an uncorrelated sleeve, not a return maximizer.

Input convention (NOTE — differs from the single-asset Strategy)
----------------------------------------------------------------
A pair needs two price series, so ``signals`` consumes a two-leg frame:

    columns = ["ts", "y", "x"]   # close prices of leg Y and leg X

``y`` is the "dependent" leg, ``x`` the "hedge" leg. The hedge ratio beta is
estimated by rolling OLS of ``y`` on ``x`` (on log prices). This is a
deliberate, documented schema; the single-asset OHLCV engines (VBTEngine,
BTEngine) cannot run a two-leg dollar-neutral book, so pairs are backtested
with the dedicated dollar-neutral P&L in ``research/pairs_trading_backtest.py``.

Signal construction (all causal)
--------------------------------
On log prices ``ly = log(y)``, ``lx = log(x)``:

  - beta_t  = rolling_cov(ly, lx, w) / rolling_var(lx, w), then **shifted one
    bar** so the hedge ratio used at t reflects only data through t-1.
  - spread_t = ly_t - beta_t * lx_t
  - z_t = (spread_t - mean_{t-1}(spread)) / std_{t-1}(spread)
    where the rolling mean / std over ``z_window`` are **shifted one bar**.

Only ``spread_t`` touches today's prices (the observation we act on); every
band it is compared against is built strictly from the past. This is the same
shift discipline used in ``bb_reversion.py`` and ``trend_following.py``.

State machine (uses the full long/short Signal):

      z <= -entry_z   →  +1  (spread cheap: long Y, short X)
      z >= +entry_z   →  -1  (spread rich: short Y, long X)
  while +1: exit when z >= -exit_z (reverted), stop when z <= -stop_z (diverged)
  while -1: exit when z <=  exit_z (reverted), stop when z >=  stop_z (diverged)
  either:  hard time-stop after ``max_hold`` bars.

``+1`` maps to ``long_entries`` / ``long_exits`` (long the *spread*); ``-1`` to
``short_entries`` / ``short_exits``. The downstream dollar-neutral engine reads
all four and translates "long spread" into long-Y/short-X leg orders.

What is intentionally not here
------------------------------
- Pair *selection* (which pairs cointegrate). That is a fitting decision and
  lives in the research backtest, done on the training window only, so the OOS
  test never sees the selection. The strategy object trades whatever pair it
  is handed.
- A Kalman-filtered time-varying beta. The rolling-OLS beta is a transparent,
  causal proxy; a Kalman beta is a documented next step.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt
import pandas as pd

from quant.strategy.base import Signal, Strategy

_REQUIRED_COLS = ("y", "x")


class PairsTrading(Strategy):
    """Z-score mean-reversion on the residual spread of a cointegrated pair."""

    def __init__(
        self,
        beta_window: int = 60,
        z_window: int = 30,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        max_hold: int = 30,
    ) -> None:
        """
        Args:
            beta_window: rolling window for the OLS hedge ratio (log prices).
            z_window: rolling window for the spread mean / std (the z-score).
            entry_z: open when ``|z| >= entry_z``. Larger = fewer, more extreme
                trades.
            exit_z: close when the spread has reverted to within ``exit_z`` of
                its mean. Must be ``< entry_z``. ``0`` exits exactly at the
                mean (more round-trips, more cost).
            stop_z: hard stop when ``|z| >= stop_z`` — the spread kept diverging,
                so the cointegration assumption is likely broken (a leg got
                acquired, a regime broke). ``0`` disables the stop. Must be
                ``> entry_z`` when enabled.
            max_hold: force-flat a position after this many bars even if it has
                not reverted; bounds the damage from a non-reverting spread.
                ``0`` disables the time stop.
        """
        if beta_window < 2:
            raise ValueError(f"beta_window must be >= 2, got {beta_window}")
        if z_window < 2:
            raise ValueError(f"z_window must be >= 2, got {z_window}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(f"exit_z ({exit_z}) must be < entry_z ({entry_z})")
        if stop_z < 0:
            raise ValueError(f"stop_z must be >= 0, got {stop_z}")
        if stop_z and stop_z <= entry_z:
            raise ValueError(f"stop_z ({stop_z}) must be > entry_z ({entry_z}) when enabled")
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        self.beta_window = int(beta_window)
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.max_hold = int(max_hold)
        self.name = (
            f"pairs_b{beta_window}_z{z_window}_e{entry_z:g}_x{exit_z:g}_s{stop_z:g}_h{max_hold}"
        )

    def frame(self, bars: pd.DataFrame) -> pd.DataFrame:
        """Causal diagnostics: beta, spread, z-score and the position state.

        Exposed (rather than buried in ``signals``) so the dollar-neutral
        backtest can hedge with the *same* causal beta the signal used, and so
        unit tests can assert on the intermediate series. Returns a frame
        indexed 0..n-1 with columns ``[beta, spread, z, state]``.
        """
        missing = [c for c in _REQUIRED_COLS if c not in bars.columns]
        if missing:
            raise ValueError(f"PairsTrading expects columns {_REQUIRED_COLS}; missing {missing}")

        y = bars["y"].astype(float).reset_index(drop=True)
        x = bars["x"].astype(float).reset_index(drop=True)
        n = len(y)

        # Log prices: the residual of a cointegrated pair is stationary in logs,
        # and a log spread is symmetric in the two legs' percentage moves.
        ly = np.log(y.where(y > 0))
        lx = np.log(x.where(x > 0))

        # Causal rolling-OLS hedge ratio. cov/var share ddof, so it cancels.
        cov = ly.rolling(self.beta_window).cov(lx)
        var = lx.rolling(self.beta_window).var()
        beta = (cov / var.replace(0.0, np.nan)).shift(1)

        spread = ly - beta * lx
        mu = spread.rolling(self.z_window).mean().shift(1)
        sd = spread.rolling(self.z_window).std(ddof=0).shift(1)
        z = (spread - mu) / sd.replace(0.0, np.nan)

        state = self._run_state_machine(z.to_numpy())

        return pd.DataFrame(
            {
                "beta": beta.to_numpy(),
                "spread": spread.to_numpy(),
                "z": z.to_numpy(),
                "state": state,
            },
            index=range(n),
        )

    def _run_state_machine(self, z: npt.NDArray[np.float64]) -> npt.NDArray[np.float64]:
        """Walk the z-score once, emitting +1 / -1 / 0 positions.

        Path-dependent (the holding clock and stop reset on each exit), so this
        is an explicit O(n) loop — the only non-vectorized part, mirroring the
        time-stop loop in ``bb_reversion``.
        """
        n = len(z)
        state = np.zeros(n, dtype=float)
        pos = 0
        held = 0
        for t in range(n):
            zt = z[t]
            if not np.isfinite(zt):
                # Warm-up / data gap: cannot evaluate the band → force flat.
                pos = 0
                held = 0
                state[t] = 0.0
                continue
            if pos == 0:
                if zt <= -self.entry_z:
                    pos = 1
                    held = 1
                elif zt >= self.entry_z:
                    pos = -1
                    held = 1
            elif pos == 1:  # long spread; entered with z very negative
                held += 1
                reverted = zt >= -self.exit_z
                stopped = self.stop_z > 0 and zt <= -self.stop_z
                timed_out = self.max_hold > 0 and held > self.max_hold
                if reverted or stopped or timed_out:
                    pos = 0
                    held = 0
            else:  # pos == -1; short spread; entered with z very positive
                held += 1
                reverted = zt <= self.exit_z
                stopped = self.stop_z > 0 and zt >= self.stop_z
                timed_out = self.max_hold > 0 and held > self.max_hold
                if reverted or stopped or timed_out:
                    pos = 0
                    held = 0
            state[t] = float(pos)
        return state

    def signals(self, bars: pd.DataFrame) -> Signal:
        state = self.frame(bars)["state"].to_numpy()
        prev = np.concatenate([[0.0], state[:-1]])
        idx = pd.RangeIndex(len(state))
        long_entries = pd.Series((state == 1.0) & (prev != 1.0), index=idx)
        long_exits = pd.Series((prev == 1.0) & (state != 1.0), index=idx)
        short_entries = pd.Series((state == -1.0) & (prev != -1.0), index=idx)
        short_exits = pd.Series((prev == -1.0) & (state != -1.0), index=idx)
        return Signal(
            long_entries=long_entries.astype(bool),
            long_exits=long_exits.astype(bool),
            short_entries=short_entries.astype(bool),
            short_exits=short_exits.astype(bool),
        )
