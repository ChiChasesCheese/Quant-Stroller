"""CreditSectorRotation — long-only US sector rotation gated by credit stress.

Economic thesis
---------------
Corporate credit spreads lead equities. When high-yield credit weakens versus
investment-grade (HYG underperforms LQD -> ``log(LQD/HYG)`` widens), risk-off
capital rotates from cyclicals (tech / consumer discretionary / industrials /
financials / materials / energy) into defensives (utilities / staples /
healthcare). The lead is well documented — Longstaff-Neis 2007 and
Amato-Furfine 2004 both find HY credit widening precedes equity weakness by
weeks-to-months — and cross-market macro work by Adrian-Boyarchenko-Giannone
(2019) confirms credit spreads dominate other financial conditions in
predicting near-term real activity.

This strategy converts that lead into a **conditional cross-sectional
universe**:

  * **HIGH stress** (credit z-score >= +1.0): rank only the three defensive
    sector ETFs {XLU, XLP, XLV} by momentum, hold top ``top_k`` equal-weight.
  * **LOW stress** (credit z-score <= -1.0): rank only the six cyclical ETFs
    {XLK, XLY, XLI, XLF, XLB, XLE} by momentum, hold top ``top_k``.
  * **NEUTRAL** (in between): rank all nine sectors, hold top ``top_k``.

We are ALWAYS 100% invested in equity sectors — never in cash and never in
bonds. That is deliberate: naive risk-off overlays that shrink to cash have
been repeatedly REJECTed in this repo (vol-managed PRs #28 / #45 both
underperform in 2008 and 2022 vs buy-and-hold because they lag the vol
signal). Instead we let credit stress **tilt the composition** while keeping
full equity beta.

Why long-only
-------------
* Sector ETFs are large-cap baskets — there is no BAB-style borrow shortage,
  so the long side captures the entire premium without needing to short.
* Short-only defensive plays (short SPY/cyclicals in stress) are already
  covered by TSMOM sleeves in the multi-asset book; this strategy is the
  *composition tilt* half of the sleeve mix, not the exposure timing half.
* The A-share PEAD post-mortem showed that "the alpha was in the short leg"
  is a real trap; keeping the long side clean sidesteps it.

Causality
---------
Credit z-score and momentum are both computed on ``shift(1)`` inputs, and the
monthly rebalance date is chosen from the *prior* period label (see
:func:`_month_start` in ``quant.alpha.cross_section``), so a value at bar ``t``
can only depend on data available at the close of ``t-1``. Truncating the
close panel or the credit series to any date ``T`` leaves every weight
``t <= T`` unchanged — verified by the ``lookahead`` unit test.

Implementation
--------------
Signature and shape match :class:`PortfolioStrategy`. ``target_weights(close)``
takes a wide ``(ts, sector)`` close panel and returns a same-shape frame with
per-row weights summing to at most ``1.0`` (equal weight across selected
sectors, zero for the rest, zero cash between rebalances is implied). The
credit series is passed in the constructor as an aligned ``pd.Series`` on the
same index as ``close`` — the caller (research script or portfolio harness)
is responsible for aligning the macro series to the close panel's calendar.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.portfolio_base import PortfolioStrategy

DEFAULT_CYCLICAL: tuple[str, ...] = ("XLK", "XLY", "XLI", "XLF", "XLB", "XLE")
DEFAULT_DEFENSIVE: tuple[str, ...] = ("XLU", "XLP", "XLV")


def _month_start_mask(idx: pd.DatetimeIndex) -> np.ndarray:
    """Boolean mask marking the first bar of each calendar month.

    Chosen from the *prior* bar's month label, so it is strictly causal —
    truncating the index at any date leaves the mask unchanged for earlier
    dates (mirrors the discipline in ``alpha.cross_section``)."""
    if len(idx) == 0:
        return np.zeros(0, dtype=bool)
    per = pd.PeriodIndex(idx, freq="M")
    flag = np.empty(len(idx), dtype=bool)
    flag[0] = True
    flag[1:] = per[1:].to_numpy() != per[:-1].to_numpy()
    return flag


def _rolling_z(series: pd.Series, window: int) -> pd.Series:
    """Trailing z-score with a minimum coverage of ``window // 2``."""
    mean = series.rolling(window, min_periods=window // 2).mean()
    std = series.rolling(window, min_periods=window // 2).std(ddof=0)
    return (series - mean) / std.replace(0.0, np.nan)


class CreditSectorRotation(PortfolioStrategy):
    """Long-only sector rotation with a credit-stress universe filter.

    Args:
        credit_stress: a ``pd.Series`` indexed on the same calendar as the
            close panel passed to :meth:`target_weights`. Higher values mean
            more credit stress. The typical construction is
            ``credit_spread_proxy(HYG, LQD)`` from
            :mod:`quant.macro.indicators`, which is
            ``log(LQD / HYG)`` — widening HY spreads push it up.
        mom_lookback: momentum lookback in bars (default 126 ~ 6 months).
        mom_skip: bars near ``t`` to skip in the momentum window (default 21
            ~ 1 month, Jegadeesh-Titman "12-1" convention).
        credit_z_window: rolling window in bars for the credit z-score
            (default 63 ~ 3 months — long enough to filter noise, short
            enough to react in a stress event).
        credit_z_threshold: absolute z-score above which the universe is
            restricted to defensives / cyclicals (default 1.0).
        top_k: number of sectors held equal-weight (default 3). Must not
            exceed the smallest sub-universe (``len(defensive)``) or the
            neutral-regime selection will always be capped.
        rebalance_days: minimum bars between rebalances (default 21). The
            actual rebalance dates are the first bar of each calendar month
            *and* every ``rebalance_days`` bars, whichever comes first —
            in practice monthly for the default value.
        cyclical: cyclical ticker tuple, default ``DEFAULT_CYCLICAL``.
        defensive: defensive ticker tuple, default ``DEFAULT_DEFENSIVE``.
    """

    name = "credit_sector_rotation"

    def __init__(
        self,
        credit_stress: pd.Series,
        *,
        mom_lookback: int = 126,
        mom_skip: int = 21,
        credit_z_window: int = 63,
        credit_z_threshold: float = 1.0,
        top_k: int = 3,
        rebalance_days: int = 21,
        cyclical: tuple[str, ...] = DEFAULT_CYCLICAL,
        defensive: tuple[str, ...] = DEFAULT_DEFENSIVE,
    ) -> None:
        if mom_lookback <= mom_skip:
            raise ValueError(f"mom_lookback ({mom_lookback}) must exceed mom_skip ({mom_skip})")
        if credit_z_window < 10:
            raise ValueError(f"credit_z_window too small: {credit_z_window}")
        if credit_z_threshold < 0:
            raise ValueError(f"credit_z_threshold must be >= 0: {credit_z_threshold}")
        if top_k < 1:
            raise ValueError(f"top_k must be >= 1: {top_k}")
        if rebalance_days < 1:
            raise ValueError(f"rebalance_days must be >= 1: {rebalance_days}")
        if top_k > len(defensive):
            raise ValueError(
                f"top_k ({top_k}) exceeds |defensive|={len(defensive)}; "
                "high-stress regime would not fill the book."
            )
        if not credit_stress.index.is_monotonic_increasing:
            raise ValueError("credit_stress index must be monotonic increasing")

        self._credit_stress = credit_stress
        self.mom_lookback = int(mom_lookback)
        self.mom_skip = int(mom_skip)
        self.credit_z_window = int(credit_z_window)
        self.credit_z_threshold = float(credit_z_threshold)
        self.top_k = int(top_k)
        self.rebalance_days = int(rebalance_days)
        self.cyclical = tuple(cyclical)
        self.defensive = tuple(defensive)

    def _regime(self, index: pd.DatetimeIndex) -> pd.Series:
        """Causal regime label per bar: -1 low stress / 0 neutral / +1 high stress.

        The credit series is z-scored on its trailing window and then
        ``shift(1)`` before the threshold comparison, so a decision on bar
        ``t`` depends only on data known at the close of ``t-1``."""
        credit = self._credit_stress.reindex(index).ffill()
        z = _rolling_z(credit, self.credit_z_window).shift(1)
        regime = pd.Series(0, index=index, dtype=int)
        regime = regime.mask(z >= self.credit_z_threshold, 1)
        regime = regime.mask(z <= -self.credit_z_threshold, -1)
        regime = regime.where(z.notna(), other=0)
        return regime

    def _momentum(self, close: pd.DataFrame) -> pd.DataFrame:
        """12-1 style momentum: ``P_{t-skip} / P_{t-lookback} - 1``, shifted for causality."""
        # ``pct_change(N).shift(skip+1)`` gives the return from t-skip-N-1 to t-skip-1,
        # so a decision on bar ``t`` uses only data known at the close of ``t-1``.
        window = self.mom_lookback - self.mom_skip
        return close.pct_change(window, fill_method=None).shift(self.mom_skip + 1)

    def target_weights(self, close: pd.DataFrame) -> pd.DataFrame:
        idx = close.index
        if not isinstance(idx, pd.DatetimeIndex):
            raise TypeError("close.index must be a DatetimeIndex")

        # Ensure both the cyclical and defensive baskets are subsets of the panel.
        available = set(close.columns)
        cyclical = tuple(c for c in self.cyclical if c in available)
        defensive = tuple(c for c in self.defensive if c in available)
        if len(defensive) < self.top_k:
            raise ValueError(
                f"panel lacks enough defensive tickers ({defensive}) for top_k={self.top_k}"
            )
        if not cyclical:
            raise ValueError("panel lacks any cyclical tickers from the configured basket")

        regime = self._regime(idx)
        mom = self._momentum(close)

        weights = pd.DataFrame(0.0, index=idx, columns=close.columns)
        universe_all = tuple(cyclical) + tuple(defensive)

        # Rebalance mask: month starts, plus every rebalance_days bars — whichever fires first.
        month_flag = _month_start_mask(idx)
        cadence_flag = np.arange(len(idx)) % self.rebalance_days == 0
        rebal_flag = month_flag | cadence_flag

        last_row: pd.Series | None = None
        for i in range(len(idx)):
            if not rebal_flag[i]:
                if last_row is not None:
                    weights.iloc[i] = last_row
                continue

            r = int(regime.iloc[i])
            if r == 1:
                candidates = defensive
            elif r == -1:
                candidates = cyclical
            else:
                candidates = universe_all

            row_mom = mom.iloc[i].reindex(list(candidates)).dropna()
            if len(row_mom) < self.top_k:
                # Not enough history for the sub-universe: fall through to the full universe
                # if it has more coverage; otherwise stay in the last known weights (or flat).
                row_mom = mom.iloc[i].reindex(list(universe_all)).dropna()
                if len(row_mom) < self.top_k:
                    if last_row is not None:
                        weights.iloc[i] = last_row
                    continue
                candidates = tuple(row_mom.index)

            picks = row_mom.nlargest(self.top_k, keep="first").index.tolist()
            row = pd.Series(0.0, index=close.columns)
            row[picks] = 1.0 / self.top_k
            weights.iloc[i] = row
            last_row = row

        return weights
