"""Point-in-time signal construction over Form 4 records.

The PIT death line: a filing dated ``d`` (EDGAR acceptance *date* — the
quarterly TSVs carry no intraday time) is tradeable only strictly AFTER ``d``.
Aligning on ``transaction_date`` instead is lookahead: the trade predates its
public filing by 0-2 days (occasionally weeks for late filers).
"""

from __future__ import annotations

import pandas as pd

# open-market conviction trades (Lakonishok-Lee 2001 / Cohen-Malloy-Pomorski 2012);
# M/A/F/G/J... are exercises, awards, tax withholding, gifts — not information trades
_BUY, _SELL = "P", "S"

_EVENT_KEY = ["issuer_cik", "insider_cik", "transaction_date", "code"]


def apply_amendments(records: pd.DataFrame) -> pd.DataFrame:
    """Collapse each event to its latest filing — a Form 4/A overrides the original.

    The quarterly datasets do not link an amendment to the original accession, so
    the event key is (issuer, insider, transaction_date, code): within a key, only
    the rows of the winning filing survive (latest filing_date; amendment wins a
    same-day tie). A corrected filing's multiple line items survive as a group.
    """
    if records.empty:
        return records.reset_index(drop=True)
    df = records.copy()
    is_amend = (df["form_type"] == "4/A").astype(int)
    order = df.assign(_amend=is_amend).sort_values(["filing_date", "_amend", "accession"])
    winners = order.groupby(_EVENT_KEY, dropna=False)["accession"].last().rename("_winner")
    joined = df.merge(winners, left_on=_EVENT_KEY, right_index=True, how="left")
    keep = (joined["_winner"] == joined["accession"]).to_numpy()
    return df.loc[keep].reset_index(drop=True)


def drop_routine_trades(records: pd.DataFrame, *, years: int = 3) -> pd.DataFrame:
    """Drop routine-trader rows per Cohen-Malloy-Pomorski (2012).

    An insider's trade in calendar month m of year y is *routine* when the same
    insider traded the same issuer in month m of each of the ``years - 1``
    preceding years (3 consecutive same-month years total) — a scheduled pattern,
    not information. Classification is per (ticker, insider).
    """
    if records.empty:
        return records.reset_index(drop=True)
    df = records.copy()
    yr = df["transaction_date"].dt.year
    mo = df["transaction_date"].dt.month
    keep = pd.Series(True, index=df.index)
    for _, idx in df.groupby(["ticker", "insider_cik"]).groups.items():
        traded = set(zip(yr.loc[idx], mo.loc[idx], strict=True))
        for i in idx:
            y, m = int(yr.loc[i]), int(mo.loc[i])
            if all((y - k, m) in traded for k in range(1, years)):
                keep.loc[i] = False
    return df.loc[keep].reset_index(drop=True)


def net_buyer_ratio(
    records: pd.DataFrame,
    dates: pd.DatetimeIndex,
    *,
    window_months: int = 6,
) -> pd.DataFrame:
    """(date x ticker) panel: (#net-buying insiders - #net-selling) / #trading insiders.

    At each signal date t the window holds open-market P/S trades with
    ``transaction_date`` in (t - window_months, t] that were *publicly filed
    strictly before t* (``filing_date < t`` — date-granular acceptance means a
    same-day filing cannot be assumed tradeable at t's close). Each insider is
    classified once by net signed shares in the window; counting insiders (not
    shares) follows Lakonishok-Lee 2001 / Cohen-Malloy-Pomorski 2012. Tickers
    with no qualifying activity read 0.0.
    """
    recs = records[records["code"].isin({_BUY, _SELL})].copy()
    columns = sorted(records["ticker"].unique()) if len(records) else []
    out = pd.DataFrame(0.0, index=dates, columns=columns)
    if recs.empty:
        return out
    recs["_signed"] = recs["shares"].fillna(0.0).where(recs["code"] == _BUY, -recs["shares"])
    for t in dates:
        start = t - pd.DateOffset(months=window_months)
        m = (
            (recs["filing_date"] < t)
            & (recs["transaction_date"] <= t)
            & (recs["transaction_date"] > start)
        )
        sub = recs.loc[m]
        if sub.empty:
            continue
        net = sub.groupby(["ticker", "insider_cik"])["_signed"].sum()
        n_buy = (net > 0).groupby(level="ticker").sum()
        n_sell = (net < 0).groupby(level="ticker").sum()
        total = net.groupby(level="ticker").size()
        ratio = (n_buy - n_sell) / total
        out.loc[t, list(ratio.index)] = ratio.to_numpy()
    return out
