"""Stocks + bonds + cash: does the crisis state help ALLOCATE, not just de-risk?

    uv run python research/crisis/multiasset_e2e.py

`attribution_e2e.py` established that on one index plus cash the crisis state is
a REJECT on Sortino — it loses to a 200-day moving average and to doing nothing.
The structural reason is that cash pays nothing in a crisis, so the only way to
win is timing, and these axes lead by roughly a year, which is far too coarse:
the published evidence (Greenwood-Shleifer-You, JFE 2019) is that price keeps
rising ~6 months and ~30% after such a signal fires.

An all-weather book does not have that problem, because it does not rely on
timing at all — it relies on a *second asset* that rises when equities fall. So
the better-posed question is whether the crisis state improves the **allocation
between** stocks and bonds rather than the exposure to stocks alone. That is a
genuinely different mechanism and deserves its own test rather than an assumption
either way.

The bond leg is constructed from the FRED 10-year constant-maturity yield with
the duration transform already reconciled against a bond ETF in
``research/bond_return_construction_recon.py`` (carry minus modified duration
times the yield change). It is not a traded series, and the honest caveat is that
it therefore has no bid-ask, no roll and no credit component — it flatters the
bond leg slightly, which biases *against* finding that the crisis state adds
anything, since a better bond leg is a stronger baseline.

**The stated failure criterion, fixed before the run:** if a crisis-tilted
allocation does not beat both static 60/40 and inverse-volatility risk parity on
Sortino, across a leave-one-decade-out check, the answer is that this factor does
not belong in the allocation either, and the campaign ends with a REJECT on both
framings rather than a search for a third.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from axes import fred, lake_root, warm_start
from crisis_e2e import price_axes

from quant.alpha.crisis import latched_state
from quant.alpha.crisis.composite import cash_ratio
from quant.alpha.crisis.exposure import ma200_exposure, metrics

OUT_DIR = Path(__file__).resolve().parent
TRADING_DAYS = 252
#: Modified duration of a 10-year constant-maturity Treasury. The reconciliation
#: script fitted ~17.5 for the 30-year against TLT; the 10-year point is roughly
#: half that. Not fitted here — a round, defensible constant.
DURATION_10Y = 8.5
COST_BPS = 5.0


def bond_total_return(root: Path) -> pd.Series:
    """Daily total return of a constant-maturity 10-year Treasury.

    ``carry - D * dy`` — the same transform the repo already reconciled against a
    bond ETF. The yield series is a daily constant-maturity quote, so this is a
    clean synthetic, not a tradable price: no roll, no spread, no credit.
    """
    y = fred(root, "DGS10").dropna()
    carry = y.shift(1) / (100.0 * TRADING_DAYS)
    duration = -DURATION_10Y * y.diff() / 100.0
    return (carry + duration).dropna().rename("bond_tr")


def cash_return(root: Path) -> pd.Series:
    """Daily 3-month bill return — what the cash leg actually earns.

    The single-asset study set this to zero as the conservative choice. Here it
    must be real, because a comparison between a bond leg and a cash leg that
    pays nothing is rigged in the bond leg's favour.
    """
    y = fred(root, "DTB3").dropna()
    return (y.shift(1) / (100.0 * TRADING_DAYS)).dropna().rename("cash_tr")


def _net(weights: pd.DataFrame, returns: pd.DataFrame, *, cost_bps: float = COST_BPS) -> pd.Series:
    """Portfolio return with one-bar lag and turnover costed."""
    w = weights.reindex(returns.index).ffill().fillna(0.0)
    lagged = w.shift(1).fillna(0.0)
    turnover = (w - w.shift(1)).abs().sum(axis=1).fillna(0.0)
    return (lagged * returns.fillna(0.0)).sum(axis=1) - turnover * (cost_bps / 1e4)


def main() -> None:
    root = lake_root()
    equity = pd.read_parquet(root / "indices" / "us_spx.parquet")
    equity["date"] = pd.to_datetime(equity["date"])
    spx = equity.set_index("date")["close"].astype("float64").dropna().sort_index()
    spx = spx[~spx.index.duplicated(keep="last")]
    if spx.index.tz is not None:
        spx.index = spx.index.tz_localize(None)

    bonds = bond_total_return(root)
    cash = cash_return(root)
    stock_ret = spx.pct_change(fill_method=None)

    components = price_axes(spx)
    start = max(warm_start(components, spx.index), bonds.index[0], cash.index[0])
    idx = spx.loc[start:].index
    returns = pd.DataFrame(
        {
            "stock": stock_ret.reindex(idx),
            "bond": bonds.reindex(idx).ffill(),
            "cash": cash.reindex(idx).ffill(),
        }
    ).dropna()
    idx = returns.index

    latched = latched_state(components, idx).reindex(idx).fillna(0.0)
    trend = ma200_exposure(spx).reindex(idx).ffill().fillna(0.0)
    crisis_cash = cash_ratio(latched, cap=0.6).reindex(idx).fillna(0.0)

    print(f"US: {idx[0].date()} → {idx[-1].date()}  n={len(idx)}")
    print(f"crisis latch on {float((latched > 0).mean()):.1%} of days\n")

    # inverse-volatility risk parity between the two risky legs
    vol = returns[["stock", "bond"]].rolling(63).std()
    inv = 1.0 / vol.replace(0.0, np.nan)
    rp = inv.div(inv.sum(axis=1), axis=0).fillna(0.5)

    policies: dict[str, pd.DataFrame] = {}
    policies["stock_only"] = pd.DataFrame({"stock": 1.0, "bond": 0.0, "cash": 0.0}, index=idx)
    policies["ma200_stock_cash"] = pd.DataFrame(
        {"stock": trend, "bond": 0.0, "cash": 1.0 - trend}, index=idx
    )
    policies["static_60_40"] = pd.DataFrame({"stock": 0.6, "bond": 0.4, "cash": 0.0}, index=idx)
    policies["risk_parity"] = pd.DataFrame(
        {"stock": rp["stock"], "bond": rp["bond"], "cash": 0.0}, index=idx
    )
    # The candidate: same 60/40 spine, but the crisis state moves equity weight
    # into BONDS (not cash), which is the all-weather mechanism rather than timing.
    tilt = crisis_cash.clip(0.0, 0.6)
    policies["crisis_tilt_60_40"] = pd.DataFrame(
        {"stock": 0.6 * (1.0 - tilt), "bond": 0.4 + 0.6 * tilt, "cash": 0.0}, index=idx
    )
    policies["crisis_tilt_rp"] = pd.DataFrame(
        {
            "stock": rp["stock"] * (1.0 - tilt),
            "bond": rp["bond"] + rp["stock"] * tilt,
            "cash": 0.0,
        },
        index=idx,
    )
    # control: the same tilt into CASH instead of bonds, to isolate whether any
    # benefit comes from the signal or merely from owning more duration.
    policies["crisis_tilt_to_cash"] = pd.DataFrame(
        {"stock": 0.6 * (1.0 - tilt), "bond": 0.4, "cash": 0.6 * tilt}, index=idx
    )

    rows = []
    nets = {}
    for name, weights in policies.items():
        net = _net(weights, returns)
        nets[name] = net
        rows.append({"policy": name} | metrics(net))
    table = pd.DataFrame(rows).set_index("policy")
    print("=== full sample ===")
    print(
        table[["cagr", "sharpe", "sortino", "calmar", "max_dd", "vol"]].to_string(
            float_format=lambda v: f"{v:.3f}"
        )
    )

    print("\n=== leave-one-decade-out (each decade scored by a rule fixed everywhere) ===")
    decades = sorted({d.year // 10 * 10 for d in idx})
    dec_rows = []
    for decade in decades:
        mask = (idx.year >= decade) & (idx.year < decade + 10)
        if mask.sum() < 500:
            continue
        row: dict[str, object] = {"decade": f"{decade}s", "n": int(mask.sum())}
        for name, net in nets.items():
            row[name] = metrics(net[mask])["sortino"]
        dec_rows.append(row)
    dec = pd.DataFrame(dec_rows)
    print(dec.to_string(index=False, float_format=lambda v: f"{v:.2f}"))

    print("\n=== verdict against the pre-declared criterion ===")
    cand, base_a, base_b = "crisis_tilt_60_40", "static_60_40", "risk_parity"
    beats_a = int((dec[cand] > dec[base_a]).sum())
    beats_b = int((dec[cand] > dec[base_b]).sum())
    n_dec = len(dec)
    print(
        f"  {cand} Sortino {table.loc[cand, 'sortino']:.3f}"
        f"  vs {base_a} {table.loc[base_a, 'sortino']:.3f}"
        f"  vs {base_b} {table.loc[base_b, 'sortino']:.3f}"
    )
    print(f"  beats {base_a} in {beats_a}/{n_dec} decades, {base_b} in {beats_b}/{n_dec}")
    print(
        f"  control (tilt to cash instead of bonds) Sortino "
        f"{table.loc['crisis_tilt_to_cash', 'sortino']:.3f}"
    )
    passed = (
        table.loc[cand, "sortino"] > table.loc[base_a, "sortino"]
        and table.loc[cand, "sortino"] > table.loc[base_b, "sortino"]
        and beats_a > n_dec / 2
        and beats_b > n_dec / 2
    )
    print(f"  ⇒ {'PASS' if passed else 'REJECT'} on the pre-declared criterion")

    payload = {
        "window": [str(idx[0].date()), str(idx[-1].date())],
        "n_obs": len(idx),
        "latch_on_rate": float((latched > 0).mean()),
        "full_sample": table.reset_index().replace({np.nan: None}).to_dict(orient="records"),
        "by_decade": dec.replace({np.nan: None}).to_dict(orient="records"),
        "verdict": "PASS" if passed else "REJECT",
    }
    out = OUT_DIR / "crisis_multiasset_results.json"
    out.write_text(json.dumps(payload, indent=1, default=str))
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
