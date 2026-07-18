"""Cross-sectional (BARRA-style) factor risk model — the F1 keystone.

Decomposes a returns panel into ``r = B f + e``:

* ``B`` — exposures, one ``(dates x names)`` panel per factor (caller supplies them,
  already aligned so the exposure on date ``t`` is the one that explains the return on
  ``t``; causality is the caller's job, checked at the truncation gate).
* ``f`` — factor returns, estimated per date by a cross-sectional OLS of that date's
  returns on that date's exposures.
* ``F = cov(f)`` — the factor covariance.
* ``D = diag(var(e))`` — specific (idiosyncratic) variance per name.

Portfolio ex-ante variance is ``w' (B F B' + D) w``; the split of that into factor vs.
specific risk (and per-factor) is the whole point — "attribution matters as much as the
number." The math core is deliberately dependency-light (numpy/pandas only).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass(frozen=True)
class FactorModel:
    """A fitted cross-sectional factor risk model.

    Attributes:
        factor_returns: ``(dates x factors)`` estimated factor returns (NaN on dates with
            too few valid names to regress).
        factor_cov: ``(factors x factors)`` factor covariance ``F``.
        specific_var: per-name idiosyncratic variance (the diagonal of ``D``).
        exposures: the exposure panels passed to :meth:`fit`, kept for :meth:`risk` /
            :meth:`decompose` (they need ``B`` on a chosen date).
        factor_names: factor order (columns of ``factor_cov`` / rows of ``B``).
    """

    factor_returns: pd.DataFrame
    factor_cov: pd.DataFrame
    specific_var: pd.Series
    exposures: Mapping[str, pd.DataFrame]
    factor_names: list[str]

    @classmethod
    def fit(
        cls,
        returns: pd.DataFrame,
        exposures: Mapping[str, pd.DataFrame],
        *,
        min_names: int | None = None,
        method: str = "ols",
        rmt_denoise: bool = False,
    ) -> FactorModel:
        """Estimate factor returns (per-date cross-sectional regression), ``F`` and ``D``.

        Args:
            returns: ``(dates x names)`` period returns.
            exposures: ``{factor: (dates x names)}`` exposure panels, reindexed onto
                ``returns``'s axes internally.
            min_names: minimum valid names required to run a date's regression; defaults to
                ``n_factors + 1`` (enough for a residual degree of freedom).
            method: ``"ols"`` (default) or ``"gls"``. GLS is a two-pass fit — an OLS pass to
                estimate specific variance, then a WLS pass weighting each name by
                ``1/specific-var``. GLS is more efficient and cuts the O(1/N) errors-in-variables
                upward bias in ``cov(f_hat)`` when specific risk is heteroskedastic (the BARRA
                approach). Under homoskedastic specific risk the two coincide.
            rmt_denoise: when True, apply Marchenko-Pastur eigenvalue cleaning to the
                estimated factor covariance ``F`` (opt-in risk hygiene; default unchanged).
        """
        if method not in ("ols", "gls"):
            raise ValueError(f"method must be 'ols' or 'gls', got {method!r}")
        factor_names = list(exposures)
        n_factors = len(factor_names)
        if n_factors == 0:
            raise ValueError("need at least one factor")
        floor = (n_factors + 1) if min_names is None else min_names

        names = list(returns.columns)
        dates = returns.index
        # Stack exposures into a (dates, names, factors) cube aligned to `returns`.
        aligned = [exposures[f].reindex(index=dates, columns=names) for f in factor_names]
        cube = np.stack([a.to_numpy(dtype=float) for a in aligned], axis=-1)  # T x N x K
        r_mat = returns.to_numpy(dtype=float)  # T x N

        def estimate(
            weights: np.ndarray | None,
        ) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
            """One pass of per-date cross-sectional regression. ``weights`` (per-name) → WLS."""
            f_rows: dict[pd.Timestamp, np.ndarray] = {}
            resid = np.full_like(r_mat, np.nan)  # T x N specific returns
            for t in range(len(dates)):
                r_t = r_mat[t]
                b_t = cube[t]  # N x K
                valid = np.isfinite(r_t) & np.isfinite(b_t).all(axis=1)
                if int(valid.sum()) < floor:
                    continue
                b_valid = b_t[valid]
                r_valid = r_t[valid]
                if weights is None:
                    f_t, *_ = np.linalg.lstsq(b_valid, r_valid, rcond=None)
                else:
                    sw = np.sqrt(weights[valid])  # row-scale => WLS by 1/specific-var
                    f_t, *_ = np.linalg.lstsq(b_valid * sw[:, None], r_valid * sw, rcond=None)
                f_rows[dates[t]] = f_t
                resid[t, valid] = r_valid - b_valid @ f_t  # unweighted residual, for D
            fr = pd.DataFrame(
                list(f_rows.values()),
                index=pd.Index(list(f_rows), name=dates.name),
                columns=factor_names,
            )
            fcov = fr.cov().loc[factor_names, factor_names]
            spec = pd.DataFrame(resid, index=dates, columns=names).var(ddof=1)
            return fr, fcov, spec

        factor_returns, factor_cov, specific_var = estimate(None)  # OLS pass
        if method == "gls":
            # weight each name by 1/specific-var from the OLS pass, then refit (WLS).
            floor_var = specific_var.replace(0.0, np.nan)
            floor_var = floor_var.fillna(floor_var.median())
            w = (1.0 / floor_var).reindex(names).to_numpy(dtype=float)
            factor_returns, factor_cov, specific_var = estimate(np.nan_to_num(w, nan=0.0))

        if rmt_denoise and len(factor_returns) > 1 and factor_cov.shape[0] >= 1:
            from quant.portfolio.covariance import rmt_denoise_cov

            factor_cov = rmt_denoise_cov(factor_cov, n_obs=len(factor_returns))

        return cls(
            factor_returns=factor_returns,
            factor_cov=factor_cov,
            specific_var=specific_var,
            exposures=exposures,
            factor_names=factor_names,
        )

    # ------------------------------------------------------------------ risk / attribution

    def _default_date(self) -> pd.Timestamp:
        """Most recent date for which we have exposures (the natural 'today')."""
        return self.exposures[self.factor_names[0]].index[-1]

    def _b_at(self, date: pd.Timestamp, names: pd.Index) -> np.ndarray:
        """Exposure matrix ``B`` (names x factors) on ``date``; missing exposures = 0."""
        cols = [
            self.exposures[f].reindex(columns=names).loc[date].to_numpy(dtype=float)
            for f in self.factor_names
        ]
        b = np.column_stack(cols)  # N x K
        filled: np.ndarray = np.nan_to_num(b, nan=0.0)
        return filled

    def _variance_parts(
        self, weights: pd.Series, date: pd.Timestamp | None
    ) -> tuple[float, float, pd.Series]:
        """Return (factor_var, specific_var, by_factor) so risk() and decompose() agree."""
        when = self._default_date() if date is None else date
        w = weights.to_numpy(dtype=float)
        b = self._b_at(when, weights.index)  # N x K
        fcov = self.factor_cov.to_numpy(dtype=float)  # K x K
        p = b.T @ w  # factor exposure of the book (K,)
        fp = fcov @ p
        factor_var = float(p @ fp)
        spec = self.specific_var.reindex(weights.index).fillna(0.0).to_numpy(dtype=float)
        specific_var = float(np.sum(w * w * spec))
        by_factor = pd.Series(p * fp, index=self.factor_names)
        return factor_var, specific_var, by_factor

    def risk(self, weights: pd.Series, date: pd.Timestamp | None = None) -> float:
        """Ex-ante portfolio volatility ``sqrt(w'(B F B' + D)w)`` (per-period, not annualized)."""
        factor_var, specific_var, _ = self._variance_parts(weights, date)
        return float(np.sqrt(max(factor_var + specific_var, 0.0)))

    def decompose(self, weights: pd.Series, date: pd.Timestamp | None = None) -> dict[str, object]:
        """Split ex-ante variance into factor vs. specific, plus per-factor contributions.

        Returns a dict with ``factor_var``, ``specific_var``, ``total_var`` and a
        ``by_factor`` Series whose entries sum to ``factor_var`` (marginal contribution to
        variance, ``p_i (F p)_i``).
        """
        factor_var, specific_var, by_factor = self._variance_parts(weights, date)
        return {
            "factor_var": factor_var,
            "specific_var": specific_var,
            "total_var": factor_var + specific_var,
            "by_factor": by_factor,
        }

    def covariance(
        self, names: pd.Index | list[str] | None = None, date: pd.Timestamp | None = None
    ) -> pd.DataFrame:
        """The full asset covariance ``Σ = B F B' + D`` on ``date`` for ``names``.

        ``names`` defaults to the specific-variance index. Consistent with :meth:`risk`:
        ``risk(w) == sqrt(w' Σ w)``. This is what a mean-variance optimizer needs.
        """
        idx = self.specific_var.index if names is None else pd.Index(names)
        when = self._default_date() if date is None else date
        b = self._b_at(when, idx)  # N x K
        fcov = self.factor_cov.to_numpy(dtype=float)  # K x K
        spec = self.specific_var.reindex(idx).fillna(0.0).to_numpy(dtype=float)
        cov = b @ fcov @ b.T + np.diag(spec)
        return pd.DataFrame(cov, index=idx, columns=idx)
