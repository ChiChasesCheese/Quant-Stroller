"""SEC EDGAR bulk fundamentals — the Financial Statement Data Sets ingest path.

The live companyfacts path (:mod:`quant.data.fundamentals.edgar`) is one HTTP
round-trip *per CIK* — fine for a sector, hopeless for a wide universe. SEC DERA
publishes quarterly flat files (``https://www.sec.gov/files/dera/data/
financial-statement-data-sets/<yyyy>q<q>.zip``, ~30-130MB each) with every
numeric XBRL fact from every filing that quarter: ``sub.txt`` (one row per
filing — adsh, cik, form, filed) and ``num.txt`` (one row per fact — adsh, tag,
version, coreg, ddate, qtrs, uom, value). One download covers the whole market.

This module parses those TSVs into the SAME long-format record schema the live
path uses (``base.RECORD_COLS``), so everything downstream — ``pit.first_announced``
/ ``select_duration`` / ``as_of_panel``, ``FundamentalStore``, ``quality.audit_
fundamentals`` — works unchanged on bulk data. PIT invariants carry over:

* ``filed_date`` (from ``sub.filed``) is the visibility anchor;
* restatements arrive as NEW rows (a later filing re-reporting the same period)
  and are never collapsed here — vintage selection stays in ``pit``;
* ``fy``/``fp`` are the FILER's fiscal labels, not calendar periods — we key on
  ``ddate`` (period end) + ``qtrs`` (duration) instead and never trust fy/fp.

Tag drift is normalized into canonical concepts (``CONCEPT_TAGS``): the same
economic quantity moves across us-gaap tags over the years (Revenues →
RevenueFromContractWithCustomerExcludingAssessedTax after ASC 606, etc.); a
preference-ordered mapping picks one fact per (cik, concept, period, filing).
Five are USD money concepts (EPS/NetIncome/Revenues/StockholdersEquity/Assets);
four more are share-count concepts (``_SHARE_CONCEPTS``, uom ``"shares"`` not
``"USD"``) feeding :mod:`quant.alpha.net_share_issuance` — each kept as its own
single-tag concept rather than merged into one bucket, since that factor reads
them by literal tag name (mirroring the live per-CIK path's uncanonicalized
concept column) and does its own most-specific-first coalescing.

The raw zips live under ``<root>/raw/edgar/fsds/`` (vendor-verbatim, gitignored
— the raw-zone convention of ``data/raw.py``); ``scripts/edgar_bulk_archive.py``
is the downloader. Incremental freshness between quarterly drops rides the
submissions API (``data.sec.gov/submissions/CIK{cik}.json``): see
:func:`parse_submissions` / :func:`has_new_filings`.
"""

from __future__ import annotations

import json
import zipfile
from collections.abc import Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from quant.data.fundamentals.base import RECORD_COLS, empty_records

