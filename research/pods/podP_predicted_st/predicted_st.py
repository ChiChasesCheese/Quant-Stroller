"""Predicted-ST exclusion filter — the pure, data-free half of pod P (qs-2ytu.3).

Everything here is a function of vendor-schema frames handed in by the caller; nothing reads a
path. ``eval.py`` owns data loading (fornax / synthetic) and the experiment plumbing.

Point-in-time contract
----------------------
``predict_st(..., year=Y)`` only ever looks at rows whose publication date is strictly before
``Y-02-01``. The inputs are the ones the hypothesis names — the FY ``Y-1`` Q3 report (income +
balance sheet, published by 10/31) and the January 四季度预告 — plus, for the pre-2020 rule, the
FY ``Y-2`` annual report (published by 4/30 of ``Y-1``). ST designations (``is_st``) enter only
through :func:`st_labels`, which scores the predictor and never feeds a weight.

Rule regimes (see README for the citation trail):

* FY <= 2019: two consecutive annual net losses, or negative net assets.
* FY >= 2020: net loss AND revenue < 1亿, or negative net assets.
* FY >= 2025: the main-board revenue threshold becomes 3亿 (ChiNext / STAR stay at 1亿).
"""

from __future__ import annotations

from collections.abc import Iterable

import numpy as np
import pandas as pd

LOSS_TYPES = frozenset({"业绩预亏", "预计减亏", "大幅减亏"})
REV_THRESHOLD = 1e8  # 1亿 CNY
REV_THRESHOLD_MAIN_FY2025 = 3e8  # 3亿 CNY, main board, FY >= 2025
NEW_RULE_FIRST_FY = 2020
MAIN_3E8_FIRST_FY = 2025
PREDICTOR_COLUMNS = ("neg_equity", "forecast_loss", "low_revenue", "prior_loss", "predicted")


def _base(code: str) -> str:
    return str(code).split(".")[0]


def is_main_board(code: str) -> bool:
    """SSE 60xxxx / SZSE 000-003xxx main board (the former SME board 002 merged into it in 2021)."""
    b = _base(code)
    return b.startswith("60") or b[:3] in {"000", "001", "002", "003"}


def revenue_threshold(code: str, fiscal_year: int) -> float:
    if fiscal_year >= MAIN_3E8_FIRST_FY and is_main_board(code):
        return REV_THRESHOLD_MAIN_FY2025
    return REV_THRESHOLD


def _published_before(df: pd.DataFrame, pub_col: str, cutoff: pd.Timestamp) -> pd.DataFrame:
    pub = pd.to_datetime(df[pub_col], errors="coerce")
    if getattr(pub.dt, "tz", None) is not None:
        pub = pub.dt.tz_localize(None)
    out = df.loc[pub < cutoff].copy()
    out["_pub"] = pub.loc[out.index]
    return out


def _first_non_null(df: pd.DataFrame, cols: Iterable[str]) -> pd.Series:
    out = pd.Series(np.nan, index=df.index, dtype=float)
    for c in cols:
        if c in df.columns:
            out = out.fillna(pd.to_numeric(df[c], errors="coerce"))
    return out


def _latest_per_period(df: pd.DataFrame) -> pd.DataFrame:
    """One row per (code, statDate): the latest version published before the cutoff."""
    return df.sort_values("_pub").drop_duplicates(["code", "statDate"], keep="last")


