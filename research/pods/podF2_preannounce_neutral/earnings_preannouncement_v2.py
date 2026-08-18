"""Beta-neutralized follow-up to the CN earnings pre-announcement drift factor (v2).

The v1 factor (:mod:`quant.alpha.earnings_preannouncement`, PR #331) was judged **REJECT but a
weak lead**: a long-only top-quantile book of live positive 业绩预告 surprises earned a 5-fold OOS
Sharpe of ~0.28 that survived 2x cost (the only cost-robust positive of its cohort), but it correlated
**0.85 with an equal-weight basket of the same universe** — i.e. most of the return was the *market
beta* the long book carries, not surprise-*specific* alpha. This module exists to answer one honest
question: **once beta is netted out, how much specific drift is left?** The expectation, given every
prior neutralization arm on this desk, is "possibly ~0" — and if so this is a documented death, not a
salvage.

Three tools on top of the v1 event construction (which is re-derived here verbatim so this module is
self-contained and does not depend on the still-open v1 PR):

- :func:`rolling_beta_panel` / :func:`beta_residual_surprise` — a strictly-PIT per-name market beta,
  and a per-bar cross-sectional residual of the surprise **orthogonalized against beta** (reusing
  :func:`quant.alpha.orthogonalize.gram_schmidt_orthogonalize`). This strips the part of the surprise
  cross-section that merely re-expresses each name's beta loading.
- :func:`big_surprise_panel` — a magnitude gate keeping only names whose surprise is an extreme
  (|cross-sectional z| ≥ threshold) event, on the thesis that drift is real only where the
  pre-announcement is genuinely *news*.
- :func:`xs_weights` — cross-sectional weights in two modes: ``long_only`` (the v1 deployable book,
  which still carries ~1 beta) and ``dollar_neutral`` (long the top quantile, short the bottom, net
  dollar zero — a **non-deployable A-share diagnostic** whose Sharpe is the cleanest read of the
  beta-netted specific edge, since A-shares cannot actually be shorted).

Strict causality is preserved exactly as in v1: a surprise enters only from its ``pub_date`` and never
one bar earlier, and the rolling beta reads only past returns (``shift(1)``). Both are pinned by
truncation-invariance tests and by the harness's ``truncation_invariance_gate`` in the eval.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "_shared"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fundamental_events import pit_event_panel
from orthogonalize import gram_schmidt_orthogonalize

# Minimal columns of the fornax fin_forecast frame. ``pub_date`` is the PIT instant; ``end_date``
# (the report PERIOD) is deliberately never read — reading it would back-fill history from the future.
FORECAST_COLS = ("code", "pub_date", "profit_ratio_min", "profit_ratio_max")


# ----------------------------------------------------------------- event construction (mirrors v1) --
def preannounce_surprise(
    forecast: pd.DataFrame,
    codes: list[str] | None = None,
    *,
    clip_pct: float | None = 1000.0,
) -> pd.DataFrame:
    """fin_forecast rows -> one surprise event per (code, pub_date): ``[code, pub_date, surprise]``.

    The surprise proxy is the midpoint of the announced YoY net-profit range
    ``(profit_ratio_min + profit_ratio_max) / 2`` (percent). A one-sided bound is still used; rows
    with neither bound are dropped; extreme turnaround midpoints are winsorized to ``±clip_pct``
    (``None`` disables). Anchored to ``pub_date`` (UTC); same-day revisions keep the LAST value.
    Behaviourally identical to the tested v1 constructor — re-derived so this module stands alone.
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
    """(date x code) PIT surprise panel: visible from ``pub_date``, NaN once stale.

    Delegates to :func:`quant.alpha.fundamental_events.pit_event_panel` (the tested death-line).
    ``events`` has columns ``[code, pub_date, surprise]``.
    """
    if events.empty:
        return pd.DataFrame(index=dates)
    renamed = events.rename(columns={"code": "ticker", "pub_date": "filed_date"})
    return pit_event_panel(renamed, dates, value_col="surprise", stale_days=stale_days)


# ------------------------------------------------------------------------ beta neutralization -------
def ew_market_return(close: pd.DataFrame) -> pd.Series:
    """Equal-weight return of the live (priced) cross-section — the market proxy for beta.

    Each bar averages the simple returns of the names with a valid price on both that bar and the
    previous one. This is the same basket whose 0.85 correlation with the v1 book is the thing to be
    netted out, so it is the natural market factor to neutralize against."""
    rets = close.pct_change()
    live = close.notna() & close.shift(1).notna()
    n = live.sum(axis=1).replace(0, np.nan)
    return (rets.where(live).sum(axis=1) / n).rename("ew_market")


def rolling_beta_panel(
    close: pd.DataFrame, *, window: int = 120, min_periods: int = 60
) -> pd.DataFrame:
    """Strictly-PIT per-name market beta: ``cov(r_i, r_mkt) / var(r_mkt)`` over a trailing window.

    The beta used to rank on bar ``t`` is estimated from returns strictly *before* ``t`` (a final
    ``shift(1)``), so no contemporaneous return leaks into the neutralization. Names with fewer than
    ``min_periods`` observations in the window read NaN (their beta is not yet estimable)."""
    rets = close.pct_change()
    mkt = ew_market_return(close)
    var = mkt.rolling(window, min_periods=min_periods).var()
    cov = rets.rolling(window, min_periods=min_periods).cov(mkt)
    beta = cov.div(var, axis=0)
    return beta.shift(1)