# canonical concept -> us-gaap tags that have carried it, in preference order
# (first match wins when one filing reports the same quantity under several tags).
CONCEPT_TAGS: dict[str, tuple[str, ...]] = {
    "EPS": (
        "EarningsPerShareDiluted",
        "EarningsPerShareBasicAndDiluted",
        "EarningsPerShareBasic",
    ),
    "NetIncome": (
        "NetIncomeLoss",
        "ProfitLoss",
        "NetIncomeLossAvailableToCommonStockholdersBasic",
    ),
    "Revenues": (
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet",
        "SalesRevenueGoodsNet",
        "SalesRevenueServicesNet",
    ),
    "StockholdersEquity": (
        "StockholdersEquity",
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
    ),
    "Assets": ("Assets",),
    # --- balance sheet levels (qs-co3z: the 9 concepts above were built for the ROE/PEAD
    # and net-share-issuance studies; a fundamental factor block needs the whole statement).
    # Alias order matters and is not cosmetic: US filers report the same quantity under
    # different tags and the spelling drifts across eras (ASC 606 moved most revenue to
    # RevenueFromContractWithCustomer*, and CostOfRevenue/CostOfGoodsAndServicesSold split
    # by filer). First match wins per filing, so the most specific/modern spelling leads.
    "Liabilities": ("Liabilities",),
    "AssetsCurrent": ("AssetsCurrent",),
    "LiabilitiesCurrent": ("LiabilitiesCurrent",),
    "AssetsNoncurrent": ("AssetsNoncurrent",),
    "LiabilitiesNoncurrent": ("LiabilitiesNoncurrent",),
    "Cash": (
        "CashAndCashEquivalentsAtCarryingValue",
        "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents",
        "CashAndDueFromBanks",
    ),
    "Inventory": ("InventoryNet",),
    "Receivables": (
        "AccountsReceivableNetCurrent",
        "ReceivablesNetCurrent",
        "AccountsAndOtherReceivablesNetCurrent",
    ),
    "Payables": (
        "AccountsPayableCurrent",
        "AccountsPayableAndAccruedLiabilitiesCurrent",
    ),
    "PPE": ("PropertyPlantAndEquipmentNet",),
    "Goodwill": ("Goodwill",),
    "IntangiblesExGoodwill": (
        "IntangibleAssetsNetExcludingGoodwill",
        "FiniteLivedIntangibleAssetsNet",
    ),
    "RetainedEarnings": ("RetainedEarningsAccumulatedDeficit",),
    "LongTermDebt": (
        "LongTermDebtNoncurrent",
        "LongTermDebt",
        "LongTermDebtAndCapitalLeaseObligations",
    ),
    "ShortTermDebt": (
        "ShortTermBorrowings",
        "OtherShortTermBorrowings",
        "DebtCurrent",
    ),
    # --- income statement flows
    "CostOfRevenue": (
        "CostOfRevenue",
        "CostOfGoodsAndServicesSold",
        "CostOfGoodsSold",
        "CostOfServices",
    ),
    "GrossProfit": ("GrossProfit",),
    "OperatingIncome": ("OperatingIncomeLoss",),
    "PretaxIncome": (
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments",
    ),
    "IncomeTax": ("IncomeTaxExpenseBenefit",),
    "ResearchAndDevelopment": ("ResearchAndDevelopmentExpense",),
    "SellingGeneralAdmin": (
        "SellingGeneralAndAdministrativeExpense",
        "GeneralAndAdministrativeExpense",
    ),
    "InterestExpense": ("InterestExpense", "InterestExpenseDebt"),
    "DepreciationAmortization": (
        "DepreciationDepletionAndAmortization",
        "DepreciationAmortizationAndAccretionNet",
        "DepreciationAndAmortization",
    ),
    # --- cash flow
    "OperatingCashFlow": (
        "NetCashProvidedByUsedInOperatingActivities",
        "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations",
    ),
    "InvestingCashFlow": (
        "NetCashProvidedByUsedInInvestingActivities",
        "NetCashProvidedByUsedInInvestingActivitiesContinuingOperations",
    ),
    "FinancingCashFlow": (
        "NetCashProvidedByUsedInFinancingActivities",
        "NetCashProvidedByUsedInFinancingActivitiesContinuingOperations",
    ),
    "CapEx": (
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "PaymentsToAcquireProductiveAssets",
    ),
    "Dividends": (
        "PaymentsOfDividends",
        "PaymentsOfDividendsCommonStock",
    ),
    "ShareBasedComp": ("ShareBasedCompensation",),
    "StockIssued": ("StockIssuedDuringPeriodValueNewIssues",),
    # Share-count facts (uom == "shares", not "USD" — see _SHARE_CONCEPTS below). Each
    # tag is its OWN canonical concept (single-element tuple), not merged into one
    # "Shares" bucket: quant.alpha.net_share_issuance.SHARE_CONCEPTS reads these as
    # literal concept names (mirroring the live per-CIK companyfacts path, whose
    # concept column is the raw us-gaap tag, uncanonicalized) and coalesces across
    # them itself via combine_first fallback, most-specific tag first.
    "CommonStockSharesOutstanding": ("CommonStockSharesOutstanding",),
    "WeightedAverageNumberOfDilutedSharesOutstanding": (
        "WeightedAverageNumberOfDilutedSharesOutstanding",
    ),
    "WeightedAverageNumberOfSharesOutstandingBasic": (
        "WeightedAverageNumberOfSharesOutstandingBasic",
    ),
    "CommonStockSharesIssued": ("CommonStockSharesIssued",),
}

