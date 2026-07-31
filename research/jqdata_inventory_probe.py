"""What is actually in the fornax jqdata archive, measured — and what each layer could ever confirm.

    ssh chi-chenheng '~/miniconda3/envs/zc/bin/python -' < research/jqdata_inventory_probe.py

Runs **on fornax**, read-only against ``~/dataset``, and writes nothing there. It is deliberately
dependency-free (pandas only, no repo import) so it can be piped over ssh without deploying a
branch — the archive is a borrowed machine's read-only mount and this only reads it.

Why an inventory is worth its own artifact
------------------------------------------
The repo's CN adapter reads ``cn_stock/daily`` and ``financials``. The archive holds fourteen more
layers — 集合竞价 order-book snapshots, 融资融券 margin balances, 龙虎榜 disclosures, PIT industry
classification, lockup expiries, 729 index histories, fund NAV and portfolios — and several have an
idea page in the docs but **no ledger row at all**, meaning nothing has ever been gated on them.

Two numbers decide whether a layer is worth an experiment, and neither is in any doc:

* **span** — measured off the files, not off a vendor claim;
* **the highest Sharpe that span could ever confirm** — ``breakeven_sharpe(span x ppy, 1)``,
  reimplemented here in a dozen lines because this script cannot import the repo. A layer whose
  ceiling sits below the effect sizes its hypothesis predicts is not worth the search, and that is
  knowable before any backtest runs.

CN trading calendar is ~243 days a year, which is what the campaign's CN runs use.
"""

from __future__ import annotations

import glob
import json
import math
import os
from pathlib import Path

import pandas as pd

ROOT = Path(os.environ.get("CN_DATASET", "/home/chenheng/dataset"))
PPY = 243  # CN trading days per year — the campaign's convention for cn.stock
OUT = Path.home() / "workspace" / "zc" / "quant" / "research" / "jqdata_inventory.json"


# --- the gate ceiling, reimplemented (this script cannot import the repo) -------------------
def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _expected_max_sharpe(n_trials: int, sr_std: float) -> float:
    """Bailey/Lopez de Prado's expected maximum of ``n_trials`` draws — the DSR benchmark."""
    if n_trials <= 1:
        return 0.0
    e = 0.5772156649015329
    a = (1 - e) * _inv_norm(1 - 1.0 / n_trials)
    b = e * _inv_norm(1 - 1.0 / (n_trials * math.e))
    return float(sr_std * (a + b))


