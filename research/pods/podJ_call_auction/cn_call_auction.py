"""A-share opening call-auction (09:25) order-book microstructure signals.

Every trading day the Shanghai/Shenzhen exchanges run a **call auction from 09:15 to 09:25**:
orders accumulate, no trade prints, and at 09:25 a single clearing price is computed that maximizes
executed volume. That clearing price *is* the day's open. The fornax snapshot
``cn_stock/call_auction/call_auction_<year>.parquet`` freezes the five-deep limit-order book at that
instant (``a1_p..a5_p`` / ``a1_v..a5_v`` asks, ``b1_p..b5_p`` / ``b1_v..b5_v`` bids, plus the
clearing ``current`` / ``volume`` / ``money``) for ~2600 names a day, 2016→2026.

This is the one moment of the A-share day when **overnight information is released in one shot**
into a batch mechanism: institutions that must trade place informed orders into the auction, and
retail chases the overnight headline. The residual book left standing after the auction clears —
how much unfilled buy interest sits above the ask stack, how far the clearing price gapped, how
abnormal the auction's own volume was — is a direct read on that imbalance.

Five primitives, all strictly same-bar-observable (everything is known at 09:25 of the bar it is
indexed on, so a truncation-invariance sweep passes by construction):

- :func:`auction_features` — one long frame of per-(date, code) microstructure: quantity- and
  **notional-weighted order-book imbalance** (OIB), top-of-book spread in bps, depth skew,
  and the *unfilled-pressure* ratio (cleared volume over cleared volume + residual book).
- :func:`volume_shock` — auction volume over its own trailing median: an attention spike.
- :func:`auction_gap` — clearing price over the previous (adjusted) close: overnight repricing.
- :func:`auction_tradable` — the **limit-up screen**. A name whose auction clears at ``high_limit``
  (one-字 涨停, typically with an empty ask stack) shows a maximal OIB and *cannot be bought*.
  Not excluding it is the classic fake-alpha generator in this data; this mask is mandatory.
- :func:`tail_weights` / :func:`hold_overlap` / :func:`ewma` — the deployability layer. A raw daily
  cross-sectional auction signal churns 200-500x a year and dies against the A-share ~21bps
  one-way cost wall, so the only interesting question is what survives after the tail is narrowed
  (``frac``), the book is overlapped over a holding period (``hold``), and/or the score is smoothed
  (``span``).

Execution convention (the easiest place to fake a look-ahead): the signal is observable at 09:25,
so the *earliest* fill is the day's own open. Feed the back-adjusted **open** panel as the price
panel and ``VectorEngine``'s one-bar shift makes a weight formed on bar ``t`` earn
``open[t+1]/open[t] - 1`` — entry at the signal day's open, exit at the next open. Feeding the
adjusted *close* panel instead gives the conservative "signal at 09:25, execute at that day's
close" variant. Never price this off the previous close.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt
import pandas as pd

LEVELS = 5
ASK_PRICE_COLS = tuple(f"a{i}_p" for i in range(1, LEVELS + 1))
ASK_VOL_COLS = tuple(f"a{i}_v" for i in range(1, LEVELS + 1))
BID_PRICE_COLS = tuple(f"b{i}_p" for i in range(1, LEVELS + 1))
BID_VOL_COLS = tuple(f"b{i}_v" for i in range(1, LEVELS + 1))
#: Columns :func:`auction_features` requires of a raw snapshot frame.
SNAPSHOT_COLS = (
    "code",
    "time",
    "current",
    "volume",
    "money",
    *ASK_PRICE_COLS,
    *ASK_VOL_COLS,
    *BID_PRICE_COLS,
    *BID_VOL_COLS,
)
#: Columns :func:`auction_features` emits.
FEATURE_COLS = (
    "date",
    "code",
    "price",
    "volume",
    "money",
    "ask_qty",
    "bid_qty",
    "ask_touch_qty",
    "bid_touch_qty",
    "ask_notional",
    "bid_notional",
    "oib_qty",
    "oib_money",
    "spread_bps",
    "depth_skew",
    "fill_ratio",
)

_FloatArr = npt.NDArray[np.float64]


# ------------------------------------------------------------------------- snapshot -> features ----
def auction_date(times: pd.Series) -> pd.Series:
    """Snapshot ``time`` (09:25:xx, exchange-local) -> the UTC-midnight trading date.

    The fornax parquets store ``time`` tz-naive in exchange local time, and the daily price
    parquets store ``date`` tz-naive at midnight; both are read as UTC elsewhere in this repo, so
    normalizing the naive local timestamp and localizing to UTC lines the two up exactly. A
    tz-aware column (a future vendor change) is first converted back to Asia/Shanghai so the
    trading date never slips a day.
    """
    ts = pd.to_datetime(times)
    if isinstance(ts.dtype, pd.DatetimeTZDtype):
        ts = ts.dt.tz_convert("Asia/Shanghai").dt.tz_localize(None)
    return ts.dt.normalize().dt.tz_localize("UTC")


def _side(prices: pd.DataFrame, volumes: pd.DataFrame) -> tuple[_FloatArr, _FloatArr, _FloatArr]:
    """(price, qty, notional) arrays for one book side; non-positive prices are absent levels."""
    p: _FloatArr = prices.to_numpy(dtype=float)
    v: _FloatArr = volumes.to_numpy(dtype=float)
    p = np.where(p > 0.0, p, np.nan)
    v = np.where(np.isfinite(p) & (v > 0.0), v, 0.0)
    qty: _FloatArr = v.sum(axis=1)
    notional: _FloatArr = np.where(np.isfinite(p), p * v, 0.0).sum(axis=1)
    return p, qty, notional


def _ratio(a: _FloatArr, b: _FloatArr) -> _FloatArr:
    """``(a - b) / (a + b)`` with a zero (or non-finite) denominator mapped to NaN."""
    denom = a + b
    out: _FloatArr = np.where(denom > 0.0, (a - b) / np.where(denom > 0.0, denom, 1.0), np.nan)
    return out


def auction_features(snap: pd.DataFrame, *, depth: int = LEVELS) -> pd.DataFrame:
    """Raw 09:25 snapshot rows -> a long per-(date, code) microstructure frame.

    ``depth`` (1..5) chooses how many book levels the imbalance aggregates. Levels quoted at a
    non-positive price are treated as *absent* (the vendor writes 0.0 for an empty level — a
    limit-up name typically has an entirely empty ask stack), so they contribute no quantity and no
    notional rather than a spurious zero-price fill.

    Emitted columns (:data:`FEATURE_COLS`):

    ``oib_qty``   ``(Σbid_v - Σask_v) / (Σbid_v + Σask_v)`` — the plain share-count imbalance.
    ``oib_money`` the same on ``Σ price x volume`` — the notional-weighted imbalance, which does not
                  let a deep, far-away penny level outweigh size at the touch.
    ``spread_bps`` ``(a1_p - b1_p) / mid x 1e4``; ``depth_skew`` the top-of-book volume imbalance.
    ``fill_ratio`` ``volume / (volume + Σask_v + Σbid_v)`` — how much of the assembled interest
                  actually cleared; a low value means heavy *unfilled* residual pressure.

    All of it is observable at 09:25 of ``date``: no shifting, no forward reference.
    """
    if not 1 <= int(depth) <= LEVELS:
        raise ValueError(f"depth must be in 1..{LEVELS}, got {depth}")
    missing = [c for c in SNAPSHOT_COLS if c not in snap.columns]
    if missing:
        raise KeyError(f"call-auction snapshot missing columns: {missing}")
    d = int(depth)
    df = snap.loc[:, list(SNAPSHOT_COLS)]
    ask_p, ask_qty, ask_notional = _side(
        df.loc[:, list(ASK_PRICE_COLS[:d])], df.loc[:, list(ASK_VOL_COLS[:d])]
    )
    bid_p, bid_qty, bid_notional = _side(
        df.loc[:, list(BID_PRICE_COLS[:d])], df.loc[:, list(BID_VOL_COLS[:d])]
    )
    a1 = ask_p[:, 0]
    b1 = bid_p[:, 0]
    mid = (a1 + b1) / 2.0
    a1v: _FloatArr = df["a1_v"].to_numpy(dtype=float)
    b1v: _FloatArr = df["b1_v"].to_numpy(dtype=float)
    price: _FloatArr = df["current"].to_numpy(dtype=float)
    volume: _FloatArr = df["volume"].to_numpy(dtype=float)
    residual = ask_qty + bid_qty
    out = pd.DataFrame(
        {
            "date": auction_date(df["time"]).to_numpy(),
            "code": df["code"].astype(str).to_numpy(),
            "price": np.where(price > 0.0, price, np.nan),
            "volume": np.where(volume >= 0.0, volume, np.nan),
            "money": df["money"].to_numpy(dtype=float),
            "ask_qty": ask_qty,
            "bid_qty": bid_qty,
            # top-of-book size, kept separate: an EMPTY ask touch (a1_v == 0) is the sharpest
            # single tell of a one-字 limit-up auction, sharper than the aggregate stack.
            "ask_touch_qty": np.maximum(a1v, 0.0),
            "bid_touch_qty": np.maximum(b1v, 0.0),
            "ask_notional": ask_notional,
            "bid_notional": bid_notional,
            "oib_qty": _ratio(bid_qty, ask_qty),
            "oib_money": _ratio(bid_notional, ask_notional),
            "spread_bps": np.where(
                mid > 0.0, (a1 - b1) / np.where(mid > 0.0, mid, 1.0) * 1e4, np.nan
            ),
            "depth_skew": _ratio(np.maximum(b1v, 0.0), np.maximum(a1v, 0.0)),
            "fill_ratio": np.where(
                (volume + residual) > 0.0,
                volume / np.where((volume + residual) > 0.0, volume + residual, 1.0),
                np.nan,
            ),
        }
    )
    return out.loc[:, list(FEATURE_COLS)]


def to_panel(
    long: pd.DataFrame,
    value_col: str,
    *,
    index: pd.DatetimeIndex | None = None,
    columns: pd.Index | None = None,
) -> pd.DataFrame:
    """Long ``[date, code, <value_col>]`` -> a ``date x code`` panel, optionally reindexed.

    Duplicate (date, code) rows keep the LAST one in the frame's own order (the vendor
    occasionally repeats a snapshot); ``index`` / ``columns`` align the result onto the price
    panel's grid so every downstream panel shares one calendar and one universe.
    """
    if value_col not in long.columns:
        raise KeyError(f"long frame has no column {value_col!r}")
    wide = long.pivot_table(index="date", columns="code", values=value_col, aggfunc="last")
    wide = wide.sort_index()
    if index is not None:
        wide = wide.reindex(index=index)
    if columns is not None:
        wide = wide.reindex(columns=columns)
    return wide


# ----------------------------------------------------------------------------- derived signals ----
def volume_shock(volume: pd.DataFrame, *, window: int = 20, min_periods: int = 5) -> pd.DataFrame:
    """Auction volume over its own **trailing** median — an attention-spike ratio.

    The denominator is shifted one bar before rolling, so today's own (possibly enormous) auction
    volume never inflates the baseline it is being compared against. Values are a plain ratio, not
    a log: rank the panel (or :func:`quant.alpha.features.cs_zscore` it) before combining, since the
    raw ratio is heavy-tailed by construction. Names with fewer than ``min_periods`` prior
    observations read NaN.
    """
    base = volume.shift(1).rolling(int(window), min_periods=int(min_periods)).median()
    return volume.div(base.where(base > 0.0))


def auction_gap(auction_price: pd.DataFrame, prev_close: pd.DataFrame) -> pd.DataFrame:
    """Overnight repricing: ``auction clearing price / previous close - 1``.

    Both panels must live in the SAME adjustment space (both back-adjusted, or both raw within a
    span with no corporate action) — mixing an unadjusted auction price with an adjusted close
    manufactures a fake gap on every ex-dividend day. ``prev_close`` is the close panel already
    lagged by the caller (or pass ``close.shift(1)``).
    """
    return auction_price.div(prev_close.where(prev_close > 0.0)) - 1.0


def unfilled_pressure(long: pd.DataFrame) -> pd.Series:
    """``1 - fill_ratio``: the share of assembled auction interest left standing unfilled."""
    return 1.0 - long["fill_ratio"]


def limit_screen(
    *,
    auction_price: pd.DataFrame,
    high_limit: pd.DataFrame,
    low_limit: pd.DataFrame,
    ask_touch_qty: pd.DataFrame,
    ask_qty: pd.DataFrame | None = None,
    tol: float = 1e-6,
) -> dict[str, pd.DataFrame]:
    """Per-reason boolean exclusion masks behind :func:`auction_tradable` (for the audit receipt).

    ``no_auction``    the auction produced no clearing price (``current <= 0`` / missing). On this
                      dataset that is 10.3% of rows in 2018 falling to 0.5% by 2025 — a
                      systematically time-varying, NOT random, hole. It is a **signal-side**
                      exclusion only: the name keeps its price bar and stays in the benchmark
                      basket, so dropping it never manufactures survivorship on the return side.
    ``limit_up``      ``price >= high_limit - tol`` **or** an empty ask touch (``a1_v <= 0``) — the
                      one-字 涨停 case. The empty-touch test catches the auctions that clear a tick
                      under the printed limit with literally no seller, which the price test alone
                      misses.
    ``limit_down``    ``price <= low_limit + tol`` — a broken one-sided book, unexitable next bar.
    ``no_ask_stack``  the whole five-deep ask stack is empty (only checked when ``ask_qty`` given).
    """
    price = auction_price.where(auction_price > 0.0)
    hi = high_limit.where(high_limit > 0.0)
    lo = low_limit.where(low_limit > 0.0)
    empty_touch = ~(ask_touch_qty.fillna(0.0) > 0.0)
    masks = {
        "no_auction": price.isna(),
        "limit_up": (price >= hi - float(tol)).fillna(False) | (price.notna() & empty_touch),
        "limit_down": (price <= lo + float(tol)).fillna(False),
    }
    if ask_qty is not None:
        masks["no_ask_stack"] = price.notna() & ~(ask_qty.fillna(0.0) > 0.0)
    return masks


def auction_tradable(
    *,
    auction_price: pd.DataFrame,
    high_limit: pd.DataFrame,
    low_limit: pd.DataFrame,
    ask_touch_qty: pd.DataFrame,
    ask_qty: pd.DataFrame | None = None,
    tol: float = 1e-6,
) -> pd.DataFrame:
    """Mandatory limit screen: ``1.0`` where the auction is actually buyable, NaN where it is not.

    The union of every :func:`limit_screen` reason, as a 1.0/NaN float mask so it multiplies
    cleanly into a score panel. **This mask constrains the SIGNAL only** — the price panel that
    returns are computed from is untouched, so an excluded name still exists, still prices, and
    still sits in the equal-weight benchmark. Excluding on the return side instead would be a
    survivorship bias.

    Skipping this screen is the single classic way to manufacture fake alpha out of this dataset:
    a limit-up auction shows the largest possible buy imbalance and is unbuyable at any size.
    """
    masks = limit_screen(
        auction_price=auction_price,
        high_limit=high_limit,
        low_limit=low_limit,
        ask_touch_qty=ask_touch_qty,
        ask_qty=ask_qty,
        tol=tol,
    )
    bad = None
    for m in masks.values():
        bad = m if bad is None else (bad | m)
    assert bad is not None
    ok = ~bad
    return ok.astype(float).where(ok)


def ewma(panel: pd.DataFrame, span: int) -> pd.DataFrame:
    """Causal EWMA smoothing of a score panel (``span <= 1`` is the identity).

    ``adjust=False`` makes the value at ``t`` a pure recursion over rows ``<= t``, so truncating
    the panel's future never moves an earlier row — the smoothing is a turnover knob, not a peek.
    """
    if int(span) <= 1:
        return panel
    return panel.ewm(span=int(span), adjust=False, min_periods=1).mean()


def tail_weights(score: pd.DataFrame, *, frac: float, mode: str = "long_only") -> pd.DataFrame:
    """Equal-weight the extreme ``frac`` tail(s) of each bar's cross-section.

    ``mode="long_only"`` is the deployable A-share book: long the top ``frac`` by score, weights
    summing to 1. ``mode="dollar_neutral"`` longs the top and shorts the bottom at ±0.5 each — a
    **non-deployable diagnostic** (single-name shorting is not available to A-share retail /
    propshop accounts), useful only to read the specific edge with market beta netted out.

    ``frac`` is deliberately small in this pod (2-5%): the whole cost-wall argument is that only an
    extreme tail can carry enough gross edge per unit of turnover to clear ~21bps a side.
    """
    if mode not in ("long_only", "dollar_neutral"):
        raise ValueError(f"mode must be 'long_only' or 'dollar_neutral', got {mode!r}")
    if not 0.0 < float(frac) <= 1.0:
        raise ValueError(f"frac must be in (0, 1], got {frac}")
    live = score.notna()
    n_live = live.sum(axis=1)
    k = np.maximum(1, (n_live * float(frac)).astype(int))
    hi = score.rank(axis=1, ascending=False, method="first")
    top = hi.le(k, axis=0) & live
    if mode == "long_only":
        n_top = top.sum(axis=1)
        return top.astype(float).div(n_top.where(n_top > 0), axis=0).fillna(0.0)
    lo = score.rank(axis=1, ascending=True, method="first")
    bot = lo.le(k, axis=0) & live & ~top
    n_top = top.sum(axis=1)
    n_bot = bot.sum(axis=1)
    longs = top.astype(float).div(n_top.where(n_top > 0), axis=0).fillna(0.0) * 0.5
    shorts = bot.astype(float).div(n_bot.where(n_bot > 0), axis=0).fillna(0.0) * 0.5
    return longs - shorts


def hold_overlap(weights: pd.DataFrame, hold: int) -> pd.DataFrame:
    """Overlapping-portfolio holding period: average the last ``hold`` target books.

    The Jegadeesh-Titman construction. A name selected on bar ``t`` stays in the book for ``hold``
    bars (with linearly decaying weight as older slices roll off), gross exposure is preserved
    (each slice sums to 1, so the average does too), and one-way turnover falls by roughly ``1/hold``.
    Strictly backward-looking, so truncation invariance is unaffected. ``hold <= 1`` is the identity.
    """
    if int(hold) <= 1:
        return weights
    return weights.rolling(int(hold), min_periods=1).mean()


def annualized_turnover(weights: pd.DataFrame, *, periods_per_year: int) -> float:
    """Mean per-bar one-way turnover ``Σ|Δw|`` annualized — the x-axis of the cost frontier."""
    if weights.empty:
        return float("nan")
    dw = weights.diff().abs().sum(axis=1)
    return float(dw.mean() * float(periods_per_year))


def breakeven_bps(gross_returns: pd.Series, weights: pd.DataFrame) -> float:
    """One-way cost (bps) at which a gross return stream's mean drops to zero.

    ``mean(gross) / mean(Σ|Δw|) x 1e4`` — cost enters the vectorized engine as
    ``Σ|Δw| x fee``, so this is exactly the fee that erases the average bar's gross profit. The
    single number that says *where the cost wall stands* for a given turnover configuration.
    """
    dw = weights.diff().abs().sum(axis=1).reindex(gross_returns.index)
    mean_dw = float(dw.mean())
    if not np.isfinite(mean_dw) or mean_dw <= 0.0:
        return float("nan")
    return float(gross_returns.mean() / mean_dw * 1e4)