# concepts whose fact unit is a share count ("shares"), not a currency amount ("USD..."). Every
# other concept keeps the USD-prefix filter (also covers "USD-per-shares" for EPS).
_SHARE_CONCEPTS: frozenset[str] = frozenset(
    {
        "CommonStockSharesOutstanding",
        "WeightedAverageNumberOfDilutedSharesOutstanding",
        "WeightedAverageNumberOfSharesOutstandingBasic",
        "CommonStockSharesIssued",
    }
)

# tag -> (canonical concept, preference rank within that concept)
_TAG_LOOKUP: dict[str, tuple[str, int]] = {
    tag: (concept, rank) for concept, tags in CONCEPT_TAGS.items() for rank, tag in enumerate(tags)
}


def parse_quarter(
    sub: pd.DataFrame,
    num: pd.DataFrame,
    *,
    cik_to_ticker: Mapping[str, str] | None = None,
) -> pd.DataFrame:
    """One quarter's (sub.txt, num.txt) -> long-format records (``RECORD_COLS``).

    Filters: mapped tags only, standard us-gaap version (custom extension tags
    carry version == adsh), parent-company facts only (``coreg`` empty),
    finite values, and a unit check that is USD for money concepts but
    "shares" for the share-count concepts (``_SHARE_CONCEPTS`` — otherwise a
    stray non-share unit under the same tag would print as a bogus share
    count). Duration facts (``qtrs`` > 0) get a derived
    ``period_start = ddate - 3*qtrs months`` so ``pit.select_duration`` windows
    (quarterly ≈ 90d, annual ≈ 365d) apply unchanged; instant facts keep NaT
    (share counts are instants, like the balance sheet).
    ``ticker`` comes from ``cik_to_ticker`` (10-digit zero-padded cik keys) and
    falls back to the cik string itself so unmapped filers stay unique in the
    store's natural key.
    """
    df = num.copy()
    df = df[df["tag"].isin(_TAG_LOOKUP)]
    df = df[df["version"].astype(str).str.startswith("us-gaap")]
    coreg = df["coreg"] if "coreg" in df else pd.Series("", index=df.index)
    df = df[coreg.isna() | (coreg.astype(str).str.len() == 0)]
    # consolidated totals only: ~66% of a modern num.txt is DISAGGREGATED (product/geography
    # axes) under the very same tag, so keeping dimensioned rows lets a segment line masquerade
    # as the total — cross-validation against FMP caught NVDA 2025-10 at 4.3B vs the real 57.0B.
    # Pre-2025 zips have no `segments` column at all, hence the tolerant default.
    segments = df["segments"] if "segments" in df else pd.Series("", index=df.index)
    df = df[segments.isna() | (segments.astype(str).str.len() == 0)]

    concept_of_tag = df["tag"].map(lambda tag: _TAG_LOOKUP[tag][0])
    is_share = concept_of_tag.isin(_SHARE_CONCEPTS)
    uom = df["uom"].astype(str)
    # share concepts: uom must literally be "shares" (case-insensitive) — a share-outstanding
    # fact tagged in a foreign or garbled unit is not a usable share count. Every other concept
    # keeps the historical USD-prefix check (also matches EPS's "USD-per-shares").
    df = df[(is_share & uom.str.lower().eq("shares")) | (~is_share & uom.str.startswith("USD"))]
    df = df[pd.to_numeric(df["value"], errors="coerce").notna()]
    if df.empty:
        return empty_records()

    concept_rank = df["tag"].map(_TAG_LOOKUP)
    df = df.assign(
        concept=concept_rank.str[0],
        _rank=concept_rank.str[1],
        # coerce: the real archive carries ddate typos like 29230630 (year 2923,
        # beyond the ns timestamp range) — garbage rows become NaT and are dropped
        period_end=pd.to_datetime(df["ddate"], format="%Y%m%d", utc=True, errors="coerce"),
    )
    df = df[df["period_end"].notna()]
    if df.empty:
        return empty_records()
    qtrs = pd.to_numeric(df["qtrs"], errors="coerce").fillna(0).astype(int)
    df["period_start"] = pd.Series(pd.NaT, index=df.index, dtype="datetime64[ns, UTC]")
    for n in sorted(set(qtrs[qtrs > 0])):
        mask = qtrs == n
        df.loc[mask, "period_start"] = df.loc[mask, "period_end"] - pd.DateOffset(months=3 * n)

    filings = sub[["adsh", "cik", "form", "filed"]].copy()
    filings["cik"] = filings["cik"].astype(int).map("{:010d}".format)
    filings["filed_date"] = pd.to_datetime(
        filings["filed"], format="%Y%m%d", utc=True, errors="coerce"
    )
    filings = filings[filings["filed_date"].notna()]
    merged = df.merge(filings[["adsh", "cik", "form", "filed_date"]], on="adsh", how="inner")

    # vendor fault guard: a report can never be filed before its period ends —
    # forward-dated ddate typos (24/93k rows in real 2024q2) would poison
    # seasonal joins with phantom future periods, so drop them here.
    merged = merged[merged["filed_date"] >= merged["period_end"]]

    # one fact per (filing, concept, period): the highest-preference tag wins
    merged = merged.sort_values("_rank").drop_duplicates(
        subset=["adsh", "cik", "concept", "period_start", "period_end"], keep="first"
    )

    mapping = dict(cik_to_ticker or {})
    out = pd.DataFrame(
        {
            "ticker": merged["cik"].map(lambda c: mapping.get(c, c)),
            "cik": merged["cik"],
            "concept": merged["concept"],
            "period_start": pd.to_datetime(merged["period_start"], utc=True),
            "period_end": merged["period_end"],
            "filed_date": merged["filed_date"],
            "value": merged["value"].astype(float),
            "form": merged["form"].astype(str),
            "unit": merged["uom"].astype(str),
        }
    )
    return (
        out[RECORD_COLS]
        .sort_values(["cik", "concept", "period_end", "filed_date"])
        .reset_index(drop=True)
    )


