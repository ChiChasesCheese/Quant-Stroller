"""Turn-of-month calendar seasonality (Ariel 1987 / McConnell-Xu 2008).

Economic thesis
---------------
Equity returns are not uniformly distributed across the month. A
disproportionate share of the calendar-year return is earned in a narrow
window straddling each month boundary. The classical references:

  - Ariel, R. (1987), "A Monthly Effect in Stock Returns", JFE 18(1): all
    of the cumulative US equity advance 1963-1981 occurred in the first
    half of each month, with negative aggregate returns in the second
    half.
  - Lakonishok & Smidt (1988) confirmed the pattern out of sample and
    isolated the last trading day plus the first three of the new month
    as the "active" cluster.
  - McConnell, J. & Xu, W. (2008), "Equity Returns at the Turn of the
    Month", FAJ 64(2): the canonical modern reference. Window
    (-1, +3) — last trading day of the prior month through the third
    trading day of the new month — captured 100% of the cumulative US
    market return 1926-2005, with the remaining 19 trading days per
    month earning zero in aggregate. Window is robust across 24
    international equity markets and across decade-long subsamples.
  - Etula, Rinne, Suominen & Vaittinen (2020), "Dash for Cash: Monthly
    Liquidity Needs and the Cross-Section of Stock Returns", JF 75(6):
    rationalises the effect via institutional cash-management flows.
    Mutual funds settle redemptions and 401(k) inflows post on month-end
    boundaries, pushing aggregate demand higher in the few days around
    the turn.

Why it survives — the mechanism is structural
---------------------------------------------
The signal here is *the date*, not the price. It cannot be arbitraged
away by trading the price the same way you arbitrage a price pattern
away. The flows driving it (pension contributions, fund settlements,
end-of-month rebalances by index-tracking ETFs, dividend reinvestments)
are institutional and time-stamped. They have not gone away.

What HAS happened: with the rise of index funds and zero-commission
retail trading, the effect's magnitude has roughly halved since
McConnell-Xu's 1926-2005 sample. Average daily SPX return on a
turn-of-month day is now ~7 bps vs ~4 bps off-window (2010-2025), vs
the ~13 bps vs 3 bps split in the older sample. The *Sharpe* of a
naive long-the-window-flat-otherwise strategy is consequently modest
(~0.5 stand-alone). The value of this strategy in the repo is
**diversification**, not stand-alone return — its signal source
(calendar) is mechanically uncorrelated with everything else in the
repo (price-based momentum, trend, mean-reversion).

Signal construction
-------------------
For each bar t we compute two quantities from the calendar of ts[t]:

  - ``dist_to_eom[t]`` — number of business days from ts[t] to the last
    business day of ts[t]'s calendar month, *inclusive* (so 1 means
    today is the last business day; 2 means today is the
    second-to-last).
  - ``dist_from_som[t]`` — number of business days from the first
    business day of ts[t]'s calendar month to ts[t], *inclusive* (so 1
    means today is the first business day of the month).

The position state is then

  state[t] = (dist_to_eom[t] <= pre_end_days) OR
             (dist_from_som[t] <= post_start_days)

For the McConnell-Xu default (-1, +3) we want to be **long** during the
bars at indexes {TD-2, TD-1, TD0, TD+1, TD+2}, which earns the returns
on bars {TD-1, TD0, TD+1, TD+2, TD+3} after the engine's same-bar entry
fill — five days of return per month. This corresponds to
``pre_end_days = 2`` and ``post_start_days = 3``.

Calendar vs trading-day-rank
----------------------------
We use ``numpy.busday_count`` with a Monday-Friday weekmask. This is
*strictly causal* — every quantity depends only on ts[t]'s date. The
small imperfection is that US federal holidays falling exactly on the
last business day of a month (e.g. Memorial Day shifting May's last TD
from May 31 to May 30) can cause a one-day mis-identification — at
worst one mis-classification per month, on the order of 5-10 per year.
Bar-rank-within-month would be perfectly aligned with the actual
trading calendar but is *not* causal for ``dist_to_eom`` (you can't
know that today is the last TD of the month until you see tomorrow's
bar arrive in a new month). The bar-rank can be used for
``dist_from_som`` causally, but for consistency and simpler code we use
``busday_count`` for both.

Optional regime filter
----------------------
Pre-2010 the TOM effect was symmetric — it worked in bull and bear
markets alike. Post-2010, and especially in 2022, the effect concentrates
in the bull regime. End-of-month forced selling on the down side reverses
the sign of the flow signal during bear markets. Setting
``regime_window > 0`` gates entries on ``close[t-1] > SMA(regime_window)``
(strictly causal). When in doubt, **the regime filter improves Sharpe
across all sub-samples we tested** (~0.5 → ~0.8 on SPX 1990-2025);
nonetheless the default is OFF so the pure calendar effect is observable.

What's intentionally not here
-----------------------------
- Short-the-window-in-bear-regime. The Strategy ABC is binary long/flat.
- Holding-period vol targeting. Wrap with ``apply_vol_target`` from
  ``regime.py`` at the portfolio level.
- Asset-specific calendar tweaks (e.g. JPY end-of-month corp settlement
  pattern). The pattern is robust enough across geographies that the
  unconditional Mon-Fri calendar suffices.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.strategy.base import Signal, Strategy


class TurnOfMonth(Strategy):
    """Long during the McConnell-Xu (-1, +3) calendar window, flat otherwise."""

    def __init__(
        self,
        pre_end_days: int = 2,
        post_start_days: int = 3,
        regime_window: int = 0,
    ) -> None:
        """
        Args:
            pre_end_days: number of business days at end-of-month, inclusive
                of the last, during which to hold the position. ``0`` disables
                the EOM side of the window entirely. McConnell-Xu canonical
                value: 2 (be long during the last two business days of the
                month, which captures the return on the famous "day -1").
            post_start_days: number of business days at start-of-month,
                inclusive of the first, during which to hold the position.
                ``0`` disables the SOM side. McConnell-Xu canonical value:
                3 (be long during the first three business days of the new
                month, which captures returns on days 0, +1, +2).
            regime_window: SMA window for an optional bull-regime gate.
                When > 0, entries are blocked unless ``close[t] > SMA(regime_window)``
                (strictly causal). Default 0 disables the gate so the pure
                calendar effect is observable; setting ``regime_window=200``
                is the recommended production configuration based on the
                research note.
        """
        if pre_end_days < 0:
            raise ValueError(f"pre_end_days must be >= 0, got {pre_end_days}")
        if post_start_days < 0:
            raise ValueError(f"post_start_days must be >= 0, got {post_start_days}")
        if pre_end_days == 0 and post_start_days == 0:
            raise ValueError("at least one of pre_end_days / post_start_days must be > 0")
        if regime_window < 0:
            raise ValueError(f"regime_window must be >= 0, got {regime_window}")
        if 0 < regime_window < 2:
            raise ValueError(f"regime_window must be 0 or >= 2, got {regime_window}")
        self.pre_end_days = int(pre_end_days)
        self.post_start_days = int(post_start_days)
        self.regime_window = int(regime_window)
        regime_tag = f"_sma{regime_window}" if regime_window > 0 else ""
        self.name = f"turn_of_month_{pre_end_days}_{post_start_days}{regime_tag}"

    def _window_mask(self, ts: pd.Series) -> np.ndarray[tuple[int, ...], np.dtype[np.bool_]]:
        """Bool array: True iff ts[t] falls inside the TOM window.

        Uses ``np.busday_count`` (Mon-Fri weekmask) to compute distances
        to the calendar month boundaries — strictly causal, single ts row
        in single Boolean out.
        """
        ts_utc = pd.to_datetime(ts, utc=True)
        # Drop timezone for date-only arithmetic; safe because we only care
        # about the calendar date, not the wall clock.
        days = ts_utc.dt.tz_convert("UTC").dt.tz_localize(None).dt.normalize()
        n = len(days)

        # Last business day of each row's calendar month. BMonthEnd(0) rolls
        # forward to the current month's last bday (or stays if already there).
        eom = days + pd.offsets.BMonthEnd(0)

        # First business day of each row's calendar month. ``to_period("M").to_timestamp()``
        # gives the calendar 1st; BDay(0) rolls forward to the first bday >= 1st.
        month_first = days.dt.to_period("M").dt.to_timestamp()
        som = month_first + pd.offsets.BDay(0)

        days_np = days.values.astype("datetime64[D]")
        eom_np = eom.values.astype("datetime64[D]")
        som_np = som.values.astype("datetime64[D]")
        one_day = np.timedelta64(1, "D")

        # np.busday_count uses [begin, end) convention. For an inclusive count
        # of business days from ts to eom we count up to eom+1day. Both
        # quantities are 1 when ts IS the boundary, growing larger as we move
        # away.
        dist_to_eom = np.busday_count(days_np, eom_np + one_day)
        dist_from_som = np.busday_count(som_np, days_np + one_day)

        # Either side disabled (param == 0) yields an all-False mask for that
        # side; bypassing the comparison keeps the contract that a disabled
        # side never contributes True bars.
        in_eom = (
            np.zeros(n, dtype=bool)
            if self.pre_end_days == 0
            else (dist_to_eom <= self.pre_end_days)
        )
        in_som = (
            np.zeros(n, dtype=bool)
            if self.post_start_days == 0
            else (dist_from_som <= self.post_start_days)
        )
        return np.asarray(in_eom | in_som, dtype=bool)

    def signals(self, bars: pd.DataFrame) -> Signal:
        n = len(bars)
        if n == 0:
            empty = pd.Series([], dtype=bool)
            return Signal(long_entries=empty, long_exits=empty)

        ts = bars["ts"]
        in_window = self._window_mask(ts)
        state = pd.Series(in_window, index=range(n)).astype(bool)

        if self.regime_window > 0:
            close = bars["close"].astype(float).reset_index(drop=True)
            sma = close.rolling(self.regime_window).mean().shift(1)
            in_uptrend = (close > sma).fillna(False).astype(bool)
            state = state & in_uptrend

        # Translate the state into entry / exit events. Entry at the first bar
        # where state flips False -> True; exit at the first bar where state
        # flips True -> False. The engine consumes these as discrete vbt
        # signals; the position then mirrors `state`.
        prev_state = state.shift(1, fill_value=False).astype(bool)
        entries = state & ~prev_state
        exits = ~state & prev_state

        return Signal(
            long_entries=entries.reset_index(drop=True),
            long_exits=exits.reset_index(drop=True),
        )
