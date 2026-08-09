"""CN lockup-expiry (限售股解禁) supply shock — a **negative screen**, not a short book.

Mechanism. When a Chinese issuer does an IPO or a private placement (定增), the shares handed to
founders, pre-IPO funds and placement investors are *restricted* (限售股): legally unsellable for a
lock-up period fixed **at issuance**. On the expiry date a block of stock — often several percent of
the float, sometimes tens of percent — becomes sellable in one step. The holders' cost basis is
typically far below the market price, so the expiry is a *scheduled, pre-announced supply shock*:
a known date on which the marginal seller shows up. jqdata ships this schedule as
``locked_shares/locked_<year>.parquet`` (``day, code, num, rate1, rate2``).

Why this is a screen and not a factor. Two prior A-share event pods on this desk (index
reconstitution, 龙虎榜) died on the same wall: the tradeable side of the event was the *negative*
one, and single-name shorting is forbidden in A-shares, so the deployable book was the useless half.
This module therefore expresses the thesis in the only shape A-shares allow — **avoid**: hold an
equal-weight basket of the PIT universe *minus* the names sitting in front of a large unlock. The
honest yardstick for such a book is not its own Sharpe (that is mostly beta) but its
**excess over the un-screened equal-weight basket**; the eval reports that everywhere.

PIT status, stated plainly — the pod's structural advantage AND its one real risk.

*The advantage.* The unlock schedule is fixed at issuance and published years ahead (the fornax
snapshot already contains ``locked_2027.parquet``), so "restricted stock scheduled to unlock in the
next N sessions" is genuinely knowable at ``t`` even though it names future dates. That is unusual:
most event factors have to wait for the announcement.

*The risk.* The files are a **latest snapshot, not a PIT snapshot**. If a lock-up plan was revised
or added after the fact, today's file shows the revised schedule on a historical date the market did
not yet know it. The mitigation baked into this module is horizon discipline: keep the forward
window short (~3 months), because a block unlocking within a quarter was, in practice, disclosed
long before. The eval runs a deliberately long-horizon arm as the contrast — if the edge only
appears at long horizons, that is the snapshot artifact talking, not the supply shock.

*What the gates can and cannot see.* Because the pressure panel is **precomputed data** handed to
the signal in the bundle, the harness's ``truncation_invariance_gate`` cannot see the forward
reference — it truncates the tail of an already-built panel and gets identical values on shared
dates. The gate certifies only that the *signal* adds no further peeking; the ex-ante-ness of the
schedule rests on the institutional facts above, not on a machine check. Everything else here is
strictly backward-looking (``pressure_behind``, prices, membership).

What ``rate1`` / ``rate2`` are — measured, not assumed. On fornax ``locked_2010..2026``, both
columns are ~100% populated (only a handful of 2010-01-04 rows are NaN), and:
``rate1`` sits in [0, ~0.90] and never exceeds 1, while ``rate2`` reaches ~39. That pins
``rate1 = num / 总股本`` (a share of total, necessarily <= 1) and ``rate2 = num / 流通股本`` (a
**multiple** of the pre-unlock float, unbounded when a newly-listed name has a tiny float).
``rate2`` is therefore the supply-shock intensity this pod wants — ``rate2 = 5`` means the tradeable
float is about to sextuple — and it is the default, winsorized so its 39x tail cannot own the
cross-sectional ranking. :func:`rate_column_diagnostics` and :func:`rate_denominator_check`
re-derive all of this from the file at run time (implied denominators from ``num / rate``) instead
of trusting the note above, and ``rate1`` is available as a robustness arm. Rows whose chosen rate
is missing are **dropped**, never back-filled from later years.
"""

from __future__ import annotations

from typing import Any, Literal

import numpy as np
import pandas as pd

from quant.core.market_structure import ConstructFn, MarketStructure

# The jqdata ``get_locked_shares`` schema.
LOCKED_COLS = ("day", "code", "num", "rate1", "rate2")

Direction = Literal["ahead", "behind"]
RatePref = Literal["rate2", "rate1", "auto"]


