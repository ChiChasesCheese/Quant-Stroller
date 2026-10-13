"""Pod Z data validation — the two legs against independent siblings. DATA ONLY (no book, no signal).

Run on fornax before the pre-registered eval (writes ``results_data_validation.json``)::

    PYTHONPATH=src ~/miniconda3/envs/zc/bin/python research/pods/podZ_pension_rebal/validate_data.py

* equity leg ``INDX/SP500TR`` vs ``US/VFINX`` (Vanguard 500 Index fund, adjusted = TR net of fee);
* bond leg (CMT-10 rebuilt from FRED ``DGS10``) vs ``US/IEF`` (7-10y Treasury ETF, 2002->),
  ``US/VFITX`` (Vanguard intermediate Treasury fund, 1991->) and the same construction on
  EODHD ``GBOND/US10Y`` yields (an independent vendor print of the same yield).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from eval import BOND, EQ, PPY, load_real

from quant.data.raw import raw_bars
from quant.data.raw_carry import cmt_total_return

HERE = Path(__file__).resolve().parent


def _ret(exchange: str, code: str) -> pd.Series:
    b = raw_bars(exchange, code, basis="adjusted")
    return b.set_index("ts")["close"].astype(float).pct_change(fill_method=None)


def _compare(a: pd.Series, b: pd.Series, name: str) -> dict[str, Any]:
    df = pd.concat({"leg": a, "ref": b}, axis=1).dropna()
    if len(df) < 250:
        return {"ref": name, "n": len(df)}
    beta = float(np.cov(df["ref"], df["leg"])[0, 1] / df["leg"].var())
    wk = (1 + df).resample("W").prod() - 1
    return {
        "ref": name,
        "span": [str(df.index.min().date()), str(df.index.max().date())],
        "n_days": len(df),
        "corr_daily": round(float(df["leg"].corr(df["ref"])), 4),
        "corr_weekly": round(float(wk["leg"].corr(wk["ref"])), 4),
        "beta_ref_on_leg": round(beta, 3),
        "ann_return_leg": round(float((1 + df["leg"]).prod() ** (PPY / len(df)) - 1), 4),
        "ann_return_ref": round(float((1 + df["ref"]).prod() ** (PPY / len(df)) - 1), 4),
        "ann_vol_leg": round(float(df["leg"].std() * np.sqrt(PPY)), 4),
        "ann_vol_ref": round(float(df["ref"].std() * np.sqrt(PPY)), 4),
    }


def main() -> int:
    bundle, diag = load_real()
    close = bundle["close"]
    r = close.pct_change(fill_method=None)
    g = raw_bars("GBOND", "US10Y", basis="raw").set_index("ts")["close"].astype(float)
    gb = cmt_total_return(g)
    gb_lvl = (1 + gb.fillna(0.0)).cumprod()
    gb_on = gb_lvl.reindex(gb_lvl.index.union(close.index)).ffill().reindex(close.index)
    big = r[BOND].abs().nlargest(6)
    out: dict[str, Any] = {
        "diagnostics": diag,
        "equity_vs_vfinx": _compare(r[EQ], _ret("US", "VFINX"), "US/VFINX"),
        "bond_vs_ief": _compare(r[BOND], _ret("US", "IEF"), "US/IEF"),
        "bond_vs_vfitx": _compare(r[BOND], _ret("US", "VFITX"), "US/VFITX"),
        "bond_vs_gbond_us10y_cmt": _compare(
            r[BOND], gb_on.pct_change(fill_method=None), "CMT(GBOND/US10Y)"
        ),
        "bond_largest_abs_daily": {str(k.date()): round(float(r[BOND][k]), 5) for k in big.index},
        "equity_largest_abs_daily": {
            str(k.date()): round(float(r[EQ][k]), 5) for k in r[EQ].abs().nlargest(6).index
        },
        "corr_eq_bond_daily_by_decade": {
            f"{d}s": round(float(v[EQ].corr(v[BOND])), 3)
            for d, v in r.dropna().groupby((r.dropna().index.year // 10) * 10)
        },
    }
    path = HERE / "results_data_validation.json"
    path.write_text(json.dumps(out, indent=2, default=str))
    print(json.dumps(out, indent=2, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
