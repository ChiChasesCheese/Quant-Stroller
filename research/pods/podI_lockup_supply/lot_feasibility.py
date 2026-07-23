"""Can a <$0.5M book actually hold the zz1000 basket the screen is measured on?

The first pass at this question was answered by arithmetic alone — "one lot of each name costs
more than the whole book, therefore the edge is unreachable" — and that framing was wrong twice
over. The shortfall was ~2%, not a structural gap; and the claim "sampling noise swamps the edge"
was asserted without ever measuring the noise. This script measures it.

A-shares trade in 100-share lots, so an equal-weight book over N names is only implementable when
每只 budget = capital/N covers one lot of every name. What that constraint actually costs is not
the weight deviation itself but the **tracking error the rounding induces**, which is what has to
be compared against the screen's own edge (+0.586%/yr on 0.292%/yr TE, see ``excess_dsr.py``).

For each N it takes the N cheapest members (the most favourable selection), floors each position
to whole lots, and prices the resulting weight error against realized daily returns.

Run on fornax (data lives there)::

    CN_DATASET=~/dataset/cn_stock PYTHONPATH=src python research/pods/podI_lockup_supply/lot_feasibility.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

_CN_ENV = "CN_" + "DATASET"
CN_DATASET = Path(os.environ.get(_CN_ENV, str(Path.home() / "dataset" / "cn_stock")))
PRICE_DIR = CN_DATASET / "daily" / "price"
UNIVERSE = CN_DATASET / "index" / "components_zz1000.parquet"

LOT = 100  # A-share board lot
CAPITAL_USD = 500_000  # propshop ceiling (CLAUDE.md 资金规模)
USDCNY = 7.2
RETURN_START = "2021-01-01"  # ~5y of daily returns to price the weight error
GRID = (1000, 800, 500, 300, 200, 100)
HERE = Path(__file__).resolve().parent


def _members() -> list[str]:
    comp = pd.read_parquet(UNIVERSE)
    comp["date"] = pd.to_datetime(comp["date"])
    return list(comp[comp["date"] == comp["date"].max()]["code"].unique())


def _prices_and_returns(codes: list[str]) -> tuple[pd.Series, pd.DataFrame]:
    """Latest tradable close (for lot sizing) + back-adjusted daily returns (for the TE)."""
    last: dict[str, float] = {}
    rets: dict[str, pd.Series] = {}
    for code in codes:
        fp = PRICE_DIR / f"{code}.parquet"
        if not fp.exists():
            continue
        df = pd.read_parquet(fp, columns=["date", "close", "factor", "paused"]).dropna()
        df = df[df["paused"] == 0.0]
        if len(df) < 300:
            continue
        ts = pd.to_datetime(df["date"])
        last[code] = float(df["close"].iloc[-1])
        rets[code] = pd.Series((df["close"] * df["factor"]).to_numpy(), index=ts).pct_change(
            fill_method=None
        )
    r = pd.DataFrame(rets).loc[RETURN_START:]
    r = r.dropna(axis=1, thresh=int(0.8 * len(r)))
    return pd.Series({c: last[c] for c in r.columns}), r


def main() -> None:
    if not PRICE_DIR.exists():
        print(f"NO price dir at {PRICE_DIR} — this script is fornax-only.")
        return

    codes = _members()
    px, rets = _prices_and_returns(codes)
    lot_value = LOT * px
    capital = CAPITAL_USD * USDCNY
    ppy = 244

    out: dict[str, Any] = {
        "capital_cny": capital,
        "n_members_latest": len(codes),
        "n_with_return_history": len(px),
        "price_median": float(px.median()),
        "price_p90": float(px.quantile(0.9)),
        "share_price_above_equal_weight_budget_at_1000": float((px > capital / 1000 / LOT).mean()),
        "all_one_lot_cny_with_history": float(lot_value.sum()),
        "all_one_lot_share_of_capital": float(lot_value.sum() / capital),
        "grid": [],
    }

    print(
        f"names={len(px)} (of {len(codes)} members)  capital=CNY {capital:,.0f}  "
        f"all-1-lot=CNY {lot_value.sum():,.0f} ({100 * lot_value.sum() / capital:.1f}% of capital)"
    )
    print(f"price median {px.median():.2f}  p90 {px.quantile(0.9):.2f}")
    print(
        f"\n{'names':>6} {'budget/name':>12} {'affordable':>11} {'weight dev':>12} {'lot TE/yr':>11}"
    )
    for n in GRID:
        sub = px.sort_values().index[:n]
        lv, budget = lot_value[sub], capital / n
        lots = np.floor(budget / lv)
        held = lots * lv
        if held.sum() <= 0:
            continue
        w = held / held.sum()
        err = w - 1.0 / n
        te = float((rets[sub].fillna(0.0) @ err).std() * np.sqrt(ppy))
        row = {
            "n": n,
            "budget_per_name_cny": float(budget),
            "affordable_share": float((budget >= lv).mean()),
            "mean_relative_weight_deviation": float(err.abs().mean() * n),
            "lot_rounding_te_annual": te,
        }
        out["grid"].append(row)
        print(
            f"{n:>6} {budget:>12,.0f} {100 * row['affordable_share']:>10.1f}% "
            f"{100 * row['mean_relative_weight_deviation']:>11.1f}% {100 * te:>10.3f}%"
        )

    print("\nreference — the screen's own edge: +0.586%/yr on 0.292%/yr tracking error")
    path = HERE / "lot_feasibility.json"
    path.write_text(json.dumps(out, indent=2))
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
