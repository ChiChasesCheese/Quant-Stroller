"""Cross-sectional overnight-vs-intraday tug-of-war strategy.

Economic thesis
---------------
Lou, Polk & Skouras (2019 JFE) show that the cross-section of stock returns
is a *tug of war* between two investor bases who trade at different times:

- **Overnight** (close→open): institutional and after-hours flow tends to
  *persist*. A name that gapped up last night is more likely to gap up
  again — informed order flow arriving at the auction.
- **Intraday** (open→close): retail attention drives the day session and
  it *reverses*. Attention-chased names on Monday give back their intraday
  gain on Tuesday.

Combining the two directions turns a modest overnight-momentum signal and
a modest intraday-reversion signal into a compound score whose two halves
reinforce rather than cancel. In sample selection language:

    score_i(t) = mean_{k=1..L} overnight_ret_i(t-k+1)
               - mean_{k=1..L} intraday_ret_i(t-k+1)

Long the top decile (positive overnight, negative intraday), short the
bottom decile. Equal-weight both sides so the book is dollar-neutral by
construction.

Why is this different from cross-sectional momentum / reversal that this
repo has already rejected? Standard 12-1 momentum and 5-day reversal look
at *close-to-close* returns and lose the two-session information the LPS
signal keeps. In the language of Lou-Polk-Skouras, close-to-close blends
persist-and-reverse: the trading day and the night cancel and the
predictive tug goes away. The overnight-intraday spread reads the two
components *separately* and takes the long from one, short from the
other.

Implementation
--------------
- Signal takes the ``open`` and ``close`` panels as a bundle. Both are
  strictly historical at the timestamp on the signal row (open[t] and
  close[t] are only known at end-of-day t).
- ``VectorEngine`` shifts the weight panel by one bar before pricing, so
  a signal computed on session t books at the close of t+1 — no
  intraday execution assumption, no lookahead.
- Rebalance every ``holding`` bars (default 5). A signal recomputed daily
  and traded weekly rides the same cost budget as ``cs_momentum``. Fresh
  signals between rebalance dates are held; there is no smoothing.
- Universe filter: a name must have at least ``min_history`` bars of
  finite score before it becomes eligible; this keeps a just-listed
  ticker's noisy first weeks out of the rank.
- Sizing: ``top_frac`` of eligible names in each leg. Setting
  ``top_frac=0.1`` on a 90-name universe gives 9-vs-9 legs. The two
  legs are each equal-weighted to 1/K, so long and short weights each
  sum to 1.0, gross exposure = 2.0, net exposure = 0.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


class OvernightIntradayXS:
    """Cross-sectional overnight-momentum minus intraday-reversion.

    Attributes:
        name: family tag, propagated into the experiment ledger.
        lookback: window (bars) over which to average the overnight and
            intraday components. A short window (3-10) is consistent with
            the fast-decay documented in LPS 2019.
        holding: rebalance cadence (bars). Between rebalances the last
            weight vector is held; realised P&L is close-to-close every bar.
        top_frac: fraction of eligible names in the top / bottom leg.
            ``0.1`` → decile long / short.
        min_history: minimum number of valid score bars before a name
            enters the ranking. Guards against listing-day artefacts.
    """

    name: str = "overnight_intraday_xs"

    def __init__(
        self,
        lookback: int = 5,
        holding: int = 5,
        top_frac: float = 0.1,
        min_history: int = 60,
    ) -> None:
        if lookback < 1:
            raise ValueError(f"lookback must be >= 1, got {lookback}")
        if holding < 1:
            raise ValueError(f"holding must be >= 1, got {holding}")
        if not 0.0 < top_frac <= 0.5:
            raise ValueError(
                f"top_frac must be in (0, 0.5], got {top_frac} — 0.5 makes long==short"
            )
        if min_history < 1:
            raise ValueError(f"min_history must be >= 1, got {min_history}")
        self.lookback = int(lookback)
        self.holding = int(holding)
        self.top_frac = float(top_frac)
        self.min_history = int(min_history)

    def target_weights(self, open_p: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
        """Compute the (date x asset) target-weight panel.

        Args:
            open_p: open price panel, columns = tickers.
            close: close price panel, aligned index and columns with ``open_p``.

        Returns:
            DataFrame with the same shape. Each row's long weights sum
            to +1, short weights to -1, non-selected names are 0. On rows
            where fewer than ``2 * ceil(N * top_frac)`` names are eligible
            the row is all zeros (no trade, hold cash).
        """
        if not open_p.index.equals(close.index) or list(open_p.columns) != list(close.columns):
            raise ValueError("open and close panels must share index and columns")

        prev_close = close.shift(1)
        overnight = (open_p / prev_close - 1.0).where(prev_close > 0)
        intraday = (close / open_p - 1.0).where(open_p > 0)
        overnight = overnight.replace([np.inf, -np.inf], np.nan)
        intraday = intraday.replace([np.inf, -np.inf], np.nan)

        overnight_avg = overnight.rolling(self.lookback, min_periods=self.lookback).mean()
        intraday_avg = intraday.rolling(self.lookback, min_periods=self.lookback).mean()

        # LPS tug-of-war: long recent overnight winners, short recent intraday winners.
        score = overnight_avg - intraday_avg

        # Eligibility: a name has ``min_history`` prior finite scores. cumsum on
        # ``notna()`` is strictly causal.
        valid_count = score.notna().astype(int).cumsum()
        eligible = valid_count >= self.min_history
        score_masked = score.where(eligible)

        # Cross-sectional ranking. ``method='first'`` deterministically breaks ties
        # by column order so runs are reproducible.
        n_eligible = score_masked.notna().sum(axis=1)
        k_per_side = np.maximum(1, np.ceil(n_eligible * self.top_frac).astype(int))

        # Ascending rank -> 1 is smallest; descending rank -> 1 is largest.
        rank_high = score_masked.rank(axis=1, ascending=False, method="first")
        rank_low = score_masked.rank(axis=1, ascending=True, method="first")

        k_series = pd.Series(k_per_side.values, index=score_masked.index)
        k_broad = pd.DataFrame(
            np.repeat(k_series.values[:, None], score_masked.shape[1], axis=1),
            index=score_masked.index,
            columns=score_masked.columns,
        )
        long_mask = (rank_high <= k_broad).astype(float)
        short_mask = (rank_low <= k_broad).astype(float)

        # Rows without enough eligible names on both sides ⇒ hold cash.
        min_names_both_sides = 2 * k_series
        insufficient = n_eligible.values < min_names_both_sides.values
        if insufficient.any():
            zero_rows = pd.Series(insufficient, index=score_masked.index)
            long_mask.loc[zero_rows] = 0.0
            short_mask.loc[zero_rows] = 0.0

        long_sum = long_mask.sum(axis=1).replace(0, np.nan)
        short_sum = short_mask.sum(axis=1).replace(0, np.nan)
        long_w = long_mask.div(long_sum, axis=0).fillna(0.0)
        short_w = short_mask.div(short_sum, axis=0).fillna(0.0)
        w = long_w - short_w

        if self.holding > 1:
            # Rebalance only every ``holding`` bars. Between rebalances the vector
            # is held (ffill), so realised P&L is close-to-close every bar but the
            # transaction schedule is weekly.
            rebalance_mask = np.arange(len(w)) % self.holding == 0
            w_gated = w.where(pd.Series(rebalance_mask, index=w.index))
            w = w_gated.ffill().fillna(0.0)

        return w

    def signal_fn(self, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        """Adapter for ``run_experiment``. The bundle must carry ``open`` and
        ``close`` panels aligned on the same (date, asset) grid."""
        if "open" not in bundle or "close" not in bundle:
            raise KeyError("bundle must contain 'open' and 'close' panels for OvernightIntradayXS")
        return self.target_weights(bundle["open"], bundle["close"])
