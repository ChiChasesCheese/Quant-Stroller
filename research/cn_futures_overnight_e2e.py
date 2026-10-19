"""qs-e80m: is "hold China index futures only overnight" tradable?

The global decomposition (``research/overnight_global_e2e.py``) found the video's China claim
holds: the A-share indices lose overnight (T+1) while the T+0 index futures earn overnight
(IF +3.9 bp/day overnight vs -0.9 intraday on the same dates as the CSI300's -6.3 / +8.0).
A nightly round trip on CFFEX index futures is not a same-day close, so the exchange fee is the
low 0.23 bp/side tier; break-even is ~2.0-2.8 bp/side. This tests it.

Predeclared (before any net result was computed):
* instruments IF / IH / IC / IM, each day the dated contract with the largest PRIOR-day open
  interest; overnight = that contract's open / its own prior close (no roll jumps);
* strategy: long at the close, flat at the next open; daily net return = overnight - 2c;
* buy-and-hold control: the same contracts close-to-close, paying 2c on each roll day;
* cost c per side: 1.0 bp central (0.23 bp fee + ~1 tick), 2.0 bp stress;
* arms: equal-weight basket of the varieties live that day, and IF alone (the longest);
  n_trials = 4 (2 arms x 2 costs), family ``cn_futures_overnight``.

``run_experiment`` prices close-to-close weight panels, so each arm is fed as a synthetic asset
whose close compounds the NET overnight return (costs embedded, ``fee_bps=0``) and held at weight
1 — the truncation gate is trivially satisfied by a constant weight; the information is in the
DSR, the folds and the control comparison.

Usage (fornax)::

    PYTHONPATH=src python research/cn_futures_overnight_e2e.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from overnight_global_e2e import _dominant_futures

OUT = Path(__file__).resolve().parent / "cn_futures_overnight_results.json"
FAMILY = "cn_futures_overnight"
N_TRIALS = 4
VARIETIES = ("IF", "IH", "IC", "IM")


def _stats(r: pd.Series) -> dict[str, float]:
    r = r.dropna()
    eq = (1 + r).cumprod()
    yrs = len(r) / 252
    return {
        "sharpe": float(r.mean() / r.std() * np.sqrt(252)),
        "cagr": float(eq.iloc[-1] ** (1 / yrs) - 1),
        "maxdd": float((eq / eq.cummax() - 1).min()),
        "vol": float(r.std() * np.sqrt(252)),
        "n": len(r),
    }


def main() -> None:
    from quant.experiment.harness import run_experiment
    from quant.experiment.ledger import LedgerRoot

    legs = {v: _dominant_futures(v) for v in VARIETIES}
    idx = sorted(set().union(*(set(x.index) for x in legs.values())))
    cal = pd.DatetimeIndex(idx)
    on = pd.DataFrame({v: legs[v]["on"] for v in VARIETIES}).reindex(cal)
    cc = pd.DataFrame({v: legs[v]["cc"] for v in VARIETIES}).reindex(cal)
    roll = (
        pd.DataFrame(
            {v: (legs[v]["code"] != legs[v]["code"].shift(1)).astype(float) for v in VARIETIES}
        )
        .reindex(cal)
        .fillna(0.0)
    )

    report: dict[str, Any] = {"family": FAMILY, "n_trials": N_TRIALS, "arms": {}}
    for c in (1.0, 2.0):
        cost = c / 1e4
        net_on = on - 2 * cost
        bh = cc - roll * 2 * cost
        for arm, cols in (("basket", list(VARIETIES)), ("IF", ["IF"])):
            r_on = net_on[cols].mean(axis=1, skipna=True).dropna()
            r_bh = bh[cols].mean(axis=1, skipna=True).dropna()
            yearly = (1 + r_on).groupby(r_on.index.year).prod() - 1
            sub = {
                lab: _stats(r_on.loc[a:b])
                for lab, a, b in (
                    ("2010-2014", "2010", "2014"),
                    ("2015-2019", "2015", "2019"),
                    ("2020-2026", "2020", "2026"),
                )
                if len(r_on.loc[a:b]) > 60
            }
            synth = pd.DataFrame({"OVN": (1 + r_on).cumprod()})

            def hold(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
                return pd.DataFrame(1.0, index=b["close"].index, columns=b["close"].columns)

            res = run_experiment(
                hold,
                {"close": synth},
                family=FAMILY,
                lookback=21,
                holding=1,
                n_trials=N_TRIALS,
                ledger_root=LedgerRoot.canonical(),
                fee_bps=0.0,
                # futures are margin-funded: the collateral earns the risk-free rate and the futures
                # price already embeds carry, so an excess-return series owes no financing charge
                financing_rate=0.0,
                exp_id=f"{FAMILY}__{arm}__c{int(c)}",
            )
            gates = {g.name: f"{g.severity.value}: {g.message}" for g in res.gates}
            key = f"{arm}__{c:.0f}bp"
            report["arms"][key] = {
                "overnight_net": _stats(r_on),
                "buy_hold_net": _stats(r_bh),
                "subperiods": sub,
                "yearly": {int(k): round(float(v), 4) for k, v in yearly.items()},
                "verdict": res.verdict,
                "oos_sharpe": res.sharpe,
                "gates": gates,
            }
            o, h = report["arms"][key]["overnight_net"], report["arms"][key]["buy_hold_net"]
            print(
                f"{key:12s} overnight net Sharpe {o['sharpe']:+.2f} CAGR {o['cagr']:+.1%} "
                f"MaxDD {o['maxdd']:.0%} | buy&hold {h['sharpe']:+.2f} {h['cagr']:+.1%} "
                f"{h['maxdd']:.0%} | {res.verdict} OOS {res.sharpe:+.2f}",
                flush=True,
            )
            for k, v in gates.items():
                print("    ", k, v)
            print("     sub:", {k: round(v["sharpe"], 2) for k, v in sub.items()})
    OUT.write_text(json.dumps(report, indent=1, default=str))
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
