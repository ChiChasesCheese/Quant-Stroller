"""Multi-horizon realized-variance ablation on VRP timing (scout tier-1 follow-up).

Motivating insight (`research/insights/`, tier 1, 2026-07-08/09): "Forecasting
Realized Volatility with Time Series Foundation Models: A Comparison with
Econometric Benchmarks" (arXiv 2607.05291). Its standard-in-the-literature
finding: blending realized-vol estimates across horizons/model classes beats a
single naive-window estimator at *forecasting* realized volatility.

`research/vrp_timing_e2e.py` (family ``vrp_timing``, PASS, Sharpe ~0.80-0.84) and
`research/vrp_term_structure_e2e.py` (family ``vrp_term_structure``, Sharpe ~0.86)
both build VRP = implied variance (VIX/100)^2 - trailing realized variance off a
single 21-day realized-variance window (`quant.macro.indicators.realized_variance`)
and trade "hold SPX while VRP > 0, else cash". Neither varies the realized-variance
*estimator* itself. This script is an honest ablation isolating exactly that: same
bundle, same VRP>0 threshold rule, same harness — only the realized-variance input
changes, to a multi-horizon blend across 5/21/63-day windows:

  (a) ``vrp_mh_avg``  — simple average of realized variance at 5/21/63 days
  (b) ``vrp_mh_ewma`` — recency-weighted blend of the same three horizons
                        (weights 0.5/0.3/0.2, favoring the short window)

If the tier-1 insight's forecasting edge transfers to this decision rule, one or
both multi-horizon variants should beat (or at least tie) the single-window
``vrp_timing`` baseline (Sharpe ~0.80) once run through the same gated harness.

    uv run python research/vrp_multihorizon_realvol_e2e.py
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
from quant.macro.indicators import realized_variance, variance_risk_premium

START = datetime(2004, 1, 1, tzinfo=UTC)
LEDGER = LedgerRoot.canonical()
HORIZONS = (5, 21, 63)
EWMA_WEIGHTS = (0.5, 0.3, 0.2)  # short/mid/long, sums to 1.0

# Baselines from the sibling scripts (single 21-day realized-variance window),
# quoted for the honest comparison printed at the end of main().
BASELINE_VRP_TIMING_SHARPE = 0.80
BASELINE_VRP_TERM_STRUCTURE_SHARPE = 0.86


def _bundle() -> dict[str, pd.DataFrame]:
    store = MacroStore(root="market_data/macro")
    panel = macro_panel(["SPX", "VIX"], START, datetime.now(tz=UTC), store=store).ffill().dropna()
    return {"close": panel[["SPX"]], "vix": panel[["VIX"]]}


def _multi_horizon_rvar_avg(returns: pd.Series) -> pd.Series:
    """Simple average of realized variance across 5/21/63-day windows."""
    rvars = [realized_variance(returns, window=w) for w in HORIZONS]
    return pd.concat(rvars, axis=1).mean(axis=1)


def _multi_horizon_rvar_ewma(returns: pd.Series) -> pd.Series:
    """Recency-weighted blend of realized variance across 5/21/63-day windows."""
    rvars = [realized_variance(returns, window=w) for w in HORIZONS]
    stacked = pd.concat(rvars, axis=1)
    weights = np.array(EWMA_WEIGHTS)
    return (stacked * weights).sum(axis=1)


def _vrp_from_rvar(bundle: dict[str, pd.DataFrame], rvar: pd.Series) -> pd.Series:
    close = bundle["close"]["SPX"]
    vix = bundle["vix"]["VIX"].reindex(close.index)
    return variance_risk_premium(vix, rvar)


def vrp_mh_avg(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close = bundle["close"]["SPX"]
    rvar = _multi_horizon_rvar_avg(close.pct_change(fill_method=None))
    vrp = _vrp_from_rvar(bundle, rvar)
    sig = (vrp > 0).astype(float)  # engine lags weights one bar
    return pd.DataFrame({"SPX": sig}).reindex(bundle["close"].index).fillna(0.0)


def vrp_mh_ewma(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close = bundle["close"]["SPX"]
    rvar = _multi_horizon_rvar_ewma(close.pct_change(fill_method=None))
    vrp = _vrp_from_rvar(bundle, rvar)
    sig = (vrp > 0).astype(float)  # engine lags weights one bar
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

    variants = {"vrp_mh_avg": vrp_mh_avg, "vrp_mh_ewma": vrp_mh_ewma, "buy_hold": buy_hold}
    n_trials = 2  # two genuine multi-horizon realized-var estimators tried (buy-hold is the benchmark, not a trial)

    rows = []
    for tag, fn in variants.items():
        # qs-9fp2: the comment above always said buy-hold was "the benchmark, not a trial", but it
        # was registered as an ordinary strategy arm and the two VRP arms were scored DSR-vs-zero
        # — never against it. A de-risking overlay on a long equity book clears DSR-vs-zero on
        # beta alone, so that verdict measured nothing. Now buy-hold IS the control and the
        # overlays are judged on ΔSharpe against it, charged the same n_trials haircut.
        is_control = fn is buy_hold
        res = run_experiment(
            fn,
            bundle,
            family="vrp_multihorizon_realvol",
            arm="control" if is_control else "strategy",
            benchmark=None if is_control else buy_hold,
            lookback=63,  # longest of the blended horizons
            holding=1,
            n_trials=n_trials,
            ledger_root=LEDGER,
            exp_id=f"e2e_{tag}",
        )
        bd = regime_breakdown(res.detail["oos_returns"])
        rows.append((tag, res))
        print(
            f"{tag:12} {res.verdict:7} Sharpe {res.sharpe:+.2f}  MaxDD {res.detail['max_dd']:+.1%}"
        )
        for rg in ("gfc_2008", "covid_2020", "hike_2022"):
            if rg in bd.index and not np.isnan(bd.loc[rg, "sharpe"]):
                print(
                    f"              {rg:11} Sharpe {bd.loc[rg, 'sharpe']:+.2f}  "
                    f"ret {bd.loc[rg, 'total_return']:+.1%}  MaxDD {bd.loc[rg, 'max_drawdown']:+.1%}"
                )

    print("\n--- multi-horizon realized-vol vs single-window VRP baselines (honest comparison) ---")
    for tag, res in rows:
        if tag == "buy_hold":
            continue
        delta = res.sharpe - BASELINE_VRP_TIMING_SHARPE
        verdict = "beats" if delta > 0.02 else ("ties" if abs(delta) <= 0.02 else "loses to")
        print(
            f"{tag:12} Sharpe {res.sharpe:+.2f} vs vrp_timing baseline "
            f"{BASELINE_VRP_TIMING_SHARPE:+.2f} ({verdict}, delta {delta:+.2f}); "
            f"vs vrp_term_structure baseline {BASELINE_VRP_TERM_STRUCTURE_SHARPE:+.2f} "
            f"(delta {res.sharpe - BASELINE_VRP_TERM_STRUCTURE_SHARPE:+.2f})"
        )
    print(
        "\n(The tier-1 insight predicts multi-horizon realized vol forecasts realized\n"
        "volatility better than a single window — this ablation tests whether that\n"
        "forecasting edge transfers to the VRP>0 timing decision. Verdict is whatever\n"
        "the gates say; REJECT is a valid and common outcome here.)"
    )


if __name__ == "__main__":
    main()
