"""qs-3sbv step 1 (fornax): broad US momentum universe → gated OHLCV panels.

Martin Luk trades fast US small/mid caps (scanner: $vol ≥ $50M, ADR ≥ 5%), which the
SP500 PIT panel cannot represent. This builds a survivorship-free broad universe from the
EODHD raw zone (via ``quant.data.raw`` — research never touches vendor paths) and assembles it through the sanctioned ``us_ohlcv_panels`` gate (adjusted basis
+ repair + ``clean_panel`` + audit) via a :class:`BroadUSUniverse` membership file.

Universe rule (no look-ahead in *what is traded*):
* EODHD ``Type == "Common Stock"`` (US + US_delisted symbol lists; ``_old`` = delisted
  entity whose ticker was later reused — kept, it is exactly the graveyard we need);
* the name **ever** reached 20d-median raw dollar volume ≥ $50M at a raw close ≥ $3.
  "Ever" only pre-filters which columns exist; the strategy re-applies the same liquidity
  test causally per day, so a name is never traded on a day it was not eligible;
* membership = first→last bar (trading period), so delisted names are held to the end.

Usage on fornax (from the repo checkout, zc env)::

    python research/martin_luk_swing_panels.py --out ~/workspace/zc/bscratch/qs-3sbv
    python research/martin_luk_swing_panels.py --out ~/workspace/zc/bscratch/qs-m85d --min-dv 2e6
"""

from __future__ import annotations

import argparse
import json
import re
from concurrent.futures import ProcessPoolExecutor
from datetime import UTC, datetime
from functools import partial
from pathlib import Path

import pandas as pd

CODE_RE = re.compile(r"^[A-Z]{1,5}(_old)?$")
MIN_DV = 50e6
MIN_PX = 3.0
START = datetime(2009, 1, 1, tzinfo=UTC)
END = datetime(2026, 7, 3, tzinfo=UTC)


