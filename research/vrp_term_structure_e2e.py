"""Term-structure-aware VRP overlay on SPX - does the VIX curve beat plain VRP?

The committed VRP overlay (BACKLOG C2) de-risks on ``VRP = (VIX/100)^2 - realized
var < 0``. Now that the CBOE vol term structure is committed (VIX3M/VIX), test
whether the *curve* is a better or complementary de-risk tell:

* ``contango``  - hold SPX while VIX3M/VIX > 1 (calm, contango), flat in
  backwardation (near vol spiking over far - the classic stress signal).
* ``ts_and_vrp`` - hold only when BOTH contango AND VRP>0 (belt and suspenders).
* ``vrp>0``     - the existing baseline.
* ``buy_hold``  - benchmark.

All through the gated harness (truncation / deflated-Sharpe, honest n_trials) and
decomposed over 2008/2020/2022 vs buy-hold. Weights are contemporaneous; the
engine lags one bar (strictly causal). Verdict = whatever the gates say.

    uv run python research/vrp_term_structure_e2e.py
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
from quant.macro.indicators import realized_variance, variance_risk_premium, vol_term_structure

START = datetime(2009, 1, 1, tzinfo=UTC)  # VIX3M history starts 2009-09
LEDGER = Path(tempfile.mkdtemp(prefix="vrp_ts_ledger_"))


def _bundle() -> dict[str, pd.DataFrame]:
    store = MacroStore(root="market_data/macro")
    panel = (
        macro_panel(["SPX", "VIX", "VIX3M"], START, datetime.now(tz=UTC), store=store)
        .ffill()
        .dropna()
    )
    return {"close": panel[["SPX"]], "vix": panel[["VIX"]], "vix3m": panel[["VIX3M"]]}


def _vrp(b: dict[str, pd.DataFrame]) -> pd.Series:
    close = b["close"]["SPX"]
    vix = b["vix"]["VIX"].reindex(close.index)
    rvar = realized_variance(close.pct_change(fill_method=None), window=21)
    return variance_risk_premium(vix, rvar)


def _ts(b: dict[str, pd.DataFrame]) -> pd.Series:
    return vol_term_structure(b["vix"]["VIX"], b["vix3m"]["VIX3M"]).reindex(b["close"].index)


def _wrap(sig: pd.Series, b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return pd.DataFrame({"SPX": sig}).reindex(b["close"].index).fillna(0.0)


def vrp_positive(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return _wrap((_vrp(b) > 0).astype(float), b)


def contango(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return _wrap((_ts(b) > 1.0).astype(float), b)


def ts_and_vrp(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return _wrap(((_ts(b) > 1.0) & (_vrp(b) > 0)).astype(float), b)


def buy_hold(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return pd.DataFrame(1.0, index=b["close"].index, columns=["SPX"])


def main() -> None:
    b = _bundle()
    print(
        f"SPX+VIX+VIX3M sample: {len(b['close'])} days "
        f"{b['close'].index[0].date()} -> {b['close'].index[-1].date()}\n"
    )
    variants = {
        "vrp>0": vrp_positive,
        "contango": contango,
        "ts_and_vrp": ts_and_vrp,
        "buy_hold": buy_hold,
    }
    n_trials = 3  # three genuine de-risk rules; buy_hold is the benchmark
    results = {}
    for tag, fn in variants.items():
        res = run_experiment(
            fn,
            b,
            family="vrp_term_structure",
            lookback=21,
            holding=1,
            n_trials=n_trials,
            ledger_root=LEDGER,
            exp_id=f"e2e_vrpts_{tag.replace('>', 'gt')}",
        )
        results[tag] = res
        bd = regime_breakdown(res.detail["oos_returns"])
        crisis = " ".join(
            f"{rg.split('_')[0]} {bd.loc[rg, 'total_return']:+.0%}"
            for rg in ("gfc_2008", "covid_2020", "hike_2022")
            if rg in bd.index and not np.isnan(bd.loc[rg, "total_return"])
        )
        print(
            f"{tag:12} {res.verdict:7} Sharpe {res.sharpe:+.2f}  "
            f"MaxDD {res.detail['max_dd']:+.1%}   [{crisis}]"
        )

    bh = results["buy_hold"].detail["oos_returns"]
    print("\n--- vs buy-hold (corr + 2022 protection) ---")
    for tag in ("vrp>0", "contango", "ts_and_vrp"):
        r = results[tag].detail["oos_returns"].reindex(bh.index)
        corr = float(pd.concat([r, bh], axis=1).dropna().corr().iloc[0, 1])
        print(f"{tag:12} corr {corr:+.2f}")
    print(
        "\n(A curve overlay earns its keep only if it beats plain VRP or buy-hold "
        "risk-adjusted, or cuts crisis drawdown more. Verdict = gates.)"
    )


if __name__ == "__main__":
    main()
