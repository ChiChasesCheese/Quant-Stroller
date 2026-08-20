"""US fundamental factor block from SEC EDGAR — the A-share block's counterpart (qs-co3z).

Same shape as :mod:`quant.alpha.fundamental_cn` on purpose: both build a
:class:`~quant.alpha.fundamental_cn.FundamentalPanels`, so the factor definitions, the
composite machinery and the interaction experiment are shared and a CN-vs-US comparison is
about the market rather than about two different pipelines.

What differs is the source and therefore the point-in-time anchor:

* CN: jqdata statements, anchored on ``pubDate``, year-to-date cumulative flows.
* US: SEC Financial Statement Data Sets, anchored on ``filed_date``, with ``qtrs`` giving the
  duration directly — no cumulative-to-quarterly step, because a US filing states the period
  each fact covers. Instead the hazard is **restatement**: the same period is refiled, and
  every as-reported version is preserved upstream (``bulk.parse_quarter`` never collapses to
  "latest"), so selecting by ``filed_date <= month end`` is what keeps history honest.

Two coverage facts shape the implementations and are not incidental:

* ``AssetsNoncurrent`` / ``LiabilitiesNoncurrent`` are reported by only ~2.5k/3.3k filers of
  16k, because most report totals and current portions and leave the rest implied. Non-current
  quantities are therefore DERIVED (total - current) rather than read from the tag.
* ``GrossProfit`` (6.8k) is far thinner than ``Revenues`` (12.4k) and ``CostOfRevenue`` (8.4k),
  so gross profit is derived as revenue - cost, falling back to the tag only where present.

Financial-sector and non-operating filers are excluded by the CALLER, as in the CN block: the
FSDS archive carries a large population of funds and BDCs whose balance sheets make most of
these ratios meaningless.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import TypeAlias

import numpy as np
import pandas as pd

from quant.alpha.fundamental_cn import FundamentalPanels

Panel: TypeAlias = pd.DataFrame

# Concepts whose value is a stock (balance-sheet instant) rather than a flow. EDGAR marks
# these with qtrs == 0; keeping the split explicit means a flow can never be carried as a
# level (which would make every turnover/margin ratio silently wrong).
_LEVEL_CONCEPTS = frozenset(
    {
        "Assets",
        "Liabilities",
        "AssetsCurrent",
        "LiabilitiesCurrent",
        "AssetsNoncurrent",
        "LiabilitiesNoncurrent",
        "Cash",
        "Inventory",
        "Receivables",
        "Payables",
        "PPE",
        "Goodwill",
        "IntangiblesExGoodwill",
        "RetainedEarnings",
        "LongTermDebt",
        "ShortTermDebt",
        "StockholdersEquity",
        "CommonStockSharesOutstanding",
        "CommonStockSharesIssued",
    }
)
_FLOW_CONCEPTS = frozenset(
    {
        "Revenues",
        "CostOfRevenue",
        "GrossProfit",
        "OperatingIncome",
        "NetIncome",
        "PretaxIncome",
        "IncomeTax",
        "ResearchAndDevelopment",
        "SellingGeneralAdmin",
        "InterestExpense",
        "DepreciationAmortization",
        "OperatingCashFlow",
        "InvestingCashFlow",
        "FinancingCashFlow",
        "CapEx",
        "Dividends",
        "ShareBasedComp",
        "StockIssued",
    }
)
_MAX_STALE_DAYS = 550  # mirrors the CN block: older than ~18 months is not "current"
_TTM_DAYS = 400  # a trailing-year window with slack for filing irregularity


def _asof_latest(
    rec: pd.DataFrame, months: pd.Index, codes: list[str], concepts: frozenset[str]
) -> dict[str, Panel]:
    """For each (month, ticker, concept): the value from the most recent filing visible then.

    Visibility is ``filed_date <= month end``. Restatements are handled by construction — the
    archive keeps every as-reported version, so taking the latest VISIBLE filing gives the
    number a person could have read that month, not the number the company later wished it
    had said."""
    out: dict[str, Panel] = {}
    sub = rec[rec["concept"].isin(concepts)]
    if sub.empty:
        return out
    month_end = pd.PeriodIndex(months, freq="M").to_timestamp(how="end").normalize()
    month_end = month_end.tz_localize("UTC")
    grid = pd.DataFrame({"month": list(months), "asof": month_end}).sort_values("asof")

    for concept, cdf in sub.groupby("concept", sort=False):
        parts: list[pd.DataFrame] = []
        for ticker, tdf in cdf.groupby("ticker", sort=False):
            t = tdf.sort_values("filed_date")
            joined = pd.merge_asof(
                grid,
                t,
                left_on="asof",
                right_on="filed_date",
                direction="backward",
                allow_exact_matches=True,
            )
            joined["ticker"] = ticker
            parts.append(joined)
        if not parts:
            continue
        merged = pd.concat(parts, ignore_index=True)
        stale = (merged["asof"] - merged["period_end"]).dt.days > _MAX_STALE_DAYS
        merged.loc[stale, "value"] = np.nan
        wide = merged.pivot_table(index="month", columns="ticker", values="value", aggfunc="last")
        out[str(concept)] = wide.reindex(index=months, columns=codes)
    return out


def _ttm_flows(
    rec: pd.DataFrame, months: pd.Index, codes: list[str]
) -> tuple[dict[str, Panel], dict[str, Panel]]:
    """Trailing-twelve-month flows and their year-ago counterparts.

    A US filing states the duration it covers (``period_start``..``period_end``), so a TTM is
    the sum of visible non-overlapping quarters rather than a cumulative difference. Annual
    facts (a 10-K covering four quarters) are used directly where present, since summing them
    with the quarters they contain would double count."""
    out: dict[str, Panel] = {}
    lag: dict[str, Panel] = {}
    sub = rec[rec["concept"].isin(_FLOW_CONCEPTS)].copy()
    if sub.empty:
        return out, lag
    sub["dur"] = (sub["period_end"] - sub["period_start"]).dt.days
    sub = sub[sub["dur"].between(60, 400)]
    if sub.empty:
        return out, lag
    annual = sub["dur"] >= 300

    month_end = pd.PeriodIndex(months, freq="M").to_timestamp(how="end").normalize()
    month_end = month_end.tz_localize("UTC")

    for concept, cdf in sub.groupby("concept", sort=False):
        cur = pd.DataFrame(np.nan, index=months, columns=codes)
        prv = pd.DataFrame(np.nan, index=months, columns=codes)
        ann = cdf[annual.reindex(cdf.index, fill_value=False)]
        by_ticker = {t: d.sort_values("filed_date") for t, d in ann.groupby("ticker", sort=False)}
        for j, asof in enumerate(month_end):
            m = months[j]
            for ticker, d in by_ticker.items():
                if ticker not in cur.columns:
                    continue
                vis = d[d["filed_date"] <= asof]
                if vis.empty:
                    continue
                vis = vis[(asof - vis["period_end"]).dt.days <= _MAX_STALE_DAYS]
                if vis.empty:
                    continue
                latest = vis.sort_values("period_end").iloc[-1]
                cur.at[m, ticker] = latest["value"]
                older = vis[vis["period_end"] <= latest["period_end"] - pd.Timedelta(days=300)]
                if not older.empty:
                    prv.at[m, ticker] = older.sort_values("period_end").iloc[-1]["value"]
        out[str(concept)] = cur
        lag[str(concept)] = prv
    return out, lag


def build_us_panels(
    records: pd.DataFrame,
    months: Sequence[str],
    codes: Sequence[str],
    market_cap: Panel,
    *,
    extra: dict[str, Panel] | None = None,
) -> FundamentalPanels:
    """Assemble PIT-aligned US accounting panels from parsed EDGAR records.

    ``records`` is the long frame ``bulk.read_quarter_zip`` produces (ticker / concept /
    period_start / period_end / filed_date / value). ``market_cap`` comes from the caller so
    the market side stays the caller's business, exactly as in the CN block."""
    months_idx = pd.Index([str(m) for m in months], name="month")
    codes = list(codes)
    panels = FundamentalPanels(
        months=months_idx, codes=codes, mcap=market_cap, extra=dict(extra or {})
    )
    if records.empty:
        return panels

    rec = records[records["ticker"].isin(codes)].copy()
    if rec.empty:
        return panels
    for col in ("period_end", "filed_date", "period_start"):
        if col in rec.columns:
            rec[col] = pd.to_datetime(rec[col], utc=True)
    # a fact filed before its period ended is a vendor typo; bulk already guards this, but the
    # panel builder must not depend on an upstream guard staying in place
    rec = rec[rec["filed_date"] >= rec["period_end"]]

    panels._level.update(_asof_latest(rec, months_idx, codes, _LEVEL_CONCEPTS))
    flows, lagged_flows = _ttm_flows(rec, months_idx, codes)
    panels._flow.update(flows)

    # year-ago LEVELS for the growth factors: same asof machinery, shifted twelve months
    prior_months = pd.Index([str(pd.Period(m, freq="M") - 12) for m in months_idx], name="month")
    prior = _asof_latest(rec, prior_months, codes, _LEVEL_CONCEPTS)
    for concept, wide in prior.items():
        wide = wide.copy()
        wide.index = months_idx
        panels._lagged[concept] = wide
    for concept, wide in lagged_flows.items():
        panels.extra[f"{concept}__prior"] = wide

    # derived quantities the tags cover poorly (see module docstring)
    lvl = panels._level
    if "Assets" in lvl and "AssetsCurrent" in lvl:
        lvl.setdefault("AssetsNoncurrentDerived", lvl["Assets"] - lvl["AssetsCurrent"])
    if "Liabilities" in lvl and "LiabilitiesCurrent" in lvl:
        lvl.setdefault(
            "LiabilitiesNoncurrentDerived", lvl["Liabilities"] - lvl["LiabilitiesCurrent"]
        )
    flw = panels._flow
    if "Revenues" in flw and "CostOfRevenue" in flw:
        derived_gp = flw["Revenues"] - flw["CostOfRevenue"]
        flw["GrossProfitDerived"] = (
            flw["GrossProfit"].combine_first(derived_gp) if "GrossProfit" in flw else derived_gp
        )
    return panels


def load_records(path: str | Path) -> pd.DataFrame:
    """Read the parsed EDGAR record archive produced by the FSDS build."""
    return pd.read_parquet(path)
