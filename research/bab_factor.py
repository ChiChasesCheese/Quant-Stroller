"""Betting-Against-Beta (BAB) building blocks — Frazzini & Pedersen (2014).

Economic thesis
---------------
Many investors are leverage- or margin-constrained, so to chase return they
*overweight high-beta assets* instead of levering a low-beta portfolio. That bids
high-beta prices up (lower future return) and leaves low-beta assets cheap (higher
risk-adjusted return). The Security Market Line is therefore too flat: alpha is
*decreasing* in beta. BAB harvests this by going long low-beta, short high-beta,
and **leverage-scaling each leg to beta 1** so the spread is (ex-ante) market
neutral — the bet is on the SML slope, not on market direction.

This module ships two strictly-causal pieces:

``RollingBeta`` (a :class:`~quant.alpha.base.Factor`)
    Per-asset rolling beta vs a market proxy, using the Frazzini-Pedersen
    estimator: ``beta = corr(window) * sigma_i / sigma_m`` with shrinkage toward
    1. All inputs look strictly backward (``rolling`` up to bar *t*), so the
    series is causal; the backtest harness adds one more shift at execution.

``bab_weights``
    Cross-sectional, rank-weighted, beta-neutralized long-short weights from a
    wide beta panel. Long the low-beta half, short the high-beta half, each leg
    scaled by the inverse of its own portfolio beta so both sides are ~beta 1.

The cross-sectional long-short PnL itself is simulated in ``research/bab_backtest.py``
(``PortfolioEngine`` is long-only), but the signal construction lives here, tested.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor


class RollingBeta(Factor):
    """Rolling market beta of an asset, Frazzini-Pedersen style (causal).

    ``beta_hat = rho_hat * (sigma_i / sigma_m)`` where ``rho_hat`` is the rolling
    return correlation and ``sigma`` are rolling return vols, then shrunk toward
    the cross-sectional prior of 1: ``beta = w * beta_hat + (1 - w) * 1``.
    Frazzini-Pedersen use a longer correlation horizon than vol horizon; both
    default to one year here, which keeps more usable history (a 5y corr window
    would drop the entire GFC from the in-sample). Window length is swept in the
    research note's parameter-stability table.
    """

    def __init__(
        self,
        market_returns: pd.Series,
        corr_window: int = 252,
        vol_window: int = 252,
        shrink: float = 0.6,
        use_log: bool = True,
    ) -> None:
        """
        Args:
            market_returns: market proxy per-bar returns, indexed by ``ts`` (UTC).
            corr_window: rolling window (bars) for the return correlation.
            vol_window: rolling window (bars) for the vol ratio.
            shrink: weight on the raw estimate; ``1 - shrink`` pulls toward 1.0.
            use_log: use log returns (matches vol estimation conventions).
        """
        if corr_window < 2 or vol_window < 2:
            raise ValueError("windows must be >= 2")
        if not 0.0 <= shrink <= 1.0:
            raise ValueError(f"shrink must be in [0, 1], got {shrink}")
        self.market_returns = market_returns
        self.corr_window = int(corr_window)
        self.vol_window = int(vol_window)
        self.shrink = float(shrink)
        self.use_log = bool(use_log)
        self.name = f"beta_{corr_window}_{vol_window}"

    def _rets(self, close: pd.Series) -> pd.Series:
        if self.use_log:
            return np.log(close / close.shift(1))
        return close.pct_change()

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        close = bars["close"].astype(float)
        ts = pd.to_datetime(bars["ts"], utc=True)
        r_i = self._rets(close)
        r_i.index = ts
        # Align the (externally supplied) market returns onto this asset's bars.
        r_m = self.market_returns.reindex(ts)

        corr = r_i.rolling(self.corr_window).corr(r_m)
        sig_i = r_i.rolling(self.vol_window).std()
        sig_m = r_m.rolling(self.vol_window).std()
        raw = corr * sig_i / sig_m.replace(0.0, np.nan)
        beta = self.shrink * raw + (1.0 - self.shrink) * 1.0
        beta.index = bars.index
        return beta.rename(self.name)


def bab_weights(
    betas: pd.DataFrame,
    min_names: int = 20,
    beta_floor: float = 0.25,
) -> pd.DataFrame:
    """Rank-weighted, beta-neutralized BAB weights from a wide beta panel.

    For each row (rebalance bar), among assets with a finite beta:

    1. Rank by beta (ascending: lowest beta = rank 0).
    2. Frazzini-Pedersen rank weights: ``w_i ∝ (z_i - z̄)``. Names below the mean
       rank go long, names above go short; each leg is normalised to gross 1.
    3. **Beta-neutralize**: scale the long leg by ``1 / beta_long`` and the short
       leg by ``1 / beta_short`` (each leg's own portfolio beta), so both sides
       are ex-ante beta ≈ 1 and the spread is market neutral.

    Args:
        betas: wide ``(ts x asset)`` panel of *causal* betas (NaN where an asset
            is not yet eligible). Caller is responsible for the one-bar execution
            shift; this function does no shifting.
        min_names: require at least this many eligible names in a row, else flat.
        beta_floor: clamp each leg's portfolio beta to at least this (avoids
            exploding inverse-beta leverage if a leg's beta is ~0).

    Returns:
        Signed weight panel, same shape as ``betas``. Positive = long (low beta),
        negative = short (high beta). NaN beta → 0 weight. All-flat rows are 0.
    """
    out = pd.DataFrame(0.0, index=betas.index, columns=betas.columns)
    for t, row in betas.iterrows():
        b = row.dropna()
        if len(b) < min_names:
            continue
        ranks = b.rank(method="first", ascending=True) - 1.0  # 0..n-1, low beta = 0
        zbar = ranks.mean()
        dev = ranks - zbar
        long_mask = dev < 0  # below-average rank → low beta → long
        short_mask = dev > 0
        if not long_mask.any() or not short_mask.any():
            continue
        # Rank weights, each leg normalised to gross 1.
        w_long = -dev[long_mask]
        w_long = w_long / w_long.sum()
        w_short = dev[short_mask]
        w_short = w_short / w_short.sum()
        # Each leg's own portfolio beta, floored to bound the inverse-beta lever.
        beta_long = max(float((w_long * b[long_mask]).sum()), beta_floor)
        beta_short = max(float((w_short * b[short_mask]).sum()), beta_floor)
        signed = pd.Series(0.0, index=b.index)
        signed[long_mask.index[long_mask]] = w_long / beta_long
        signed[short_mask.index[short_mask]] = -w_short / beta_short
        out.loc[t, signed.index] = signed.to_numpy()
    return out