def quarter_ids(start: str, end: str) -> list[str]:
    """Inclusive ``<yyyy>q<q>`` ids from start to end (the SEC file-name scheme)."""
    y0, q0 = int(start[:4]), int(start[5])
    y1, q1 = int(end[:4]), int(end[5])
    ids: list[str] = []
    y, q = y0, q0
    while (y, q) <= (y1, q1):
        ids.append(f"{y}q{q}")
        y, q = (y + 1, 1) if q == 4 else (y, q + 1)
    return ids


# real sub.txt carries filer names with non-UTF-8 (cp1252) bytes; only the columns
# we join on are needed, so parse fault-tolerantly and lean.
_SUB_COLS = ["adsh", "cik", "form", "filed"]
# `segments` only exists in post-2024 zips, so usecols is a predicate (a plain list would
# ValueError on the older ones) — parse_quarter tolerates its absence.
_NUM_COLS = ["adsh", "tag", "version", "coreg", "segments", "ddate", "qtrs", "uom", "value"]


def archive_quarters(root: Path | str | None = None) -> list[Path]:
    """Every ``<yyyy>q<q>.zip`` in a downloaded FSDS archive, oldest first.

    The data layer owns raw-zone access (layer discipline): research reaches for this rather
    than globbing ``raw/edgar/fsds`` itself, which is what ``test_layer_discipline`` enforces.
    ``root`` defaults to the raw zone the data layer already resolves (env or repo default),
    so callers need not know where the archive lives — knowing that is itself a layering
    violation the gate checks for."""
    from quant.data.raw import raw_root

    base = raw_root(root)
    fsds = base if base.name == "fsds" else base / "raw" / "edgar" / "fsds"
    return sorted(fsds.glob("*.zip"))


def read_archive(
    root: Path | str | None = None, *, cik_to_ticker: Mapping[str, str] | None = None
) -> pd.DataFrame:
    """Parse an entire FSDS archive into one long record frame.

    A quarter that fails to parse is skipped rather than raised: a 65-quarter build must not
    die on one corrupt download, and a silently short frame is easier to spot downstream (via
    coverage) than a crash is to recover from mid-run."""
    frames: list[pd.DataFrame] = []
    for path in archive_quarters(root):
        try:
            frames.append(read_quarter_zip(path, cik_to_ticker=cik_to_ticker))
        except Exception:  # noqa: BLE001 — one bad quarter cannot kill the archive
            continue
    return pd.concat(frames, ignore_index=True) if frames else empty_records()


