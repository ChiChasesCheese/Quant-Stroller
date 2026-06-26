"""Variance Risk Premium (VRP) factor.

VRP_t = IV_t^2  -  RV_t

where IV_t is annualized implied variance (we use (VIX_t / 100)^2 in decimal
terms) and RV_t is annualized realized variance of an equity index over a
trailing window. Both legs are *annualized variances*, not vols.

Economic motivation
-------------------
Implied variance from index options is, on average, materially higher than
subsequent realized variance — option buyers overpay for downside
insurance. The wedge is the *variance risk premium*. Bollerslev, Tauchen
and Zhou (2009, JF/RFS) showed it predicts equity returns at the monthly
horizon, and the result has been replicated in over a decade of follow-on
work. The signal interpretation is:

  - Large positive VRP: insurance is rich relative to recent realized vol.
    Selling insurance (or being long equities through a premium-harvest
    regime) is rewarded. The "loser" is the protection buyer who paid up.
  - Small / negative VRP: realized vol has caught up to (or exceeded)
    implied — the regime is in stress and premiums no longer compensate
    for risk taken. Expected forward equity return is low.

Causality discipline
--------------------
All inputs are strictly backward-looking:

  - IV_t is the VIX *close* at time t (announced same day, before the next
    day's open — usable for next-day positioning, not same-day).
  - RV_t is the trailing realized variance over [t-w+1, t] of the
    *underlying index* (not VIX itself), computed from past log returns.

The factor returns the raw VRP series aligned on the bars index. The
strategy layer is responsible for an explicit shift(1) (or equivalent) when
producing tradeable positions, mirroring the discipline in trend_following
and bb_reversion.

Cross-asset use
---------------
For a single-asset SPX timing rule the RV leg is computed *from the same
bars* the strategy is trading. For cross-asset applications (FX, single
names) the factor accepts a pre-computed RV series — the VRP is still the
equity-market insurance premium, applied as a *global risk regime
indicator*. The cross-asset literature (Brunnermeier-Nagel-Pedersen,
Lustig-Roussanov-Verdelhan) backs VIX/VRP as a global pricing factor for
carry trades.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor


def realized_variance(close: pd.Series, window: int, periods_per_year: int = 252) -> pd.Series:
    """Trailing annualized realized variance of log returns.

    RV_t = (252 / w) * sum_{i=1..w} r_{t-i+1}^2  using *log* returns.

    Returned as decimal annualized variance (e.g. 0.04 for 20% annualized vol).
    """
    if window < 2:
        raise ValueError(f"window must be >= 2, got {window}")
    logret = np.log(close.astype(float)).diff()
    rv = logret.pow(2).rolling(window).sum() * (periods_per_year / window)
    return rv


class VRPFactor(Factor):
    """Variance Risk Premium aligned to a bars DataFrame.

    Parameters
    ----------
    vix:
        VIX close series indexed (or with a ``ts`` column) by UTC timestamps,
        values in percent (e.g. 25.0 = 25% annualized implied vol). The
        constructor accepts a ``pd.Series`` indexed by ``ts`` *or* a
        DataFrame with a ``ts`` column and a numeric ``close`` column.
    rv_window:
        Lookback window for trailing realized variance, in days. The BTZ
        original uses 22; we expose it as a parameter and validate
        robustness in the research note.
    external_rv:
        Optional pre-computed annualized realized variance series. When
        provided, the factor uses this for the RV leg instead of computing
        it from the bars' own close column. Required for cross-asset
        applications (FX) where the RV should still come from the equity
        index, not the asset being traded. Indexed by ts (UTC).
    periods_per_year:
        Annualization factor. 252 for daily equity data.
    """

    def __init__(
        self,
        vix: pd.Series | pd.DataFrame,
        rv_window: int = 22,
        external_rv: pd.Series | None = None,
        periods_per_year: int = 252,
    ) -> None:
        if rv_window < 2:
            raise ValueError(f"rv_window must be >= 2, got {rv_window}")
        if periods_per_year < 1:
            raise ValueError(f"periods_per_year must be >= 1, got {periods_per_year}")
        self.rv_window = int(rv_window)
        self.periods_per_year = int(periods_per_year)
        self._vix_series = self._to_series(vix, "vix", value_col="close")
        self._external_rv = None if external_rv is None else self._to_series(external_rv, "rv")
        self.name = f"vrp_{rv_window}"

    @staticmethod
    def _to_series(x: pd.Series | pd.DataFrame, label: str, value_col: str = "close") -> pd.Series:
        if isinstance(x, pd.DataFrame):
            if "ts" not in x.columns:
                raise ValueError(f"{label} DataFrame missing 'ts' column")
            if value_col not in x.columns:
                raise ValueError(f"{label} DataFrame missing {value_col!r} column")
            s = pd.Series(x[value_col].to_numpy(dtype=float), index=pd.DatetimeIndex(x["ts"]))
        elif isinstance(x, pd.Series):
            if not isinstance(x.index, pd.DatetimeIndex):
                raise ValueError(f"{label} Series must be indexed by DatetimeIndex")
            s = x.astype(float)
        else:
            raise TypeError(f"{label} must be Series or DataFrame, got {type(x)}")
        if s.index.tz is None:
            s = s.tz_localize("UTC")
        return s.sort_index()

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        if "ts" not in bars.columns:
            raise ValueError("bars DataFrame missing 'ts' column")
        if "close" not in bars.columns:
            raise ValueError("bars DataFrame missing 'close' column")
        ts = pd.DatetimeIndex(bars["ts"])
        if ts.tz is None:
            ts = ts.tz_localize("UTC")

        iv_pct = self._vix_series.reindex(ts, method="ffill")
        iv2 = (iv_pct / 100.0) ** 2

        if self._external_rv is not None:
            rv = self._external_rv.reindex(ts, method="ffill")
        else:
            close = pd.Series(bars["close"].to_numpy(dtype=float), index=ts)
            rv = realized_variance(close, self.rv_window, self.periods_per_year)

        vrp = (iv2 - rv).to_numpy()
        return pd.Series(vrp, index=bars.index, name=self.name)