# ------------------------------------------------------------------ rate semantics / ingestion ---
def _utc(values: Any) -> pd.Series:
    return pd.Series(pd.to_datetime(pd.Series(values).to_numpy(), utc=True))


def ratio_scale(values: pd.Series) -> float:
    """Divisor turning a lockup ``rate`` column into a **fraction / multiple** (1.0 or 100.0).

    Guessing percent-vs-fraction wrong misprices the whole screen by 100x, so decide from the
    data — but decide on the **median**, not a tail quantile. ``rate2`` is legitimately allowed to
    exceed 1 (an IPO unlock can be several times the tiny pre-unlock float; the measured 2010-2026
    maximum is ~39), so a tail test would misread a perfectly good fraction column as percent.
    Measured on fornax ``locked_2010/2016/2022/2026``: ``rate1`` median 0.013-0.051,
    ``rate2`` median 0.026-0.250 — both already fractions, so this returns 1.0 there.
    """
    v = pd.to_numeric(values, errors="coerce").dropna().abs()
    if v.empty:
        return 1.0
    return 100.0 if float(v.median()) > 1.5 else 1.0


def rate_denominator_check(frame: pd.DataFrame, *, min_events: int = 3) -> dict[str, Any]:
    """Cross-validate the ``rate1``/``rate2`` denominators against ``num`` — no external data.

    ``num`` is a share COUNT, so ``num / rate`` recovers the implied denominator. Two checks:

    1. ``implied_total = num / rate1`` should be >= ``implied_float = num / rate2`` on essentially
       every row (total shares >= float shares). Reported as ``share_total_ge_float``.
    2. Total share count is far more stable through time than the float (which grows exactly when
       lockups expire). So within a code's own event history the coefficient of variation of
       ``implied_total`` should be much SMALLER than that of ``implied_float``. Reported as the
       median CV of each; ``verdict`` states the conclusion the numbers support.

    Together these pin ``rate1 = num / 总股本`` and ``rate2 = num / 流通股本`` from the file alone.
    """
    out: dict[str, Any] = {}
    if frame.empty or not {"num", "rate1", "rate2"}.issubset(frame.columns):
        return {"verdict": "insufficient columns"}
    num = pd.to_numeric(frame["num"], errors="coerce")
    r1 = pd.to_numeric(frame["rate1"], errors="coerce") / ratio_scale(frame["rate1"])
    r2 = pd.to_numeric(frame["rate2"], errors="coerce") / ratio_scale(frame["rate2"])
    ok = num.gt(0) & r1.gt(0) & r2.gt(0)
    if not bool(ok.any()):
        return {"verdict": "no rows with positive num and both rates"}
    imp_total = (num[ok] / r1[ok]).rename("implied_total")
    imp_float = (num[ok] / r2[ok]).rename("implied_float")
    out["n_rows_checked"] = int(ok.sum())
    out["median_implied_total_shares"] = float(imp_total.median())
    out["median_implied_float_shares"] = float(imp_float.median())
    out["share_total_ge_float"] = float((imp_total >= imp_float * 0.999).mean())

    codes = frame.loc[ok, "code"].astype(str)
    grp = pd.DataFrame({"code": codes, "total": imp_total, "float": imp_float}).groupby("code")
    sizes = grp.size()
    keep = set(sizes[sizes >= int(min_events)].index)
    if keep:
        sub = pd.DataFrame({"code": codes, "total": imp_total, "float": imp_float})
        sub = sub[sub["code"].isin(keep)]
        cv = sub.groupby("code").agg(lambda s: float(s.std() / s.mean()) if s.mean() else np.nan)
        out["n_codes_with_history"] = len(cv)
        out["median_cv_implied_total"] = float(cv["total"].median())
        out["median_cv_implied_float"] = float(cv["float"].median())
        stable = out["median_cv_implied_total"] < out["median_cv_implied_float"]
    else:
        out["n_codes_with_history"] = 0
        stable = False
    out["verdict"] = (
        "consistent with rate1 = num/总股本 and rate2 = num/流通股本 "
        "(implied total >= implied float, and implied total is the more stable of the two)"
        if out["share_total_ge_float"] > 0.95 and stable
        else "denominators NOT confirmed from the file — treat the chosen rate as an unlabelled "
        "size proxy and say so in the write-up"
    )
    return out