def company_ticker_map(root: Path | str | None = None) -> dict[str, str]:
    """SEC's ``company_tickers.json`` as ``{10-digit cik: ticker}`` (empty when absent)."""
    from quant.data.raw import raw_root

    base = raw_root(root)
    path = base / "raw" / "edgar" / "company_tickers.json"
    if not path.exists():
        path = base / "company_tickers.json"
    if not path.exists():
        return {}
    raw = json.loads(path.read_text())
    rows = raw.values() if isinstance(raw, dict) else raw
    return {str(r["cik_str"]).zfill(10): str(r["ticker"]) for r in rows if r.get("ticker")}


def read_quarter_zip(
    path: Path | str, *, cik_to_ticker: Mapping[str, str] | None = None
) -> pd.DataFrame:
    """Parse one downloaded ``<yyyy>q<q>.zip`` (sub.txt + num.txt) into records."""
    with zipfile.ZipFile(path) as zf:
        with zf.open("sub.txt") as f:
            sub = pd.read_csv(
                f, sep="\t", usecols=_SUB_COLS, dtype={"filed": int}, encoding="cp1252"
            )
        with zf.open("num.txt") as f:
            num = pd.read_csv(
                f,
                sep="\t",
                usecols=lambda c: c in set(_NUM_COLS),
                dtype={"tag": str, "version": str, "coreg": str, "segments": str, "uom": str},
                encoding="cp1252",
                low_memory=False,
            )
    return parse_quarter(sub, num, cik_to_ticker=cik_to_ticker)


def fsds_dir(root: Path | str) -> Path:
    """The raw-zone home of the quarterly zips: ``<root>/raw/edgar/fsds``."""
    return Path(root).expanduser() / "raw" / "edgar" / "fsds"


def load_bulk_records(
    quarters: Sequence[str],
    *,
    root: Path | str,
    cik_to_ticker: Mapping[str, str] | None = None,
) -> pd.DataFrame:
    """Concatenate parsed records across quarters from the raw zone. A missing
    quarter fails loud (run ``scripts/edgar_bulk_archive.py`` first) — silent
    gaps would bias SUE histories."""
    frames: list[pd.DataFrame] = []
    for q in quarters:
        path = fsds_dir(root) / f"{q}.zip"
        if not path.exists():
            raise FileNotFoundError(f"{path} missing — archive quarter {q} first")
        frames.append(read_quarter_zip(path, cik_to_ticker=cik_to_ticker))
    if not frames:
        return empty_records()
    return pd.concat(frames, ignore_index=True)


def load_cik_tickers(path: Path | str) -> dict[str, str]:
    """SEC ``company_tickers.json`` -> {10-digit cik: TICKER} (uppercased)."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    return {f"{int(row['cik_str']):010d}": str(row["ticker"]).upper() for row in payload.values()}


_PERIODIC_FORMS = ("10-K", "10-Q", "10-K/A", "10-Q/A", "20-F", "40-F")


def parse_submissions(payload: dict[str, Any]) -> pd.DataFrame:
    """``data.sec.gov/submissions/CIK{cik}.json`` -> recent filings frame.

    ``accepted`` keeps EDGAR's acceptanceDateTime to the second — the true
    dissemination instant (a filing accepted after-hours trades the next day)."""
    recent = (payload.get("filings") or {}).get("recent") or {}
    df = pd.DataFrame(
        {
            "accession": recent.get("accessionNumber", []),
            "form": recent.get("form", []),
            "filed_date": pd.to_datetime(recent.get("filingDate", []), utc=True),
            "accepted": pd.to_datetime(recent.get("acceptanceDateTime", []), utc=True),
        }
    )
    return df


def has_new_filings(
    payload: dict[str, Any],
    *,
    since: datetime,
    forms: Sequence[str] = _PERIODIC_FORMS,
) -> bool:
    """Cheap incremental probe between quarterly bulk drops: does this filer have
    a periodic report filed on/after ``since``? If yes, the gap is fetched via the
    live per-CIK companyfacts path (``EdgarFundamentalSource``); the next bulk
    quarter then supersedes it idempotently through the store's natural-key dedup."""
    df = parse_submissions(payload)
    if df.empty:
        return False
    mask = df["form"].isin(list(forms)) & (df["filed_date"] >= pd.Timestamp(since))
    return bool(mask.any())
