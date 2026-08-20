"""COT positioning as a macro feature — pre-registered regime test (family: cot_positioning).

Honest positioning: the repo has no US futures price line, so this is NOT an
independent futures strategy — it tests whether CFTC non-commercial positioning
in the equity-index contract carries *regime information* for the committed
cross-market refs (`market_data/macro/SPX.csv`), the same feature/overlay role
the macro layer plays.

Pre-registered design (written before running):

* Data: legacy COT (Socrata 6dca-aqww, live fetch) for E-MINI S&P 500
  (``13874A``, 1997→); SPX = committed macro store total-return series (2004→).
* Feature: non-commercial net positioning / open interest, 156-week trailing
  z-score (min 52), projected onto trading days **by published_at**
  (``as_of_daily`` — Friday 15:30 ET release; report_date alignment would be a
  3-day lookahead).
* H1 (primary, aligned with the "macro = volatility law" finding in
  research/macro_indicators.md): extreme positioning ``|z| > 1.5`` precedes
  higher forward 21-day realized SPX volatility. Test: Welch t on
  non-overlapping (every 21st day) samples; supported iff t > 2.
* H2 (secondary, expected dead): signed z times forward 21-day SPX return.
  Only |t| > 2 on the non-overlapping sample would count.
* Also reported: forward max drawdown over 21d by regime (descriptive).

Verdict + numbers land in ``research/cot_positioning_report.json``. Single
pre-registered spec, n_trials=1 (no threshold shopping: 1.5-sigma and 21d fixed
up front, mirroring the macro-consistency study's conventions).

Usage:  uv run python research/cot_positioning_e2e.py       (network: CFTC Socrata)
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from quant.data.cot import as_of_daily, fetch_cot, net_positioning_z, normalize_cot
from quant.data.macro.store import MacroStore

CODE = "13874A"  # E-MINI S&P 500
Z_EXTREME = 1.5
FWD = 21
OUT = Path(__file__).parent / "cot_positioning_report.json"


def forward_vol(ret: pd.Series, horizon: int = FWD) -> pd.Series:
    """Annualized realized vol over the NEXT `horizon` days (t+1..t+horizon)."""
    return ret.shift(-1).rolling(horizon).std(ddof=0).shift(-(horizon - 1)) * np.sqrt(252)


def forward_ret(price: pd.Series, horizon: int = FWD) -> pd.Series:
    return price.shift(-horizon) / price - 1


def forward_max_dd(price: pd.Series, horizon: int = FWD) -> pd.Series:
    """Worst peak-to-trough inside the next `horizon` days (descriptive only)."""
    vals = price.to_numpy()
    out = np.full(len(vals), np.nan)
    for i in range(len(vals) - horizon):
        win = vals[i + 1 : i + 1 + horizon]
        peak = np.maximum.accumulate(win)
        out[i] = float(((win - peak) / peak).min())
    return pd.Series(out, index=price.index)


def main() -> None:
    cot = normalize_cot(fetch_cot("legacy", contract_codes=[CODE]))
    z = net_positioning_z(cot, window=156, min_periods=52)
    cot = cot.merge(
        z[CODE].rename("net_z"),
        left_on="report_date",
        right_index=True,
        how="left",
    )

    spx_long = MacroStore().read(["SPX"])
    spx = spx_long.set_index("date")["value"].sort_index()
    index = pd.DatetimeIndex(spx.index)
    daily_z = as_of_daily(cot, index, "net_z")[CODE]

    ret = spx.pct_change()
    fvol, fret = forward_vol(ret), forward_ret(spx)
    fdd = forward_max_dd(spx)

    frame = pd.DataFrame({"z": daily_z, "fvol": fvol, "fret": fret, "fdd": fdd}).dropna(
        subset=["z", "fvol"]
    )
    frame = frame.iloc[::FWD]  # non-overlapping forward windows
    extreme = frame["z"].abs() > Z_EXTREME

    a, b = frame.loc[extreme, "fvol"], frame.loc[~extreme, "fvol"]
    t_vol, p_vol = stats.ttest_ind(a, b, equal_var=False)
    ret_ok = frame.dropna(subset=["fret"])
    t_ret, _p_ret = stats.ttest_ind(
        ret_ok.loc[ret_ok["z"].abs() > Z_EXTREME, "fret"],
        ret_ok.loc[ret_ok["z"].abs() <= Z_EXTREME, "fret"],
        equal_var=False,
    )
    # signed direction (secondary): correlation of z with forward return
    ic = ret_ok["z"].corr(ret_ok["fret"], method="spearman")

    h1 = bool(t_vol > 2 and a.mean() > b.mean())
    report = {
        "family": "cot_positioning",
        "spec": {
            "contract": CODE,
            "z_window_weeks": 156,
            "z_extreme": Z_EXTREME,
            "fwd_days": FWD,
            "alignment": "published_at (Friday 15:30 ET), non-overlapping 21d samples",
            "n_trials": 1,
        },
        "sample": {
            "cot_reports": len(cot),
            "cot_span": [
                str(cot["report_date"].min().date()),
                str(cot["report_date"].max().date()),
            ],
            "n_extreme": int(extreme.sum()),
            "n_rest": int((~extreme).sum()),
        },
        "H1_forward_vol": {
            "vol_extreme": round(float(a.mean()), 4),
            "vol_rest": round(float(b.mean()), 4),
            "ratio": round(float(a.mean() / b.mean()), 3),
            "t": round(float(t_vol), 2),
            "p": round(float(p_vol), 4),
            "supported": h1,
        },
        "H2_forward_return": {
            "ret_extreme": round(
                float(ret_ok.loc[ret_ok["z"].abs() > Z_EXTREME, "fret"].mean()), 4
            ),
            "ret_rest": round(float(ret_ok.loc[ret_ok["z"].abs() <= Z_EXTREME, "fret"].mean()), 4),
            "t": round(float(t_ret), 2),
            "spearman_ic_signed": round(float(ic), 3),
            "supported": bool(abs(t_ret) > 2),
        },
        "descriptive_fwd_maxdd": {
            "dd_extreme": round(float(frame.loc[extreme, "fdd"].mean()), 4),
            "dd_rest": round(float(frame.loc[~extreme, "fdd"].mean()), 4),
        },
    }
    OUT.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
