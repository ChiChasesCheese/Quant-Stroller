"""Engle-Granger pairs trading on two cointegrated assets.

Economic thesis
---------------
Two assets that share a common stochastic trend (cointegrated) move
together in the long run even though they wander individually. Their
*linear combination* — the "spread" — is stationary. When the spread
deviates far from its rolling mean it is statistically expected to
revert, regardless of whether the joint trend is up, down, or sideways.

Why this complements every directional strategy already in the repo
-------------------------------------------------------------------
Every strategy already on ``main`` makes a *directional* bet — trend
following, dual momentum, cross-sectional momentum, Bollinger reversion,
risk-parity-weighted longs. They all earn their P&L from the level of
one asset. Pairs-cointegration trades the *difference* between two assets:
each leg has the same beta exposure to the joint drift, so the net
portfolio is by construction first-order market-neutral. The alpha
source is convergence of the spread, not the direction of either leg.

That means the equity curve is mechanically near-orthogonal to every
existing strategy in the repo. Even a modest stand-alone Sharpe earns
its slot through diversification — exactly the gap criterion 2 of the
agent brief is asking the next strategy to fill.

References:
  - Engle, R. F. & Granger, C. W. J. (1987). "Co-Integration and Error
    Correction: Representation, Estimation, and Testing." *Econometrica.*
    The two-step procedure used below: OLS hedge ratio, then test the
    residuals for stationarity (in our backtest harness, not inline).
  - Gatev, Goetzmann & Rouwenhorst (2006). "Pairs Trading: Performance
    of a Relative-Value Arbitrage Rule." *Review of Financial Studies.*
    Documents Sharpe > 1 with low equity-market correlation on US
    equities 1962-2002 using a 2sigma open / 0sigma close rule.
  - Vidyamurthy (2004). "Pairs Trading: Quantitative Methods and Analysis."
    Practitioner reference for hedge-ratio estimation and trade design.

Signal semantics — the SPREAD is the synthetic asset being traded
-----------------------------------------------------------------
``bars`` here is *not* an OHLCV frame in the usual sense. It must contain
two price columns named ``a`` and ``b``. The returned ``Signal`` describes
positions on the *spread* ``s_t = a_t - beta_{t-1} * b_t``:

  - ``long_entries[t]``   : open a long-spread position (long A, short beta*B).
  - ``long_exits[t]``     : close an existing long-spread position.
  - ``short_entries[t]``  : open a short-spread position (short A, long beta*B).
  - ``short_exits[t]``    : close an existing short-spread position.

The backtest harness that consumes this Signal is responsible for
sizing the two legs — typically dollar-neutral with leg weights
``+1`` on A and ``-beta_{t-1}`` on B.

Causality discipline
--------------------
Every quantity used at bar ``t`` is computed only from data up to ``t-1``:

  - ``beta_t`` is the OLS slope estimated on
    ``(a[t-1-w_beta : t-1], b[t-1-w_beta : t-1])``  → ``rolling().shift(1)``.
  - ``mu_t`` and ``sigma_t`` of the spread are rolling stats up to ``t-1``,
    so the z-score ``z_t = (s_t - mu_t)/sigma_t`` uses today's spread
    against *yesterday's* rolling moments. (If we built ``mu`` and
    ``sigma`` from a window that already contains ``s_t``, an outlier
    spread would silently dampen its own z-score — a subtle form
    of look-ahead.)

The fact that ``s_t`` itself uses today's prices is fine: the trader
*observes* today's close and acts at the close. What we cannot do is
fit the hedge ratio with today's data and apply it to today's spread
— the rolling-OLS shift is the guard against that.

Why three exits (band, hard stop, time stop)
--------------------------------------------
1. **Band exit** (``z`` crosses back inside ``exit_z``) is the textbook
   convergence trade. Gatev-Goetzmann-Rouwenhorst use ``exit_z = 0``;
   we default to ``0.5`` because a slightly tighter exit cuts the
   long tail of slow-bleed positions without giving back much edge.
2. **Hard stop** (``|z| > stop_z``) covers the catastrophic case where
   cointegration has structurally broken (e.g. policy shock, takeover,
   currency-peg break). Without it, a single fold can wipe years of
   compounding. ``stop_z = 4.0`` is the classic 2x the entry threshold.
3. **Time stop** (``max_hold`` bars) covers the slow case: spread has
   not breached the hard stop but is grinding sideways at extreme z,
   tying up capital. ``max_hold = 30`` approx 6 weeks of trading days,
   matched to the half-life implied by ``z_window = 30``.

All three are mandatory in production pairs systems; without any one
of them the strategy has unbounded downside on a single bad pair.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


def _rolling_hedge_ratio(a: pd.Series, b: pd.Series, window: int) -> pd.Series:
    """Rolling OLS slope of ``a`` on ``b`` (no intercept), strictly causal.

    beta_t = sum a_i b_i / sum b_i^2 over the window ending at ``t``. We omit
    an intercept because both series are prices on the same dollar
    scale and we are not regressing against an offset; this also keeps
    the regression unitless under simple scaling.

    Returns a Series aligned on ``a.index`` whose values are
    ``NaN`` until the window fills.
    """
    if window < 2:
        raise ValueError(f"hedge-ratio window must be >= 2, got {window}")
    ab = (a * b).rolling(window).sum()
    bb = (b * b).rolling(window).sum()
    beta = ab / bb.replace(0.0, np.nan)
    return beta


class PairsCointegration(Strategy):
    """Engle-Granger cointegration pairs trade on a single asset pair.

    Args:
        beta_window: rolling window (bars) for the hedge-ratio OLS.
            60 approx 3 months daily — long enough for stable beta, short enough
            to track slow regime drift. Must be >= 2.
        z_window: rolling window (bars) for the z-score mean/std.
            30 approx 6 weeks — typical mean-reversion half-life on FX and
            equity pair spreads. Must be >= 2.
        entry_z: absolute z-score that opens a fresh position. ``2.0`` is
            the Gatev-Goetzmann-Rouwenhorst convention.
        exit_z: absolute z-score that closes the position once the spread
            has reverted partway. ``0.5`` — slightly tighter than the
            classic ``0`` to reduce slow-bleed exposure.
        stop_z: hard-stop absolute z-score; assumed cointegration break.
            ``4.0`` = 2x entry. Must be > ``entry_z``.
        max_hold: max bars a position may be open. ``0`` disables.
        min_periods: minimum bars before the strategy will trade. Defaults
            to ``max(beta_window, z_window) + 1`` — the first bar with a
            valid, fully-formed signal.
    """

    name: str = "pairs_coint"

    def __init__(
        self,
        beta_window: int = 60,
        z_window: int = 30,
        entry_z: float = 2.0,
        exit_z: float = 0.5,
        stop_z: float = 4.0,
        max_hold: int = 30,
        min_periods: int | None = None,
    ) -> None:
        if beta_window < 2:
            raise ValueError(f"beta_window must be >= 2, got {beta_window}")
        if z_window < 2:
            raise ValueError(f"z_window must be >= 2, got {z_window}")
        if entry_z <= 0:
            raise ValueError(f"entry_z must be > 0, got {entry_z}")
        if exit_z < 0:
            raise ValueError(f"exit_z must be >= 0, got {exit_z}")
        if exit_z >= entry_z:
            raise ValueError(
                f"exit_z ({exit_z}) must be < entry_z ({entry_z}); otherwise "
                "the strategy would close as soon as it opened."
            )
        if stop_z <= entry_z:
            raise ValueError(
                f"stop_z ({stop_z}) must be > entry_z ({entry_z}) so it gates a tail event."
            )
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        self.beta_window = int(beta_window)
        self.z_window = int(z_window)
        self.entry_z = float(entry_z)
        self.exit_z = float(exit_z)
        self.stop_z = float(stop_z)
        self.max_hold = int(max_hold)
        self.min_periods = (
            int(min_periods)
            if min_periods is not None
            else max(self.beta_window, self.z_window) + 1
        )
        self.name = (
            f"pairs_coint_b{self.beta_window}_z{self.z_window}"
            f"_e{self.entry_z:g}_x{self.exit_z:g}_s{self.stop_z:g}_h{self.max_hold}"
        )

    def compute_spread(self, bars: pd.DataFrame) -> pd.DataFrame:
        """Return a frame with [beta, spread, mu, sigma, z] aligned on bars.

        Exposed as a public method so the validation harness and tests can
        introspect the same quantities the state machine sees.
        """
        if "a" not in bars.columns or "b" not in bars.columns:
            raise KeyError(
                "PairsCointegration expects bars with columns 'a' and 'b' "
                "(the two leg prices); OHLCV columns are not used."
            )
        a = bars["a"].astype(float).reset_index(drop=True)
        b = bars["b"].astype(float).reset_index(drop=True)
        beta_t = _rolling_hedge_ratio(a, b, self.beta_window).shift(1)
        spread = a - beta_t * b
        mu = spread.rolling(self.z_window).mean().shift(1)
        sigma = spread.rolling(self.z_window).std(ddof=0).shift(1)
        z = (spread - mu) / sigma.replace(0.0, np.nan)
        return pd.DataFrame({"beta": beta_t, "spread": spread, "mu": mu, "sigma": sigma, "z": z})

    def signals(self, bars: pd.DataFrame) -> Signal:
        diag = self.compute_spread(bars)
        z = diag["z"].to_numpy()
        n = len(z)

        long_entries = np.zeros(n, dtype=bool)
        long_exits = np.zeros(n, dtype=bool)
        short_entries = np.zeros(n, dtype=bool)
        short_exits = np.zeros(n, dtype=bool)

        # Position state: +1 = long spread, -1 = short spread, 0 = flat.
        # Walk forward once. The state is path-dependent (open / close
        # transitions resolve relative to the prior state and the
        # holding clock), so this O(n) loop is unavoidable.
        state = 0
        held = 0
        for t in range(n):
            zt = z[t]
            if t < self.min_periods or not np.isfinite(zt):
                continue

            if state == 0:
                # Flat — look for an entry. Hard-stop region is treated as
                # "no trade" rather than "entry into a known break": if
                # |z| has already blown past stop_z, the cointegration
                # assumption is too suspect to fade.
                if abs(zt) >= self.stop_z:
                    continue
                if zt <= -self.entry_z:
                    long_entries[t] = True
                    state = 1
                    held = 1
                elif zt >= self.entry_z:
                    short_entries[t] = True
                    state = -1
                    held = 1
            elif state == 1:
                # Long spread is open. Exit when spread mean-reverts past
                # the exit threshold from below, blows past the hard stop,
                # or hits the time stop.
                time_stop = self.max_hold > 0 and held >= self.max_hold
                if (zt >= -self.exit_z) or (zt <= -self.stop_z) or time_stop:
                    long_exits[t] = True
                    state = 0
                    held = 0
                else:
                    held += 1
            else:  # state == -1
                time_stop = self.max_hold > 0 and held >= self.max_hold
                if (zt <= self.exit_z) or (zt >= self.stop_z) or time_stop:
                    short_exits[t] = True
                    state = 0
                    held = 0
                else:
                    held += 1

        idx = pd.RangeIndex(n)
        return Signal(
            long_entries=pd.Series(long_entries, index=idx, name="long_entries"),
            long_exits=pd.Series(long_exits, index=idx, name="long_exits"),
            short_entries=pd.Series(short_entries, index=idx, name="short_entries"),
            short_exits=pd.Series(short_exits, index=idx, name="short_exits"),
        )
