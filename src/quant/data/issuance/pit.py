"""Point-in-time issuance-supply intensity over EDGAR filings.

The PIT death line: a filing dated ``d`` (EDGAR dissemination *date* — the form
index carries no intraday time) enters the signal only strictly AFTER ``d``.
Counting a same-day filing at ``t = d`` is lookahead.

Signal #4 (super-IPO queue draining liquidity) is a *market-level* supply gauge, not a
cross-section: the quantity that matters is how much new equity is hitting the
tape in a trailing window, so the primitive returns a ``(dates,)`` series. A
top-overlay consumes its trailing z-score (supply running hot vs its own
history), not the raw count.
"""

from __future__ import annotations

import pandas as pd

from quant.data.issuance.source import ISSUANCE_FORMS


def issuance_intensity(
    records: pd.DataFrame,
    dates: pd.DatetimeIndex,
    *,
    window_days: int = 90,
    forms: frozenset[str] | None = None,
) -> pd.Series:
    """``(dates,)`` count of issuance filings publicly disseminated in ``(t-window, t]``.

    At each signal date ``t`` the window holds filings with ``filing_date`` in
    ``(t - window_days, t)`` — strictly before ``t`` (date-granular
    dissemination means a same-day filing is not yet tradeable at ``t``'s close).
    ``forms`` restricts the counted forms (default ``ISSUANCE_FORMS``); an empty
    record set reads 0 everywhere.
    """
    keep = ISSUANCE_FORMS if forms is None else forms
    out = pd.Series(0.0, index=dates, name="issuance_intensity")
    if records.empty:
        return out
    recs = records[records["form_type"].isin(keep)]
    if recs.empty:
        return out
    filed = recs["filing_date"]
    for t in dates:
        start = t - pd.Timedelta(days=window_days)
        # PIT death line: strictly before t (a filing dated t is not yet public at t's close)
        out.loc[t] = float(((filed < t) & (filed > start)).sum())
    return out


def issuance_intensity_z(
    records: pd.DataFrame,
    dates: pd.DatetimeIndex,
    *,
    window_days: int = 90,
    baseline_days: int = 756,
    forms: frozenset[str] | None = None,
) -> pd.Series:
    """Trailing z-score of :func:`issuance_intensity` (supply hot vs its own history).

    The overlay wants "issuance running unusually hot", not the raw level (which
    trends with market size), so we standardize each day against a trailing
    ``baseline_days`` window of the intensity series (min-periods = a year). The
    z uses only past intensity, so it inherits the PIT death line. Days without
    enough baseline read 0.0 (neutral).
    """
    intensity = issuance_intensity(records, dates, window_days=window_days, forms=forms)
    min_periods = min(252, len(intensity))
    roll = intensity.rolling(baseline_days, min_periods=min_periods)
    z = (intensity - roll.mean()) / roll.std(ddof=0)
    return z.replace([float("inf"), float("-inf")], 0.0).fillna(0.0).rename("issuance_intensity_z")