def rate_column_diagnostics(frame: pd.DataFrame) -> dict[str, Any]:
    """Measure — not assume — what ``rate1``/``rate2`` mean and how far back they are usable.

    Returns per-year non-null coverage for both columns, their detected scale, quantiles of the
    (scaled) ``rate2``, and ``median_rate2_over_rate1``. A median > 1 says ``rate2`` has the
    smaller denominator = float shares, so ``rate2`` is the supply-shock-relevant ratio.
    """
    out: dict[str, Any] = {"n_rows": len(frame)}
    if frame.empty:
        return out
    day = _utc(frame["day"])
    out["span"] = [str(day.min().date()), str(day.max().date())]
    year = day.dt.year.to_numpy()
    cov: dict[str, dict[str, float]] = {}
    for col in ("rate1", "rate2"):
        if col not in frame.columns:
            continue
        v = pd.to_numeric(frame[col], errors="coerce").to_numpy()
        per_year = pd.Series(np.isfinite(v).astype(float)).groupby(year).mean()
        cov[col] = {str(int(y)): round(float(x), 4) for y, x in per_year.items()}
        out[f"{col}_scale_divisor"] = ratio_scale(frame[col])
    out["nonnull_share_by_year"] = cov
    if {"rate1", "rate2"}.issubset(frame.columns):
        r1 = pd.to_numeric(frame["rate1"], errors="coerce") / ratio_scale(frame["rate1"])
        r2 = pd.to_numeric(frame["rate2"], errors="coerce") / ratio_scale(frame["rate2"])
        both = r1.notna() & r2.notna() & (r1.abs() > 1e-12)
        med = float((r2[both] / r1[both]).median()) if bool(both.any()) else float("nan")
        out["median_rate2_over_rate1"] = med
        out["n_rows_both_rates"] = int(both.sum())
        out["interpretation"] = (
            "rate2 > rate1 => rate2 has the smaller denominator => rate2 = share of FLOAT "
            "(流通股本), rate1 = share of total shares"
            if np.isfinite(med) and med > 1.05
            else (
                "rate2 ~= rate1 or smaller => cannot separate the two denominators from data; "
                "treat the chosen rate as an unlabelled size proxy"
            )
        )
        for tag, series in (("rate1", r1), ("rate2", r2)):
            q = series.dropna()
            if not q.empty:
                out[f"{tag}_quantiles"] = {
                    str(p): round(float(q.quantile(p)), 6) for p in (0.5, 0.9, 0.99, 1.0)
                }
                out[f"{tag}_share_above_one"] = float((q > 1.0).mean())
    out["denominator_check"] = rate_denominator_check(frame)
    return out


