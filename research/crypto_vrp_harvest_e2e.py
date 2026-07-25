"""Crypto VRP *harvest* diagnostic — how big is the insurance premium, how fat the tail?

Companion to ``research/crypto_vrp_e2e.py``. That script asks the *timing* question
("hold spot while VRP is healthy") and runs it through the gated harness — variants
REJECT (short DVOL sample, high correlation to spot beta). This script asks the
*other* half of the user's question directly: **is there a sell-side edge at all
— can you be the insurance company?**

It measures the naked short-variance carry (``quant.macro.indicators.short_variance_carry``):
each day you sell 1-day variance at yesterday's DVOL and pay today's realized squared
return. Cumulated, that is the option-seller's equity path with the spot delta stripped
out. We quantify:

  * the premium's size (mean daily carry, % of days positive, annualized Sharpe),
  * its LEFT TAIL — worst day, worst week, max drawdown of the seller's equity, and
    the named crypto crash windows (2021-05 cascade, 2022 LUNA, 2022 FTX),
  * how many months of collected rent a single crash erases,
  * BTC↔ETH carry correlation (qs-y1na.7 — second underlier only helps if not ~1.0).

This is a DIAGNOSTIC, not a gated backtest, and it is deliberately NOT routed through
``run_experiment``: a short-variance carry is not a spot-weight strategy, and harvesting
it for real needs an option chain + delta hedging that this framework does not yet have
(that is Path B — see docs/superpowers/specs/2026-07-22-crypto-options-book-design.md).
Reporting it as a tradable Sharpe would be dishonest. What it honestly shows is whether
the premium exists and what shape its blow-up takes — the input to deciding whether the
Path B build is worth it.

    uv run python research/crypto_vrp_harvest_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.macro.indicators import short_variance_carry

START = datetime(2021, 1, 1, tzinfo=UTC)  # DVOL history starts 2021-03
PPY = 365  # crypto trades 365 d/yr
ASSETS: dict[str, tuple[str, str]] = {
    "BTC": ("BTC", "DVOL_BTC"),
    "ETH": ("ETH", "DVOL_ETH"),
}

# Named crypto stress windows — a short-vol book is exactly what dies here, so the
# diagnostic is not honest without them (mirrors crypto_funding_carry_e2e.py).
CRISIS_WINDOWS = {
    "2021-05 cascade": ("2021-05-01", "2021-06-30"),
    "2022-05 LUNA": ("2022-05-01", "2022-05-31"),
    "2022-11 FTX": ("2022-11-01", "2022-11-30"),
    "2022 full": ("2022-01-01", "2022-12-31"),
}


def _bundle(spot_id: str, dvol_id: str) -> pd.DataFrame:
    store = MacroStore(root="market_data/macro")
    return (
        macro_panel([spot_id, dvol_id], START, datetime.now(tz=UTC), store=store).ffill().dropna()
    )


def _max_drawdown(equity: pd.Series) -> float:
    peak = equity.cummax()
    return float((equity - peak).min())


def _report_asset(asset: str, spot_id: str, dvol_id: str) -> pd.Series:
    panel = _bundle(spot_id, dvol_id)
    close = panel[spot_id]
    dvol = panel[dvol_id]
    rets = close.pct_change(fill_method=None)
    carry = short_variance_carry(rets, dvol, periods_per_year=PPY).dropna()
    equity = carry.cumsum()  # seller's variance-PnL path (return^2 units)

    n = len(carry)
    ann = (
        float(carry.mean() / carry.std(ddof=0) * np.sqrt(PPY))
        if carry.std(ddof=0)
        else float("nan")
    )
    print(
        f"\n=== {asset} short-variance carry: {n} days "
        f"{carry.index[0].date()} -> {carry.index[-1].date()} ===\n"
    )
    print("--- premium (are you paid to sell insurance?) ---")
    print(f"  mean daily carry   {carry.mean():+.2e}  (variance/day)")
    print(f"  days positive      {(carry > 0).mean():.1%}")
    print(f"  annualized Sharpe  {ann:+.2f}   (naked, no hedge, pre-cost — an UPPER bound)")
    print(f"  cumulative carry   {equity.iloc[-1]:+.4f}")

    print("\n--- the left tail (what one crash does) ---")
    worst_day = carry.min()
    worst_week = carry.rolling(5).sum().min()
    mdd = _max_drawdown(equity)
    months_erased = (
        float(-worst_day / (carry[carry > 0].mean() * 21)) if carry.mean() else float("nan")
    )
    print(f"  worst single day   {worst_day:+.4f}  on {carry.idxmin().date()}")
    print(f"  worst 5-day        {worst_week:+.4f}")
    print(f"  max drawdown (eq)  {mdd:+.4f}")
    print(f"  one worst day ≈ erases {months_erased:.1f} months of collected rent")

    print("\n--- crisis windows (short-vol book dies here) ---")
    for name, (a, b) in CRISIS_WINDOWS.items():
        seg = carry.loc[a:b]
        if len(seg) == 0:
            print(f"  {name:16} no data")
            continue
        print(f"  {name:16} carry {seg.sum():+.4f}  ({len(seg)}d, worst day {seg.min():+.4f})")
    return carry


def main() -> None:
    carries: dict[str, pd.Series] = {}
    for asset, (spot_id, dvol_id) in ASSETS.items():
        carries[asset] = _report_asset(asset, spot_id, dvol_id)

    aligned = pd.concat([carries["BTC"], carries["ETH"]], axis=1, keys=["BTC", "ETH"]).dropna()
    corr = float(aligned.corr().iloc[0, 1]) if len(aligned) >= 30 else float("nan")
    print(f"\n=== BTC↔ETH naked-carry correlation ===\n  corr {corr:+.2f}  (n={len(aligned)})")
    print(
        "\nRead: a positive drift you keep in calm months, punctured by sharp negative"
        "\nspikes in every named crash — the textbook 'collect rent, blow up' short-vol"
        "\npayoff. The naked Sharpe is an UPPER bound (no bid/ask, no margin, no gap-through"
        "\nrisk, no delta hedge slippage). Whether the real, chain-traded, hedged version"
        "\nclears the double gate is the Path B question, not something this proxy settles."
        "\nIf BTC↔ETH carry corr is high, a second underlier does not diversify the blow-up."
    )


if __name__ == "__main__":
    main()
