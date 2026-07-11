"""Reconcile gate: the remote-filled baseline cache vs the committed baseline.

Activation step ② of the remote-baseline migration (spec
2026-07-11-remote-baseline-provisioning-design.md): before the remote cache can be
trusted as the ONLY source (and before market_data/ may be deleted), every name in
the frozen universe must reconcile between the two roots on close-to-close returns
(``cross_source_reconcile`` — returns, not levels, so a rebasing difference can't
mask a dividend/split-adjustment mismatch).

KNOWN CONVENTION GAP (2026-07-11 first sweep: 83/90 raw FAIL, all quarterly-spaced):
the committed baseline was fetched ``auto_adjust=False`` (split-adjusted only), the
remote cache is EODHD ``adjusted_close`` (total-return: splits + dividends). So every
ex-dividend date books a dividend-sized return divergence by construction.
``--explain-div`` (1 EODHD credit per raw-FAIL name) fetches the ex-div calendar and
re-verdicts: a name whose divergent days all land on ex-div dates is
``PASS_DIV_CONVENTION`` — a convention difference, not pollution. Residual FAILs are
real and block the migration.

    uv run python -m scripts.reconcile_remote_baseline --explain-div   # the real gate
    uv run python -m scripts.reconcile_remote_baseline --cache /path --json out.json
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

import requests

from quant.config import PROJECT_ROOT, settings
from quant.core.symbols import Symbol
from quant.data.health import cross_source_reconcile
from quant.data.provision import baseline_universe
from quant.data.storage.csv_store import CsvBarStore


def ex_div_dates(code: str) -> set[str]:
    """Ex-dividend dates for ``code`` from EODHD (1 credit)."""
    resp = requests.get(
        f"https://eodhd.com/api/div/{code}.US",
        params={"api_token": settings().eodhd_api_key, "fmt": "json", "from": "1990-01-01"},
        timeout=30,
    )
    rows = resp.json() if resp.status_code == 200 else []
    return {str(r["date"]) for r in rows}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("symbols", nargs="*", help="default: the full baseline universe")
    ap.add_argument("--cache", type=Path, default=None, help="remote cache root")
    ap.add_argument("--json", type=Path, default=None, help="write full reports here")
    ap.add_argument(
        "--explain-div",
        action="store_true",
        help="re-verdict raw FAILs whose divergent days are all ex-div dates",
    )
    args = ap.parse_args()

    committed = CsvBarStore(root=PROJECT_ROOT / "market_data")
    cache = CsvBarStore(root=args.cache or settings().quant_data_cache)
    codes = args.symbols or [str(u["code"]) for u in baseline_universe()]

    reports: dict[str, dict[str, object]] = {}
    for code in codes:
        sym = Symbol(market="us", kind="stock", code=code)
        a = committed.read_bars(sym, "1d")
        b = cache.read_bars(sym, "1d")
        if a.empty or b.empty:
            reports[code] = {"verdict": "FAIL", "message": "missing in one root"}
            continue
        rep = cross_source_reconcile(a, b)
        reports[code] = asdict(rep)
        reports[code]["verdict"] = rep.verdict.name
        if rep.verdict.name != "PASS" and args.explain_div:
            # full divergent-day set (the report truncates to 10 examples)
            ra = a.set_index("ts")["close"].pct_change().dropna()
            rb = b.set_index("ts")["close"].pct_change().dropna()
            diff = (ra - rb).dropna().abs()
            div_days = {str(d.date()) for d in diff[diff > rep.threshold].index}
            unexplained = sorted(div_days - ex_div_dates(code))
            reports[code]["unexplained_dates"] = unexplained
            if not unexplained:
                reports[code]["verdict"] = "PASS_DIV_CONVENTION"
            else:
                reports[code]["message"] = (
                    f"{len(unexplained)} divergent days NOT on ex-div dates: {unexplained[:5]}"
                )

    n = len(reports)
    fails = {c: r for c, r in reports.items() if r["verdict"] == "FAIL"}
    warns = {c: r for c, r in reports.items() if r["verdict"] == "WARN"}
    n_conv = sum(1 for r in reports.values() if r["verdict"] == "PASS_DIV_CONVENTION")
    print(
        f"reconciled {n} names: {n - len(fails) - len(warns) - n_conv} PASS, "
        f"{n_conv} PASS_DIV_CONVENTION, {len(warns)} WARN, {len(fails)} FAIL"
    )
    for c, r in sorted({**warns, **fails}.items()):
        print(f"  {r['verdict']:4} {c}: {r.get('message', '')}")
    if args.json:
        args.json.write_text(json.dumps(reports, indent=2, default=str))
        print(f"wrote {args.json}")
    raise SystemExit(1 if fails else 0)


if __name__ == "__main__":
    main()