def predict_st(
    income: pd.DataFrame,
    balance: pd.DataFrame,
    forecast: pd.DataFrame,
    *,
    year: int,
) -> pd.DataFrame:
    """Per-code predictor flags for the designation season of ``year`` (index = code).

    ``income`` holds single-quarter rows (jqdata ``get_fundamentals`` shape: ``code``,
    ``statDate``, ``pubDate``, ``operating_revenue`` / ``total_operating_revenue``,
    ``np_parent_company_owners`` / ``net_profit``); ``balance`` holds point-in-time rows with
    ``equities_parent_company_owners`` / ``total_owner_equities``; ``forecast`` is the 业绩预告 axis
    (``code``, ``end_date``, ``pub_date``, ``type``, ``profit_max``).
    """
    cutoff = pd.Timestamp(f"{year}-02-01")
    fy = year - 1

    inc = _published_before(income, "pubDate", cutoff)
    inc["statDate"] = pd.to_datetime(inc["statDate"], errors="coerce")
    inc = _latest_per_period(inc)
    inc["_rev"] = _first_non_null(inc, ("operating_revenue", "total_operating_revenue"))
    inc["_np"] = _first_non_null(inc, ("np_parent_company_owners", "net_profit"))

    # low revenue: Q1+Q2+Q3 single quarters of FY, annualised x 4/3 (all three must be present)
    q = inc[inc["statDate"].isin(pd.to_datetime([f"{fy}-03-31", f"{fy}-06-30", f"{fy}-09-30"]))]
    rev9 = q.groupby("code")["_rev"].agg(["sum", "count"])
    rev9 = rev9.loc[rev9["count"] == 3, "sum"]
    thresholds = pd.Series({c: revenue_threshold(c, fy) for c in rev9.index}, dtype=float)
    low_revenue = (rev9 * 4.0 / 3.0) < thresholds.reindex(rev9.index)

    # prior loss: FY-1 annual net profit = sum of its four single quarters (all four present)
    py = fy - 1
    qa = inc[inc["statDate"].dt.year == py]
    annual = qa.groupby("code")["_np"].agg(["sum", "count"])
    prior_loss = annual.loc[annual["count"] == 4, "sum"] < 0

    # negative net assets on the latest balance sheet at or after the FY Q3 report
    bal = _published_before(balance, "pubDate", cutoff)
    bal["statDate"] = pd.to_datetime(bal["statDate"], errors="coerce")
    bal = bal[bal["statDate"] >= pd.Timestamp(f"{fy}-09-30")]
    bal = bal.sort_values(["statDate", "_pub"]).drop_duplicates("code", keep="last")
    bal["_eq"] = _first_non_null(bal, ("equities_parent_company_owners", "total_owner_equities"))
    neg_equity = (bal.set_index("code")["_eq"] < 0).dropna()

    # January 业绩预告 for FY: loss if the upper bound is negative or the type says loss
    fc = _published_before(forecast, "pub_date", cutoff)
    end = pd.to_datetime(fc["end_date"], errors="coerce")
    fc = fc.loc[end == pd.Timestamp(f"{fy}-12-31")]
    fc = fc.sort_values("_pub").drop_duplicates("code", keep="last").set_index("code")
    pmax = pd.to_numeric(fc.get("profit_max"), errors="coerce")
    forecast_loss = (pmax < 0) | fc["type"].astype(str).isin(LOSS_TYPES)

    codes = sorted(
        set(low_revenue.index)
        | set(prior_loss.index)
        | set(neg_equity.index)
        | set(forecast_loss.index)
    )
    out = pd.DataFrame(index=pd.Index(codes, name="code"))
    out["neg_equity"] = neg_equity.reindex(out.index, fill_value=False).astype(bool)
    out["forecast_loss"] = forecast_loss.reindex(out.index, fill_value=False).astype(bool)
    out["low_revenue"] = low_revenue.reindex(out.index, fill_value=False).astype(bool)
    out["prior_loss"] = prior_loss.reindex(out.index, fill_value=False).astype(bool)
    if fy >= NEW_RULE_FIRST_FY:
        out["predicted"] = out["neg_equity"] | (out["forecast_loss"] & out["low_revenue"])
    else:
        out["predicted"] = out["neg_equity"] | (out["forecast_loss"] & out["prior_loss"])
    return out


