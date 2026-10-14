"""podAH — CN mutual-fund holdings data check (qs-2ytu.20). ZERO-TRIAL data probe.

Seed: CN fund quarter-end window-dressing reversal (SCOUT #13, sell-timing only). Before any
alpha pod can be admitted, four data questions must be answered on fornax:

1. Does the jqdata cn_stock zone hold mutual-fund **stock-level holdings** (quarterly top-10,
   semi-annual / annual full), plus fund NAV / AUM and a fund-type field?
2. Per report: is there a PIT ``pub_date`` distinct from the period end, and what is the lag?
3. First year, per-quarter coverage (#funds, #rows, #distinct stocks), gaps, end date.
4. Reachable history T and the number of quarter-end events usable after the PIT lag.

No returns, no signal, no ``run_experiment``, no ledger rows, **0 trials**.

Everything is read through :func:`quant.data.cn_ashare.cn_root` (the jqdata A-share zone) and
:func:`quant.data.cn_ashare.cn_archive_root` (its parent, for the sibling-zone inventory) — never
a hand-built dataset path. Three tables turn out to matter:

* ``fund_portfolio.parquet`` — jqdata ``finance.FUND_PORTFOLIO``: the fund-side **asset
  allocation** (stock / bond / cash value and % of total assets, ``total_asset`` = AUM) per fund
  per quarter, with ``pub_date``. It is NOT ``FUND_PORTFOLIO_STOCK`` (per-stock holdings).
* ``finance_extra/shareholder_top10.parquet`` — the **stock-side** 十大股东 table (jqdata
  ``finance.STK_SHAREHOLDER_TOP10``), whose ``shareholder_class == '证券投资基金'`` rows are
  funds that sit among a listed company's ten largest holders, with the company report's
  ``pub_date``. This is the only per-stock fund-holding information on disk — a censored proxy
  (a fund only appears where it is a top-10 holder of that company).
* ``fund_nav/nav_<year>.parquet`` — unit / accumulated NAV, exchange-listed funds and ETFs only.

Run on fornax (data host; zc env python, no uv)::

    PYTHONPATH=src ~/miniconda3/envs/zc/bin/python research/pods/podAH_cn_fund_holdings/check.py

Offline smoke test (no data host; runs every statistic on a small synthetic frame of the same
schema and writes ``results_synthetic.json``)::

    uv run python research/pods/podAH_cn_fund_holdings/check.py --synthetic
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.data.cn_ashare import cn_archive_root, cn_root
from quant.experiment.stats import breakeven_sharpe

HERE = Path(__file__).resolve().parent
TICKET = "qs-2ytu.20"
PPY = 252
K_TRIALS = 1  # a new family: the alpha pod would charge one pre-registered arm
PRICE_END = pd.Timestamp("2026-07-31")  # cn_stock daily freeze (POD_BRIEF data traps)

# jqdata FUND_PORTFOLIO_STOCK schema (what the ticket asks for): a fund code, a STOCK symbol,
# the rank / shares / market value and the % of NAV. Any parquet carrying a stock-symbol column
# next to a holding-size column would be a fund-side holdings table.
HOLDINGS_SCHEMA_HINTS = ({"symbol", "proportion"}, {"symbol", "shares", "rank"})
HOLDINGS_NAME_TOKENS = ("portfolio_stock", "fund_hold", "holding", "fund_stock", "持仓")

PUBLIC_FUND = "证券投资基金"
PRIVATE_TOKENS = ("私募",)
PASSIVE_RE = re.compile(r"指数|交易型开放式|ETF|联接")
EQUITY_NAME_RE = re.compile(r"股票型|混合型|偏股")
EQUITY_RATE_MIN = 60.0  # % of total assets in stocks — "equity fund" screen (CSRC 股票型 floor 80)
LOF_TAGS = ("(LOF)", "\uff08LOF\uff09")  # ascii and full-width brackets
SHARE_CLASS_RE = re.compile(r"[A-Z]?类?$")

MIN_STOCKS_PER_EVENT = 300  # a quarter-end event needs a cross-section to sort
MAX_STALENESS_DAYS = 200  # holdings older than ~2 quarters at the event are not "current"


# ----------------------------------------------------------------------------------------------
# helpers


def _pct(s: pd.Series, qs: tuple[float, ...] = (0.05, 0.5, 0.95, 0.99)) -> dict[str, float]:
    s = s.dropna()
    if s.empty:
        return {"n": 0}
    out: dict[str, float] = {"n": len(s), "min": float(s.min()), "max": float(s.max())}
    for q in qs:
        out[f"p{round(q * 100)}"] = float(s.quantile(q))
    return out


def _fund_key(name: object) -> str:
    """Normalise a fund name for cross-table matching: drop the custodian prefix
    (``中国银行股份有限公司-…``), the share-class suffix (``A类`` / ``C``) and an ``(LOF)`` tag."""
    s = str(name).strip()
    s = s.rsplit("-", 1)[-1]
    for tag in LOF_TAGS:
        s = s.replace(tag, "")
    return SHARE_CLASS_RE.sub("", s).strip()


def _quarter(ts: pd.Series) -> pd.Series:
    return ts.dt.to_period("Q").astype(str)


# ----------------------------------------------------------------------------------------------
# 1. inventory — is a fund-side stock-holdings table anywhere on disk?


def inventory(zone: Path, archive: Path) -> dict[str, Any]:
    import pyarrow.parquet as pq

    zone_entries = sorted(p.name for p in zone.iterdir()) if zone.is_dir() else []
    archive_entries = sorted(p.name for p in archive.iterdir()) if archive.is_dir() else []
    name_hits: list[str] = []
    schema_hits: list[str] = []
    probed: dict[str, list[str]] = {}
    # top-level parquet files + the first parquet of every subdirectory (two levels): schemas
    # are read from the footer only, so this is cheap even for the per-stock price trees.
    candidates: list[Path] = [p for p in zone.glob("*.parquet")]
    for sub in sorted(p for p in zone.iterdir() if p.is_dir()) if zone.is_dir() else []:
        first = sorted(sub.glob("*.parquet"))[:1]
        candidates += first
        for sub2 in sorted(p for p in sub.iterdir() if p.is_dir()):
            candidates += sorted(sub2.glob("*.parquet"))[:1]
        candidates += [
            p for p in sub.glob("*.parquet") if any(t in p.name for t in HOLDINGS_NAME_TOKENS)
        ]
    for p in sorted(set(candidates)):
        rel = str(p.relative_to(zone))
        if any(t in p.name.lower() for t in HOLDINGS_NAME_TOKENS):
            name_hits.append(rel)
        try:
            cols = set(pq.read_schema(p).names)
        except Exception:  # a corrupt footer is itself a finding, not a crash
            cols = set()
        probed[rel] = sorted(cols)[:12]
        if any(h <= cols for h in HOLDINGS_SCHEMA_HINTS):
            schema_hits.append(rel)
    for sib in archive_entries:
        if any(t in sib.lower() for t in HOLDINGS_NAME_TOKENS):
            name_hits.append(f"<archive>/{sib}")
    return {
        "zone_entries": zone_entries,
        "archive_entries": archive_entries,
        "n_parquet_schemas_probed": len(probed),
        "holdings_name_hits": name_hits,
        "holdings_schema_hits": schema_hits,
        "fund_side_stock_holdings_present": bool(schema_hits),
    }


# ----------------------------------------------------------------------------------------------
# 2. fund_portfolio — fund-side asset allocation (AUM, equity share), PIT pub_date


def fund_portfolio_stats(fp: pd.DataFrame) -> dict[str, Any]:
    fp = fp.copy()
    for c in ("period_start", "period_end", "pub_date"):
        fp[c] = pd.to_datetime(fp[c], errors="coerce")
    fp["lag"] = (fp["pub_date"] - fp["period_end"]).dt.days
    fp["report_type"] = fp["report_type"].fillna("<none: irregular period>")
    by_type = {
        str(k): {"rows": len(g), "lag_days": _pct(g["lag"])} for k, g in fp.groupby("report_type")
    }
    qe = fp[fp["period_end"].dt.is_quarter_end].copy()
    qe["q"] = _quarter(qe["period_end"])
    eq = qe[qe["stock_rate"].fillna(0) >= EQUITY_RATE_MIN]
    eq_active = eq[~eq["name"].fillna("").str.contains(PASSIVE_RE)]
    per_q = pd.DataFrame(
        {
            "funds": qe.groupby("q")["code"].nunique(),
            "equity_funds": eq.groupby("q")["code"].nunique(),
            "active_equity_funds": eq_active.groupby("q")["code"].nunique(),
            "active_equity_stock_value_cny_bn": eq_active.groupby("q")["stock_value"].sum() / 1e9,
        }
    ).fillna(0)
    quarters = pd.period_range(qe["period_end"].min(), qe["period_end"].max(), freq="Q")
    gaps = [str(q) for q in quarters if str(q) not in per_q.index]
    return {
        "what_it_is": "jqdata finance.FUND_PORTFOLIO: per-fund asset allocation (no stock ids)",
        "columns": list(fp.columns.drop("lag")),
        "has_stock_identifier_column": bool({"symbol", "stock_code"} & set(fp.columns)),
        "rows": len(fp),
        "distinct_funds": int(fp["code"].nunique()),
        "first_period_end": str(fp["period_end"].min().date()),
        "last_period_end": str(fp["period_end"].max().date()),
        "last_pub_date": str(fp["pub_date"].max().date()),
        "pub_date_null_share": round(float(fp["pub_date"].isna().mean()), 5),
        "pub_before_period_end_rows": int((fp["lag"] < 0).sum()),
        "duplicate_code_period_type_rows": int(
            fp.duplicated(["code", "period_end", "report_type"]).sum()
        ),
        "by_report_type": by_type,
        "quarter_gaps": gaps,
        "per_quarter": {
            q: {k: round(float(v), 1) for k, v in row.items()} for q, row in per_q.iterrows()
        },
    }


# ----------------------------------------------------------------------------------------------
# 3. fund_nav / fund meta — NAV coverage and whether a fund-type field exists


def fund_nav_stats(nav_by_year: dict[int, pd.DataFrame], fp_codes: set[str]) -> dict[str, Any]:
    per_year = {}
    for y, n in sorted(nav_by_year.items()):
        codes6 = set(n["code"].astype(str).str[:6])
        per_year[str(y)] = {
            "rows": len(n),
            "codes": len(codes6),
            "codes_also_in_fund_portfolio": len(codes6 & fp_codes),
        }
    return {
        "scope": "exchange-listed funds + ETFs only (downloader iterates the listed-fund metas)",
        "per_year": per_year,
        "fund_portfolio_funds_total": len(fp_codes),
    }


def fund_meta_stats(meta: pd.DataFrame) -> dict[str, Any]:
    return {
        "rows": len(meta),
        "columns": list(meta.columns),
        "type_counts": {str(k): int(v) for k, v in meta["type"].value_counts().items()},
        "has_csrc_category_field": False,
        "note": "`type` is the exchange listing vehicle (etf/lof/fja/fjb/reits/mmf), not the "
        "CSRC investment category; no FUND_MAIN_INFO table is on disk",
    }


# ----------------------------------------------------------------------------------------------
# 4. stock-side proxy — funds among each listed company's top-10 shareholders


def top10_fund_rows(top10: pd.DataFrame, fp: pd.DataFrame) -> pd.DataFrame:
    """Periodic-report, quarter-end, first-published rows whose holder is a public securities
    investment fund, tagged passive / active-equity via the fund-side table."""
    t = top10[top10["shareholder_class"] == PUBLIC_FUND].copy()
    t = t[t["change_reason"] == "定期报告"]
    for c in ("end_date", "pub_date"):
        t[c] = pd.to_datetime(t[c], errors="coerce")
    t = t[t["end_date"].dt.is_quarter_end & t["pub_date"].notna()]
    name = t["shareholder_name"].fillna("")
    t = t[name.str.contains(PUBLIC_FUND) & ~name.str.contains("|".join(PRIVATE_TOKENS))]
    # PIT: a (company, period) pair can be republished (corrections) — keep the FIRST pub_date
    first_pub = t.groupby(["code", "end_date"])["pub_date"].transform("min")
    t = t[t["pub_date"] == first_pub].copy()
    t["fund_key"] = t["shareholder_name"].map(_fund_key)
    t["passive"] = t["shareholder_name"].str.contains(PASSIVE_RE)

    f = fp.copy()
    f["period_end"] = pd.to_datetime(f["period_end"], errors="coerce")
    f["fund_key"] = f["name"].map(_fund_key)
    alloc = (
        f.groupby(["fund_key", "period_end"])["stock_rate"].max().rename("fund_stock_rate")
    ).reset_index()
    t = t.merge(
        alloc, left_on=["fund_key", "end_date"], right_on=["fund_key", "period_end"], how="left"
    )
    t["matched_to_fund_portfolio"] = t["fund_stock_rate"].notna()
    by_rate = t["fund_stock_rate"].fillna(-1) >= EQUITY_RATE_MIN
    by_name = t["shareholder_name"].str.contains(EQUITY_NAME_RE) & t["fund_stock_rate"].isna()
    t["active_equity"] = ~t["passive"] & (by_rate | by_name)
    t["lag"] = (t["pub_date"] - t["end_date"]).dt.days
    return t.drop(columns=["period_end"])


def top10_proxy_stats(t: pd.DataFrame, listed: pd.DataFrame) -> dict[str, Any]:
    t = t.copy()
    t["q"] = _quarter(t["end_date"])
    t["qoy"] = t["end_date"].dt.quarter
    lag_by_q = {f"Q{q}": _pct(g["lag"]) for q, g in t.groupby("qoy")}
    act = t[t["active_equity"]]
    n_listed = {}
    for q in sorted(t["q"].unique()):
        e = pd.Period(q).end_time.normalize()
        n_listed[q] = int(((listed["start_date"] <= e) & (listed["end_date"] >= e)).sum())
    per_q = pd.DataFrame(
        {
            "rows_public_fund": t.groupby("q").size(),
            "stocks_public_fund": t.groupby("q")["code"].nunique(),
            "funds_public": t.groupby("q")["fund_key"].nunique(),
            "rows_active_equity": act.groupby("q").size(),
            "stocks_active_equity": act.groupby("q")["code"].nunique(),
            "funds_active_equity": act.groupby("q")["fund_key"].nunique(),
            "listed_stocks": pd.Series(n_listed),
        }
    ).fillna(0)
    per_q["active_equity_stock_coverage"] = (
        per_q["stocks_active_equity"] / per_q["listed_stocks"].replace(0, np.nan)
    ).round(3)
    return {
        "what_it_is": "stock-side 十大股东 (STK_SHAREHOLDER_TOP10) rows whose holder class is "
        "证券投资基金 — a fund is visible only where it is a top-10 holder of the company",
        "rows_public_fund": len(t),
        "name_match_to_fund_portfolio": round(float(t["matched_to_fund_portfolio"].mean()), 3),
        "passive_share": round(float(t["passive"].mean()), 3),
        "active_equity_share": round(float(t["active_equity"].mean()), 3),
        "pub_before_end_rows": int((t["lag"] < 0).sum()),
        "lag_lt15d_rows_since_2005": int(
            ((t["lag"] < 15) & (t["end_date"] >= pd.Timestamp("2005-01-01"))).sum()
        ),
        "active_equity_share_ratio_pct": _pct(act["share_ratio"], (0.25, 0.5, 0.75)),
        "first_end_date": str(t["end_date"].min().date()),
        "last_end_date": str(t["end_date"].max().date()),
        "lag_days_by_quarter_of_year": lag_by_q,
        "per_quarter": {
            q: {k: (round(float(v), 3)) for k, v in row.items()} for q, row in per_q.iterrows()
        },
    }


def report_calendar(top10: pd.DataFrame) -> pd.DataFrame:
    """Every (company, quarter-end period) with a periodic-report top-10 table, at its FIRST
    publication date — whatever the holder classes. Needed so a company whose latest report
    shows no fund is not credited with an older snapshot that did."""
    t = top10[top10["change_reason"] == "定期报告"][["code", "end_date", "pub_date"]].copy()
    for c in ("end_date", "pub_date"):
        t[c] = pd.to_datetime(t[c], errors="coerce")
    t = t[t["end_date"].dt.is_quarter_end & t["pub_date"].notna()]
    return t.groupby(["code", "end_date"], as_index=False)["pub_date"].min()


def quarter_end_events(
    t: pd.DataFrame, reports: pd.DataFrame, first: str, last: pd.Timestamp
) -> dict[str, Any]:
    """For each quarter-end event date E: per company, the latest periodic report with
    ``pub_date < E`` (strictly published before the event). A company counts when that latest
    report lists an active-equity fund among its top-10 holders and is <= MAX_STALENESS_DAYS old;
    the event is usable when >= MIN_STOCKS_PER_EVENT companies count."""
    fund_snap = set(map(tuple, t.loc[t["active_equity"], ["code", "end_date"]].to_numpy()))
    rows = []
    for e in pd.date_range(first, last, freq="QE"):
        seen = reports[(reports["pub_date"] < e) & (reports["end_date"] < e)]
        if seen.empty:
            rows.append({"event": str(e.date()), "stocks": 0, "usable": False})
            continue
        latest = seen.groupby("code")["end_date"].max()
        has_fund = pd.Series(
            [(c, d) in fund_snap for c, d in latest.items()], index=latest.index, dtype=bool
        )
        stale = (e - latest).dt.days
        fresh = stale[has_fund & (stale <= MAX_STALENESS_DAYS)]
        rows.append(
            {
                "event": str(e.date()),
                "stocks": len(fresh),
                "companies_with_a_report": len(latest),
                "median_staleness_days": float(fresh.median()) if len(fresh) else None,
                "one_quarter_old_share": round(float((fresh <= 95).mean()), 3)
                if len(fresh)
                else None,
                "usable": bool(len(fresh) >= MIN_STOCKS_PER_EVENT),
            }
        )
    ev = pd.DataFrame(rows)
    usable = ev[ev["usable"]]
    # T is measured from the first event of the LAST unbroken run of usable events
    run_start = None
    for i in range(len(ev) - 1, -1, -1):
        if not ev.loc[i, "usable"]:
            break
        run_start = ev.loc[i, "event"]
    t_years = round((PRICE_END - pd.Timestamp(run_start)).days / 365.25, 2) if run_start else 0.0
    n_run = int((ev["event"] >= run_start).sum()) if run_start else 0
    return {
        "rule": f"active-equity fund visible in >= {MIN_STOCKS_PER_EVENT} companies' latest "
        f"top-10 published before the event, snapshot <= {MAX_STALENESS_DAYS}d old",
        "events": rows,
        "n_usable_events_total": len(usable),
        "first_usable_event": usable["event"].iloc[0] if len(usable) else None,
        "unbroken_run_start": run_start,
        "n_events_unbroken_run": n_run,
        "T_years_unbroken_run_to_price_end": t_years,
    }


def admission(t_years: float) -> dict[str, Any]:
    t_scored = t_years / 2.0
    n_obs = int(t_scored * PPY)
    return {
        "k": K_TRIALS,
        "T_years": t_years,
        "T_scored_years": round(t_scored, 2),
        "n_obs_scored": n_obs,
        "breakeven_sharpe": round(breakeven_sharpe(K_TRIALS, n_obs), 3) if n_obs > 1 else None,
    }


# ----------------------------------------------------------------------------------------------
# synthetic smoke mode — the same pipeline on a tiny frame of the real schemas


def _synthetic() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict[int, pd.DataFrame]]:
    rng = np.random.default_rng(0)
    qe = pd.date_range("2012-03-31", "2026-03-31", freq="QE")
    funds = [f"{i:06d}" for i in range(1, 41)]
    fnames = {c: f"测试{i}股票型证券投资基金" for i, c in enumerate(funds)}
    fnames[funds[0]] = "测试沪深300交易型开放式指数证券投资基金"
    rate = {c: float(rng.uniform(50, 95)) for c in funds}  # equity share is a fund trait
    fp_rows = []
    for e in qe:
        for c in funds:
            lag = int(rng.integers(15, 26))
            fp_rows.append(
                {
                    "id": len(fp_rows),
                    "code": c,
                    "name": fnames[c] + ("A类" if int(c) % 2 else ""),
                    "period_start": (e - pd.offsets.QuarterBegin(startingMonth=1)).date(),
                    "period_end": e.date(),
                    "pub_date": (e + pd.Timedelta(days=lag)).date(),
                    "report_type_id": 403000.0 + e.quarter,
                    "report_type": ["第一季度", "第二季度", "第三季度", "第四季度"][e.quarter - 1],
                    "stock_rate": rate[c],
                    "stock_value": float(rng.uniform(1e8, 1e10)),
                    "total_asset": float(rng.uniform(2e8, 2e10)),
                }
            )
    fp = pd.DataFrame(fp_rows)
    stocks = [f"{600000 + i}.XSHG" for i in range(500)]
    listed = pd.DataFrame(
        {
            "code": stocks,
            "start_date": pd.Timestamp("2005-01-01"),
            "end_date": pd.Timestamp("2200-01-01"),
        }
    )
    t_rows = []
    for e in qe:
        lag = {1: 27, 2: 55, 3: 28, 4: 100}[e.quarter]
        for s in stocks[: 420 + int(rng.integers(0, 80))]:
            c = funds[int(rng.integers(0, len(funds)))]
            t_rows.append(
                {
                    "id": len(t_rows),
                    "code": s,
                    "end_date": e.date(),
                    "pub_date": (e + pd.Timedelta(days=lag)).date(),
                    "change_reason": "定期报告",
                    "shareholder_name": "中国银行股份有限公司-" + fnames[c],
                    "shareholder_class": PUBLIC_FUND,
                    "share_ratio": float(rng.uniform(0.5, 5)),
                }
            )
    top10 = pd.DataFrame(t_rows)
    nav = {
        y: pd.DataFrame({"code": [f"{c}.XSHE" for c in funds[:10]], "date": f"{y}-06-30"})
        for y in range(2012, 2027)
    }
    return fp, top10, listed, nav


# ----------------------------------------------------------------------------------------------


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--synthetic", action="store_true", help="offline smoke test")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    zone = cn_root()
    if args.synthetic:
        fp, top10, listed, nav = _synthetic()
        inv: dict[str, Any] = {"synthetic": True, "fund_side_stock_holdings_present": False}
        meta_stats: dict[str, Any] = {"synthetic": True}
        out = args.out or HERE / "results_synthetic.json"
    else:
        fp_path = zone / "fund_portfolio.parquet"
        top10_path = zone / "finance_extra" / "shareholder_top10.parquet"
        if not fp_path.exists() or not top10_path.exists():
            print(f"no jqdata cn_stock zone at {zone} — run on fornax or pass --synthetic.")
            return 2
        inv = inventory(zone, cn_archive_root())
        fp = pd.read_parquet(fp_path)
        top10 = pd.read_parquet(
            top10_path,
            columns=[
                *("code", "end_date", "pub_date", "change_reason"),
                *("shareholder_name", "shareholder_class", "share_ratio"),
            ],
        )
        listed = pd.read_parquet(zone / "meta" / "securities_stock.parquet")
        meta_stats = fund_meta_stats(pd.read_parquet(zone / "meta" / "securities_fund.parquet"))
        nav = {
            int(p.stem.split("_")[-1]): pd.read_parquet(p, columns=["code", "date"])
            for p in sorted((zone / "fund_nav").glob("nav_*.parquet"))
        }
        out = args.out or HERE / "results_data_check.json"
    for c in ("start_date", "end_date"):
        listed[c] = pd.to_datetime(listed[c])

    fp_stats = fund_portfolio_stats(fp)
    nav_stats = fund_nav_stats(nav, set(fp["code"].astype(str).str[:6]))
    rows = top10_fund_rows(top10, fp)
    proxy = top10_proxy_stats(rows, listed)
    events = quarter_end_events(rows, report_calendar(top10), "2005-03-31", PRICE_END)
    t_proxy = float(events["T_years_unbroken_run_to_price_end"])

    present = bool(inv["fund_side_stock_holdings_present"])
    result = {
        "ticket": TICKET,
        "trials_charged": 0,
        "source": "jqdata cn_stock zone via quant.data.cn_ashare.cn_root() (read-only)",
        "price_end": str(PRICE_END.date()),
        "q1_holdings_inventory": inv,
        "q1_fund_portfolio_asset_allocation": fp_stats,
        "q1_fund_nav": nav_stats,
        "q1_fund_meta": meta_stats,
        "q2_q3_stock_side_top10_proxy": proxy,
        "q4_quarter_end_events_proxy": events,
        "admission_as_specified": {
            "fund_side_holdings_present": present,
            "T_years": None if not present else "see proxy",
            "note": "no FUND_PORTFOLIO_STOCK table on disk => T = 0 for the specified signal",
        },
        "admission_stock_side_proxy": admission(t_proxy),
        "data_decision": (
            "DATA-PASS"
            if present
            else "DATA-FAIL (fund-side holdings absent; stock-side "
            "top-10 proxy reported for a re-specified ticket)"
        ),
    }
    out.write_text(json.dumps(result, indent=1, ensure_ascii=False, default=str) + "\n")
    summary = {
        "data_decision": result["data_decision"],
        "proxy_first_end": proxy["first_end_date"],
        "proxy_last_end": proxy["last_end_date"],
        "events": {k: v for k, v in events.items() if k != "events"},
        "admission_stock_side_proxy": result["admission_stock_side_proxy"],
    }
    print(json.dumps(summary, indent=1, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