def lockup_events(
    frame: pd.DataFrame,
    *,
    codes: list[str] | None = None,
    prefer: RatePref = "rate2",
    min_ratio: float = 0.0,
    winsor: float | None = 3.0,
) -> pd.DataFrame:
    """``locked_shares`` rows -> ``[code, day, ratio, num]``; ``ratio`` = unlock / shares.

    ``prefer`` picks the rate column (``"auto"`` = ``rate2`` where finite, else ``rate1``); values
    are rescaled by :func:`ratio_scale` (a no-op on the measured fornax files, which already ship
    fractions). With ``prefer="rate2"`` the value is a **multiple of the pre-unlock float**, so it
    can legitimately exceed 1 — ``rate2 = 5`` means the tradeable float is about to sextuple.

    ``winsor`` clips that multiple (default 3.0 = "the float at most quadruples"). The measured tail
    reaches 39, and an unclipped tail would single-handedly dominate any cross-sectional ranking; the
    clip keeps the extreme events in the top bucket without letting one of them BE the bucket. Pass
    ``None`` to disable. Rows whose chosen rate is missing are **dropped** — an unlock we cannot
    normalize is not tradeable evidence, and filling it from another year would be look-ahead by
    another name. Same ``(code, day)`` rows are summed (a day can unlock several tranches), and the
    clip is applied AFTER that sum. ``min_ratio`` drops sub-threshold dust up front.
    """
    empty = pd.DataFrame(columns=["code", "day", "ratio", "num"])
    missing = [c for c in ("day", "code", "num") if c not in frame.columns]
    if missing:
        raise KeyError(f"locked_shares frame missing columns: {missing}")
    if frame.empty:
        return empty
    g = frame.copy()
    if codes is not None:
        g = g[g["code"].isin(set(codes))]
    if g.empty:
        return empty

    def _scaled(col: str) -> pd.Series:
        if col not in g.columns:
            return pd.Series(np.nan, index=g.index)
        return pd.to_numeric(g[col], errors="coerce") / ratio_scale(g[col])

    r1, r2 = _scaled("rate1"), _scaled("rate2")
    if prefer == "rate1":
        ratio = r1
    elif prefer == "rate2":
        ratio = r2
    else:
        ratio = r2.where(r2.notna(), r1)
    out = pd.DataFrame(
        {
            "code": g["code"].astype(str).to_numpy(),
            "day": _utc(g["day"]).to_numpy(),
            "ratio": ratio.to_numpy(),
            "num": pd.to_numeric(g["num"], errors="coerce").to_numpy(),
        }
    ).dropna(subset=["day", "ratio"])
    out = out[out["ratio"] > float(min_ratio)]
    if out.empty:
        return empty
    merged = (
        out.groupby(["code", "day"], as_index=False)
        .agg(ratio=("ratio", "sum"), num=("num", "sum"))
        .sort_values(["day", "code"])
        .reset_index(drop=True)
    )
    if winsor is not None:
        merged["ratio"] = merged["ratio"].clip(upper=float(winsor))
    return merged


def unlock_matrix(
    events: pd.DataFrame, dates: pd.DatetimeIndex, columns: list[str]
) -> pd.DataFrame:
    """(date x code) unlock ratio, each event snapped **forward** to the first session >= its day.

    Snapping forward (never backward) keeps a weekend/holiday unlock from landing on a session that
    already closed — the block becomes sellable on the next open session, not the previous one.
    """
    mat = pd.DataFrame(0.0, index=dates, columns=columns)
    if events.empty:
        return mat
    col_pos = {c: i for i, c in enumerate(columns)}
    idx = pd.DatetimeIndex(dates)
    arr = mat.to_numpy()
    days = pd.DatetimeIndex(events["day"])
    pos = idx.searchsorted(days, side="left")
    for p, code, ratio in zip(pos, events["code"], events["ratio"], strict=True):
        j = col_pos.get(str(code))
        if j is None or p >= len(idx):
            continue
        arr[p, j] += float(ratio)
    return pd.DataFrame(arr, index=dates, columns=columns)


def window_pressure(
    unlock: pd.DataFrame, *, window: int, direction: Direction = "ahead"
) -> pd.DataFrame:
    """Summed unlock ratio in a window around each bar.

    ``direction="ahead"``  -> sessions ``(t, t+window]``: restricted stock **scheduled** to unlock
    soon. Forward-referencing on purpose (the schedule is fixed at issuance — see module docstring).
    ``direction="behind"`` -> sessions ``[t-window+1, t]``: unlocks that have **already** happened,
    strictly backward-looking, safe by construction.
    """
    w = int(window)
    if w < 1:
        raise ValueError(f"window must be >= 1, got {window}")
    arr = unlock.to_numpy(dtype=float)
    cum = np.vstack([np.zeros((1, arr.shape[1])), np.cumsum(arr, axis=0)])  # cum[i] = sum of [0,i)
    n = arr.shape[0]
    i = np.arange(n)
    if direction == "ahead":
        hi = np.minimum(i + 1 + w, n)
        out = cum[hi] - cum[i + 1]
    elif direction == "behind":
        lo = np.maximum(i + 1 - w, 0)
        out = cum[i + 1] - cum[lo]
    else:  # pragma: no cover - Literal-typed
        raise ValueError(f"direction must be 'ahead' or 'behind', got {direction!r}")
    return pd.DataFrame(out, index=unlock.index, columns=unlock.columns)


