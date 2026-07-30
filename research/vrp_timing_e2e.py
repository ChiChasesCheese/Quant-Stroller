"""VRP timing on US equity — clears BACKLOG C2 (the repo's first VIX trade).

Variance risk premium VRP = implied variance (VIX/100)^2 - trailing realized
variance. The premise (you are paid to sell insurance): equities earn the premium
while VRP is healthy and positive; when VRP collapses negative (realized risk
overtakes what options priced) you want to be flat. So the timing rule is "hold
SPX while VRP > 0, go to cash when it isn't".

Run through the gated harness (truncation / deflated-Sharpe with honest n_trials)
and decomposed over the 2008 / 2020 / 2022 stress windows vs buy-and-hold, because
the only thing that makes a de-risking overlay credible is *measured* crisis
behavior, not a story.

    uv run python research/vrp_timing_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.backtest.regime import regime_breakdown
from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.macro.indicators import realized_variance, rolling_z, variance_risk_premium

START = datetime(2004, 1, 1, tzinfo=UTC)
LEDGER = LedgerRoot.canonical()


def _bundle() -> dict[str, pd.DataFrame]:
    store = MacroStore(root="market_data/macro")
    panel = macro_panel(["SPX", "VIX"], START, datetime.now(tz=UTC), store=store).ffill().dropna()
    return {"close": panel[["SPX"]], "vix": panel[["VIX"]]}


def _vrp(bundle: dict[str, pd.DataFrame]) -> pd.Series:
    close = bundle["close"]["SPX"]
    vix = bundle["vix"]["VIX"].reindex(close.index)
    rvar = realized_variance(close.pct_change(fill_method=None), window=21)
    return variance_risk_premium(vix, rvar)


def vrp_positive(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    vrp = _vrp(bundle)
    sig = (vrp > 0).astype(float)  # engine lags weights one bar
    return pd.DataFrame({"SPX": sig}).reindex(bundle["close"].index).fillna(0.0)


def vrp_zscore(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    vrp = _vrp(bundle)
    z = rolling_z(vrp, window=252)
    sig = (z > -1.0).astype(float)  # flat only when VRP is unusually depressed
    return pd.DataFrame({"SPX": sig}).reindex(bundle["close"].index).fillna(0.0)


def buy_hold(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return pd.DataFrame(1.0, index=bundle["close"].index, columns=["SPX"])


def main() -> None:
    bundle = _bundle()
    n = len(bundle["close"])
    print(
        f"SPX+VIX sample: {n} days {bundle['close'].index[0].date()} -> "
        f"{bundle['close'].index[-1].date()}\n"
    )

    variants = {"vrp>0": vrp_positive, "vrp_z>-1": vrp_zscore, "buy_hold": buy_hold}
    n_trials = 2  # two genuine VRP timing rules tried (buy-hold is the benchmark, not a trial)

    # qs-9fp2: the line above always said buy-hold was "the benchmark, not a trial" — but it was
    # registered as an ordinary strategy arm, so it landed in the ledger as a PASS of family
    # vrp_timing (Sharpe 0.805) and the timing rules were scored against ZERO, never against it.
    # Saying it in a comment is not saying it to the machine.
    rows = []
    for tag, fn in variants.items():
        is_control = fn is buy_hold
        res = run_experiment(
            fn,
            bundle,
            family="vrp_timing",
            arm="control" if is_control else "strategy",
            benchmark=None if is_control else buy_hold,
            lookback=21,
            holding=1,
            n_trials=n_trials,
            ledger_root=LEDGER,
            exp_id=f"e2e_vrp_{tag.replace('>', 'gt').replace('-', 'm')}",
        )
        bd = regime_breakdown(res.detail["oos_returns"])
        rows.append((tag, res))
        print(
            f"{tag:10} {res.verdict:7} Sharpe {res.sharpe:+.2f}  MaxDD {res.detail['max_dd']:+.1%}"
        )
        for rg in ("gfc_2008", "covid_2020", "hike_2022"):
            if rg in bd.index and not np.isnan(bd.loc[rg, "sharpe"]):
                print(
                    f"            {rg:11} Sharpe {bd.loc[rg, 'sharpe']:+.2f}  "
                    f"ret {bd.loc[rg, 'total_return']:+.1%}  MaxDD {bd.loc[rg, 'max_drawdown']:+.1%}"
                )

    # crisis comparison vs buy-hold: does the overlay actually protect?
    bh = next(r for t, r in rows if t == "buy_hold")
    bh_bd = regime_breakdown(bh.detail["oos_returns"])
    vp = next(r for t, r in rows if t == "vrp>0")
    vp_bd = regime_breakdown(vp.detail["oos_returns"])
    print("\n--- VRP>0 vs buy-hold in crises (the honest test) ---")
    for rg in ("gfc_2008", "covid_2020", "hike_2022"):
        if rg in bh_bd.index:
            print(
                f"{rg:11} buy_hold ret {bh_bd.loc[rg, 'total_return']:+.1%} | "
                f"vrp>0 ret {vp_bd.loc[rg, 'total_return']:+.1%}"
            )
    print(
        "\n(VRP timing earns its keep only if it cuts crisis drawdown without "
        "killing the full-sample return. Verdict is whatever the gates say.)"
    )


if __name__ == "__main__":
    main()