def beta_residual_surprise(surprise: pd.DataFrame, beta: pd.DataFrame) -> pd.DataFrame:
    """Per-bar cross-sectional residual of the surprise orthogonalized against beta.

    On each bar, among names that have BOTH a live surprise and an estimable beta, run
    :func:`~quant.alpha.orthogonalize.gram_schmidt_orthogonalize` on ``[beta, surprise]`` (beta first,
    so the surprise is residualized against it) and keep the surprise residual — the part of the
    surprise cross-section that is *not* a restatement of each name's beta loading. The residual is
    demeaned (centered), so "positive" now means "high surprise relative to what its beta predicts".
    Bars with fewer than 3 jointly-valid names fall back to the raw surprise (nothing to residualize
    against). NaN elsewhere."""
    beta = beta.reindex(index=surprise.index, columns=surprise.columns)
    out = pd.DataFrame(np.nan, index=surprise.index, columns=surprise.columns)
    for ts in surprise.index:
        s = surprise.loc[ts]
        b = beta.loc[ts]
        joint = s.notna() & b.notna()
        if int(joint.sum()) < 3:
            present = s.notna()
            if present.any():
                out.loc[ts, present] = s[present].to_numpy()
            continue
        names = s.index[joint]
        frame = pd.DataFrame(
            {"beta": b[names].to_numpy(), "surprise": s[names].to_numpy()}, index=names
        )
        resid = gram_schmidt_orthogonalize(frame)["surprise"]
        out.loc[ts, names] = resid.to_numpy()
    return out


def cross_sectional_z(surprise: pd.DataFrame) -> pd.DataFrame:
    """Per-bar cross-sectional z-score of the surprise (mean 0, std 1 across live names each bar)."""
    mu = surprise.mean(axis=1)
    sd = surprise.std(axis=1).replace(0.0, np.nan)
    return surprise.sub(mu, axis=0).div(sd, axis=0)


def big_surprise_panel(surprise: pd.DataFrame, *, z_min: float = 1.5) -> pd.DataFrame:
    """Keep only extreme surprises (|cross-sectional z| ≥ ``z_min``); the rest read NaN.

    A magnitude gate: a pre-announcement is treated as tradable news only when it stands out in its
    own bar's cross-section. The surviving values are the ORIGINAL surprises (not the z-scores), so
    downstream ranking / positive-only logic is unchanged — only the eligible set shrinks."""
    z = cross_sectional_z(surprise)
    return surprise.where(z.abs() >= float(z_min))


# ------------------------------------------------------------------------- cross-sectional weights --
def xs_weights(
    bundle: dict[str, pd.DataFrame],
    *,
    frac: float = 0.2,
    positive_only: bool = True,
    mode: str = "long_only",
    surprise_key: str = "surprise",
) -> pd.DataFrame:
    """Cross-sectional weights from a live surprise panel, long-only or dollar-neutral.

    ``mode="long_only"`` reproduces the v1 deployable book: among names with a valid price and (if
    ``positive_only``) a positive surprise, take the top ``frac`` by surprise and equal-weight them
    (weights sum to 1). This still carries ~1 market beta.

    ``mode="dollar_neutral"`` is the beta-netting **diagnostic**: long the top ``frac`` by surprise
    and short the bottom ``frac``, equal-weighting each leg to ±0.5 so net dollar is zero (gross 1).
    ``positive_only`` is ignored here — the short leg is the point. A-shares cannot actually be
    shorted, so this arm measures the specific edge, not a deployable book. ``bundle`` must carry
    ``close`` (date x code) and ``surprise_key`` (the live PIT panel)."""
    if mode not in ("long_only", "dollar_neutral"):
        raise ValueError(f"mode must be 'long_only' or 'dollar_neutral', got {mode!r}")
    close = bundle["close"]
    surprise = bundle[surprise_key].reindex(index=close.index, columns=close.columns)
    tradable = close.notna()
    score = surprise.where(tradable)
    w = pd.DataFrame(0.0, index=close.index, columns=close.columns)

    if mode == "long_only":
        if positive_only:
            score = score.where(score > 0.0)
        ranks = score.rank(axis=1, ascending=False, method="first")
        live = score.notna()
        for ts, cnt in live.sum(axis=1).items():
            if cnt < 1:
                continue
            k = max(1, int(cnt * frac))
            picks = ranks.columns[(ranks.loc[ts] <= k).to_numpy() & live.loc[ts].to_numpy()]
            if len(picks):
                w.loc[ts, picks] = 1.0 / len(picks)
        return w

    # dollar_neutral: long top-frac, short bottom-frac, net dollar zero.
    live = score.notna()
    ranks_hi = score.rank(axis=1, ascending=False, method="first")
    ranks_lo = score.rank(axis=1, ascending=True, method="first")
    for ts, cnt in live.sum(axis=1).items():
        if cnt < 2:
            continue
        k = max(1, int(cnt * frac))
        live_row = live.loc[ts].to_numpy()
        longs = ranks_hi.columns[(ranks_hi.loc[ts] <= k).to_numpy() & live_row]
        long_set = set(longs)
        shorts = [
            c
            for c in ranks_lo.columns[(ranks_lo.loc[ts] <= k).to_numpy() & live_row]
            if c not in long_set
        ]
        if len(longs):
            w.loc[ts, longs] = 0.5 / len(longs)
        if len(shorts):
            w.loc[ts, shorts] = -0.5 / len(shorts)
    return w
