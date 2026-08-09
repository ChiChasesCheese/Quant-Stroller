"""cn_splice — chain the frozen jqdata skeleton with the AkShare free increment, seam-clean.

The jqdata parquet is a licensed but *frozen* archive (last bar 2026-06-26); AkShare
(:class:`~quant.data.sources.akshare_cn_src.AksharedCNSource`) supplies the fresh tail. Both are
back-adjusted total-return series, but on **different adjustment bases** — jqdata anchors its index
on the first raw close (``close/pre_close``), akshare's hfq folds corporate actions into its own
factor — so the two series carry unrelated *levels*. A naive ``concat`` would book the level ratio
as one giant return on the boundary day (the same failure mode as mixing an unadjusted open with an
adjusted close, which once fabricated a phantom dividend in the small-cap sleeve).

The fix is a **scalar rebase** at the latest date the two series share: multiply the whole akshare
segment by ``jq[anchor] / ak[anchor]``. Scalar multiplication is return-invariant, so every akshare
increment return is preserved *exactly*; only the level is shifted to meet jqdata at the seam. The
boundary return then equals akshare's own return there — no fabricated jump. See ``test_cn_splice``.
"""

from __future__ import annotations

from typing import TypeVar

import pandas as pd


class SpliceError(ValueError):
    """Raised when the two segments cannot be spliced (no overlap to rebase against)."""


_Indexed = TypeVar("_Indexed", pd.Series, pd.DataFrame)


def _dedup_index(obj: _Indexed) -> _Indexed:
    """Ascending, one row per timestamp — the shape the rebase anchor lookup assumes (qs-e1nu.21).

    Both rebase functions below pick an ``anchor`` timestamp and read a scalar at it. A repeated
    anchor makes ``.loc[anchor]`` return a *Series*, and ``float()`` of a Series raises
    ``TypeError: cannot convert the series to <class 'float'>`` — which is exactly what
    ``SplicedCnSource`` was doing to every CN consumer, since neither of its constituent
    adapters deduplicates.

    **Why dedup here rather than widening SplicedCnSource's try/except.** The other half of the
    fix looks cheaper: ``splice_bars`` sits outside ``fetch_bars``'s ``except Exception: return
    hist``, so moving the call inside would turn the crash into a jqdata-only degrade. It is the
    wrong half. That fallback is scoped to the *AkShare fetch* on purpose — an unreachable free
    endpoint is an outage, and falling back to the licensed archive loses only freshness. A
    duplicated timestamp is not an outage; it is a data *shape* this function can handle exactly.
    Degrading on it would silently drop the fresh increment — the CN paper track's out-of-sample
    clock would stop ticking with no error anywhere, which is the failure mode this seam exists to
    prevent.

    Widening the guard would also swallow :class:`SpliceError` (no overlap) — and that is a
    *separate* judgement, deliberately not settled here. Review #653 reproduced a pure-data route
    to it: a name suspended across the whole overlap window has no bar in common with the
    increment, so ``SpliceError`` escapes ``fetch_bars`` on nothing worse than a long halt. A
    duplicated timestamp is a data *shape* this function can fix, so it must not be swallowed; a
    missing overlap is a data *condition* this function genuinely cannot resolve, and whether the
    seam should degrade on it (an explicit ``except SpliceError``, not a blanket ``except``) is
    its own ticket. Do not read this paragraph as a claim that today's escape is correct.

    ``keep="last"`` matches the bars contract (``quant.data.base``): a re-sent bar is either
    identical or a revision, and the revision is what the vendor most recently believes. The
    neighbouring :func:`splice_guidance` has always deduplicated its own key; the omission was
    specific to the price path.
    """
    out = obj.sort_index(kind="stable")  # stable: ties keep the vendor's own emission order
    return out[~out.index.duplicated(keep="last")]