def _inv_norm(p: float) -> float:
    """Acklam's inverse normal CDF — enough precision for a capacity table."""
    a = [
        -39.69683028665376,
        220.9460984245205,
        -275.9285104469687,
        138.3577518672690,
        -30.66479806614716,
        2.506628277459239,
    ]
    b = [
        -54.47609879822406,
        161.5858368580409,
        -155.6989798598866,
        66.80131188771972,
        -13.28068155288572,
    ]
    c = [
        -0.007784894002430293,
        -0.3223964580411365,
        -2.400758277161838,
        -2.549732539343734,
        4.374664141464968,
        2.938163982698783,
    ]
    d = [0.007784695709041462, 0.3224671290700398, 2.445134137142996, 3.754408661907416]
    pl, ph = 0.02425, 1 - 0.02425
    if p < pl:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1
        )
    if p > ph:
        q = math.sqrt(-2 * math.log(1 - p))
        return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / (
            (((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1
        )
    q, r = p - 0.5, (p - 0.5) ** 2
    return (
        (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5])
        * q
        / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)
    )


def breakeven_sharpe(n_obs: int, n_trials: int = 1, ppy: int = PPY) -> float:
    """The annualised Sharpe needed to clear the DSR gate at this length — the layer's ceiling."""
    if n_obs < 30:
        return float("inf")
    sr_std = math.sqrt(ppy / n_obs)
    bench = _expected_max_sharpe(n_trials, sr_std)
    lo, hi = bench, bench + 10.0
    for _ in range(200):
        mid = (lo + hi) / 2
        z = (mid - bench) * math.sqrt((n_obs - 1) / ppy) / math.sqrt(1.0)
        if _norm_cdf(z) >= 0.95:
            hi = mid
        else:
            lo = mid
    return float(hi)


# --- layer probes ---------------------------------------------------------------------------
DATE_COLS = ("date", "day", "trade_date", "ts", "datetime", "pub_date", "end_date", "time")


def date_span(df: pd.DataFrame) -> tuple[str, str, str]:
    for c in DATE_COLS:
        if c in df.columns:
            s = pd.to_datetime(df[c], errors="coerce").dropna()
            if len(s):
                return c, str(s.min().date()), str(s.max().date())
    if isinstance(df.index, pd.DatetimeIndex) and len(df.index):
        return "<index>", str(df.index.min().date()), str(df.index.max().date())
    return "", "", ""


def probe_dir(name: str, rel: str, note: str) -> dict[str, object]:
    p = ROOT / rel
    row: dict[str, object] = {"layer": name, "path": rel, "note": note}
    if not p.exists():
        row["status"] = "ABSENT"
        return row
    files = (
        sorted(glob.glob(str(p / "**" / "*.parquet"), recursive=True)) if p.is_dir() else [str(p)]
    )
    row["n_files"] = len(files)
    if not files:
        row["status"] = "no parquet"
        return row
    try:
        head = pd.read_parquet(files[0])
        tail = pd.read_parquet(files[-1]) if files[-1] != files[0] else head
    except Exception as exc:  # a layer that will not read is a layer we do not have
        row["status"] = f"unreadable: {type(exc).__name__}"
        return row
    col, lo, _ = date_span(head)
    _, _, hi = date_span(tail)
    row["status"] = "ok"
    row["columns"] = list(head.columns)[:16]
    row["rows_first_file"] = len(head)
    row["date_col"] = col
    row["first"] = lo
    row["last"] = hi
    if lo and hi:
        years = (pd.Timestamp(hi) - pd.Timestamp(lo)).days / 365.25
        row["years"] = round(years, 2)
        n = int(years * PPY)
        row["ceiling_sharpe_1trial"] = round(breakeven_sharpe(n), 3)
        row["ceiling_sharpe_10trials"] = round(breakeven_sharpe(n, 10), 3)
    return row


LAYERS: list[tuple[str, str, str]] = [
    ("daily_ohlcv", "cn_stock/daily", "the adapter's workhorse — control for this table"),
    ("financials", "cn_stock/financials", "used by cn_ashare.fundamental()"),
    ("finance_extra", "cn_stock/finance_extra", "UNUSED — extra statement items"),
    (
        "call_auction",
        "cn_stock/call_auction",
        "UNUSED — opening auction snapshots, rare microstructure",
    ),
    (
        "mtss",
        "cn_stock/mtss",
        "UNUSED — margin buy / short balance per stock (the CN leverage-flow axis)",
    ),
    ("billboard", "cn_stock/billboard", "UNUSED — dragon-tiger disclosures (who bought, by seat)"),
    ("index_daily", "cn_stock/index_daily", "729 index histories"),
    ("index_weights", "cn_stock/index_weights", "PIT constituents — already used for survivorship"),
    (
        "industry_pit",
        "cn_stock/industry_pit",
        "PIT industry map — needed for honest neutralisation",
    ),
    ("is_st", "cn_stock/is_st", "ST flag — universe hygiene"),
    ("locked_shares", "cn_stock/locked_shares", "UNUSED — lockup expiry = a dated supply shock"),
    ("fund_nav", "cn_stock/fund_nav", "UNUSED — mutual fund NAV"),
    ("margin", "cn_stock/margin", "UNUSED — margin eligibility list"),
    ("concepts", "cn_stock/concepts", "UNUSED — theme membership"),
    ("macro_cn", "cn_stock/macro", "CN macro series"),
    ("meta", "cn_stock/meta", "instrument metadata"),
    (
        "cn_options_daily",
        "cn_options/daily",
        "option bars — pod H ran here, never reached the ledger",
    ),
    ("cn_options_greeks", "cn_options/greeks", "vendor greeks"),
    ("cn_futures_daily", "cn_futures/daily", "per-contract futures"),
    (
        "cn_futures_continuous",
        "cn_futures/continuous",
        "190 continuous series; only 55 used so far",
    ),
    (
        "cn_futures_member_rank",
        "cn_futures/member_rank",
        "UNUSED — broker position ranks (positioning axis)",
    ),
]


def main() -> None:
    rows = [probe_dir(*layer) for layer in LAYERS]
    print(f"{'layer':24} {'files':>6} {'years':>6} {'ceil@1':>7} {'ceil@10':>8}  span")
    for r in rows:
        if r.get("status") != "ok":
            print(f"{r['layer']:24} {'-':>6} {'-':>6} {'-':>7} {'-':>8}  {r.get('status')}")
            continue
        y = r.get("years", "")
        print(
            f"{r['layer']:24} {r['n_files']:6d} {y!s:>6} "
            f"{r.get('ceiling_sharpe_1trial', '-')!s:>7} {r.get('ceiling_sharpe_10trials', '-')!s:>8}  "
            f"{r.get('first', '?')} .. {r.get('last', '?')}"
        )
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps({"root": str(ROOT), "ppy": PPY, "layers": rows}, indent=2, default=str)
    )
    print(f"\nwrote {OUT}")


if __name__ == "__main__":
    main()
