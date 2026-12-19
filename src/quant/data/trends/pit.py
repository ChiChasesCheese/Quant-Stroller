"""Point-in-time search-attention saturation over Trends snapshots.

The PIT death line lives in the store: at a signal date ``t`` we read only the
snapshot pulled ``as_of <= t`` (``TrendStore.read_as_of``), so a future re-
normalized pull can never leak in. On top of that view, "sector-heat keyword search volume starts to fall"
is a *saturation* state: concept-keyword interest rolling over (its trailing
rate-of-change turning negative) after a run-up. We aggregate the per-keyword
RoC across the concept basket into one market-level ``(dates,)`` series — the
overlay consumes its sign/level, never the raw 0-100 interest (which is not
comparable across pulls).
"""

from __future__ import annotations

import pandas as pd

from quant.data.trends.store import TrendStore


def saturation_state(
    store: TrendStore,
    keywords: list[str],
    dates: pd.DatetimeIndex,
    *,
    roc_days: int = 30,
) -> pd.Series:
    """``(dates,)`` mean trailing rate-of-change of concept-keyword interest.

    At each signal date ``t`` the store serves the snapshot knowable at ``t``
    (``as_of <= t``); we take, per keyword, the interest ``roc_days`` before
    ``t`` vs the latest value at/-before ``t`` and average the relative changes
    across the basket. Negative = attention rolling over (saturation), positive =
    still building. Dates with no visible snapshot read 0.0 (neutral). Reads are
    strictly ``as_of <= t`` so no future re-normalization leaks in.
    """
    out = pd.Series(0.0, index=dates, name="search_saturation")
    for t in dates:
        wide = store.read_as_of(keywords, t)
        if wide.empty:
            continue
        visible = wide[wide.index <= t]
        if len(visible) < 2:
            continue
        cutoff = t - pd.Timedelta(days=roc_days)
        past = visible[visible.index <= cutoff]
        rocs: list[float] = []
        for kw in wide.columns:
            latest = visible[kw].dropna()
            if latest.empty:
                continue
            now = float(latest.iloc[-1])
            base_series = past[kw].dropna() if kw in past.columns else past.get(kw, pd.Series())
            if base_series is None or base_series.empty:
                continue
            base = float(base_series.iloc[-1])
            if base <= 0:
                continue
            rocs.append((now - base) / base)
        if rocs:
            out.loc[t] = float(pd.Series(rocs).mean())
    return out
