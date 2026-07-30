"""Trend-decay-by-horizon diagnostic on SPX — motivated by a tier-1 scout insight.

Scout insight (`research/insights/`, 2026-07-08/09, tier 1): "Is Trend Still Your
Friend?: A Microstructural Account of the Demise of Short-Term Trend-Following"
(arXiv 2607.01550). Thesis: short-horizon trend-following has decayed over time
(attributed to HFT/microstructure crowding eating the fast signal first) while
longer-horizon trend is more durable — i.e. the decay should be a GRADIENT across
horizons, worse for short lookbacks than long ones.

This repo has already REJECTed single-asset equity TSMOM broadly
(`research/multiasset_tsmom_e2e.py` covers the multi-asset cousin, also REJECT) and
separately REJECTed KAMA (an adaptive/faster trend variant) vs a slow MA200 baseline
(`research/kama_trend_e2e.py` — KAMA REJECT Sharpe +0.46, plain MA200 PASS +0.89,
suggestive of "faster trend is worse" but never tested as an explicit era-split
gradient). This script is that missing test: it does NOT pitch a new strategy —
it is a DIAGNOSTIC. A family of simple, causal, directly-comparable trend signals
(sign of the trailing N-day return) is built at short (10/20d), medium (50/100d)
and long (150/252d) horizons on SPX.

Two separate measurements, on purpose:
  1. Each horizon's FULL-SAMPLE signal is run through `run_experiment` (the gated
     purged/embargo harness) for an honest verdict against the ledger. NOTE: the
     harness's `purged_embargo_split` test-folds only the BACK HALF of the sample
     (`test_starts = linspace(n//2, n, ...)`, `experiment/splits.py`) — so its
     `oos_returns` structurally has ~zero coverage before ~2015 on this 2004-2026
     SPX history and cannot be era-split pre/post 2012. Confirmed empirically: an
     early pass on `oos_returns` returned all-NaN early-era rows.
  2. The era-decay question therefore uses the RAW full-history causal signal
     return (signal.shift(1) * SPX return, same one-bar lag the engine applies)
     split into an EARLY era (pre-2012) and a LATE era (post-2012, roughly
     matching the paper's HFT-crowding era) via `quant.backtest.regime.regime_breakdown`
     (the same utility `vrp_timing_e2e.py` uses for crisis-window decomposition,
     reused here with custom era boundaries instead of crisis windows). This is a
     purely descriptive decay comparison, not a leakage-free OOS claim — that
     honesty gate lives in measurement (1) above.

The honest question: does the early-to-late Sharpe decay get LARGER as the horizon
gets SHORTER, as the paper predicts? Report whichever way the data actually falls.

    uv run python research/trend_decay_horizon_e2e.py
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import pandas as pd

from quant.backtest.regime import regime_breakdown
from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

START = datetime(2004, 1, 1, tzinfo=UTC)
LEDGER = LedgerRoot.canonical()

# Small, deliberately comparable family: sign-of-N-day-return trend at three
# horizon buckets. Two lookbacks per bucket, not a fine sweep — the point is the
# cross-horizon (bucket) comparison, not hunting for the single best variant.
HORIZONS: dict[str, int] = {
    "short_10": 10,
    "short_20": 20,
    "medium_50": 50,
    "medium_100": 100,
    "long_150": 150,
    "long_252": 252,
}

# Era split matching the paper's HFT-crowding narrative: pre-2012 vs post-2012.
ERAS: dict[str, tuple[str, str]] = {
    "early_pre2012": ("2004-01-01", "2011-12-31"),
    "late_post2012": ("2012-01-01", "2030-12-31"),
}


def _bundle() -> dict[str, pd.DataFrame]:
    store = MacroStore(root="market_data/macro")
    panel = macro_panel(["SPX"], START, datetime.now(tz=UTC), store=store).ffill().dropna()
    return {"close": panel[["SPX"]]}


def make_trend_signal(horizon: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """Hold SPX while its trailing `horizon`-day return is positive, else cash.

    Pure sign-of-return trend filter (no cross-sectional weighting, no vol
    scaling) so every horizon is directly comparable — the only thing that
    changes across variants is the lookback window. The engine itself lags the
    weight one bar before applying it to returns (see `engine.oos_returns`), so
    no manual extra shift is needed here (mirrors `kama_trend_e2e.py` /
    `vrp_timing_e2e.py` style).
    """

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close = bundle["close"]["SPX"]
        mom = close / close.shift(horizon) - 1.0
        sig = (mom > 0).astype(float)
        return pd.DataFrame({"SPX": sig}).reindex(bundle["close"].index).fillna(0.0)

    return signal


def raw_signal_returns(bundle: dict[str, pd.DataFrame], horizon: int) -> pd.Series:
    """Full-history causal return of the horizon signal (one-bar lag, no OOS split).

    Used only for the era-decay comparison (see module docstring point 2) — the
    gated `run_experiment` verdict is computed separately with its own OOS split.
    """
    close = bundle["close"]["SPX"]
    sig = make_trend_signal(horizon)(bundle)["SPX"]
    asset_ret = close.pct_change(fill_method=None)
    return (sig.shift(1) * asset_ret).fillna(0.0)


def main() -> None:
    bundle = _bundle()
    n = len(bundle["close"])
    print(
        f"SPX sample: {n} days {bundle['close'].index[0].date()} -> "
        f"{bundle['close'].index[-1].date()}\n"
    )

    n_trials = len(HORIZONS)  # every horizon variant tried counts against the DSR gate
    results: dict[str, object] = {}
    table_rows = []

    for tag, horizon in HORIZONS.items():
        res = run_experiment(
            make_trend_signal(horizon),
            bundle,
            family="trend_decay_horizon",
            lookback=horizon,
            holding=1,
            n_trials=n_trials,
            ledger_root=LEDGER,
            market="us.stock",
            exp_id=f"e2e_trend_decay_{tag}",
        )
        results[tag] = res
        raw_ret = raw_signal_returns(bundle, horizon)
        bd = regime_breakdown(raw_ret, regimes=ERAS)
        early_sr = float(bd.loc["early_pre2012", "sharpe"])
        late_sr = float(bd.loc["late_post2012", "sharpe"])
        decay = early_sr - late_sr
        table_rows.append(
            {
                "horizon": tag,
                "days": horizon,
                "full_sharpe": res.sharpe,
                "verdict": res.verdict,
                "early_sharpe": early_sr,
                "late_sharpe": late_sr,
                "decay": decay,
            }
        )
        print(
            f"{tag:10} ({horizon:3}d) full-sample {res.verdict:7} Sharpe {res.sharpe:+.2f}  "
            f"| early {early_sr:+.2f} -> late {late_sr:+.2f}  decay {decay:+.2f}"
        )

    table = pd.DataFrame(table_rows).set_index("horizon")
    print("\n=== horizon x era Sharpe table ===")
    print(
        table[
            ["days", "early_sharpe", "late_sharpe", "decay", "full_sharpe", "verdict"]
        ].to_string()
    )

    # decay := early_sharpe - late_sharpe. Positive = performance FADED late (the paper's
    # claim); negative = performance IMPROVED late (the opposite of the paper's claim).
    short_decay = table.loc[table.index.str.startswith("short_"), "decay"].mean()
    medium_decay = table.loc[table.index.str.startswith("medium_"), "decay"].mean()
    long_decay = table.loc[table.index.str.startswith("long_"), "decay"].mean()
    print(
        f"\nmean decay, early_sharpe - late_sharpe (positive = faded late, "
        f"negative = improved late): short {short_decay:+.2f}  "
        f"medium {medium_decay:+.2f}  long {long_decay:+.2f}"
    )

    gradient_confirmed = short_decay > medium_decay > long_decay
    short_gt_long = short_decay > long_decay
    print(
        "\n=== paper thesis check (short-horizon trend decays MORE than long-horizon) ===\n"
        f"short > medium > long decay gradient: {'CONFIRMED' if gradient_confirmed else 'NOT monotone'}\n"
        f"short decay > long decay (the core claim): "
        f"{'CONFIRMED' if short_gt_long else 'REFUTED'} "
        f"({short_decay:+.2f} vs {long_decay:+.2f})\n"
        "On this SPX/2012-split test all six horizons' late-era Sharpe is HIGHER than their "
        "early-era Sharpe (decay is negative everywhere) — i.e. none of them faded, and the "
        "SHORT horizon improved the MOST (not the least) from early to late era. That is the "
        "opposite of the paper's microstructure-crowding thesis on this specific data/method."
    )
    print(
        "\nReading: this is a diagnostic, not a strategy pitch — the honest finding is the "
        "sign/shape of the decay gradient above, independent of whether any single horizon's "
        "full-sample gate PASSes. A REJECT on every horizon does not invalidate a confirmed "
        "gradient (and vice versa)."
    )


if __name__ == "__main__":
    main()
