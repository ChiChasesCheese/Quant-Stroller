"""Grade podI's lockup screen on the quantity a screen should be graded on.

``eval.py`` ran the harness gates against the **book** Sharpe (0.19) and, correctly, got a
``deflated_sharpe`` FAIL. But a negative screen holds the same basket minus a few names, so its
book series is ~1.00 correlated with the basket and its bare Sharpe is almost entirely the
microcap beta it inherits — the gate graded the wrong series. The deployable claim is the
**excess over the un-screened equal-weight basket**, and ``eval.py`` reported that excess Sharpe
(1.996) without ever charging it the multiple-testing haircut it owes.

This script closes that gap with measured — not assumed — inputs. The orchestrator's first pass
used a normal approximation (skew=0, kurt=3); the excess of a screen is plausibly fat-tailed and
left-skewed (it sits out a handful of crash names), which would *lower* the probability. Here the
real series is rebuilt and handed to the repo's own ``deflated_sharpe_gate``, so skew/kurtosis come
from the data rather than from an assumption.

It also answers the question a Sharpe cannot: **how much money is this**. A 2.0 excess Sharpe on a
0.4%/yr tracking error is a very different proposition from the same Sharpe on 5%/yr.

Run on fornax (data lives there)::

    CN_DATASET=~/dataset/cn_stock PYTHONPATH=src python research/pods/podI_lockup_supply/excess_dsr.py
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent


def _load_eval() -> Any:
    spec = importlib.util.spec_from_file_location("podI_eval", HERE / "eval.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["podI_eval"] = mod
    spec.loader.exec_module(mod)
    return mod


def _stats(r: pd.Series, ppy: int) -> dict[str, float | int]:
    r = r.dropna()
    eq = (1.0 + r).cumprod()
    return {
        "n_obs": len(r),
        "ann_return": float((1.0 + r.mean()) ** ppy - 1.0),
        "ann_vol": float(r.std() * np.sqrt(ppy)),
        "sharpe": float(r.mean() / r.std() * np.sqrt(ppy)) if r.std() > 0 else float("nan"),
        "skew": float(r.skew()),
        "excess_kurtosis": float(r.kurt()),
        "max_dd": float((eq / eq.cummax() - 1.0).min()),
        "worst_day": float(r.min()),
        "hit_rate": float((r > 0).mean()),
    }


def main() -> None:
    ev = _load_eval()
    from quant.core.clock import daily_periods_per_year
    from quant.experiment.gates import deflated_sharpe_gate

    if not ev.LOCKED_DIR.exists():
        print(f"NO locked_shares at {ev.LOCKED_DIR} — this script is fornax-only.")
        return

    ppy = daily_periods_per_year("XSHG")
    locked = ev._locked_frame()
    events = ev.lockup_events(locked, prefer=ev.RATE_PREF, winsor=ev.RATE_WINSOR)
    events_rate1 = ev.lockup_events(locked, prefer="rate1", winsor=1.0)
    close, at_limit = ev._load_fornax("zz1000")

    codes = list(close.columns)
    dates = pd.DatetimeIndex(close.index)
    unlock = ev.unlock_matrix(ev._align_codes(events, codes), dates, codes)
    unlock_r1 = ev.unlock_matrix(ev._align_codes(events_rate1, codes), dates, codes)
    bundle: dict[str, pd.DataFrame] = {
        "close": close,
        "at_limit": at_limit,
        "pressure_ahead": ev.window_pressure(unlock, window=ev.AHEAD_WINDOW, direction="ahead"),
        "pressure_pre": ev.window_pressure(unlock, window=ev.PRE_WINDOW, direction="ahead"),
        "pressure_long": ev.window_pressure(unlock, window=ev.LONG_WINDOW, direction="ahead"),
        "pressure_rate1": ev.window_pressure(unlock_r1, window=ev.AHEAD_WINDOW, direction="ahead"),
        **{
            f"pressure_post_{k}": ev.window_pressure(unlock, window=k, direction="behind")
            for k in ev.POST_K_GRID
        },
    }

    print("== rebuilding EW basket and the pre-registered avoid_screen headline ==")
    ew = ev._ew_arm(bundle, ppy, "excessdsr")
    head = ev._run(
        lambda b: ev.avoid_screen_weights(b, threshold=ev.THRESH_HEAD),
        bundle,
        market=ev.MARKET,
        fee_bps=None,
        cost_scenario=ev.COST_SCENARIO,
        exp_id="podI_excessdsr_avoid_screen",
    )

    ew_oos = ew.detail["oos_returns"]
    bk_oos = head.detail["oos_returns"]
    common = bk_oos.index.intersection(ew_oos.index)
    excess = (bk_oos.reindex(common) - ew_oos.reindex(common)).dropna()

    out: dict[str, Any] = {
        "ppy": int(ppy),
        "threshold": float(ev.THRESH_HEAD),
        "ahead_window": int(ev.AHEAD_WINDOW),
        "book": _stats(bk_oos, ppy),
        "ew_basket": _stats(ew_oos, ppy),
        "excess": _stats(excess, ppy),
        "corr_book_vs_ew": float(bk_oos.reindex(common).corr(ew_oos.reindex(common))),
        "corr_excess_vs_ew": float(excess.corr(ew_oos.reindex(excess.index))),
    }

    # The haircut the excess owes. 42 = this pod's own sweep; 84 = the ledger's family-union
    # effective count (zz1000 + hs300 both charged to cn_lockup_supply).
    out["dsr_on_excess"] = {}
    for nt in (42, 84):
        g = deflated_sharpe_gate(excess, nt, periods_per_year=ppy)
        out["dsr_on_excess"][str(nt)] = {
            "severity": g.severity.value,
            "message": g.message,
            "detail": g.detail,
        }
    g_book = deflated_sharpe_gate(bk_oos, 84, periods_per_year=ppy)
    out["dsr_on_book_for_contrast"] = {
        "severity": g_book.severity.value,
        "message": g_book.message,
        "detail": g_book.detail,
    }

    path = HERE / "excess_dsr.json"
    path.write_text(json.dumps(out, indent=2, default=str))
    print(json.dumps(out, indent=2, default=str))
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
