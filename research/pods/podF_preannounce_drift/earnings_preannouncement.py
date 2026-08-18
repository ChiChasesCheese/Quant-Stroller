"""Earnings *pre-announcement* drift (业绩预告漂移) — a CN A-share event factor.

Chinese listed firms issue an earnings PRE-announcement (业绩预告) days-to-weeks BEFORE the
official report, flagging a large net-profit move (大幅上升 / 大幅下降 / 扭亏 / 首亏 …) together with
a year-over-year net-profit RANGE. The midpoint of that YoY range is a point-in-time earnings
surprise proxy visible only from its ``pub_date`` (the announcement instant); the cross-sectional
drift after a big positive surprise is the tradable signal.

This is the *pre-report precursor* — distinct from the realized-earnings guidance-PEAD BookSpec in
:mod:`quant.papertrack.cn_pead` (a market-neutral long-basket / short-index sleeve). Here the
deliverable is a **long-only cross-sectional alpha factor** over an adjusted-close panel, built the
same *event → strictly-PIT (date x code) panel → cross-sectional weights* way as
:mod:`quant.alpha.fundamental_events` (whose :func:`pit_event_panel` death-line we reuse verbatim).

The one thing that is easy to get wrong and is pinned by unit tests: **strict causality**. Nothing
dated ``end_date`` (the report PERIOD) ever enters — only ``pub_date`` makes a surprise visible, and
never one day before. A truncation-invariance test proves a surprise announced on day *d* cannot be
seen on *d-1*.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

from quant.alpha.base import Factor

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "_shared"))

from fundamental_events import pit_event_panel

# Minimal columns of the fornax fin_forecast frame this module reads. ``pub_date`` is the PIT
# instant (announcement day); ``end_date`` (report period) is deliberately NOT used — reading it
# would back-fill history from the future.
FORECAST_COLS = ("code", "pub_date", "profit_ratio_min", "profit_ratio_max")


def preannounce_surprise(
    forecast: pd.DataFrame,
    codes: list[str] | None = None,
    *,
    clip_pct: float | None = 1000.0,
) -> pd.DataFrame:
    """fin_forecast rows -> one surprise event per (code, pub_date): ``[code, pub_date, surprise]``.

    The surprise proxy is the midpoint of the announced YoY net-profit range
    ``(profit_ratio_min + profit_ratio_max) / 2`` (percent). Rows whose midpoint is undefined (both
    bounds NaN — e.g. a 扭亏 turnaround where last year's base was negative so the ratio is
    meaningless) are dropped. Extreme midpoints are winsorized to ``±clip_pct`` (turnaround pre-
    announcements can quote thousands-of-percent ratios that would otherwise dominate the cross
    section) — pass ``clip_pct=None`` to disable. Same-day revisions for one code keep the LAST
    published value. Anchored to ``pub_date`` (UTC), the point-in-time instant; ``end_date`` is
    never read. Returns an empty ``[code, pub_date, surprise]`` frame when nothing survives.
    """
    empty = pd.DataFrame(columns=["code", "pub_date", "surprise"])
    missing = [c for c in FORECAST_COLS if c not in forecast.columns]
    if missing:
        raise KeyError(f"forecast frame missing columns: {missing}")
    g = forecast.loc[:, list(FORECAST_COLS)].copy()
    if codes is not None:
        g = g[g["code"].isin(set(codes))]
    if g.empty:
        return empty
    lo = pd.to_numeric(g["profit_ratio_min"], errors="coerce")
    hi = pd.to_numeric(g["profit_ratio_max"], errors="coerce")
    # midpoint; if exactly one bound is present use it (a one-sided guidance is still information).
    mid = pd.concat([lo, hi], axis=1).mean(axis=1, skipna=True)
    if clip_pct is not None:
        mid = mid.clip(lower=-abs(clip_pct), upper=abs(clip_pct))
    out = pd.DataFrame(
        {
            "code": g["code"].astype(str).to_numpy(),
            "pub_date": pd.to_datetime(g["pub_date"], utc=True).to_numpy(),
            "surprise": mid.to_numpy(),
        }
    )
    out = out.dropna(subset=["surprise", "pub_date"])
    if out.empty:
        return empty
    # same code + same pub_date (intraday revision): keep the last published midpoint.
    out = (
        out.sort_values("pub_date")
        .drop_duplicates(subset=["code", "pub_date"], keep="last")
        .reset_index(drop=True)
    )
    return out


def preannounce_panel(
    events: pd.DataFrame,
    dates: pd.DatetimeIndex,
    *,
    stale_days: int = 90,
) -> pd.DataFrame:
    """(date x code) PIT surprise panel: each surprise visible from ``pub_date``, expiring when stale.

    Delegates to :func:`quant.alpha.fundamental_events.pit_event_panel` (the tested death-line: a
    surprise dated ``d`` is forward-filled from ``d`` and no earlier, and reads NaN once no fresh
    pre-announcement has arrived within ``stale_days``). ``stale_days`` doubles as the drift-holding
    horizon — a name stays long-eligible only while its surprise is fresh, so the position naturally
    decays over the post-announcement drift window (roughly one quarter by default). ``events`` has
    columns ``[code, pub_date, surprise]``.
    """
    if events.empty:
        return pd.DataFrame(index=dates)
    renamed = events.rename(columns={"code": "ticker", "pub_date": "filed_date"})
    return pit_event_panel(renamed, dates, value_col="surprise", stale_days=stale_days)


def xs_preannounce_weights(
    bundle: dict[str, pd.DataFrame],
    *,
    frac: float = 0.2,
    positive_only: bool = True,
) -> pd.DataFrame:
    """Long-only cross-sectional weights: hold the top ``frac`` of live positive surprises.

    On each bar, among names with a *live* (non-stale) pre-announcement surprise AND a valid price,
    take the top ``frac`` by surprise and equal-weight them (weights sum to 1). ``positive_only``
    restricts the long book to genuinely positive surprises (a big *downward* pre-announcement is
    not a buy). No shorting — A-shares are long-only for a propshop; the harness's ``market=`` no-
    short enforcement is then a no-op on this book. ``bundle`` must carry ``close`` (date x code)
    and ``surprise`` (the PIT panel from :func:`preannounce_panel`).
    """
    close = bundle["close"]
    surprise = bundle["surprise"].reindex(index=close.index, columns=close.columns)
    tradable = close.notna()  # only names with a price on the bar
    score = surprise.where(tradable)
    if positive_only:
        score = score.where(score > 0.0)
    w = pd.DataFrame(0.0, index=close.index, columns=close.columns)
    ranks = score.rank(axis=1, ascending=False, method="first")
    live = score.notna()
    n_live = live.sum(axis=1)
    for ts, cnt in n_live.items():
        if cnt < 1:
            continue
        k = max(1, int(cnt * frac))
        picks = ranks.columns[(ranks.loc[ts] <= k).to_numpy() & live.loc[ts].to_numpy()]
        if len(picks):
            w.loc[ts, picks] = 1.0 / len(picks)
    return w


class PreannounceSurpriseFactor(Factor):
    """Per-name PIT pre-announcement surprise as a :class:`~quant.alpha.base.Factor`.

    Constructed with the fin_forecast frame and the single ``code`` it scores; ``compute(bars)``
    returns that name's strictly-point-in-time surprise series aligned to the bars index (NaN before
    the first announcement and once the last one goes stale). This is the single-name view of the
    same event stream the cross-sectional :func:`xs_preannounce_weights` trades — it exists so the
    factor catalog / battery can carry pre-announcement drift through the standard ``Factor`` seam.
    """

    name = "preannounce_surprise"

    def __init__(
        self,
        forecast: pd.DataFrame,
        code: str,
        *,
        stale_days: int = 90,
        clip_pct: float | None = 1000.0,
    ) -> None:
        self._code = str(code)
        self._stale = int(stale_days)
        self._events = preannounce_surprise(forecast, codes=[self._code], clip_pct=clip_pct)

    def compute(self, bars: pd.DataFrame) -> pd.Series:
        dates = pd.DatetimeIndex(pd.to_datetime(bars["ts"], utc=True))
        panel = preannounce_panel(self._events, dates, stale_days=self._stale)
        if self._code in panel.columns:
            values = panel[self._code].to_numpy()
        else:
            values = pd.Series(index=dates, dtype=float).to_numpy()
        return pd.Series(values, index=bars.index, name=self.name)
