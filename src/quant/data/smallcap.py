"""US small-cap / micro-cap survivorship-free research universe.

The S&P 500 panel (:func:`quant.data.panel.us_ohlcv_panels`) is the *large*-cap cross-section.
This module is its small-cap twin: the universe of names that are **not** in the index — the
native habitat of the classic "small-only" anomalies (short-term reversal, low-vol / BAB,
illiquidity premium) that go flat or negative on large caps.

The hard constraint: the EODHD $29.99 symbol list carries **no market-cap or sector field**, so
small-cap membership cannot be a cap cutoff. Instead it is defined *dynamically from causal
average dollar volume* (ADV, the only size proxy the price data gives us), point-in-time:

1. **enumerate** exchange-listed common stock (active + delisted), dropping deep-OTC tiers
   (PINK / NMFQS / OTCGREY / OTCQB / …) that are un-tradeable junk — :func:`us_listed_common_stock`;
2. **exclude** the current S&P 500 members (they are large-cap by definition) via the same
   point-in-time membership used by :class:`~quant.data.universe.SP500Universe`;
3. **floor** to tradeable names — a trailing-ADV floor (a $0.5M propshop must be able to get in)
   and a penny-stock price floor;
4. **keep the least-liquid bucket** by trailing ADV (the genuinely small names, so a large ADR or
   a name just outside the index doesn't sneak in as "small").

Every liquidity/price input is **lagged** (``shift(1)``): a name's own current-bar volume can
never make it a member today, so the universe is free of look-ahead. Delisted names are held
while they were alive and then terminate, so the panel is survivorship-free (a delisted series
ends early — verified by :func:`quant.data.quality.audit_universe`).

Like the rest of the data layer this is **raw-only**: off fornax the raw store is absent and the
panel comes back empty. It lives inside ``quant.data`` so it may read the raw zone directly."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from quant.data.panel import gate_assembled_panels
from quant.data.raw import raw_ohlcv_panels, raw_symbol_records
from quant.data.universe import SP500Universe

# Real listing venues for US common stock. Everything else in the EODHD ``Exchange`` field
# (PINK/NMFQS/OTCGREY/OTCQB/OTCQX/OTCCE/OTCMKTS/OTCBB and the ``US`` index pseudo-venue) is a
# deep-OTC / non-tradeable tier we never want in a research universe.
LISTED_EXCHANGES: tuple[str, ...] = ("NASDAQ", "NYSE", "NYSE ARCA", "BATS", "AMEX", "NYSE MKT")
_COMMON_STOCK: tuple[str, ...] = ("Common Stock",)
_OHLCV = ["open", "high", "low", "close", "volume"]


def us_listed_common_stock(
    *,
    root: Path | str | None = None,
    exchanges: tuple[str, ...] = LISTED_EXCHANGES,
    include_delisted: bool = True,
    types: tuple[str, ...] = _COMMON_STOCK,
) -> list[str]:
    """Codes for exchange-listed US common stock (active + delisted), deep-OTC dropped.

    The broad universe the small-cap membership is carved out of: filter the archived symbol
    lists to ``types`` (common stock) traded on a real ``exchanges`` venue. ``include_delisted``
    defaults True so the enumeration is survivorship-free from the start."""
    rows = raw_symbol_records("US", root=root, include_delisted=include_delisted)
    allow = set(exchanges)
    keep = set(types)
    codes = {str(r["Code"]) for r in rows if r.get("Type") in keep and r.get("Exchange") in allow}
    return sorted(codes)


def _lagged_adv(close: pd.DataFrame, volume: pd.DataFrame, window: int) -> pd.DataFrame:
    """Trailing ``window``-bar average dollar volume, known as of the prior bar (causal).

    ``min_periods`` tolerates the interior NaNs that pepper a wide microcap panel (clean_panel
    bad-tick removal + IPO/delist edges), so a name with partial history still gets an ADV instead
    of the whole trailing window collapsing to NaN."""
    dollar = close * volume.reindex(index=close.index, columns=close.columns)
    min_periods = min(window, max(1, window // 3))
    return dollar.rolling(window, min_periods=min_periods).mean().shift(1)


def real_sessions(close: pd.DataFrame, *, min_coverage: float = 0.1) -> pd.DatetimeIndex:
    """The dates that are genuine trading sessions, dropping off-calendar junk timestamps.

    The raw union index across ~20k names picks up stray dates from a handful of malformed
    delisted parquets (weekend/holiday prints) where almost nothing trades. A single such date
    inside a rolling window NaNs the whole window for *every* name, so ADV / vol / return factors
    silently collapse. Keep only dates whose cross-section coverage is at least ``min_coverage``
    times the median — the junk dates (a handful of names) fall away, the NYSE calendar remains."""
    per_day = close.notna().sum(axis=1)
    if per_day.empty:
        idx = close.index
        assert isinstance(idx, pd.DatetimeIndex)
        return idx
    keep = per_day >= max(1.0, min_coverage * float(per_day.median()))
    out = close.index[keep.to_numpy()]
    assert isinstance(out, pd.DatetimeIndex)
    return out


def smallcap_membership(
    close: pd.DataFrame,
    volume: pd.DataFrame,
    sp500_members: pd.DataFrame,
    *,
    adv_window: int = 63,
    adv_floor: float = 1_000_000.0,
    price_floor: float = 1.0,
    bottom_frac: float = 0.5,
) -> pd.DataFrame:
    """Boolean (date x code) small-cap membership mask — the dynamic, PIT, look-ahead-free core.

    A cell is a member on date *t* when, using only information known *before* ``t``:

    * it is **not** an S&P 500 member on *t* (``sp500_members`` is the aligned PIT membership);
    * its trailing ``adv_window``-bar ADV (lagged one bar) clears ``adv_floor`` — tradeable;
    * its prior close clears ``price_floor`` — not a penny stock / bad tick;
    * a current price exists (you need one to actually hold it); and
    * it sits in the least-liquid ``bottom_frac`` of the still-eligible names that day (by lagged
      ADV) — the genuinely small tail, so mid/large non-members are dropped.

    All liquidity/price gates are lagged, so a name's own current-bar volume never admits it
    today. ``bottom_frac=1.0`` keeps the whole tradeable non-member set (skips the size bucket)."""
    adv = _lagged_adv(close, volume, adv_window)
    members = sp500_members.reindex(index=close.index, columns=close.columns, fill_value=False)
    eligible = (
        close.notna() & (close.shift(1) >= price_floor) & (adv >= adv_floor) & ~members.astype(bool)
    )
    # least-liquid bucket among the eligible names, ranked by lagged ADV (ascending = smallest).
    ranked = adv.where(eligible).rank(axis=1, ascending=True, method="first")
    count = eligible.sum(axis=1)
    threshold = (count * bottom_frac).clip(lower=1.0)
    keep = ranked.le(threshold, axis=0)
    return (eligible & keep).fillna(False)


def _sp500_member_matrix(uni: SP500Universe, idx: pd.DatetimeIndex) -> pd.DataFrame:
    """PIT S&P 500 membership on ``idx`` with columns in raw (dash) code form.

    ``SP500Universe`` keys share classes with a dot (BRK.B); the raw store archives them with a
    dash (BRK-B). Rename so the exclusion aligns to the raw-code panel, OR-collapsing any codes
    that collide after the substitution."""
    mat = uni.membership_matrix(idx)
    mat.columns = [str(c).replace(".", "-") for c in mat.columns]
    if mat.columns.duplicated().any():
        mat = mat.T.groupby(level=0).any().T
    return mat


def smallcap_ohlcv_panels(
    start: datetime,
    end: datetime,
    *,
    root: Path | str | None = None,
    sp500: SP500Universe | None = None,
    exchanges: tuple[str, ...] = LISTED_EXCHANGES,
    adv_window: int = 63,
    adv_floor: float = 1_000_000.0,
    price_floor: float = 1.0,
    bottom_frac: float = 0.5,
    audit: bool = True,
) -> dict[str, pd.DataFrame]:
    """Small-cap twin of :func:`quant.data.panel.us_ohlcv_panels`.

    Composes the layers in order: raw bars for all exchange-listed common stock ->
    :func:`quant.data.artifacts.clean_panel` (drops garbage feeds / bad ticks — critical for the
    long delisted tail) -> :func:`smallcap_membership` (exclude index members, floor liquidity,
    keep the small bucket). Returns aligned ``{open,high,low,close,volume,vwap}`` on one
    (date x code) grid, survivorship-free (delisted names held while alive, then NaN). Raw-only:
    empty off fornax."""
    from quant.data.artifacts import clean_panel

    empty = {f: pd.DataFrame() for f in [*_OHLCV, "vwap"]}
    codes = us_listed_common_stock(root=root, exchanges=exchanges, include_delisted=True)
    if not codes:
        return empty
    panels = raw_ohlcv_panels("US", codes, root=root, start=start, end=end)
    close = panels["close"]
    if close.empty:
        return empty

    # drop off-calendar junk dates BEFORE any rolling: one stray timestamp inside a window
    # NaNs that window for every name (see real_sessions), silently emptying ADV/vol/returns.
    sessions = real_sessions(close)
    panels = {f: df.reindex(index=sessions) for f, df in panels.items()}
    close = panels["close"]

    cleaned, _n, dropped = clean_panel(close)
    keep_cols = [c for c in cleaned.columns if c not in set(dropped)]
    cleaned = cleaned[keep_cols].dropna(how="all", axis=1).dropna(how="all", axis=0)
    if cleaned.empty:
        return empty
    idx = cleaned.index
    assert isinstance(idx, pd.DatetimeIndex)
    volume = panels["volume"].reindex(index=idx, columns=cleaned.columns)

    uni = sp500 or SP500Universe()
    sp_members = _sp500_member_matrix(uni, idx).reindex(
        index=idx, columns=cleaned.columns, fill_value=False
    )
    members = smallcap_membership(
        cleaned,
        volume,
        sp_members,
        adv_window=adv_window,
        adv_floor=adv_floor,
        price_floor=price_floor,
        bottom_frac=bottom_frac,
    )
    masked = cleaned.where(members).dropna(how="all", axis=1).dropna(how="all", axis=0)
    if masked.empty:
        return empty
    cell = masked.notna()
    out = {
        f: panels[f].reindex(index=masked.index, columns=masked.columns).where(cell) for f in _OHLCV
    }
    out["close"] = masked
    out["vwap"] = (out["high"] + out["low"] + out["close"]) / 3.0
    # qs-zzrq: this path previously had no audit gate at all, yet it serves the universe with the
    # densest adjustment artifacts.
    return gate_assembled_panels(out, audit=audit)
