"""Sentiment indicators - pure, strictly-causal functions on aligned pandas Series.

The factorization recipe from ``docs/concepts/market-sentiment-factors.md`` as
code:

1. **normalize** a raw proxy to a comparable scale - :func:`rolling_z` (trailing
   z-score) or :func:`rolling_percentile` (0-100, the Fear & Greed convention).
2. **aggregate** several oriented proxies into one composite -
   :func:`composite_index` (equal-weight of per-column trailing percentiles).
   :func:`fear_greed_from_macro` builds one from data we already own.
3. **act at extremes, contrarian** - :func:`contrarian_signal` fades greed and
   buys fear, and is zero in the middle where sentiment is mostly noise.

Convention: raw normalizers return the *contemporaneous* level (value at ``t``
uses the window ending at ``t``); the decision helper :func:`contrarian_signal`
applies the one-bar lag, so a signal at ``t`` uses only information through
``t-1`` - same causal discipline as :mod:`quant.macro.indicators`."""

from __future__ import annotations

import numpy as np
import pandas as pd

# rolling_z already lives in the macro indicator layer (the canonical home for
# causal Series stats); re-export it here so sentiment code and tests get it from
# one definition instead of a duplicate.
from quant.macro.indicators import rolling_z

__all__ = [
    "composite_index",
    "contrarian_signal",
    "fear_greed_from_macro",
    "rolling_percentile",
    "rolling_z",
]


def rolling_percentile(series: pd.Series, window: int = 252) -> pd.Series:
    """Trailing percentile rank of the current value in its window, in [0, 100].

    100 = highest in the trailing window, 0 = lowest. Matches the Fear & Greed
    0-100 convention so percentiled proxies average cleanly in a composite."""

    def _pct(x: np.ndarray) -> float:
        return float((x <= x[-1]).mean()) * 100.0

    return series.rolling(window, min_periods=window // 2).apply(_pct, raw=True)


def composite_index(components: pd.DataFrame, window: int = 252) -> pd.Series:
    """Equal-weight Fear & Greed-style composite in [0, 100] from oriented proxies.

    Each column of ``components`` must already be *oriented so higher = greedier*
    (invert fear-like inputs before passing them in, e.g. use ``-VIX``). Every
    column is converted to a trailing :func:`rolling_percentile` and averaged
    across whatever columns are non-NaN at each date - so a partial panel still
    yields a score (the more of CNN's seven you supply, the closer it tracks)."""
    if components.shape[1] == 0:
        return pd.Series(dtype="float64", index=components.index)
    pct = components.apply(lambda col: rolling_percentile(col, window))
    return pct.mean(axis=1, skipna=True)


def fear_greed_from_macro(
    panel: pd.DataFrame,
    *,
    window: int = 252,
    momentum_window: int = 125,
    return_window: int = 20,
) -> pd.Series:
    """A CNN-style equity Fear & Greed index rebuilt from the committed macro layer.

    ``panel`` is a wide ``date x series_id`` frame (see
    :func:`quant.data.macro.ingest.macro_panel`); this uses whichever of these it
    finds, each oriented so higher = greedier before compositing:

    * **momentum** - ``SPX`` above its ``momentum_window`` MA (CNN's S&P-vs-125d).
    * **strength** - ``SPX`` trailing ``return_window`` return (risk-on drift).
    * **low volatility** - ``-VIX`` (calm = greed).
    * **junk demand** - ``HYG / LQD`` (high-yield outperforming IG = greed).

    A **proxy**, flagged as such: it reuses the risk-appetite half of the macro
    layer we already own and omits CNN's put/call and 52-week-high breadth (no
    committed source yet). Strictly causal - all inputs are trailing."""
    oriented: dict[str, pd.Series] = {}
    if "SPX" in panel:
        spx = panel["SPX"]
        oriented["momentum"] = (
            spx / spx.rolling(momentum_window, min_periods=momentum_window // 2).mean() - 1.0
        )
        oriented["strength"] = spx.pct_change(return_window, fill_method=None)
    if "VIX" in panel:
        oriented["low_vol"] = -panel["VIX"]
    if "HYG" in panel and "LQD" in panel:
        oriented["junk_demand"] = panel["HYG"] / panel["LQD"]
    if not oriented:
        return pd.Series(dtype="float64", index=panel.index)
    return composite_index(pd.DataFrame(oriented), window)


def contrarian_signal(
    index_0_100: pd.Series,
    *,
    fear_below: float = 25.0,
    greed_above: float = 75.0,
) -> pd.Series:
    """Causal contrarian signal in {-1, 0, +1} from a 0-100 sentiment index.

    ``+1`` (lean long) when sentiment is in extreme *fear* (``<= fear_below``),
    ``-1`` (lean short / de-risk) in extreme *greed* (``>= greed_above``), ``0``
    in the middle band where sentiment carries little information. The index is
    lagged one bar first, so the signal at ``t`` uses only data through ``t-1``.
    This encodes the doc's core finding: the edge lives at the tails, faded - not
    in the middle, and not trend-followed."""
    lagged = index_0_100.shift(1)
    sig = pd.Series(0.0, index=index_0_100.index)
    sig = sig.mask(lagged <= fear_below, 1.0)
    sig = sig.mask(lagged >= greed_above, -1.0)
    return sig.where(lagged.notna())
