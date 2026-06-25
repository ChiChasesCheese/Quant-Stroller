"""FX short-horizon reversal factor.

Economic thesis
---------------
Over 1- to 2-week horizons, the largest recent movers among free-floating
major currencies tend to *partially* revert. The other side is end-of-day
flow that overreacts to news / order-imbalance pressure; the strategy
collects the liquidity premium that absorbs it. Distinct from the
``cs_momentum`` family on ``main``: opposite sign (sell winners / buy
losers), shorter horizon (5-10 days, not 1-12 months), and cross-sectional
across the *FX* asset class which the repo has touched almost zero times.

Why FX rather than equities for this signal
-------------------------------------------
Short-horizon reversal is the cleanest factor to *contaminate* with
bid-ask bounce. FX majors have spreads measured in fractions of a basis
point — orders of magnitude tighter than single equities — so a reversal
edge net of cost survives where the equity version often does not. The
seminal Lo-MacKinlay (1990) result is *gross* of cost; in practice the
factor zoo for equities downplays it. FX is the natural venue.

Signal construction
-------------------
The input bars frame is single-series (one currency vs USD), with the
``close`` column = **units of foreign currency per 1 USD** (the H.10 Fed
convention used by ``datasets/exchange-rates``). A *long-foreign* position
appreciates when ``close`` falls, so its log return is::

    r_long_foreign_t = -(log(close_t) - log(close_{t-1}))
                     =  log(close_{t-1}) - log(close_t)

The factor is the *sum* of long-foreign log returns over the trailing
``lookback`` days, evaluated at bar t::

    F_t = sum_{k=0}^{lookback-1} r_long_foreign_{t-k}
        = log(close_{t-lookback}) - log(close_t)

Higher F_t  → foreign currency rallied recently → *reversal candidate to
short*. The cross-sectional ranker turns F into long-short weights; this
file only computes the per-series factor, so a single-asset ``Factor``
subclass is the right shape.

Causality
---------
``F_t`` uses only ``close[t-lookback]`` and ``close[t]``, both known by
end-of-day t. The cross-sectional consumer is responsible for the extra
``shift(1)`` before trading; doing it here would conflate factor
definition with consumer behaviour.

Why no demeaning / no z-score at this layer
-------------------------------------------
Cross-sectional rank and standardisation depend on the *peer set*, which
is a portfolio-level concept. A single ``Factor`` operating on one bars
frame has no access to its peers and must stay raw. The
``FXXSReversal`` strategy in ``quant.strategy.fx_xs_reversal`` does the
cross-sectional standardisation.

References
----------
- Lo & MacKinlay (1990), "When are Contrarian Profits Due to Stock Market
  Overreaction?", Review of Financial Studies.
- Asness, Moskowitz & Pedersen (2013), "Value and Momentum Everywhere",
  Journal of Finance — short-horizon reversal as a sibling factor to the
  longer-horizon momentum premium.
- Burnside et al. (2011) on FX premia and the role of liquidity provision
  in collecting them.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.alpha.base import Factor


class FXReversalFactor(Factor):
    """Trailing-``lookback``-day long-foreign log return on an FX close series.

    The output is *positive* when the foreign currency has rallied vs USD
    (i.e. its USD-quoted price went up; the H.10 rate ``close`` went down).
    Higher value → larger reversal candidate to short on the long-foreign
    side.
    """

    def __init__(self, lookback: int = 5) -> None:
        """
        Args:
            lookback: number of bars in the trailing return window. Literature
                centres on 5-10 days for FX cross-sectional reversal; values
                outside ``[2, 30]`` are rejected so this is not silently used
                as a long-horizon momentum (opposite sign) by accident.
        """
        if not 2 <= lookback <= 30:
            raise ValueError(f"lookback must be in [2, 30], got {lookback}")
        self.lookback = int(lookback)
        self.name = f"fx_reversal_{self.lookback}"

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        if "close" not in bars.columns:
            raise ValueError("bars must contain a 'close' column")
        close = bars["close"].astype(float)
        # Long-foreign log return over lookback = log(close[t-L]) - log(close[t]).
        # Equivalent to ``-log(close).diff(L)`` and aligned on the input index.
        log_close = np.log(close.where(close > 0))
        out = -(log_close - log_close.shift(self.lookback))
        return out
