"""Post-IPO event-time factors — the young-listings cross-section (family ``ipo_first_month``).

Four candidate signals over a cohort panel (see :mod:`quant.data.ipo.pit`), all strictly
causal: at event age ``a`` each reads only the offer price (fixed when the deal priced) and
bars up to and including age ``a``.

* :func:`pop` — first observable close over the offer price. The underpricing "pop" is the
  classic sentiment proxy: an offer that opened 80% above its price was allocated into
  demand the bookrunner deliberately under-filled, and the literature reads the excess as
  attention/overoptimism that mean-reverts rather than as information.
* :func:`drift` — return since the first observable close. The complementary claim:
  whatever the pop was, the *post-listing* path carries the information (post-IPO
  momentum), so buy what has been going up since it started trading.
* :func:`discount_to_offer` — where the stock trades relative to its offer price. A
  "broken deal" (below offer) is the state in which the underwriter's price support has
  failed and the stabilization bid is gone.
* :func:`turnover_decay` — recent dollar volume against the first day's. Flipping intensity
  decaying fast is the observable trace of the allocation overhang clearing; staying high
  says the float is still churning.

Each is a *panel of factor values*, not weights — portfolio construction stays in the
experiment. NaN outside the cohort's visible age window, which is what keeps a young-IPO
cross-section from silently including anything else.

**A short leg is not offered on purpose.** Recent IPOs are the canonical hard-to-borrow
book: for most of the first month the float is small, the borrow is unavailable or priced
in the tens of percent annualized, and the quiet-period window is exactly when it is worst.
A backtest with a short leg here would be claiming a trade a $0.5M propshop cannot get
filled, so these factors are consumed long-only.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def _at_first_age(panel: pd.DataFrame, age: pd.DataFrame) -> pd.DataFrame:
    """Each name's value at event age 1, held forward — the cohort's "day one" anchor.

    Forward-filling a value observed at age 1 is causal at every later age; it is the one
    piece of cross-sectional state a post-IPO factor cannot get from a rolling window,
    because there is no history before it.
    """
    first = panel.where(age == 1.0)
    return first.ffill().where(age.notna())


def pop(close: pd.DataFrame, offer: pd.DataFrame, age: pd.DataFrame) -> pd.DataFrame:
    """First observable close / offer - 1, held for the whole cohort window.

    The paired vendor omits the listing day itself, so "first observable close" is the
    age-1 close (see :mod:`quant.data.sources.stockanalysis_src`). That makes this a
    slightly *later* read of underpricing than the day-0 pop used in the literature —
    stated rather than papered over, since no day-0 print exists in this axis.
    """
    return (_at_first_age(close, age) / offer - 1.0).where(age.notna())


def drift(close: pd.DataFrame, age: pd.DataFrame) -> pd.DataFrame:
    """Return since the first observable close (post-listing momentum, event-time)."""
    return (close / _at_first_age(close, age) - 1.0).where(age.notna())


def discount_to_offer(close: pd.DataFrame, offer: pd.DataFrame, age: pd.DataFrame) -> pd.DataFrame:
    """Current close / offer - 1. Negative = broken deal (support bid gone)."""
    return (close / offer - 1.0).where(age.notna())


def turnover_decay(
    close: pd.DataFrame, volume: pd.DataFrame, age: pd.DataFrame, *, window: int = 3
) -> pd.DataFrame:
    """log(mean dollar volume over the last ``window`` bars / age-1 dollar volume).

    Zero and negative dollar volumes cannot be logged; they become NaN (i.e. "no reading
    for this name today") rather than -inf, which would sort to the bottom of every
    cross-section and turn a data hole into a position.
    """
    dollar = close * volume
    recent = dollar.rolling(window, min_periods=1).mean()
    ratio = recent / _at_first_age(dollar, age)
    return np.log(ratio.where(ratio > 0.0)).where(age.notna())


def cohort_rank(factor: pd.DataFrame, eligible: pd.DataFrame) -> pd.DataFrame:
    """Cross-sectional percentile rank in [0, 1] among the eligible names of each date.

    Ranking inside the cohort (rather than z-scoring) is deliberate: the raw factors are
    heavy-tailed by construction — a 300% pop is an ordinary observation here — and one
    such name would otherwise dominate a z-scored book.
    """
    masked = factor.where(eligible)
    return masked.rank(axis=1, pct=True)
