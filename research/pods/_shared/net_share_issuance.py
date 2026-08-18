"""Net-share-issuance (dilution) factor — the cross-sectional half of the supply axis.

Sibling of :mod:`quant.alpha.shareholder_count` (ownership structure) and the
counterpart to :mod:`quant.alpha.top_states.issuance_supply` (which aggregates
EDGAR filing *counts* into one market-level number). That aggregate REJECTed as
a timing overlay — see ``research/rejected/top_attention_flow_overlay.md``: the
market-level series had real forward-return content but only in the left tail,
and averaging across firms destroys the per-firm effect the literature actually
documents (Daniel-Titman 2006, Pontiff-Woodgate 2008): **firms that expand their
share count underperform firms that shrink it**, over slow (quarters-to-years)
horizons.

So the factor here is per-name and slow: the trailing change in *point-in-time*
shares outstanding, signed so that a **shrinking float scores high**.

**Strict PIT.** The share count is read through
:func:`quant.data.fundamentals.pit.as_of_panel`, whose death line is the
``filed_date`` of each companyfacts fact — a count becomes visible on the day its
filing is disseminated, is forward-filled from there, and never a bar earlier.
Restatements of an old period that arrive later are new facts on their own filed
date, so history is never rewritten.

**Warmup is NaN, not zero.** A name without a full ``window_days`` of PIT history
has no defined change; emitting 0.0 would rank it in the middle of the
cross-section as if it were a measured non-issuer. NaN keeps it out of the book.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.data.fundamentals.pit import as_of_panel

#: companyfacts concepts carrying a share count, most specific first. The first
#: concept that yields data for a name wins — issuers report inconsistently, and
#: the diluted weighted-average count is the usual fallback when the instant
#: ``CommonStockSharesOutstanding`` tag is absent.
SHARE_CONCEPTS: tuple[str, ...] = (
    "CommonStockSharesOutstanding",
    "WeightedAverageNumberOfDilutedSharesOutstanding",
    "WeightedAverageNumberOfSharesOutstandingBasic",
    "CommonStockSharesIssued",
)


def pit_share_panel(
    records: pd.DataFrame,
    dates: pd.DatetimeIndex,
    *,
    concepts: tuple[str, ...] = SHARE_CONCEPTS,
    min_shares: float = 1.0,
) -> pd.DataFrame:
    """``date x ticker`` PIT share count, coalesced over ``concepts`` in priority order.

    Counts below ``min_shares`` (zero, negative, or an obviously broken unit) are
    dropped rather than logged — ``log`` of a non-positive count is not a
    dilution measurement, it is a data error.
    """
    panels = [as_of_panel(records, dates, concept) for concept in concepts]
    panels = [p for p in panels if not p.empty]
    if not panels:
        return pd.DataFrame(index=dates)
    out = panels[0]
    for nxt in panels[1:]:
        out = out.combine_first(nxt)
    out = out.where(out >= min_shares)
    return out.reindex(sorted(out.columns), axis=1)


def share_change_panel(
    records: pd.DataFrame,
    dates: pd.DatetimeIndex,
    *,
    window_days: int = 252,
    concepts: tuple[str, ...] = SHARE_CONCEPTS,
) -> pd.DataFrame:
    """``date x ticker`` trailing ``Δlog(shares)`` over ``window_days`` trading days.

    Positive = the float expanded (dilution). NaN wherever either endpoint is
    unknown, so warmup and coverage gaps never masquerade as "no issuance".
    """
    shares = pit_share_panel(records, dates, concepts=concepts)
    if shares.empty:
        return shares
    log_shares = np.log(shares)
    return log_shares - log_shares.shift(window_days)


def net_issuance_score(
    records: pd.DataFrame,
    dates: pd.DatetimeIndex,
    *,
    window_days: int = 252,
    concepts: tuple[str, ...] = SHARE_CONCEPTS,
) -> pd.DataFrame:
    """Tradeable score: the NEGATIVE of :func:`share_change_panel`.

    Shrinking float (buybacks) scores high, dilution scores low — so the usual
    "long the top quantile" convention expresses the documented direction.
    """
    change = share_change_panel(records, dates, window_days=window_days, concepts=concepts)
    if change.empty:
        return change
    return (-change).rename_axis(columns=None)