def _scan(code: str, min_dv: float = MIN_DV) -> dict[str, object] | None:
    from quant.data.raw import raw_bars

    d = raw_bars("US", code, basis="raw")  # raw prints: $volume must be raw close x raw shares
    if len(d) < 60:
        return None
    dv = (d["close"] * d["volume"]).rolling(20).median()
    ok = (dv >= min_dv) & (d["close"] >= MIN_PX)
    if not bool(ok.any()):
        return None
    dates = d["ts"].dt.tz_localize(None)
    return {"ticker": code, "start_date": dates.min(), "end_date": dates.max()}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument(
        "--min-dv",
        type=float,
        default=MIN_DV,
        help="ever-liquid bar ($, 20d median raw $vol); qs-m85d used 2e6 for a small-cap universe",
    )
    args = ap.parse_args()
    out: Path = args.out.expanduser()
    out.mkdir(parents=True, exist_ok=True)

    from quant.data.raw import raw_exchange_codes, raw_universe

    common = set(raw_universe("US", types=("Common Stock",)))  # US + US_delisted lists
    files = [c for c in raw_exchange_codes("US") if CODE_RE.match(c)]
    # ``_old`` entities are listed in US_delisted under their base code; accept either form.
    cands = [c for c in files if c in common or c.removesuffix("_old") in common]
    print(f"lake files matching regex={len(files)} common-stock candidates={len(cands)}")
    with ProcessPoolExecutor(32) as ex:
        scan = partial(_scan, min_dv=args.min_dv)
        rows = [r for r in ex.map(scan, cands, chunksize=64) if r is not None]
    uni = pd.DataFrame(rows).sort_values("ticker").reset_index(drop=True)
    n_old = int(uni["ticker"].str.endswith("_old").sum())
    n_dead = int((uni["end_date"] < pd.Timestamp("2026-06-01")).sum())
    print(f"ever-eligible names={len(uni)} (_old={n_old}, ended before 2026-06={n_dead})")
    csv = out / "universe.csv"
    uni.to_csv(csv, index=False)

    from quant.data.panel import us_ohlcv_panels
    from quant.data.quality import Severity, _check_basis_consistency, audit_panels
    from quant.data.raw import raw_ohlcv_panels
    from quant.data.universe import BroadUSUniverse

    panels = us_ohlcv_panels(
        START,
        END,
        universe=BroadUSUniverse(csv),
        audit=False,
    )
    # The audit FAILs on two vendor-defect classes (not return-based, so excluding the
    # offending names is not outcome-correlated): open/close adjustment-basis disagreement
    # (qs-3qyx phantom dividend) and close <= 0 prints. Drop exactly those columns, then
    # re-run the full unwaivable audit on what remains.
    close = panels["close"]
    nonpos = [str(c) for c in close.columns[close.le(0).any().to_numpy()]]
    basis_bad = []
    for col in close.columns:
        sub = pd.DataFrame({"close": close[col], "open": panels["open"][col]}).dropna()
        if not sub.empty and _check_basis_consistency(sub, 0.005).severity is Severity.FAIL:
            basis_bad.append(str(col))
    excluded = sorted(set(nonpos) | set(basis_bad))
    (out / "excluded.json").write_text(json.dumps({"nonpositive": nonpos, "basis": basis_bad}))
    panels = {k: v.drop(columns=excluded, errors="ignore") for k, v in panels.items()}
    report = audit_panels(panels)
    report.raise_if_failed()
    for chk in report.checks:
        if chk.severity is not Severity.OK:
            print(f"audit {chk.severity.value}: {chk.name} — {chk.message}")
    close = panels["close"]
    print(
        f"gated panel: {close.shape} dates {close.index.min()}..{close.index.max()}; "
        f"cleaned away={len(uni) - close.shape[1] - len(excluded)} audit-excluded={len(excluded)}"
    )
    for f in ("open", "high", "low", "close", "volume"):
        panels[f].astype("float32").to_parquet(out / f"{f}.parquet")

    idx = raw_ohlcv_panels("US", ["QQQ", "IWM", "SPY"], start=START, end=END)["close"]
    idx.to_parquet(out / "etf_close.parquet")
    print("etf", idx.shape, list(idx.columns))

    # --- sensitivity panel: names clean_panel dropped whole (>=2 bars |ret|>100%) ----------
    # That rule is volume-blind, so it also deletes real super-movers (GME/QUBT/LUNR class) —
    # an outcome-correlated edit for a momentum strategy. Rescue them with the volume-aware
    # repair only: keep a >100% bar iff its volume >= 3x the trailing 60d median, NaN the rest.
    gone = sorted(set(uni["ticker"]) - set(close.columns) - set(excluded))
    rp = raw_ohlcv_panels("US", gone, start=START, end=END)
    rc = rp["close"].reindex(close.index)
    rv = rp["volume"].reindex(close.index)
    from quant.data.artifacts import repair_adjustment_artifacts

    rep, scale, _ = repair_adjustment_artifacts(rc, rv)
    ret = rep.pct_change(fill_method=None)
    med = rv.rolling(60, min_periods=20).median().shift(1)
    bad = (ret.abs() > 1.0) & ~(rv >= 3.0 * med)
    rep = rep.mask(bad)
    keep = [c for c in rep.columns if rep[c].notna().sum() > 0 and not bool(rep[c].le(0).any())]
    resc = {"close": rep[keep]}
    for f in ("open", "high", "low"):
        resc[f] = (rp[f].reindex(close.index) * scale)[keep].where(resc["close"].notna())
    resc["volume"] = rv[keep].where(resc["close"].notna())
    for f, v in resc.items():
        v.astype("float32").to_parquet(out / f"rescue_{f}.parquet")
    print(f"rescue panel: {len(keep)} of {len(gone)} clean-dropped names with in-window data")

    # --- raw dollar volume (raw close x raw shares): adjusted close x raw shares misstates
    # $volume across later splits (a 1:10 reverse split inflates history 10x).
    cols = list(close.columns) + keep
    rawc = raw_ohlcv_panels("US", cols, basis="raw", start=START, end=END)
    dv = (rawc["close"] * rawc["volume"]).reindex(index=close.index, columns=cols)
    dv.astype("float32").to_parquet(out / "dollar_volume.parquet")
    print("dollar volume", dv.shape)


if __name__ == "__main__":
    main()
