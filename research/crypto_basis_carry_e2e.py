"""Spot-perp cash-and-carry (backlog qs-m2w) — delta-neutral funding collection, gated.

PREREGISTERED HYPOTHESIS: long spot + short perp (1x each leg) is delta-neutral
and collects funding when positive. Per symbol the daily carry return is
``spot_ret - perp_ret + funding_day`` (short perp RECEIVES positive funding);
compounding it gives a synthetic carry total-return index per symbol, and the
strategy is LONG-ONLY in that synthetic space: hold the top-25% of names by
trailing 7d mean annualized funding, only where that trailing funding is
positive (no reason to pay to be delta-neutral), weekly rebalance. n_trials=2
(the positive-funding filter on/off was a considered design choice).

Cost basis: each unit of synthetic turnover trades BOTH legs, so the fee is
2x the measured crypto.spot central one-way cost — passed explicitly.

Crisis windows are mandatory (2021-05, 2022): cash-and-carry is short-crowding —
its blow-up mode is a funding flip + basis dislocation exactly there. The
harness's purged walk-forward tests only the back half of the sample (2023-04→),
so those windows are reported from a full-sample causal replication (same
signal, one-bar shift, same two-leg fee), labeled as diagnostics, not OOS.

Venue basis risk: history is Binance while default execution is OKX — funding
levels differ across venues (documented in config/data_contracts/crypto_funding.yaml,
reconciled against Deribit in research/crypto_funding_reconcile.py).

Run:  uv run python research/crypto_basis_carry_e2e.py
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.report import format_report
from quant.core.cost_model import cost_bps
from quant.core.market_structure import TradeMode
from quant.data.funding import (
    annualized_funding,
    daily_funding_sum,
    load_funding,
    load_klines_close,
)
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

ROOT = Path("data/funding")
LEDGER = LedgerRoot.canonical()
FAMILY = "crypto_basis_carry"
LOOKBACK = 7
FRAC = 0.25
HOLD = 7

CRISIS_WINDOWS = {
    "2021-05 cascade": ("2021-05-01", "2021-06-30"),
    "2022 full (LUNA+FTX)": ("2022-01-01", "2022-12-31"),
    "2022-05 LUNA": ("2022-05-01", "2022-05-31"),
    "2022-11 FTX": ("2022-11-01", "2022-11-30"),
}


def carry_index(spot: pd.DataFrame, perp: pd.DataFrame, funding_day: pd.DataFrame) -> pd.DataFrame:
    """Synthetic per-symbol total-return index of the 1x long-spot / 1x short-perp pair."""
    idx = spot.index.intersection(perp.index)
    cols = spot.columns.intersection(perp.columns)
    spot_ret = spot.loc[idx, cols].pct_change(fill_method=None)
    perp_ret = perp.loc[idx, cols].pct_change(fill_method=None)
    fday = funding_day.reindex(index=idx, columns=cols).fillna(0.0)
    carry_ret = (spot_ret - perp_ret + fday).where(spot_ret.notna() & perp_ret.notna())
    return (1 + carry_ret.fillna(0.0)).cumprod().where(carry_ret.notna().cummax())


def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close, fund = bundle["close"], bundle["funding_ann"]
    exp_funding = fund.rolling(LOOKBACK, min_periods=max(2, LOOKBACK // 2)).mean()
    score = exp_funding.where(close.notna()).where(exp_funding > 0)  # collect-only
    n = score.notna().sum(axis=1)
    k = (n * FRAC).clip(lower=1).astype(int)
    long = score.rank(axis=1, ascending=False).le(k, axis=0).astype(float)
    w = long.div(long.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    keep = pd.Series(np.arange(len(w)) % HOLD == 0, index=w.index)
    return w.where(keep, np.nan).ffill().fillna(0.0)


def main() -> None:
    funding = load_funding(ROOT)
    perp = load_klines_close(ROOT, plane="um")
    spot = load_klines_close(ROOT, plane="spot")
    fday = daily_funding_sum(funding)
    index = carry_index(spot, perp, fday)
    fund_ann = annualized_funding(funding).reindex(index.index).astype(float)
    cols = index.columns.intersection(fund_ann.columns)
    index, fund_ann = index[cols], fund_ann[cols]
    print(
        f"carry-index panel: {index.shape[0]} days x {index.shape[1]} symbols "
        f"({index.index.min().date()} -> {index.index.max().date()})"
    )

    two_leg_fee = 2.0 * cost_bps("crypto.spot", "central")
    res = run_experiment(
        signal,
        {"close": index, "funding_ann": fund_ann},
        family=FAMILY,
        lookback=LOOKBACK,
        holding=HOLD,
        n_trials=2,  # preregistered: positive-funding filter was a considered choice
        ledger_root=LEDGER,
        market="crypto.spot",
        declared_mode=TradeMode.LONG_ONLY,
        fee_bps=two_leg_fee,  # both legs trade on every synthetic rebalance
        exp_id="crypto_basis_carry",
    )
    print(format_report(res))
    print(f"    two-leg fee basis: {two_leg_fee:.1f} bps one-way")
    # crisis diagnostics: full-sample causal replication (harness OOS = back half only)
    w = signal({"close": index, "funding_ann": fund_ann}).shift(1).fillna(0.0)
    rets = index.pct_change(fill_method=None)
    diag = ((w * rets).sum(axis=1) - w.diff().abs().sum(axis=1) * two_leg_fee / 1e4).dropna()
    print("    crisis windows (full-sample causal replication, NOT OOS):")
    for name, (a, b) in CRISIS_WINDOWS.items():
        seg = diag.loc[a:b]
        msg = f"{100 * ((1 + seg).prod() - 1):+.1f}% ({len(seg)}d)" if len(seg) else "no data"
        print(f"    {name}: {msg}")


if __name__ == "__main__":
    main()