def splice_close(jq: pd.Series, ak: pd.Series) -> pd.Series:
    """Splice a jqdata history series with an akshare increment into one continuous series.

    ``jq`` is the trusted history (kept verbatim through its last date, the freeze point); ``ak``
    is the increment, rebased onto jqdata's level at the latest common date and appended for dates
    strictly after the freeze. Both are indexed by tz-aware timestamps. Raises :class:`SpliceError`
    if the increment does not overlap the history (caller must fetch akshare from *before* the
    freeze so a common anchor exists).
    """
    jq = _dedup_index(jq.dropna())
    ak = _dedup_index(ak.dropna())
    if jq.empty:
        return ak
    if ak.empty:
        return jq
    freeze = jq.index.max()
    common = jq.index.intersection(ak.index)
    if len(common) == 0:
        raise SpliceError(
            "akshare increment does not overlap jqdata history — fetch akshare starting "
            f"before the freeze date {freeze.date()} so a common rebase anchor exists"
        )
    anchor = common.max()
    ratio = float(jq.loc[anchor]) / float(ak.loc[anchor])
    tail = (ak * ratio)[ak.index > freeze]
    return pd.concat([jq, tail]).sort_index()


_PRICE_COLS = ("open", "high", "low", "close")
_BAR_COLS = ["ts", "open", "high", "low", "close", "volume"]


def splice_bars(jq: pd.DataFrame, ak: pd.DataFrame) -> pd.DataFrame:
    """Splice two ``[ts, ohlcv]`` bars frames into one continuous frame (the OHLCV analogue of
    :func:`splice_close`).

    The rebase factor is computed once from ``close`` at the latest common date and applied to ALL
    four price columns of the akshare tail (so open/high/low/close keep their intrabar geometry and
    their close-to-close returns), while ``volume`` is carried through unscaled. Returns are
    therefore identical to what :func:`splice_close` produces for the close column — the seam is
    return-continuous. Empty inputs pass through the non-empty side.

    Both sides are deduplicated on ``ts`` first (last copy wins) — see :func:`_dedup_index` for
    why that is the fix and not a wider ``try/except`` at the call site.
    """
    if jq.empty:
        return ak.reset_index(drop=True)
    if ak.empty:
        return jq.reset_index(drop=True)
    j = _dedup_index(jq.set_index("ts"))
    a = _dedup_index(ak.set_index("ts"))
    freeze = j.index.max()
    common = j.index.intersection(a.index)
    if len(common) == 0:
        raise SpliceError(
            "akshare increment does not overlap jqdata history — fetch akshare starting "
            f"before the freeze date {freeze.date()} so a common rebase anchor exists"
        )
    anchor = common.max()
    ratio = float(j.loc[anchor, "close"]) / float(a.loc[anchor, "close"])
    tail = a[a.index > freeze].copy()
    for col in _PRICE_COLS:
        if col in tail.columns:
            tail[col] = tail[col] * ratio
    out = pd.concat([j, tail]).sort_index().reset_index()
    return out[[c for c in _BAR_COLS if c in out.columns]]


def _naive_dt(s: pd.Series) -> pd.Series:
    """Coerce a date column to tz-naive datetime (jqdata stores pub_date as object strings)."""
    d = pd.to_datetime(s, errors="coerce")
    if isinstance(d.dtype, pd.DatetimeTZDtype):
        d = d.dt.tz_localize(None)
    return d


def splice_guidance(jq: pd.DataFrame, ak: pd.DataFrame, *, freeze: pd.Timestamp) -> pd.DataFrame:
    """Splice jqdata fin_forecast with the akshare guidance increment on ``pub_date``.

    Guidance is an event stream keyed by ``pub_date`` (the PIT anchor). akshare re-reports old
    periods, so only rows announced strictly after ``freeze`` are genuinely new; everything at or
    before ``freeze`` is jqdata's authority. Concats jqdata verbatim with the post-freeze akshare
    rows, de-duplicated on ``(code, end_date, pub_date)`` keeping jqdata on conflict. ``pub_date`` /
    ``end_date`` are returned as tz-naive datetimes (jqdata stores them as object strings on disk).
    """
    fz = pd.Timestamp(freeze)
    fz = fz.tz_convert("UTC").tz_localize(None) if fz.tzinfo is not None else fz
    jq = jq.copy()
    jq["pub_date"] = _naive_dt(jq["pub_date"])
    jq["end_date"] = _naive_dt(jq["end_date"])
    if ak.empty:
        return jq.reset_index(drop=True)
    ak = ak.copy()
    ak["pub_date"] = _naive_dt(ak["pub_date"])
    ak["end_date"] = _naive_dt(ak["end_date"])
    fresh = ak[ak["pub_date"] > fz]
    out = pd.concat([jq, fresh], ignore_index=True)
    return out.drop_duplicates(subset=["code", "end_date", "pub_date"], keep="first").reset_index(
        drop=True
    )
