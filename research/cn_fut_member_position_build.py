"""CN futures **member positioning** — build the book's daily returns on fornax. Pre-registered.

    ssh chi-chenheng 'cd ~/workspace/zc/quant && PYTHONPATH=src \
      ~/miniconda3/envs/zc/bin/python -' < research/cn_fut_member_position_build.py

This script only *builds* the return stream. The verdict is passed on the local machine by
``research/cn_fut_member_position_e2e.py``, because fornax's checkout predates the financing charge
(#613) and the arms/control discipline (#614) — running the gate there would judge with an older
gate. Heavy data stays on the borrowed machine; a few thousand floats come home.

Why this layer, and why now
---------------------------
``~/dataset/cn_futures/member_rank`` holds **21.5 years** of per-contract, per-broker position
ranks — 2M rows a year, three rank types (volume, long open interest, short open interest), with
the position size and its daily change. Nothing in 387 ledger rows has ever touched it. The
measured inventory (``research/jqdata_inventory.json``) puts its ceiling at
``breakeven_sharpe(21.5y, 1 trial) = 0.355``, which is the lowest bar of any layer we hold — the
same arithmetic that killed the IB futures axis (bar 1.285) makes this one worth asking.

The economic claim is not "positioning data is magic". It is narrower: **CN futures exchanges
publish, daily, which brokers hold the largest long and short open interest**, and those brokers'
books are dominated by institutional and proprietary flow rather than retail. If that flow is
informed, its aggregate net tilt should lead returns.

The pre-registration, fixed before the first number was seen
------------------------------------------------------------
* **Universe** — products from ``cn_futures_panel``'s existing liquidity filter, unchanged. No
  re-selection: picking products after seeing results is the hidden search dimension §6d warns of.
* **Signal** — per product per day, ``net = sum(long-rank indicator) - sum(short-rank indicator)``
  over the ranked members, divided by open interest. Cross-sectionally ranked, lagged one day.
* **Book** — long the top third, short the bottom third, dollar-neutral, gross 1.0, **weights held
  21 bars** (sampled every 21st bar and held, so "monthly" is a property of the weights and not a
  hint to the engine — the trap that cost 0.19 Sharpe in §6f).
* **Direction** — **follow the members** (long where net positioning is most long). Declared in
  advance. The negation is built too, but it is a **sign check**, not a second candidate: if the
  premium is real the mirror must be symmetrically negative, and if both are positive the signal is
  picking up something other than direction.
* **Cost** — 5bps per unit turnover, the same tier the CN futures carry work used, so the two are
  comparable without re-arguing costs.

Nothing here is swept. One signal, one direction, one holding period.
"""

from __future__ import annotations

import glob
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

DS = os.environ.get("CN_DATASET", "/home/chenheng/dataset")
OUT = (
    Path.home() / "workspace" / "zc" / "quant" / "research" / "cn_fut_member_position_returns.json"
)
HOLD_BARS = 21
FEE_BPS = 5.0
SINCE = "2005-01-01"

#: The exchanges label these three rank tables; only the open-interest ones carry a direction.
LONG_RANK = "持买单量排名"
SHORT_RANK = "持卖单量排名"


def member_net_ratio() -> pd.DataFrame:
    """Per product per day: (long member OI - short member OI) / total OI, from the rank tables."""
    frames: list[pd.DataFrame] = []
    for f in sorted(glob.glob(f"{DS}/cn_futures/member_rank/*.parquet")):
        d = pd.read_parquet(f, columns=["day", "underlying_code", "rank_type", "indicator"])
        d = d[d["rank_type"].isin([LONG_RANK, SHORT_RANK])]
        if d.empty:
            continue
        d["signed"] = np.where(d["rank_type"] == LONG_RANK, d["indicator"], -d["indicator"])
        g = d.groupby(["day", "underlying_code"]).agg(
            net=("signed", "sum"), gross=("indicator", "sum")
        )
        frames.append(g.reset_index())
    if not frames:
        raise SystemExit("no member_rank data found")
    allrows = pd.concat(frames, ignore_index=True)
    allrows["ratio"] = allrows["net"] / allrows["gross"].replace(0.0, np.nan)
    wide = allrows.pivot_table(index="day", columns="underlying_code", values="ratio")
    wide.index = pd.to_datetime(wide.index, utc=True)
    return wide.sort_index()


def main() -> None:
    from quant.data.crossasset import cn_futures_panel

    panel = cn_futures_panel(since=SINCE)
    close = panel["close"]
    print(
        f"panel: {close.shape[1]} products x {len(close)} days, {close.index[0].date()} .. {close.index[-1].date()}"
    )

    ratio = member_net_ratio()
    print(
        f"member_rank: {ratio.shape[1]} products x {len(ratio)} days, {ratio.index[0].date()} .. {ratio.index[-1].date()}"
    )

    common = sorted(set(close.columns) & set(ratio.columns))
    print(f"products in BOTH panel and member_rank: {len(common)}")
    if len(common) < 9:
        raise SystemExit(f"only {len(common)} overlapping products — too few for a tercile book")

    close = close[common]
    ratio = ratio.reindex(close.index)[common]
    rets = close.pct_change()

    # cross-sectional rank of the positioning tilt, lagged one day
    ranks = ratio.rank(axis=1, pct=True)
    n_avail = ratio.notna().sum(axis=1)
    long = (ranks >= 2.0 / 3.0).astype(float)
    short = (ranks <= 1.0 / 3.0).astype(float)
    nl = long.sum(axis=1).replace(0, np.nan)
    ns = short.sum(axis=1).replace(0, np.nan)
    w = long.div(nl, axis=0) - short.div(ns, axis=0)
    w = w.where(ratio.notna(), 0.0).fillna(0.0)
    # monthly is a property of the WEIGHTS, not a hint to the engine
    w = w.iloc[::HOLD_BARS].reindex(w.index).ffill().fillna(0.0).shift(1).fillna(0.0)

    def book(weights: pd.DataFrame) -> pd.Series:
        gross = (weights * rets.fillna(0.0)).sum(axis=1)
        turn = weights.diff().abs().sum(axis=1).fillna(0.0)
        return (gross - turn * FEE_BPS / 1e4).replace([np.inf, -np.inf], np.nan).dropna()

    follow = book(w)
    mirror = book(-w)

    def stats(s: pd.Series) -> dict[str, float]:
        v = float(s.std(ddof=1) * np.sqrt(243))
        return {
            "n": len(s),
            "ann_return": float(s.mean() * 243),
            "ann_vol": v,
            "sharpe": float(s.mean() * 243 / v) if v > 0 else float("nan"),
        }

    print(f"\nfollow-the-members : {stats(follow)}")
    print(f"mirror (sign check): {stats(mirror)}")
    print(f"mean coverage: {float(n_avail.mean()):.1f} products/day")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(
        json.dumps(
            {
                "products": common,
                "hold_bars": HOLD_BARS,
                "fee_bps": FEE_BPS,
                "mean_products_per_day": float(n_avail.mean()),
                "turnover_ann": float(w.diff().abs().sum(axis=1).mean() * 243),
                "follow": {
                    "dates": [str(d.date()) for d in follow.index],
                    "returns": follow.tolist(),
                },
                "mirror": {"returns": mirror.tolist()},
                "stats": {"follow": stats(follow), "mirror": stats(mirror)},
            },
            default=str,
        )
    )
    print(f"\nwrote {OUT}")


if __name__ == "__main__":
    main()
