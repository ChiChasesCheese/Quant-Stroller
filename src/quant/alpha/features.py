"""Composable, strictly-causal cross-sectional feature transforms.

A *panel* is a ``pd.DataFrame`` indexed by date (rows) with columns = tickers.
Every transform here operates **per date** (cross-sectionally) and uses only
same-or-past data — no forward leakage. They are small pure functions meant to
be composed (``cs_zscore(neutralize(x, by=beta))``), concentrating the
feature-engineering complexity (z-score / rank / neutralize / winsorize / lag)
that was previously hand-rolled in every ``research/*.py`` script behind one
narrow interface.

NaNs (missing names on a given date) are handled gracefully: they propagate as
NaN in the output and never contaminate a cross-section's statistics.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def cs_zscore(panel: pd.DataFrame) -> pd.DataFrame:
    """Cross-sectional rank-based z-score, per date.

    Ranks each row, centers by the row mean, and scales by the row std. Using
    ranks (not raw values) makes it robust to outliers — a single wild name
    cannot blow up the scale. NaNs do not participate in the ranking and stay
    NaN in the output. Constant rows (zero std) become NaN (no spread to score).

    This is the proven logic from ``research/signal_composite.py::zscore``.
    """
    r = panel.rank(axis=1)
    centered = r.sub(r.mean(axis=1), axis=0)
    scaled = centered.div(r.std(axis=1).replace(0, np.nan), axis=0)
    return scaled


def cs_rank(panel: pd.DataFrame) -> pd.DataFrame:
    """Cross-sectional rank scaled to ``[0, 1]``, per date.

    The smallest value on a date maps to 0, the largest to 1, monotone in
    between. NaNs are ignored (do not consume rank slots) and stay NaN. A row
    with a single valid name maps it to 0.5 (no spread to rank against).
    """
    r = panel.rank(axis=1)
    count = panel.notna().sum(axis=1)
    denom = (count - 1).replace(0, np.nan)
    scaled = r.sub(1.0).div(denom, axis=0)
    # single-name rows have no spread: place them at the midpoint
    singletons = count == 1
    if singletons.any():
        scaled = scaled.mask(singletons & panel.notna(), 0.5)
    return scaled


def neutralize(panel: pd.DataFrame, by: pd.DataFrame) -> pd.DataFrame:
    """Cross-sectionally regress ``panel`` on ``by`` and return the residual.

    For each date, fits an OLS line (with intercept) of ``panel`` against the
    ``by`` factor across names and returns ``panel - fitted``. This strips the
    ``by`` exposure (e.g. beta / size / a sector proxy), leaving only the part
    of the signal orthogonal to it. Regressing a factor on itself yields ~0.

    Operates only within a single date (no cross-date / forward info), so it is
    causal. Names missing in either ``panel`` or ``by`` on a date are excluded
    from that date's fit and returned as NaN; a date with fewer than two usable
    names (cannot fit a line) is returned all-NaN.
    """
    aligned = by.reindex(index=panel.index, columns=panel.columns)
    out = pd.DataFrame(np.nan, index=panel.index, columns=panel.columns)
    for ts in panel.index:
        y = panel.loc[ts]
        x = aligned.loc[ts]
        mask = y.notna() & x.notna()
        if int(mask.sum()) < 2:
            continue
        yv = y[mask].to_numpy(dtype=float)
        xv = x[mask].to_numpy(dtype=float)
        design = np.column_stack([np.ones_like(xv), xv])
        coef, *_ = np.linalg.lstsq(design, yv, rcond=None)
        resid = yv - design @ coef
        out.loc[ts, mask[mask].index] = resid
    return out


def winsorize(panel: pd.DataFrame, p: float = 0.01) -> pd.DataFrame:
    """Clip each date's cross-section to its ``[p, 1 - p]`` quantiles.

    Tames cross-sectional outliers before scoring: values below the lower
    quantile are pulled up to it and values above the upper quantile pulled
    down, while the interior is left exactly as-is. Quantiles are computed per
    row ignoring NaNs, so missing names neither move a bound nor get clipped.
    """
    lo = panel.quantile(p, axis=1)
    hi = panel.quantile(1.0 - p, axis=1)
    return panel.clip(lower=lo, upper=hi, axis=0)


def lag(panel: pd.DataFrame, n: int = 1) -> pd.DataFrame:
    """Shift the panel forward by ``n`` dates to enforce causality.

    After lagging, the row at date ``t`` holds the values originally observed at
    ``t - n``, so a signal can only ever act on information available at least
    ``n`` periods earlier (the first ``n`` rows become NaN). Use this whenever a
    feature would otherwise reference same-bar data that is not yet tradable.
    """
    return panel.shift(n)