# ------------------------------------------------------------------------ portfolio construction --
def rebalance_flags(index: pd.DatetimeIndex, *, monthly: bool = True) -> np.ndarray:
    """Boolean per-bar rebalance mask — first session of each month, decided from the PRIOR bar.

    Causal by construction (never "the last bar of the month", which moves when the tail is
    truncated), so a monthly book still passes the truncation-invariance sweep.
    """
    n = len(index)
    if not monthly or n == 0:
        return np.ones(n, dtype=bool)
    per = pd.PeriodIndex(index, freq="M")
    flag = np.empty(n, dtype=bool)
    flag[0] = True
    flag[1:] = per[1:].to_numpy() != per[:-1].to_numpy()
    return flag


def _hold(target: pd.DataFrame, close: pd.DataFrame, *, monthly: bool) -> pd.DataFrame:
    """Trade ``target`` only on rebalance bars, hold in between, drop names that stop pricing."""
    flags = rebalance_flags(pd.DatetimeIndex(target.index), monthly=monthly)
    held = pd.DataFrame(np.nan, index=target.index, columns=target.columns)
    rows = np.flatnonzero(flags)
    held.iloc[rows] = target.to_numpy()[rows]
    held = held.ffill().fillna(0.0)
    # a held name that stops pricing (delisted / left the PIT universe) is liquidated, and the
    # book renormalizes over what is still live — cash drag is not an accidental alpha source.
    held = held.where(close.notna(), 0.0)
    gross = held.abs().sum(axis=1).replace(0.0, np.nan)
    return held.div(gross, axis=0).fillna(0.0)


def _equal_weight(mask: pd.DataFrame) -> pd.DataFrame:
    n = mask.sum(axis=1).replace(0, np.nan)
    return mask.astype(float).div(n, axis=0).fillna(0.0)


def _fallback_empty_rows(keep: pd.DataFrame, live: pd.DataFrame) -> pd.DataFrame:
    """Rows where the screen kept nothing fall back to the full live basket (never cash)."""
    empty = ~keep.any(axis=1)
    if bool(empty.any()):
        keep = keep.copy()
        keep.loc[empty.to_numpy(), :] = live.loc[empty.to_numpy(), :]
    return keep


def ew_weights(bundle: dict[str, pd.DataFrame], *, monthly: bool = True) -> pd.DataFrame:
    """The un-screened equal-weight basket — the benchmark every long-only arm must beat."""
    close = bundle["close"]
    return _hold(_equal_weight(close.notna()), close, monthly=monthly)


def avoid_screen_weights(
    bundle: dict[str, pd.DataFrame],
    *,
    threshold: float = 0.01,
    pressure_key: str = "pressure_ahead",
    monthly: bool = True,
) -> pd.DataFrame:
    """**Headline shape.** Equal-weight the universe *minus* names facing a large unlock.

    A name is dropped for the coming period when its windowed unlock pressure is ``>= threshold``
    (a fraction of shares, e.g. 0.01 = 1%). If the screen would empty the book we fall back to the
    full basket: this is a cross-sectional avoidance rule, not a market-timing rule, and going to
    cash would smuggle in a timing bet the pod never tested.
    """
    close = bundle["close"]
    pressure = bundle[pressure_key].reindex(index=close.index, columns=close.columns).fillna(0.0)
    live = close.notna()
    keep = _fallback_empty_rows(live & (pressure < float(threshold)), live)
    return _hold(_equal_weight(keep), close, monthly=monthly)


