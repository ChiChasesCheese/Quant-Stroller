"""Ornstein-Uhlenbeck mean-reversion on a single price-like series.

Economic thesis
---------------
Many financial time series are short-run mean-reverting around a slowly-
drifting equilibrium. Three settings where this is reliable:

  - **Cointegrated equity spreads** (e.g. AAPL vs MSFT, KO vs PEP). After a
    regression hedge, the residual spread is stationary by construction
    (Engle-Granger 1987). Once a spread deviates from zero, it tends to
    snap back at a measurable speed.
  - **FX cross-rates and FX pair spreads**: Engel-Hamilton (1990), Mark
    (1995). PPP-anchored mean reversion is slow over short windows but
    detectable.
  - **Volatility indices** (VIX): canonically mean-reverting; see
    Dotsis-Psychoyios-Skiadopoulos (2007) for explicit OU fits.

We model the candidate series ``S`` as an Ornstein-Uhlenbeck process:

  dS_t = theta * (mu - S_t) * dt + sigma * dW_t

Discretized one-bar:

  delta_S_t = a + b * S_{t-1} + eps_t,   where  b = -theta,  a = theta * mu

Both ``theta`` (mean-reversion speed) and ``mu`` (long-run equilibrium) are
estimated by rolling OLS over the most recent ``fit_window`` bars. The
fitted half-life is

  half_life = -ln 2 / ln(1 + b)

which is only finite-positive when b is in (-1, 0). We gate every signal
on ``half_life`` lying in a literature-plausible range -- series that
don't actually mean-revert get filtered out at the fit step. This is the
substantive difference vs Bollinger-band reversion: BB trades any series
whose realised stdev is large; OU trades only series whose AR(1)
coefficient says reversion exists.

Signal construction (causal)
----------------------------
At every bar ``t`` we use parameters fitted on the window ending at
``t-1`` (``shift(1)`` discipline, as in ``trend_following.py``):

  z_t = (S_t - mu_hat_{t-1}) / sigma_eq_{t-1}

  long_entry  : z_t < -z_entry  AND  half_life in [min, max]
  long_exit   : z_t >= -z_exit  OR   held >= max_hold
  short_entry : z_t > +z_entry  AND  half_life in [min, max]
  short_exit  : z_t <=  z_exit  OR   held >= max_hold

``sigma_eq`` is the **stationary** stdev of the AR(1), not the raw
rolling stdev of S; for slowly-reverting series the two diverge
meaningfully.

The signal stream emits both ``long_*`` and ``short_*`` (the ``Signal``
dataclass supports both). The VBT engine in this repo runs long-only, so
short signals are exposed for pair-trading harnesses that account for
them explicitly -- see ``research/ou_reversion_backtest.py``.

What this is, and isn't
-----------------------
- It IS a single-series mean-reversion strategy with an explicit
  mean-reversion-speed gate. Apply it to log-prices for single-asset
  reversion, or to a pre-computed cointegrated spread for pairs trading.
- It is NOT a cointegration test (no ADF / no p-value). The half-life
  gate is a coarse-but-causal proxy -- much cheaper, no scipy dep, and
  doesn't blow up the rolling fit cost.
- It does NOT size positions by z-score magnitude. Threshold entry, flat
  exit, fixed gross exposure. Vol-scaling is a portfolio-level concern;
  apply it via ``apply_vol_target`` from ``regime.py`` if wanted.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class OUReversion(Strategy):
    """Ornstein-Uhlenbeck mean reversion with a half-life sanity gate.

    Parameters
    ----------
    fit_window:
        Rolling OLS window for the OU parameters. Default 60 bars
        (~3 trading months for daily data). Below 30 the fit is noisy;
        above 250 the assumption of constant theta/mu is doubtful.
    z_entry:
        |z-score| threshold for entry. 2.0 corresponds to a 1-in-22
        breach for a Gaussian -- strict enough to filter chop.
    z_exit:
        |z-score| threshold for exit. Default 0.0 (revert to equilibrium).
        Setting > 0 banks some of the reversion early; setting < 0 rides
        the move through the mean to a symmetric overshoot.
    min_halflife, max_halflife:
        Half-life sanity gate in bars. Default [5, 60] for daily data.
        Below 5 is so fast the bar-resolution can't capture it; above 60
        is so slow the trade ties up capital indefinitely.
    max_hold:
        Hard time stop. Position closes after ``max_hold`` bars even if
        reversion has not happened. 0 disables.
    use_log:
        Apply ``log()`` to the input ``close`` before fitting. Set False
        when fitting on a pre-computed spread (which may be negative);
        set True (default) for raw price levels.

    Notes
    -----
    All rolling stats use ``shift(1)``, so the parameters at bar ``t``
    are computed from data ending at ``t-1``. That keeps the signal
    strictly causal -- see ``test_no_lookahead``.
    """

    def __init__(
        self,
        fit_window: int = 60,
        z_entry: float = 2.0,
        z_exit: float = 0.0,
        min_halflife: float = 5.0,
        max_halflife: float = 60.0,
        max_hold: int = 30,
        use_log: bool = True,
    ) -> None:
        if fit_window < 10:
            raise ValueError(f"fit_window must be >= 10, got {fit_window}")
        if z_entry <= 0:
            raise ValueError(f"z_entry must be > 0, got {z_entry}")
        if z_exit < 0:
            raise ValueError(f"z_exit must be >= 0, got {z_exit}")
        if z_exit >= z_entry:
            raise ValueError(
                f"z_exit ({z_exit}) must be < z_entry ({z_entry}) "
                "to avoid same-bar entry-exit oscillation"
            )
        if min_halflife <= 0:
            raise ValueError(f"min_halflife must be > 0, got {min_halflife}")
        if max_halflife <= min_halflife:
            raise ValueError(
                f"max_halflife ({max_halflife}) must be > min_halflife ({min_halflife})"
            )
        if max_hold < 0:
            raise ValueError(f"max_hold must be >= 0, got {max_hold}")
        self.fit_window = int(fit_window)
        self.z_entry = float(z_entry)
        self.z_exit = float(z_exit)
        self.min_halflife = float(min_halflife)
        self.max_halflife = float(max_halflife)
        self.max_hold = int(max_hold)
        self.use_log = bool(use_log)
        self.name = (
            f"ou_rev_w{fit_window}_zE{z_entry:g}_zX{z_exit:g}"
            f"_hl{int(min_halflife)}-{int(max_halflife)}_h{max_hold}"
            f"_{'log' if use_log else 'lin'}"
        )

    @staticmethod
    def rolling_ou_fit(
        s: pd.Series, window: int
    ) -> tuple[pd.Series, pd.Series, pd.Series, pd.Series]:
        """Rolling OLS of dS_t on S_{t-1}. Returns (beta, mu_eq, sigma_eq, half_life).

        beta < 0 means mean-reverting; beta in (-1, 0) gives finite-positive
        half-life. sigma_eq is the **stationary** stdev of the AR(1), not the
        raw stdev of S -- it's the right yardstick to z-score against.

        Math (no greek to keep ruff happy):
        Model: S_t - S_{t-1} = a + b * S_{t-1} + eps_t,  eps_t ~ N(0, sig_e^2)
        AR(1):  S_t = (1 + b) * S_{t-1} + a + eps_t,    rho = 1 + b
        Stationary mean:     mu_eq = a / (1 - rho) = -a / b
        Stationary variance: sig_eq^2 = sig_e^2 / (1 - rho^2) = sig_e^2 / (-2b - b^2)
        Half-life of AR(1):  -ln 2 / ln(rho) = -ln 2 / ln(1 + b)
        """
        ds = s.diff()
        s_lag = s.shift(1)

        # Rolling cross-moments. ddof=0 is the population estimator -- matches
        # how vectorbt and the bb_reversion family compute rolling stats.
        mean_ds = ds.rolling(window).mean()
        mean_s = s_lag.rolling(window).mean()
        prod_mean = (ds * s_lag).rolling(window).mean()  # E[dS * S_lag]
        var_s = s_lag.rolling(window).var(ddof=0)
        var_ds = ds.rolling(window).var(ddof=0)

        cov = prod_mean - mean_ds * mean_s

        # Avoid 0-div on flat S_lag (gives no information; resulting nan is fine)
        beta = pd.Series(
            np.where(var_s > 0, cov / var_s.replace(0, np.nan), np.nan),
            index=s.index,
        )
        alpha = mean_ds - beta * mean_s

        mu_eq = -alpha / beta.replace(0, np.nan)

        # Residual variance = var(dS) - beta^2 * var(S_lag). Clip to >=0 to
        # absorb tiny rounding errors that would otherwise give a sqrt of a
        # negative number on near-flat windows.
        var_resid = (var_ds - beta**2 * var_s).clip(lower=0.0)
        denom = 1.0 - (1.0 + beta) ** 2  # = -2 * beta - beta^2
        sigma_eq_sq = pd.Series(
            np.where(denom > 0, var_resid / denom.replace(0, np.nan), np.nan),
            index=s.index,
        )
        sigma_eq = np.sqrt(sigma_eq_sq)

        # half-life = -ln(2) / ln(1 + beta); valid only when 1 + beta in (0, 1)
        rho = 1.0 + beta
        valid_rho = (rho > 0) & (rho < 1)
        with np.errstate(divide="ignore", invalid="ignore"):
            hl_raw = -np.log(2.0) / np.log(rho.where(valid_rho))
        half_life = pd.Series(hl_raw, index=s.index)

        return beta, mu_eq, sigma_eq, half_life

    def signals(self, bars: pd.DataFrame) -> Signal:
        s = bars["close"].astype(float).reset_index(drop=True)
        if self.use_log:
            # log() is undefined for non-positive values; mark as NaN so the
            # rolling fit excludes them without raising. Pass use_log=False if
            # running on a pre-computed (possibly negative) spread.
            s = pd.Series(np.where(s > 0, np.log(s), np.nan), index=s.index)

        n = len(s)
        empty_bool = pd.Series(False, index=range(n))
        if n < self.fit_window + 2:
            return Signal(
                long_entries=empty_bool.copy(),
                long_exits=empty_bool.copy(),
                short_entries=empty_bool.copy(),
                short_exits=empty_bool.copy(),
            )

        beta, mu_eq, sigma_eq, half_life = self.rolling_ou_fit(s, self.fit_window)

        # Causal shift: signals at bar t use params fit on the window ending t-1
        beta_s = beta.shift(1)
        mu_s = mu_eq.shift(1)
        sigma_s = sigma_eq.shift(1)
        hl_s = half_life.shift(1)

        # Gate: only trade when the OU fit is plausible.
        gate = (
            (beta_s < 0)
            & (beta_s > -1)
            & (hl_s >= self.min_halflife)
            & (hl_s <= self.max_halflife)
            & (sigma_s > 0)
            & sigma_s.notna()
            & mu_s.notna()
        ).fillna(False)

        z = (s - mu_s) / sigma_s

        long_entry = (z < -self.z_entry).fillna(False) & gate
        long_exit_ind = (z >= -self.z_exit).fillna(False)
        short_entry = (z > self.z_entry).fillna(False) & gate
        short_exit_ind = (z <= self.z_exit).fillna(False)

        # State machine: O(n) walk to handle max_hold path-dependence. We
        # can't vectorize because the time-stop reset at exit changes the
        # held-bars counter for subsequent bars.
        le = long_entry.to_numpy()
        lx = long_exit_ind.to_numpy()
        se = short_entry.to_numpy()
        sx = short_exit_ind.to_numpy()

        state_arr = np.zeros(n, dtype=np.int8)
        st = 0
        held = 0
        for t in range(n):
            if st == 1:
                if lx[t] or (self.max_hold > 0 and held >= self.max_hold):
                    st = 0
                    held = 0
                else:
                    held += 1
            elif st == -1:
                if sx[t] or (self.max_hold > 0 and held >= self.max_hold):
                    st = 0
                    held = 0
                else:
                    held += 1
            else:
                # Conflict: both long_entry and short_entry can't fire at the
                # same bar by band geometry (z can't be both < -e and > +e).
                # Defensive priority: neither (treat as ambiguous).
                if le[t] and not se[t]:
                    st = 1
                    held = 1
                elif se[t] and not le[t]:
                    st = -1
                    held = 1
            state_arr[t] = st

        state = pd.Series(state_arr, index=range(n))
        prev = state.shift(1, fill_value=0)

        long_entries = ((state == 1) & (prev != 1)).astype(bool).reset_index(drop=True)
        long_exits = ((prev == 1) & (state != 1)).astype(bool).reset_index(drop=True)
        short_entries = ((state == -1) & (prev != -1)).astype(bool).reset_index(drop=True)
        short_exits = ((prev == -1) & (state != -1)).astype(bool).reset_index(drop=True)

        return Signal(
            long_entries=long_entries,
            long_exits=long_exits,
            short_entries=short_entries,
            short_exits=short_exits,
        )
