"""52-week-high single-asset timing on US equity — BACKLOG C8b (single-asset variant).

The cross-sectional 52-week-high (George-Hwang) is already REJECTED on the PIT universe.
This is the *single-asset market-timing* cousin: hold SPX while it sits near its own trailing
252-day high (the uptrend is intact), stand down when it has fallen more than a threshold below
that high (a drawdown from the peak). Positions realised close-to-close, so the gates apply
normally.

The pre-declared GUARD (the reason this stayed a low-priority idea): distance-from-high is a
slow trend measure, so it must beat a plain 200-day moving-average filter to earn its keep — a
timing rule that merely matches "hold while above the 200d MA" is just a trend filter wearing a
different hat, not a distinct edge. So the verdict hinges on the 52wh rule beating MA200, not on
a bare positive Sharpe.

    uv run python research/high52w_timing_e2e.py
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

START = datetime(2004, 1, 1, tzinfo=UTC)
LEDGER = LedgerRoot.canonical()
HIGH_WINDOW = 252  # ~52 weeks of trading days
MA_WINDOW = 200


def _bundle() -> dict[str, pd.DataFrame]:
    store = MacroStore(root="market_data/macro")
    panel = macro_panel(["SPX"], START, datetime.now(tz=UTC), store=store).ffill().dropna()
    return {"close": panel[["SPX"]]}


def _near_high(bundle: dict[str, pd.DataFrame], *, thresh: float) -> pd.DataFrame:
    """Hold while close is within ``thresh`` of the trailing 252-day high, else cash.

    Causal: the rolling high at t uses closes up to t (known at the close you trade on); the
    engine lags the weight one bar, so there is no look-ahead."""
    close = bundle["close"]["SPX"]
    high = close.rolling(HIGH_WINDOW, min_periods=HIGH_WINDOW).max()
    sig = (close >= high * (1.0 - thresh)).astype(float)
    return pd.DataFrame({"SPX": sig}).reindex(bundle["close"].index).fillna(0.0)


def near_high_10(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return _near_high(bundle, thresh=0.10)


def near_high_05(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return _near_high(bundle, thresh=0.05)


def ma200_filter(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """The GUARD baseline: hold while close > 200-day MA. 52wh must beat this to be distinct."""
    close = bundle["close"]["SPX"]
    ma = close.rolling(MA_WINDOW, min_periods=MA_WINDOW).mean()
    sig = (close > ma).astype(float)
    return pd.DataFrame({"SPX": sig}).reindex(bundle["close"].index).fillna(0.0)


def buy_hold(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return pd.DataFrame(1.0, index=bundle["close"].index, columns=["SPX"])


def main() -> None:
    bundle = _bundle()
    n = len(bundle["close"])
    print(
        f"SPX sample: {n} days {bundle['close'].index[0].date()} -> "
        f"{bundle['close'].index[-1].date()}\n"
    )

    # two genuine 52wh timing rules are the trials; MA200 and buy-hold are CONTROLS (qs-9fp2).
    # Declaring that is not bookkeeping: before it, all four arms were independent DSR-vs-zero
    # runs in one family, so the scoreboard headlined MA200's 0.887 as "high52w_timing's best
    # result" and both 52wh arms booked PASS at 0.774/0.832 — i.e. the family's own pre-declared
    # guard ("52wh must beat MA200") had already FAILED, and nothing in the machine said so.
    # The rule switches between SPX and cash, so its claim is incremental to holding SPX: that
    # makes it an overlay, and MA200 — the tougher control, and the declared guard — its
    # benchmark. The guard is now the verdict.
    variants = {
        "near_high_10%": (near_high_10, "strategy"),
        "near_high_5%": (near_high_05, "strategy"),
        "ma200_filter": (ma200_filter, "control"),
        "buy_hold": (buy_hold, "control"),
    }
    n_trials = 2

    results = {}
    for tag, (fn, arm) in variants.items():
        res = run_experiment(
            fn,
            bundle,
            family="high52w_timing",
            arm=arm,
            stack="overlay" if arm == "strategy" else "alpha",
            benchmark=ma200_filter if arm == "strategy" else None,
            lookback=HIGH_WINDOW,
            holding=1,
            n_trials=n_trials,
            ledger_root=LEDGER,
            market="us.stock",
            exp_id=f"e2e_high52w_{tag.replace('%', 'pct').replace('_', '')}",
        )
        results[tag] = res
        bd = regime_breakdown(res.detail["oos_returns"])
        print(
            f"{tag:14} {res.verdict:7} Sharpe {res.sharpe:+.2f}  MaxDD {res.detail['max_dd']:+.1%}"
        )
        for rg in ("gfc_2008", "covid_2020", "hike_2022"):
            if rg in bd.index and not np.isnan(bd.loc[rg, "sharpe"]):
                print(
                    f"               {rg:11} ret {bd.loc[rg, 'total_return']:+.1%}  "
                    f"MaxDD {bd.loc[rg, 'max_drawdown']:+.1%}"
                )

    # the pre-declared guard: 52wh must beat the plain MA200 filter to be a distinct edge.
    best_52wh = max(results["near_high_10%"].sharpe, results["near_high_5%"].sharpe)
    ma = results["ma200_filter"].sharpe
    print(
        f"\n--- the guard (52wh vs MA200) ---\n"
        f"best 52wh Sharpe {best_52wh:+.2f}  |  MA200 filter Sharpe {ma:+.2f}  |  "
        f"edge over MA200 {best_52wh - ma:+.2f}"
    )
    print(
        "reading it: unless the best 52wh rule clears the gate AND beats MA200 by a real margin,"
        " distance-from-high is just a slow trend filter — a known effect, not a distinct edge."
    )


if __name__ == "__main__":
    main()