def top_pressure_screen_weights(
    bundle: dict[str, pd.DataFrame],
    *,
    frac: float = 0.10,
    pressure_key: str = "pressure_ahead",
    monthly: bool = True,
) -> pd.DataFrame:
    """Dose-conditional screen: avoid only the top ``frac`` of that bar's *positive*-pressure names.

    Absolute thresholds mix a dose question with a base-rate question (how many names have any
    unlock at all drifts over time). Ranking inside the event population isolates the dose: if the
    mechanism is real, cutting only the biggest unlocks should capture most of the benefit.
    """
    close = bundle["close"]
    pressure = bundle[pressure_key].reindex(index=close.index, columns=close.columns).fillna(0.0)
    live = close.notna()
    scored = pressure.where(live & (pressure > 0.0))
    ranks = scored.rank(axis=1, ascending=False, method="first")
    cnt = scored.notna().sum(axis=1)
    k = (cnt * float(frac)).apply(lambda x: max(1.0, float(int(x))))
    drop = ranks.le(k, axis=0).fillna(False) & scored.notna()
    keep = _fallback_empty_rows(live & ~drop, live)
    return _hold(_equal_weight(keep), close, monthly=monthly)


def post_expiry_weights(
    bundle: dict[str, pd.DataFrame],
    *,
    threshold: float = 0.01,
    pressure_key: str = "pressure_behind",
    monthly: bool = True,
) -> pd.DataFrame:
    """Long-only relief book: hold names whose large unlock has **already** happened.

    "利空出尽": the overhang was priced in on the way to the date, the block cleared, and the name
    rebounds. Strictly backward-looking (the pressure window is ``[t-k+1, t]``). Concentrated and
    therefore noisy — falls back to the full basket when no name qualifies.
    """
    close = bundle["close"]
    pressure = bundle[pressure_key].reindex(index=close.index, columns=close.columns).fillna(0.0)
    live = close.notna()
    pick = _fallback_empty_rows(live & (pressure >= float(threshold)), live)
    return _hold(_equal_weight(pick), close, monthly=monthly)


def avoid_spread_weights(
    bundle: dict[str, pd.DataFrame],
    *,
    frac: float = 0.2,
    pressure_key: str = "pressure_ahead",
    monthly: bool = True,
) -> pd.DataFrame:
    """**Non-deployable diagnostic.** Dollar-neutral: short the heaviest upcoming unlocks, long the
    unaffected names.

    A-shares forbid single-name shorts, so this book cannot be traded. It exists to read the size of
    the beta-netted, unlock-specific edge: if even this spread is flat, the avoid-screen has nothing
    to harvest and the long-only arms' Sharpe is pure market beta.
    """
    close = bundle["close"]
    pressure = bundle[pressure_key].reindex(index=close.index, columns=close.columns).fillna(0.0)
    live = close.notna()
    scored = pressure.where(live & (pressure > 0.0))
    ranks = scored.rank(axis=1, ascending=False, method="first")
    cnt = scored.notna().sum(axis=1)
    k = (cnt * float(frac)).apply(lambda x: max(1.0, float(int(x))))
    short = ranks.le(k, axis=0).fillna(False) & scored.notna()
    long = live & (pressure <= 0.0)
    w = _equal_weight(long) * 0.5 - _equal_weight(short) * 0.5
    both = (short.any(axis=1) & long.any(axis=1)).to_numpy()
    w.loc[~both, :] = 0.0
    return _hold(w, close, monthly=monthly)


