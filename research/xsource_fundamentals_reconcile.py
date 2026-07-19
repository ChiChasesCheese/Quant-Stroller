"""Fundamentals cross-source reconciliation — EDGAR vs FMP (qs-m74.5).

Runs on fornax. Domain = fundamentals; canonical = **EDGAR** (the archived quarterly Financial
Statement Data Sets, i.e. the filings themselves); corroborator = the independent **FMP**.

Fundamentals are reconciled on two axes (see :func:`quant.data.reconcile.reconcile_fundamentals`):
the **value** and the **disclosure timestamp**. The second one is the whole point — a vendor
reporting the right revenue against the wrong filing date hands a backtest free look-ahead, and
no price-domain check can catch that.

Two vendor-shape normalizations live here (not in the engine):

* **period end** — EDGAR ``ddate`` is snapped to month end while FMP carries the true fiscal end
  (AAPL Q2-2026: ``2026-03-31`` vs ``2026-03-28``), so both sides are keyed by month end;
* **first announcement** — EDGAR keeps every restatement of a period; only the *earliest* filing
  is point-in-time, so duplicates collapse to the first ``filed_date``.

Run on fornax:  PYTHONPATH=src ~/miniconda3/envs/zc/bin/python \
    research/xsource_fundamentals_reconcile.py --out ~/workspace/zc/xval_fundamentals.json
"""

from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.data.fundamentals.bulk import load_bulk_records, load_cik_tickers, quarter_ids
from quant.data.reconcile import reconcile_fundamentals

LAKE = Path("~/workspace/zc/data_lake").expanduser()
UNIVERSE = ["AAPL", "MSFT", "NVDA", "JPM", "XOM", "JNJ", "WMT", "KO"]
QUARTERS = ("2023q1", "2026q1")
# canonical EDGAR concept -> FMP /stable/income-statement field (quarterly flow concepts only:
# balance-sheet instants would need a second endpoint and match on a different period semantics).
CONCEPTS = {"Revenues": "revenue", "NetIncome": "netIncome"}
PERIODIC = ("10-Q", "10-K")
# our FMP tier caps `limit` at 5 (HTTP 402 above it), so corroboration covers the most recent
# five quarters — enough to catch a live vendor mismatch, not a decade-long audit.
FMP_LIMIT = 5


def _fmp_key() -> str:
    cfg = json.loads((Path.home() / ".openbb_platform/user_settings.json").read_text())
    return str(cfg.get("credentials", {}).get("fmp_api_key", ""))


def _month_end(s: pd.Series) -> pd.Series:
    """Both vendors keyed on the fiscal month end — EDGAR snaps ddate, FMP does not."""
    # MonthEnd(0) rolls a mid-month date forward to that month's end and leaves an already-
    # month-end date alone, all without dropping the tz (to_period would).
    return pd.to_datetime(s, utc=True).dt.normalize() + pd.offsets.MonthEnd(0)


def _edgar_facts(tickers: list[str]) -> pd.DataFrame:
    quarters = quarter_ids(*QUARTERS)
    cik_map = load_cik_tickers(LAKE / "raw" / "edgar" / "company_tickers.json")
    rec = load_bulk_records(quarters, root=LAKE, cik_to_ticker=cik_map)
    if rec.empty:
        return rec
    rec = rec[
        rec["ticker"].isin(tickers) & rec["concept"].isin(CONCEPTS) & rec["form"].isin(PERIODIC)
    ]
    # quarterly flows only (qtrs==1 → ~90d duration); annual/半年 rows would compare apples to pears
    dur = (rec["period_end"] - rec["period_start"]).dt.days
    rec = rec[dur.between(80, 100)]
    rec = rec.assign(period_end=_month_end(rec["period_end"]))
    # PIT: the FIRST filing of a period is what was knowable; later restatements are not
    rec = rec.sort_values("filed_date").drop_duplicates(["ticker", "concept", "period_end"])
    return rec[["ticker", "concept", "period_end", "filed_date", "value"]]


def _fmp_facts(ticker: str, key: str) -> pd.DataFrame:
    url = (
        "https://financialmodelingprep.com/stable/income-statement"
        f"?symbol={ticker}&period=quarter&limit={FMP_LIMIT}&apikey={key}"
    )
    try:
        rows = json.loads(urllib.request.urlopen(url, timeout=45).read())
    except urllib.error.HTTPError as exc:  # 402 = symbol outside our tier
        print(f"  {ticker}: FMP HTTP {exc.code} — skipped")
        return pd.DataFrame()
    if not isinstance(rows, list) or not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    out = []
    for concept, field in CONCEPTS.items():
        if field not in df:
            continue
        part = df[["date", "filingDate", field]].rename(columns={field: "value"})
        out.append(part.assign(ticker=ticker, concept=concept))
    if not out:
        return pd.DataFrame()
    facts = pd.concat(out, ignore_index=True)
    facts["period_end"] = _month_end(facts["date"])
    facts["filed_date"] = pd.to_datetime(facts["filingDate"], utc=True)
    facts["value"] = pd.to_numeric(facts["value"], errors="coerce")
    facts = facts[facts["value"].notna() & facts["filed_date"].notna()]
    return facts[["ticker", "concept", "period_end", "filed_date", "value"]]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--tickers", nargs="*", default=UNIVERSE)
    args = ap.parse_args()

    key = _fmp_key()
    edgar = _edgar_facts(list(args.tickers))
    print(
        f"edgar facts: {len(edgar)} rows over {edgar['ticker'].nunique() if len(edgar) else 0} tickers"
    )
    fmp = pd.concat(
        [f for t in args.tickers if not (f := _fmp_facts(t, key)).empty] or [pd.DataFrame()],
        ignore_index=True,
    )
    if edgar.empty or fmp.empty:
        print("fundamentals: no overlap — nothing to reconcile")
        return

    pairs = reconcile_fundamentals(edgar, fmp, name="fmp")
    flagged = sorted(p["symbol"] for p in pairs if p["verdict"] == "fail")
    report = {
        "domain": "fundamentals",
        "canonical": "edgar",
        "corroborators": ["fmp"],
        "n_pairs": len(pairs),
        "n_flagged": len(flagged),
        "flagged_symbols": flagged,
        "canonical_suspects": [],
        "pairs": pairs,
        "note": "value AND PIT filing-date agreement; a PIT-only mismatch is look-ahead risk",
        "as_of": datetime.now(tz=UTC).isoformat(timespec="seconds"),
    }
    for p in pairs:
        print(
            f"  {p['symbol']:5} {p['verdict']:5} n={p['n_overlap']:3} "
            f"val_div={p['n_divergent']} pit_div={p['n_pit_divergent']} "
            f"max_lag={p['max_filed_lag_days']}d"
        )
    print(f"fundamentals: {len(flagged)}/{len(pairs)} flagged: {flagged}")
    if args.out:
        args.out.write_text(json.dumps([report], ensure_ascii=False, indent=1))
        print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
