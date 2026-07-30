"""Crypto VRP timing on BTC/ETH via Deribit DVOL — does the "crypto VIX" de-risk?

The equity VRP story, ported to crypto now that DVOL is committed: crypto VRP =
implied variance ``(DVOL/100)^2`` minus trailing realized variance. Premise
(same insurance-seller logic): hold the underlier while option sellers are paid
more than subsequently-realized risk (VRP>0), go to cash when realized overtakes
implied.

Short sample (DVOL starts 2021-03) so the deflated-Sharpe gate is hard by
construction — reported honestly. Through the gated harness + 2022 crypto-winter
breakdown vs buy-and-hold. Weights contemporaneous; engine lags one bar.

ETH extension (qs-y1na.7): same timing variants on ETH + DVOL_ETH, plus spot /
strategy correlation vs BTC (dispersion only matters if the second sleeve is not
~1.0 beta to the first).

    uv run python research/crypto_vrp_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import numpy as np
import pandas as pd

from quant.backtest.regime import regime_breakdown
from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.macro.indicators import realized_variance, rolling_z, variance_risk_premium

START = datetime(2021, 1, 1, tzinfo=UTC)  # DVOL history starts 2021-03
LEDGER = LedgerRoot.canonical()
ASSETS: dict[str, tuple[str, str]] = {
    "BTC": ("BTC", "DVOL_BTC"),
    "ETH": ("ETH", "DVOL_ETH"),
}


def _bundle(spot_id: str, dvol_id: str) -> dict[str, pd.DataFrame]:
    store = MacroStore(root="market_data/macro")
    panel = (
        macro_panel([spot_id, dvol_id], START, datetime.now(tz=UTC), store=store).ffill().dropna()
    )
    return {"close": panel[[spot_id]], "dvol": panel[[dvol_id]]}


def _vrp(b: dict[str, pd.DataFrame], spot_id: str, dvol_id: str) -> pd.Series:
    close = b["close"][spot_id]
    dvol = b["dvol"][dvol_id].reindex(close.index)
    rvar = realized_variance(close.pct_change(fill_method=None), window=21, periods_per_year=365)
    return variance_risk_premium(dvol, rvar)


def _wrap(sig: pd.Series, b: dict[str, pd.DataFrame], spot_id: str) -> pd.DataFrame:
    return pd.DataFrame({spot_id: sig}).reindex(b["close"].index).fillna(0.0)


def _variants(spot_id: str, dvol_id: str) -> dict[str, Any]:
    def vrp_positive(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return _wrap((_vrp(b, spot_id, dvol_id) > 0).astype(float), b, spot_id)

    def vrp_z(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return _wrap(
            (rolling_z(_vrp(b, spot_id, dvol_id), window=126) > -1.0).astype(float), b, spot_id
        )

    def buy_hold(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return pd.DataFrame(1.0, index=b["close"].index, columns=[spot_id])

    return {"vrp>0": vrp_positive, "vrp_z>-1": vrp_z, "buy_hold": buy_hold}


def _run_asset(asset: str, spot_id: str, dvol_id: str) -> dict[str, Any]:
    b = _bundle(spot_id, dvol_id)
    print(
        f"\n=== {asset}+{dvol_id} sample: {len(b['close'])} days "
        f"{b['close'].index[0].date()} -> {b['close'].index[-1].date()} ===\n"
    )
    variants = _variants(spot_id, dvol_id)
    # Two timing rules searched; buy_hold is the non-searched baseline.
    n_trials = 2
    results = {}
    for tag, fn in variants.items():
        safe = tag.replace(">", "gt").replace("-", "m")
        res = run_experiment(
            fn,
            b,
            family="crypto_vrp",
            lookback=21,
            holding=1,
            n_trials=n_trials,
            periods_per_year=365,
            ledger_root=LEDGER,
            exp_id=f"e2e_cvrp_{asset.lower()}_{safe}",
        )
        results[tag] = res
        bd = regime_breakdown(res.detail["oos_returns"])
        crisis = " ".join(
            f"{rg.split('_')[0]} {bd.loc[rg, 'total_return']:+.0%}"
            for rg in ("covid_2020", "hike_2022")
            if rg in bd.index and not np.isnan(bd.loc[rg, "total_return"])
        )
        print(
            f"{tag:10} {res.verdict:7} Sharpe {res.sharpe:+.2f}  "
            f"MaxDD {res.detail['max_dd']:+.1%}   [{crisis}]"
        )

    bh = results["buy_hold"].detail["oos_returns"]
    print("\n--- vs buy-hold (corr) ---")
    for tag in ("vrp>0", "vrp_z>-1"):
        r = results[tag].detail["oos_returns"].reindex(bh.index)
        corr = float(pd.concat([r, bh], axis=1).dropna().corr().iloc[0, 1])
        print(f"{tag:10} corr {corr:+.2f}")
    return {"bundle": b, "results": results}


def main() -> None:
    out: dict[str, dict[str, Any]] = {}
    for asset, (spot_id, dvol_id) in ASSETS.items():
        out[asset] = _run_asset(asset, spot_id, dvol_id)

    btc_close = out["BTC"]["bundle"]["close"]["BTC"]
    eth_close = out["ETH"]["bundle"]["close"]["ETH"]
    spot_corr = float(
        pd.concat(
            [btc_close.pct_change(fill_method=None), eth_close.pct_change(fill_method=None)],
            axis=1,
        )
        .dropna()
        .corr()
        .iloc[0, 1]
    )
    print(f"\n=== BTC↔ETH dispersion ===\n  spot daily-return corr  {spot_corr:+.2f}")
    for tag in ("vrp>0", "vrp_z>-1", "buy_hold"):
        rb = out["BTC"]["results"][tag].detail["oos_returns"]
        re = out["ETH"]["results"][tag].detail["oos_returns"]
        aligned = pd.concat([rb, re], axis=1).dropna()
        if len(aligned) < 30:
            print(f"  {tag:10} OOS corr  n/a (n={len(aligned)})")
            continue
        corr = float(aligned.corr().iloc[0, 1])
        print(f"  {tag:10} OOS corr  {corr:+.2f}")
    print(
        "\n(Short DVOL history makes DSR hard by design. Verdict = gates.)"
        "\nSpot corr ~0.8+ means ETH is a second underlier, not an orthogonal pod."
    )


if __name__ == "__main__":
    main()