def limit_aware_construct(market: str = "cn.stock") -> ConstructFn:
    """``construct=`` hook: market structure **plus** the venue's real limit-up/down flags.

    :meth:`MarketStructure.enforce` infers a limit day from ``|pct_change| >= price_limit_pct``,
    which is wrong for the 5% (ST) and 20% (创业板/科创板) boards. When the bundle carries an
    ``at_limit`` boolean panel built from jqdata's own ``high_limit``/``low_limit``, we additionally
    freeze the book on those bars (no fill at the limit). Both tests read bar ``t``'s close against
    ``t-1``, i.e. information available at the close you trade on, so the composite stays causal.

    **qs-e1nu.2**: the ``ms.enforce`` half is now obsolete when this is passed alongside
    ``run_experiment(market="cn.stock")`` — the harness composes that same enforcement after any
    caller construct, so it no longer has to be re-applied here to avoid being switched off. The
    ``at_limit`` half is NOT obsolete: it is real venue data the inferred rule cannot reproduce.
    Trimming this to the ``at_limit`` overlay alone is this module's maintainer's call.
    """
    ms = MarketStructure.from_market(market)

    def _construct(weights: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        w = ms.enforce(weights, bundle["close"])
        at_limit = bundle.get("at_limit")
        if at_limit is not None:
            mask = at_limit.reindex_like(w).fillna(False).astype(bool)
            w = w.mask(mask).ffill().fillna(0.0)
        return w

    return _construct


# ------------------------------------------------------------------------------- diagnostics ------
def annualized_turnover(weights: pd.DataFrame, periods_per_year: int) -> float:
    """One-way annualized turnover: mean per-bar sum |Δw| x sessions per year."""
    if weights.empty:
        return float("nan")
    delta = weights.fillna(0.0).diff().abs().sum(axis=1)
    return float(delta.iloc[1:].mean() * periods_per_year)


def dose_response(
    pressure: pd.DataFrame,
    close: pd.DataFrame,
    *,
    horizon: int = 20,
    n_bins: int = 10,
    step: int = 5,
    min_names: int = 20,
) -> dict[str, Any]:
    """Forward return by unlock-size decile — the pod's most important evidence.

    On every ``step``-th bar, the names with positive pressure are ranked into ``n_bins`` equal
    groups and each is credited with its ``horizon``-bar forward return, both raw and **in excess of
    that bar's live cross-sectional mean** (which removes the market move common to all bins). A
    real supply shock must show a dose-response: monotonically worse forward returns as the unlock
    gets bigger. No monotonicity => the Sharpe of any arm above is noise, whatever its sign.
    """
    fwd = close.shift(-int(horizon)) / close - 1.0
    live_mean = fwd.where(close.notna()).mean(axis=1)
    sums = np.zeros(n_bins)
    xs_sums = np.zeros(n_bins)
    ratio_sums = np.zeros(n_bins)
    counts = np.zeros(n_bins)
    rows = range(0, len(close.index), max(1, int(step)))
    for i in rows:
        ts = close.index[i]
        p = pressure.iloc[i]
        f = fwd.iloc[i]
        valid = (p > 0.0) & f.notna() & close.iloc[i].notna()
        m = int(valid.sum())
        if m < int(min_names):
            continue
        pv = p[valid]
        order = pv.rank(method="first").to_numpy()
        bins = np.minimum((order - 1) * n_bins // m, n_bins - 1).astype(int)
        fv = f[valid].to_numpy()
        base = float(live_mean.loc[ts]) if np.isfinite(live_mean.loc[ts]) else 0.0
        np.add.at(sums, bins, fv)
        np.add.at(xs_sums, bins, fv - base)
        np.add.at(ratio_sums, bins, pv.to_numpy())
        np.add.at(counts, bins, 1.0)
    with np.errstate(invalid="ignore", divide="ignore"):
        mean_raw = np.where(counts > 0, sums / counts, np.nan)
        mean_xs = np.where(counts > 0, xs_sums / counts, np.nan)
        mean_ratio = np.where(counts > 0, ratio_sums / counts, np.nan)
    table = [
        {
            "bin": int(b + 1),
            "n_obs": int(counts[b]),
            "mean_unlock_ratio": float(mean_ratio[b]),
            "mean_fwd_ret": float(mean_raw[b]),
            "mean_fwd_excess": float(mean_xs[b]),
        }
        for b in range(n_bins)
    ]
    ok = np.isfinite(mean_xs)
    if int(ok.sum()) >= 3:
        bins_ok = np.arange(n_bins)[ok]
        spearman = float(pd.Series(mean_xs[ok]).rank().corr(pd.Series(bins_ok, dtype=float).rank()))
        top_minus_bottom = float(mean_xs[ok][-1] - mean_xs[ok][0])
    else:
        spearman, top_minus_bottom = float("nan"), float("nan")
    return {
        "horizon": int(horizon),
        "n_bins": int(n_bins),
        "step": int(step),
        "table": table,
        "spearman_bin_vs_excess": spearman,
        "top_minus_bottom_excess": top_minus_bottom,
        "n_obs_total": int(counts.sum()),
        "monotone_as_expected": bool(np.isfinite(spearman) and spearman <= -0.6),
    }
