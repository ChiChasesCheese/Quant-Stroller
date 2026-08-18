"""NVDA adj-divergence diagnosis harness (qs-thq).

Three modes, honest about data availability:

1. **baseline-only** (this Mac default): load ``.baseline_cache`` NVDA bars and run
   :func:`ohlc_close_adj_consistency` — catches mixed OHLC/close adjustment axes.
   Does **not** substitute for EODHD↔Yahoo↔FMP three-source recon.
2. **CSV inject**: ``--eodhd/--yahoo/--fmp`` paths (ts,close) → pair diagnoses + majority
   attribution via :func:`reconcile_domain`.
3. **live** (``--live``): same fetchers as ``xsource_us_eod_reconcile.py`` — needs
   ``EODHD_API_KEY`` + network + OpenBB FMP key. Skip cleanly when missing.

All three-source modes also run :func:`adj_diagnostics.check_split_boundary` against
each vendor's own series for NVDA's two known splits (2021-07-20 4:1, 2024-06-10 10:1) —
a ground-truth check against a public fact, independent of vendor agreement, that a real
split-misadjustment bug would show as a phantom one-day jump right at the effective date.

fornax SoT ``~/workspace/zc/data_lake`` is required for a warehouse-faithful e2e;
when absent this script prints ``FORNAX_E2E=BLOCKED`` and exits 0 after whatever
local evidence it could gather (never fake-passes three-source recon).

Run::

    uv run python research/diagnose_nvda_adj.py
    uv run python research/diagnose_nvda_adj.py --baseline /path/to/.baseline_cache
    uv run python research/diagnose_nvda_adj.py --eodhd a.csv --yahoo b.csv --fmp c.csv
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import pandas as pd
from adj_diagnostics import (
    check_split_boundary,
    diagnose_adj_divergence,
    ohlc_close_adj_consistency,
)

from quant.data.reconcile import SourceRef, reconcile_domain

SYMBOL = "NVDA"
FORNAX_LAKE = Path.home() / "workspace/zc/data_lake"

# Public facts (not sourced from any of the three vendors under test): NVDA's two most
# recent splits, per NVDA's investor-relations split history.
NVDA_KNOWN_SPLITS: tuple[tuple[str, float], ...] = (
    ("2021-07-20", 4.0),
    ("2024-06-10", 10.0),
)
DEFAULT_BASELINE_CANDIDATES = (
    Path(__file__).resolve().parents[1] / ".baseline_cache",
    Path("/Users/chizhang/Code/quant/.baseline_cache"),
    Path.home() / "Code/quant/.baseline_cache",
)


def _load_ts_close(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path)
    if "ts" not in df.columns or "close" not in df.columns:
        raise SystemExit(f"{path}: need ts,close columns; got {list(df.columns)}")
    out = pd.DataFrame(
        {"ts": pd.to_datetime(df["ts"], utc=True), "close": df["close"].astype(float)}
    )
    return out.sort_values("ts").reset_index(drop=True)


def _find_baseline(explicit: Path | None) -> Path | None:
    if explicit is not None:
        return explicit if explicit.exists() else None
    for root in DEFAULT_BASELINE_CANDIDATES:
        bars = root / "us" / "stock" / "NVDA" / "1d" / "bars.csv"
        if bars.exists():
            return bars
    return None


def _baseline_evidence(bars_path: Path) -> dict[str, Any]:
    bars = pd.read_csv(bars_path, parse_dates=["ts"])
    if bars["ts"].dt.tz is None:
        bars["ts"] = bars["ts"].dt.tz_localize("UTC")
    rep = ohlc_close_adj_consistency(bars)
    # Window around the fornax-reported FMP first-divergent date.
    w = bars[(bars["ts"] >= "2016-05-01") & (bars["ts"] <= "2016-05-31")]
    mid = (w["open"] + w["high"] + w["low"]) / 3.0
    window = {
        "n": len(w),
        "median_ohlc_mid": float(mid.median()) if len(w) else None,
        "median_close": float(w["close"].median()) if len(w) else None,
        "median_close_over_ohlc": float((w["close"] / mid).median()) if len(w) else None,
    }
    return {"bars_path": str(bars_path), "ohlc_close": rep, "may2016_window": window}


def _pair_diagnose(
    left_name: str, left: pd.DataFrame, right_name: str, right: pd.DataFrame
) -> dict[str, Any]:
    d = diagnose_adj_divergence(left, right, symbol=SYMBOL, left=left_name, right=right_name)
    return d.to_dict()


def _split_boundary_evidence(frames: dict[str, pd.DataFrame]) -> dict[str, Any]:
    """Ground truth vs public facts: does each vendor's own adjusted series stay
    continuous across NVDA's known 2021-07-20 (4:1) and 2024-06-10 (10:1) splits?

    This is independent of the cross-vendor recon — it only needs one series plus the
    public split fact. A vendor with a real split-adjustment bug leaves a phantom jump
    right at the effective date; a vendor that merely differs on a dividend-adjustment
    convention (the older, small-magnitude class seen 2016-2020) leaves this test clean.
    """
    out: dict[str, Any] = {}
    for name, frame in frames.items():
        checks = [
            check_split_boundary(frame, date=date, factor=factor).to_dict()
            for date, factor in NVDA_KNOWN_SPLITS
        ]
        out[name] = {
            "checks": checks,
            "all_consistent": all(c["consistent"] for c in checks),
        }
    return out


def _csv_three_source(eodhd: Path, yahoo: Path, fmp: Path) -> dict[str, Any]:
    frames = {
        "eodhd": _load_ts_close(eodhd),
        "yahoo": _load_ts_close(yahoo),
        "fmp": _load_ts_close(fmp),
    }

    def _fetch(name: str):
        frame = frames[name]

        def _load(_code: str) -> pd.DataFrame:
            return frame

        return _load

    report = reconcile_domain(
        "us_eod",
        SourceRef("eodhd", _fetch("eodhd")),
        [SourceRef("yahoo", _fetch("yahoo")), SourceRef("fmp", _fetch("fmp"))],
        [SYMBOL],
    )
    diagnoses = [
        _pair_diagnose("eodhd", frames["eodhd"], "yahoo", frames["yahoo"]),
        _pair_diagnose("eodhd", frames["eodhd"], "fmp", frames["fmp"]),
    ]
    return {
        "mode": "csv_inject",
        "domain_report": report.to_dict(),
        "diagnoses": diagnoses,
        "canonical_suspects": report.canonical_suspects,
        "split_boundary": _split_boundary_evidence(frames),
    }


def _live_three_source() -> dict[str, Any] | None:
    if not os.environ.get("EODHD_API_KEY"):
        return None
    # Load sibling research driver fetchers without requiring ``research`` as a package.
    import importlib.util

    driver = Path(__file__).resolve().parent / "xsource_us_eod_reconcile.py"
    spec = importlib.util.spec_from_file_location("xsource_us_eod_reconcile", driver)
    if spec is None or spec.loader is None:
        return {"mode": "live", "error": f"cannot load {driver}"}
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    try:
        eodhd = mod._eodhd_adjusted(SYMBOL)
        yahoo = mod._yahoo_adjusted(SYMBOL)
        fmp = mod._fmp_adjusted(SYMBOL)
    except Exception as exc:
        return {"mode": "live", "error": str(exc)}
    if eodhd.empty or yahoo.empty or fmp.empty:
        return {
            "mode": "live",
            "error": f"empty frames eodhd={len(eodhd)} yahoo={len(yahoo)} fmp={len(fmp)}",
        }
    report = reconcile_domain(
        "us_eod",
        SourceRef("eodhd", lambda c: eodhd),
        [SourceRef("yahoo", lambda c: yahoo), SourceRef("fmp", lambda c: fmp)],
        [SYMBOL],
    )
    return {
        "mode": "live",
        "domain_report": report.to_dict(),
        "diagnoses": [
            _pair_diagnose("eodhd", eodhd, "yahoo", yahoo),
            _pair_diagnose("eodhd", eodhd, "fmp", fmp),
        ],
        "canonical_suspects": report.canonical_suspects,
        "split_boundary": _split_boundary_evidence({"eodhd": eodhd, "yahoo": yahoo, "fmp": fmp}),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--baseline", type=Path, default=None, help="NVDA bars.csv or cache root")
    ap.add_argument("--eodhd", type=Path, default=None)
    ap.add_argument("--yahoo", type=Path, default=None)
    ap.add_argument("--fmp", type=Path, default=None)
    ap.add_argument("--live", action="store_true", help="attempt live EODHD/Yahoo/FMP fetch")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    fornax_ok = FORNAX_LAKE.is_dir()
    evidence: dict[str, Any] = {
        "symbol": SYMBOL,
        "fornax_data_lake": str(FORNAX_LAKE),
        "fornax_present": fornax_ok,
        "FORNAX_E2E": "OK" if fornax_ok else "BLOCKED",
        "three_source_recon": "NOT_RUN",
        "notes": [],
    }

    baseline_arg = args.baseline
    if baseline_arg is not None and baseline_arg.is_dir():
        baseline_arg = baseline_arg / "us" / "stock" / "NVDA" / "1d" / "bars.csv"
    bars_path = _find_baseline(baseline_arg)
    if bars_path is not None:
        evidence["baseline"] = _baseline_evidence(bars_path)
        if evidence["baseline"]["ohlc_close"].get("mixed_adj_axes"):
            evidence["notes"].append(
                "baseline NVDA: mixed OHLC/close adjustment axes "
                f"(hist_ratio={evidence['baseline']['ohlc_close']['historical_median_ratio']:.4f}, "
                f"recent_ratio={evidence['baseline']['ohlc_close']['recent_median_ratio']:.4f}) "
                "— close looks fully split-adjusted while historical OHLC look raw"
            )
    else:
        evidence["notes"].append("no .baseline_cache NVDA bars found")

    if args.eodhd and args.yahoo and args.fmp:
        evidence["three_source"] = _csv_three_source(args.eodhd, args.yahoo, args.fmp)
        evidence["three_source_recon"] = "CSV_INJECT"
    elif args.live:
        live = _live_three_source()
        if live is None:
            evidence["notes"].append("EODHD_API_KEY missing — live three-source skipped")
            evidence["three_source_recon"] = "SKIPPED_NO_EODHD_KEY"
        else:
            evidence["three_source"] = live
            evidence["three_source_recon"] = "LIVE_ERROR" if "error" in live else "LIVE"
    else:
        evidence["notes"].append(
            "three-source recon not attempted (pass --eodhd/--yahoo/--fmp or --live); "
            "fornax warehouse raw unavailable on this host"
        )

    if not fornax_ok:
        evidence["notes"].append(
            f"BLOCKER: {FORNAX_LAKE} missing — cannot re-run warehouse-faithful "
            "us_eod EODHD↔Yahoo↔FMP recon that produced the qs-thq canonical-suspect flag"
        )

    text = json.dumps(evidence, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        args.out.write_text(text)
        print(f"wrote {args.out}", file=sys.stderr)

    # Never fake-pass: exit 0 after honest evidence; supervisor reads FORNAX_E2E.
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
