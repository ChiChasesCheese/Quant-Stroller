"""Cross-sectional long/short weight generator for the overnight-intraday tug-of-war.

This is the ``SignalFn`` shape ``run_experiment`` consumes (bundle -> weight panel).
Each date, rank names by :func:`tug_of_war_score`, take the top ``frac`` on the long
side and the bottom ``frac`` on the short side, equal weight within each leg,
dollar-neutral overall (long weight sum = +1, short weight sum = -1, gross = 2). To
keep turnover low we rebalance on the first trading bar of each month (causal — see
``cross_section._month_start``). Non-rebalance dates ``ffill`` the last positions.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.cross_section import _month_start
from quant.alpha.overnight_intraday import tug_of_war_score


def _rebalance_weights(score: pd.DataFrame, frac: float) -> pd.DataFrame:
    """Cross-sectional dollar-neutral top/bottom quantile from a score panel."""
    idx = score.index
    reb = _month_start(idx)
    w = pd.DataFrame(np.nan, index=idx, columns=score.columns)
    for i in np.flatnonzero(reb):
        s = score.iloc[i].dropna()
        if len(s) < 4:
            continue
        k = max(1, int(len(s) * frac))
        long_ix = s.nlargest(k).index
        short_ix = s.nsmallest(k).index
        row = pd.Series(0.0, index=score.columns)
        row[long_ix] = 1.0 / k
        row[short_ix] = -1.0 / k
        w.iloc[i] = row
    return w.ffill().fillna(0.0)


def tug_of_war_ls_weights(
    bundle: dict[str, pd.DataFrame],
    *,
    lookback: int = 63,
    frac: float = 0.2,
) -> pd.DataFrame:
    """Dollar-neutral L/S weights on the overnight-intraday tug-of-war score.

    ``bundle`` must contain ``open`` and ``close`` DataFrames (columns = tickers,
    rows = ts, UTC). ``lookback`` sets the trailing session window (63d default = a
    quarter of trading days). ``frac`` is the top/bottom fraction each leg holds
    (0.2 default = quintile). Returns weights aligned with ``bundle["close"]``.
    """
    open_ = bundle["open"]
    close = bundle["close"]
    score = tug_of_war_score(open_, close, lookback=lookback)
    return _rebalance_weights(score, frac=frac).reindex_like(close).fillna(0.0)
