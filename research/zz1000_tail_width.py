"""qs-eicm: does the surviving zz1000 monthly sleeve get STRONGER as the tail narrows?

The prompt comes from a 2026-08 audit of an outside A-share model, where sweeping the
selection tail was monotone in the unhelpful direction: widening 1% -> 30% took the gross
long/short spread from +47.3%/yr down to +12.6%, and the within-group IC of the long side
went to zero above 5% and negative above 20%. Alpha sat in the extreme tail; the middle
carried no ordering information at all.

Our own sleeve (`research/zz1000_practical_e2e.py`) runs at frac=0.1 (~100 names) and 0.05.
If that concentration pattern also holds here, 0.01-0.02 should be better still. The only
thing narrowing costs is capacity, and at a propshop AUM under $0.5M capacity is not the
binding constraint (see the capital-scale memo) — so this is close to a free question.

Deliberately NOT free in one respect: sweeping five fractions is a SELECTION over five
results, so it must be charged as one. It is the exact mirror image of qs-ijga's synthesis
arm (many inputs, one result, charged 1), and charging it as anything less would be the
laundering that ticket exists to prevent. `charge_batch(len(FRACS), external_search=50)`
keeps the 50-trial floor the sleeve's earlier honesty reports already declared, so the
charge can only go up from what has been paid before, never down.

Runs off cached parquet only — no CN_DATASET, no ohlcv_panels, so it does not hit the
non-waivable panel_field_basis_consistency gate that blocks qs-3qyx.

    ~/miniconda3/envs/zc/bin/python research/zz1000_tail_width.py
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.market_structure import MarketStructure
from quant.experiment.battery import charge_batch
from quant.experiment.stats import honesty_report

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "research" / "data_cache"
HOLD = 21
FRACS = (0.01, 0.02, 0.05, 0.10, 0.20)
FEES = (10.0, 20.0, 45.0)
# The sleeve's published honesty reports already declared a 50-trial budget; keep it as a
# floor so this sweep can only raise the bar it is judged against.
CHARGE = int(charge_batch(len(FRACS), external_search=50))


def load() -> tuple[pd.DataFrame, pd.DataFrame]:
    score = pd.read_parquet(CACHE / "cn_zoo_score_zz1000.parquet")
    score.index = pd.DatetimeIndex(score.index).tz_localize(None)
    close = pd.read_parquet(CACHE / "cn_zz1000_close.parquet")
    close.index = pd.DatetimeIndex(close.index).tz_localize(None)
    score = score.reindex(index=close.index, columns=close.columns).where(close.notna())
    return score, close


def book(score: pd.DataFrame, close: pd.DataFrame, frac: float, fee: float, ms):  # type: ignore[no-untyped-def]
    ret = close.pct_change(fill_method=None)
    keep = pd.Series(np.arange(len(score)) % HOLD == 0, index=score.index)
    n = score.notna().sum(axis=1)
    k = (n * frac).clip(lower=1).astype(int)
    w = score.rank(axis=1, ascending=False).le(k, axis=0).astype(float)
    w = w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    w = ms.enforce(w.where(keep, np.nan).ffill().fillna(0.0), close)
    pnl = ((w.shift(1) * ret).sum(axis=1) - w.diff().abs().sum(axis=1) * fee / 1e4).dropna()
    pnl = pnl[pnl.index >= score.dropna(how="all").index.min()]
    bench = ret.mean(axis=1).reindex(pnl.index).fillna(0.0)
    names = int(k[keep].replace(0, np.nan).dropna().median())
    turnover = float(w.diff().abs().sum(axis=1).mean() * 252)
    return pnl, pnl - bench, names, turnover


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", default=str(ROOT / "research" / "logs" / "zz1000_tail_width.json"))
    args = ap.parse_args()

    score, close = load()
    ms = MarketStructure.from_market("cn.stock")
    print(f"panel {close.shape} {close.index[0].date()}->{close.index[-1].date()}")
    print(f"charge: {CHARGE} trials (selection over {len(FRACS)} fractions, floor 50)\n")

    rows: list[dict[str, object]] = []
    for frac in FRACS:
        for fee in FEES:
            absolute, excess, names, turnover = book(score, close, frac, fee, ms)
            for tag, series in (("ABS", absolute), ("EXC", excess)):
                m = compute_metrics((1 + series).cumprod(), periods_per_year=252)
                hr = honesty_report(series, n_trials=CHARGE, periods_per_year=252)
                rows.append(
                    {
                        "frac": frac,
                        "names": names,
                        "fee_bps": fee,
                        "basis": tag,
                        "sharpe": round(float(m.sharpe), 3),
                        "cagr": round(float(m.summary().get("cagr", 0.0)), 4),
                        "max_dd": round(float(m.max_drawdown), 4),
                        "turnover_ann": round(turnover, 2),
                        "significant": bool(hr.significant),
                    }
                )

    hdr = f"{'frac':>6}{'names':>7}{'fee':>6}{'basis':>7}{'Sharpe':>9}{'CAGR':>9}{'MaxDD':>8}{'signif':>8}"
    print(hdr)
    for r in rows:
        print(
            f"{r['frac']:>6.2f}{r['names']:>7}{r['fee_bps']:>6.0f}{r['basis']:>7}"
            f"{r['sharpe']:>9.2f}{100 * float(r['cagr']):>8.1f}%{100 * float(r['max_dd']):>7.0f}%"
            f"{r['significant']!s:>8}"
        )

    exc = [r for r in rows if r["basis"] == "EXC"]
    print(f"\n超额 Sharpe 随尾部宽度 (charge={CHARGE}):")
    for fee in FEES:
        line = "  ".join(f"{r['frac']:.0%}:{r['sharpe']:+.2f}" for r in exc if r["fee_bps"] == fee)
        print(f"  @{fee:.0f}bps  {line}")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"charge": CHARGE, "rows": rows}, indent=2), encoding="utf-8")
    print(f"\nsaved {out}")


if __name__ == "__main__":
    main()
