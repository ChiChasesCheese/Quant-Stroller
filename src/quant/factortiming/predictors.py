"""Causal predictor panels for factor timing.

Every predictor is a ``date x factor`` panel of standardised (expanding z-score)
values known at end of month ``t`` — :mod:`quant.factortiming.managed` applies the
one-month lag so nothing leaks. Two families:

* **Factor-specific** — each factor's own trailing momentum and realised volatility.
  These vary across factors (SMB's momentum ≠ HML's), matching the paper's
  "factor-specific characteristics".
* **Common macro** — a single series (term spread, credit spread) broadcast across
  all factors, matching the paper's "macroeconomic variables".

The paper also uses valuation spreads between the long and short legs of each factor
(the B/M spread of HML, etc.); those need CRSP/Compustat leg holdings and are *not*
reproduced here — see the research note for that scope gap."""

from __future__ import annotations

import pandas as pd


def zscore_expanding(panel: pd.DataFrame, *, min_periods: int = 36) -> pd.DataFrame:
    """Causal per-column standardisation: at each ``t`` use only data through ``t``.

    An expanding mean/std (never the full sample) keeps the transform point-in-time.
    Columns warm up as NaN until ``min_periods`` observations exist."""
    mean = panel.expanding(min_periods=min_periods).mean()
    std = panel.expanding(min_periods=min_periods).std()
    return (panel - mean) / std.replace(0.0, pd.NA)


def factor_momentum(factors: pd.DataFrame, *, lookback: int = 12) -> pd.DataFrame:
    """Trailing ``lookback``-month cumulative return of each factor, as of ``t`` (inclusive)."""
    return factors.rolling(lookback).sum()


def factor_volatility(factors: pd.DataFrame, *, lookback: int = 12) -> pd.DataFrame:
    """Trailing ``lookback``-month realised volatility of each factor, as of ``t``."""
    return factors.rolling(lookback).std()


def broadcast_series(series: pd.Series, columns: list[str], index: pd.Index) -> pd.DataFrame:
    """Broadcast one common (macro) series across every factor column onto ``index``."""
    aligned = series.reindex(index)
    return pd.DataFrame({c: aligned for c in columns})


def build_default_predictors(
    factors: pd.DataFrame,
    *,
    macro: dict[str, pd.Series] | None = None,
    min_periods: int = 36,
) -> dict[str, pd.DataFrame]:
    """Assemble the reproduction's standardised predictor set.

    ``factors`` is a ``date x factor`` return panel; ``macro`` maps a predictor name
    to a common monthly series (already aligned in time, e.g. a term spread). Returns
    a dict of ``date x factor`` standardised panels ready for
    :func:`quant.factortiming.managed.build_managed`."""
    cols = list(factors.columns)
    raw: dict[str, pd.DataFrame] = {
        "mom": factor_momentum(factors),
        "vol": factor_volatility(factors),
    }
    for name, series in (macro or {}).items():
        raw[name] = broadcast_series(series, cols, factors.index)
    return {name: zscore_expanding(panel, min_periods=min_periods) for name, panel in raw.items()}
