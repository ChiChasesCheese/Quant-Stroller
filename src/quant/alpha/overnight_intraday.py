"""Overnight vs intraday return decomposition — cross-sectional factors.

Each daily bar splits into two sessions:

    overnight_t = open_t / close_{t-1} - 1        (close -> open)
    intraday_t  = close_t / open_t - 1            (open  -> close)

Two literature findings we rely on:

* **Overnight persistence.** Berkman-Koch-Tuttle-Zhang (2012) and Aboody-Even-Tov-
  Lehavy-Trueman (2018) both document that names with strong recent overnight returns
  tend to keep printing positive overnights — attention/retail flows are slow-moving.

* **Intraday reversal.** Bogousslavsky (2021, JF) and Lou-Polk-Skouras (2019, JFE)
  show intraday returns partially reverse the next day — liquidity providers get paid
  to warehouse imbalance.

The single trailing-return factors mix the two sessions and, in the shrinking part of
the literature, both are close to arb'd out. The *spread* between them isolates the
two components' opposite-signed information and has been shown to have longer half-life
than either leg alone. That's the factor here.

All three factors return a **cross-sectional score panel** (date x asset), monotone
so that "higher is expected to outperform"; downstream ``cross_section.monthly_long``
or an L/S sort in a research script build the actual book.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def _pct(a: pd.DataFrame, b: pd.DataFrame) -> pd.DataFrame:
    """``a / b - 1`` with infs -> NaN. ``a`` and ``b`` MUST be aligned."""
    r = a / b - 1.0
    return r.replace([np.inf, -np.inf], np.nan)


def overnight_returns(open_: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
    """Per-name overnight return ``open_t / close_{t-1} - 1``.

    Aligns ``open_`` and ``close`` on the union index and columns, so a mismatched
    pair still produces a well-formed panel (missing days are NaN).
    """
    idx = open_.index.union(close.index)
    cols = open_.columns.union(close.columns)
    o = open_.reindex(index=idx, columns=cols)
    c = close.reindex(index=idx, columns=cols)
    return _pct(o, c.shift(1))


def intraday_returns(open_: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
    """Per-name intraday return ``close_t / open_t - 1``. Same shape as inputs."""
    idx = open_.index.union(close.index)
    cols = open_.columns.union(close.columns)
    o = open_.reindex(index=idx, columns=cols)
    c = close.reindex(index=idx, columns=cols)
    return _pct(c, o)


def overnight_score(
    open_: pd.DataFrame, close: pd.DataFrame, *, lookback: int = 21
) -> pd.DataFrame:
    """Trailing average overnight return over ``lookback`` days.

    Persistence signal: high past overnight -> expect more overnight tomorrow. Score
    is causal (uses only history up to and including bar ``t``), so downstream the
    engine's own ``.shift(1)`` at execution is what makes it tradeable.
    """
    if lookback < 1:
        raise ValueError(f"lookback must be >= 1, got {lookback}")
    on = overnight_returns(open_, close)
    return on.rolling(int(lookback), min_periods=int(lookback)).mean()


def intraday_score(open_: pd.DataFrame, close: pd.DataFrame, *, lookback: int = 21) -> pd.DataFrame:
    """Negative trailing average intraday return over ``lookback`` days.

    Reversal signal: high recent intraday -> expect lower intraday tomorrow, so the
    signed score is ``-mean``. Higher score therefore always means "expected to
    outperform", matching the sign convention of ``overnight_score``.
    """
    if lookback < 1:
        raise ValueError(f"lookback must be >= 1, got {lookback}")
    id_ = intraday_returns(open_, close)
    return -id_.rolling(int(lookback), min_periods=int(lookback)).mean()


def overnight_minus_intraday_score(
    open_: pd.DataFrame, close: pd.DataFrame, *, lookback: int = 21
) -> pd.DataFrame:
    """Overnight persistence + intraday reversal, combined.

    Equal to ``mean(overnight, lookback) - mean(intraday, lookback)`` — algebraically
    the sum of ``overnight_score`` and ``intraday_score`` (they are already sign-
    aligned to "higher = better"). This is the panel-level analogue of the two-session
    signal in Bogousslavsky (2021). Higher spread is expected to outperform next bar.
    """
    if lookback < 1:
        raise ValueError(f"lookback must be >= 1, got {lookback}")
    on = overnight_returns(open_, close)
    id_ = intraday_returns(open_, close)
    lookback = int(lookback)
    return (
        on.rolling(lookback, min_periods=lookback).mean()
        - id_.rolling(lookback, min_periods=lookback).mean()
    )
