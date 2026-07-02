"""Crypto VRP timing on BTC via Deribit DVOL - does the "crypto VIX" de-risk?

The equity VRP story, ported to crypto now that DVOL is committed: crypto VRP =
implied variance ``(DVOL/100)^2`` minus BTC trailing realized variance. Premise
(same insurance-seller logic): hold BTC while option sellers are paid more than
subsequently-realized risk (VRP>0), go to cash when realized overtakes implied.

Short sample (DVOL starts 2021-03) so the deflated-Sharpe gate is hard by
construction - reported honestly. Through the gated harness + 2022 crypto-winter
breakdown vs buy-and-hold. Weights contemporaneous; engine lags one bar.

    uv run python research/crypto_vrp_e2e.py
"""

from __future__ import annotations

import tempfile
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.regime import regime_breakdown
from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.experiment.harness import run_experiment
from quant.macro.indicators import realized_variance, rolling_z, variance_risk_premium

START = datetime(2021, 1, 1, tzinfo=UTC)  # DVOL history starts 2021-03
LEDGER = Path(tempfile.mkdtemp(prefix="crypto_vrp_ledger_"))


def _bundle() -> dict[str, pd.DataFrame]:
    store = MacroStore(root="market_data/macro")
    panel = (
        macro_panel(["BTC", "DVOL_BTC"], START, datetime.now(tz=UTC), store=store).ffill().dropna()
    )
    return {"close": panel[["BTC"]], "dvol": panel[["DVOL_BTC"]]}


def _vrp(b: dict[str, pd.DataFrame]) -> pd.Series:
    close = b["close"]["BTC"]
    dvol = b["dvol"]["DVOL_BTC"].reindex(close.index)
    rvar = realized_variance(close.pct_change(fill_method=None), window=21, periods_per_year=365)
    return variance_risk_premium(dvol, rvar)


def _wrap(sig: pd.Series, b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return pd.DataFrame({"BTC": sig}).reindex(b["close"].index).fillna(0.0)


def vrp_positive(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return _wrap((_vrp(b) > 0).astype(float), b)


def vrp_z(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return _wrap((rolling_z(_vrp(b), window=126) > -1.0).astype(float), b)


def buy_hold(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return pd.DataFrame(1.0, index=b["close"].index, columns=["BTC"])


def main() -> None:
    b = _bundle()
    print(
        f"BTC+DVOL sample: {len(b['close'])} days "
        f"{b['close'].index[0].date()} -> {b['close'].index[-1].date()}\n"
    )
    variants = {"vrp>0": vrp_positive, "vrp_z>-1": vrp_z, "buy_hold": buy_hold}
    n_trials = 2
    results = {}
    for tag, fn in variants.items():
        res = run_experiment(
            fn,
            b,
            family="crypto_vrp",
            lookback=21,
            holding=1,
            n_trials=n_trials,
            periods_per_year=365,
            ledger_root=LEDGER,
            exp_id=f"e2e_cvrp_{tag.replace('>', 'gt').replace('-', 'm')}",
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
    print("\n(Short DVOL history makes DSR hard by design. Verdict = gates.)")


if __name__ == "__main__":
    main()