def window_bounds(index: pd.DatetimeIndex, year: int) -> tuple[pd.Timestamp, pd.Timestamp] | None:
    """First session >= Y-02-01 and last session <= Y-04-30 on ``index`` (tz-aware or naive)."""
    tz = index.tz
    lo = pd.Timestamp(f"{year}-02-01", tz=tz)
    hi = pd.Timestamp(f"{year}-04-30 23:59:59", tz=tz)
    inside = index[(index >= lo) & (index <= hi)]
    if len(inside) == 0:
        return None
    return pd.Timestamp(inside[0]), pd.Timestamp(inside[-1])


def window_flags(
    index: pd.DatetimeIndex, columns: pd.Index, predicted: dict[int, set[str]]
) -> pd.DataFrame:
    """``date x code`` bool: True inside year Y's 2/1-4/30 window for names in ``predicted[Y]``."""
    flags = np.zeros((len(index), len(columns)), dtype=bool)
    col_pos = {c: i for i, c in enumerate(columns)}
    for year, names in predicted.items():
        b = window_bounds(index, year)
        if b is None:
            continue
        rows = (index >= b[0]) & (index <= b[1])
        cols = [col_pos[c] for c in names if c in col_pos]
        if cols:
            flags[np.ix_(rows, cols)] = True
    return pd.DataFrame(flags, index=index, columns=columns)


def st_labels(is_st: pd.DataFrame, year: int) -> tuple[set[str], set[str]]:
    """``(new_st, already_st)`` for year Y from the presence-only ``is_st`` axis (labels only).

    ``already_st``: ST on the last ``is_st`` session before Y-02-01. ``new_st``: ST on any session
    in [Y-02-01, Y-05-31] and not already ST — the designation season the filter is betting on.
    """
    d = pd.to_datetime(is_st["date"], errors="coerce")
    if getattr(d.dt, "tz", None) is not None:
        d = d.dt.tz_localize(None)
    flag = is_st["is_st"].astype(bool) if "is_st" in is_st.columns else pd.Series(True, d.index)
    st = is_st.loc[flag].assign(_d=d.loc[flag])
    cutoff = pd.Timestamp(f"{year}-02-01")
    before = st[st["_d"] < cutoff]
    already: set[str] = set()
    if not before.empty:
        last = before["_d"].max()
        already = set(before.loc[before["_d"] == last, "code"].astype(str))
    season = st[(st["_d"] >= cutoff) & (st["_d"] <= pd.Timestamp(f"{year}-05-31"))]
    new = set(season["code"].astype(str)) - already
    return new, already


def sleeve_weights(
    score: pd.DataFrame,
    raw_close: pd.DataFrame,
    flags: pd.DataFrame | None,
    *,
    frac: float,
    gross: float,
    hold: int,
    capital: float,
    lot: int,
) -> pd.DataFrame:
    """The zz1000 sleeve's target book, optionally with the predicted-ST exclusion.

    Top ``frac`` of live names by score, equal weight x ``gross``, rebalanced every ``hold``
    sessions on a fixed modulo grid (``zz1000_futures_hedge_e2e.stock_leg``), each rebalance
    floored to whole ``lot``-share lots at ``capital`` using that day's raw close. With ``flags``:
    flagged names are removed before ranking, and a flagged name still held from an earlier
    rebalance is sold to cash on the flagged session (no renormalisation — no new bet).
    """
    s = (
        score
        if flags is None
        else score.where(~flags.reindex_like(score).fillna(False).astype(bool))
    )
    n = s.notna().sum(axis=1)
    k = (n * frac).clip(lower=1).astype(int)
    pick = s.rank(axis=1, ascending=False, method="first").le(k, axis=0) & s.notna()
    w = pick.astype(float)
    w = w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0) * gross

    px = raw_close.reindex_like(w)
    shares = np.floor((w * capital) / (px * lot)) * lot
    w_lot = (shares * px / capital).fillna(0.0)

    keep = pd.Series(np.arange(len(w)) % hold == 0, index=w.index)
    out = w_lot.where(keep, np.nan).ffill().fillna(0.0)
    if flags is not None:
        out = out.mask(flags.reindex_like(out).fillna(False).astype(bool) & (out > 0), 0.0)
    return out
