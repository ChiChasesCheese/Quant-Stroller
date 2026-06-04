"""Validation harness for TimeSeriesMomentum.

Mandatory artefacts (per task brief):

  - traditional-market primary universe: SPY + MSFT + GLD + RUT (4 assets)
  - >=5 years of history
  - walk-forward train/test 70/30 + 5-fold expanding window
  - regime decomposition (2020-21 bull / 2022 bear / 2023-25 recovery)
  - parameter-stability grid (>=3 neighbouring configs)
  - correlation matrix vs existing repo strategies (bb_reversion, dual_momentum,
    risk_parity, trend_following) on the same traditional universe
  - crypto (BTC + ETH) appears only as a separate cross-check table

Costs: 5 bps/side on traditional (TSMOM monthly rebalance ~ 12-15 round-trips
/ year so this is conservative for a fee model), 10 bps/side on crypto.

Run:
    uv run python -m research.tsmom_backtest

Outputs a structured JSON-ish dump to stdout and saves all tables to
``research/tsmom_results.json`` for the markdown writer.
"""

from __future__ import annotations

import json
import sys
import warnings
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

# Local import — research/ is not a package, so use sys.path hack.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from data_loader import (
    fetch_anthonyfam,
    fetch_coin,
    fetch_msft,
    fetch_spy,
)

# Hide vectorbt's numpy / pandas DeprecationWarning noise.
warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=FutureWarning)

from quant.backtest.portfolio_engine import PortfolioEngine  # noqa: E402
from quant.strategy.bb_reversion import BBReversion  # noqa: E402
from quant.strategy.dual_momentum import DualMomentumRotation  # noqa: E402
from quant.strategy.risk_parity import RiskParity  # noqa: E402
from quant.strategy.trend_following import TrendFollowing  # noqa: E402
from quant.strategy.tsmom import TimeSeriesMomentum  # noqa: E402
from quant.strategy.universal_rp import UniversalRP  # noqa: E402

START = "2010-01-01"
END = "2025-08-29"

# Regime windows for decomposition. End-dates are inclusive.
REGIMES = {
    "2010-2019 (pre-COVID baseline)": ("2010-01-01", "2019-12-31"),
    "2020-2021 (COVID + reflation)": ("2020-01-01", "2021-12-31"),
    "2022 (Fed tightening bear)": ("2022-01-01", "2022-12-31"),
    "2023-2025 (recovery + AI rally)": ("2023-01-01", "2025-08-29"),
}

# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------


def load_traditional_panel() -> pd.DataFrame:
    """Build a wide close panel for SPY + MSFT + GLD + RUT (Russell 2000 index).

    All four series are forward-aligned on the union of their daily timestamps
    so the engine sees one consistent index. Leading NaN per asset is OK —
    the strategy and engine both tolerate ragged starts.
    """
    spy = fetch_spy().set_index("ts")["close"].rename("SPY")
    msft = fetch_msft().set_index("ts")["close"].rename("MSFT")
    gld = fetch_anthonyfam("GLD").set_index("ts")["close"].rename("GLD")
    rut = fetch_anthonyfam("RUT").set_index("ts")["close"].rename("RUT")
    panel = pd.concat([spy, msft, gld, rut], axis=1).sort_index()
    panel = panel.loc[START:END]
    # Keep dates where at least one asset trades, then ffill within each asset.
    panel = panel.dropna(how="all").ffill()
    # If any asset is still NaN at the very beginning (asset not yet listed),
    # the engine will treat that as "not in portfolio" via the row-sum cap.
    return panel


def load_crypto_panel() -> pd.DataFrame:
    """Build a wide close panel for BTC + ETH (crypto cross-check)."""
    btc = fetch_coin("btc").set_index("ts")["close"].rename("BTC")
    eth = fetch_coin("eth").set_index("ts")["close"].rename("ETH")
    panel = pd.concat([btc, eth], axis=1).sort_index()
    panel = panel.loc[START:END]
    panel = panel.dropna(how="all").ffill()
    return panel


# ---------------------------------------------------------------------------
# Metrics container
# ---------------------------------------------------------------------------


@dataclass
class Perf:
    name: str
    start: str
    end: str
    cagr: float
    sharpe: float
    sortino: float
    max_drawdown: float
    calmar: float
    total_return: float
    n_bars: int

    @classmethod
    def from_equity(cls, name: str, equity: pd.Series, ppy: int = 252) -> Perf:
        from quant.backtest.metrics import compute_metrics

        m = compute_metrics(equity, periods_per_year=ppy)
        return cls(
            name=name,
            start=str(equity.index[0].date()),
            end=str(equity.index[-1].date()),
            cagr=round(m.cagr, 4),
            sharpe=round(m.sharpe, 3),
            sortino=round(m.sortino, 3),
            max_drawdown=round(m.max_drawdown, 4),
            calmar=round(m.calmar, 3),
            total_return=round(m.total_return, 4),
            n_bars=len(equity),
        )


# ---------------------------------------------------------------------------
# Backtest wrappers
# ---------------------------------------------------------------------------


def run_strategy(close: pd.DataFrame, strategy, fees_bps: float, ppy: int) -> pd.Series:
    """Run a PortfolioStrategy through the PortfolioEngine and return the equity."""
    w = strategy.target_weights(close)
    engine = PortfolioEngine(init_cash=100_000.0, fees_bps=fees_bps, periods_per_year=ppy)
    res = engine.run(close, w)
    return res.equity


def run_bb_reversion_on_panel(close: pd.DataFrame, fees_bps: float) -> pd.Series:
    """BBReversion is single-asset; we equal-weight it across the panel by
    running once per column through VBTEngine and averaging the equity curves.
    This is a pragmatic stand-in to get a single equity curve for correlation
    against the multi-asset TSMOM. Not a perfectly cash-shared backtest, but
    sufficient for correlation-matrix purposes."""
    from quant.backtest.vbt_engine import VBTEngine

    equities = []
    for col in close.columns:
        bars = (
            close[[col]]
            .rename(columns={col: "close"})
            .reset_index()
            .rename(columns={"ts": "ts", "index": "ts"})
        )
        if "ts" not in bars.columns:
            bars["ts"] = close.index
        # Add OHLC stubs so VBT is happy.
        bars["open"] = bars["close"]
        bars["high"] = bars["close"]
        bars["low"] = bars["close"]
        bars["volume"] = 0.0
        bars = bars[["ts", "open", "high", "low", "close", "volume"]].dropna(subset=["close"])
        strat = BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10)
        try:
            res = VBTEngine(init_cash=100_000.0, fees_bps=fees_bps).run(bars, strat)
            equities.append(res.equity.rename(col))
        except Exception:
            continue
    if not equities:
        return pd.Series(dtype=float)
    df = pd.concat(equities, axis=1)
    df.index = pd.to_datetime(df.index, utc=True)
    df = df.ffill().fillna(100_000.0)
    return df.mean(axis=1)


# ---------------------------------------------------------------------------
# Walk-forward
# ---------------------------------------------------------------------------


def walk_forward_split(n: int, train_frac: float = 0.7) -> tuple[tuple[int, int], tuple[int, int]]:
    """Single 70/30 train/test split. Returns (train_slice, test_slice)
    as (start, end) index tuples (end exclusive)."""
    train_end = int(n * train_frac)
    return (0, train_end), (train_end, n)


def expanding_fold_splits(n: int, n_folds: int = 5, min_train: int = 252 * 3):
    """Generator of (train_end, test_end) for an expanding-window cross-validation.
    Each fold trains on [0 : train_end), tests on [train_end : test_end)."""
    if n_folds < 2:
        raise ValueError("need n_folds >= 2")
    test_size = (n - min_train) // n_folds
    if test_size < 60:
        raise ValueError(f"too few bars for {n_folds} folds (test_size={test_size})")
    for k in range(n_folds):
        train_end = min_train + k * test_size
        test_end = train_end + test_size
        if test_end > n:
            test_end = n
        yield train_end, test_end


# ---------------------------------------------------------------------------
# Strategy factory for grid sweep
# ---------------------------------------------------------------------------


def make_default_tsmom() -> TimeSeriesMomentum:
    return TimeSeriesMomentum(
        lookback_days=252,
        skip_days=21,
        vol_window=60,
        target_vol=0.15,
        rebalance_days=21,
        periods_per_year=252,
        max_gross_exposure=1.0,
        ensemble_lookbacks=None,
    )


def make_ensemble_tsmom() -> TimeSeriesMomentum:
    # 1/3/12-month ensemble; skip=0 because the short 21-day horizon would
    # otherwise be entirely consumed by the skip — defeating the ensemble's
    # purpose of carrying a 1-month signal.
    return TimeSeriesMomentum(
        lookback_days=252,
        skip_days=0,
        vol_window=60,
        target_vol=0.15,
        rebalance_days=21,
        periods_per_year=252,
        max_gross_exposure=1.0,
        ensemble_lookbacks=(21, 63, 252),
    )


# Parameter-stability grid: literature centre + 8 neighbours.
def neighbour_grid() -> dict[str, TimeSeriesMomentum]:
    cfgs = {
        "default(252/21/60/0.15)": TimeSeriesMomentum(
            lookback_days=252, skip_days=21, vol_window=60, target_vol=0.15
        ),
        "lookback=189 (9M)": TimeSeriesMomentum(
            lookback_days=189, skip_days=21, vol_window=60, target_vol=0.15
        ),
        "lookback=315 (15M)": TimeSeriesMomentum(
            lookback_days=315, skip_days=21, vol_window=60, target_vol=0.15
        ),
        "vol_window=30": TimeSeriesMomentum(
            lookback_days=252, skip_days=21, vol_window=30, target_vol=0.15
        ),
        "vol_window=120": TimeSeriesMomentum(
            lookback_days=252, skip_days=21, vol_window=120, target_vol=0.15
        ),
        "skip=0": TimeSeriesMomentum(
            lookback_days=252, skip_days=0, vol_window=60, target_vol=0.15
        ),
        "target_vol=0.10": TimeSeriesMomentum(
            lookback_days=252, skip_days=21, vol_window=60, target_vol=0.10
        ),
        "target_vol=0.20": TimeSeriesMomentum(
            lookback_days=252, skip_days=21, vol_window=60, target_vol=0.20
        ),
        "ensemble(1/3/12M)": make_ensemble_tsmom(),
    }
    return cfgs


# ---------------------------------------------------------------------------
# Main driver
# ---------------------------------------------------------------------------


def main() -> None:
    print("Loading data...")
    trad = load_traditional_panel()
    crypto = load_crypto_panel()
    print(
        f"Traditional panel: {trad.shape[0]} bars x {trad.shape[1]} assets "
        f"({trad.index[0].date()} -> {trad.index[-1].date()})"
    )
    print(
        f"Crypto panel:      {crypto.shape[0]} bars x {crypto.shape[1]} assets "
        f"({crypto.index[0].date()} -> {crypto.index[-1].date()})"
    )

    out: dict[str, object] = {
        "trad_panel": {
            "cols": list(trad.columns),
            "start": str(trad.index[0].date()),
            "end": str(trad.index[-1].date()),
            "n_bars": len(trad),
        },
        "crypto_panel": {
            "cols": list(crypto.columns),
            "start": str(crypto.index[0].date()),
            "end": str(crypto.index[-1].date()),
            "n_bars": len(crypto),
        },
    }

    # -------- Section 1: default TSMOM on traditional, full sample --------
    print("\n[1] Default TSMOM (full-sample, traditional) ...")
    full_eq = run_strategy(trad, make_default_tsmom(), fees_bps=5.0, ppy=252)
    out["full_sample_default"] = asdict(Perf.from_equity("TSMOM default", full_eq))

    # Buy-and-hold benchmark (equal-weight SPY+MSFT+GLD+RUT, rebal monthly).
    bh_w = pd.DataFrame(0.25, index=trad.index, columns=trad.columns)
    engine = PortfolioEngine(init_cash=100_000.0, fees_bps=5.0, periods_per_year=252)
    bh_eq = engine.run(trad, bh_w).equity
    out["full_sample_buyhold"] = asdict(Perf.from_equity("EQW B&H", bh_eq))

    # -------- Section 2: walk-forward 70/30 --------
    print("\n[2] Walk-forward 70/30 on default TSMOM ...")
    (_tr0, _tr1), (te0, te1) = walk_forward_split(len(trad), train_frac=0.7)
    trad_test = trad.iloc[te0:te1]
    test_eq = run_strategy(trad_test, make_default_tsmom(), fees_bps=5.0, ppy=252)
    out["walkforward_70_30_test"] = asdict(
        Perf.from_equity(
            f"TSMOM OOS test [{trad.index[te0].date()}-{trad.index[te1 - 1].date()}]",
            test_eq,
        )
    )

    # -------- Section 3: 5-fold expanding walk-forward --------
    print("\n[3] 5-fold expanding walk-forward ...")
    fold_results = []
    for k, (train_end, test_end) in enumerate(
        expanding_fold_splits(len(trad), n_folds=5, min_train=252 * 3)
    ):
        # Note: TimeSeriesMomentum has no per-fold tuning step (parameters are
        # literature-fixed), so train/test conceptually means "train = warmup
        # the rolling stats, test = report performance on the OOS segment".
        # We feed the full prefix through the strategy and slice the equity
        # to the test segment.
        prefix = trad.iloc[:test_end]
        eq = run_strategy(prefix, make_default_tsmom(), fees_bps=5.0, ppy=252)
        # Pull the test-window slice and rebase to 1.0 for fair comparison.
        eq_test = eq.iloc[train_end:test_end]
        if eq_test.empty:
            continue
        eq_test = eq_test / eq_test.iloc[0]
        fold_results.append(
            asdict(
                Perf.from_equity(
                    f"fold {k + 1} [{trad.index[train_end].date()}-{trad.index[test_end - 1].date()}]",
                    eq_test,
                )
            )
        )
    out["walkforward_5fold_expanding"] = fold_results

    # -------- Section 4: regime decomposition (default TSMOM) --------
    print("\n[4] Regime decomposition ...")
    regime_results = {}
    for label, (s, e) in REGIMES.items():
        sub = trad.loc[s:e]
        if len(sub) < 60:
            continue
        # Feed a prefix that includes prior history so the signal is warmed up.
        prefix_end = trad.index.get_indexer([sub.index[-1]], method="nearest")[0] + 1
        prefix = trad.iloc[:prefix_end]
        eq_full = run_strategy(prefix, make_default_tsmom(), fees_bps=5.0, ppy=252)
        eq_window = eq_full.loc[s:e]
        if eq_window.empty:
            continue
        eq_window = eq_window / eq_window.iloc[0]
        # Also a B&H baseline on the same window.
        bh_window = bh_eq.loc[s:e]
        bh_window = bh_window / bh_window.iloc[0] if not bh_window.empty else bh_window
        regime_results[label] = {
            "TSMOM": asdict(Perf.from_equity("TSMOM", eq_window)),
            "EQW B&H": asdict(Perf.from_equity("EQW B&H", bh_window)),
        }
    out["regime_decomposition"] = regime_results

    # -------- Section 5: parameter-stability grid (full sample) --------
    print("\n[5] Parameter-stability grid ...")
    grid_results = {}
    for label, strat in neighbour_grid().items():
        eq = run_strategy(trad, strat, fees_bps=5.0, ppy=252)
        grid_results[label] = asdict(Perf.from_equity(label, eq))
    out["parameter_grid"] = grid_results

    # -------- Section 6: correlation matrix against existing strategies --------
    print("\n[6] Correlation matrix vs existing strategies ...")
    eq_curves = {"TSMOM": full_eq, "EQW B&H": bh_eq}
    other_strategies: dict[str, object] = {
        "dual_momentum": DualMomentumRotation(
            safe_asset="GLD", lookback_days=252, rebalance_days=21, top_k=1
        ),
        "risk_parity": RiskParity(vol_window=60, rebalance_days=21),
        "trend_following": TrendFollowing(
            entry_lookback=20, exit_lookback=10, regime_filter=True, trend_period=100
        ),
        "universal_rp": UniversalRP(vol_window=60, rebalance_days=21, target_vol=0.15),
    }
    for name, s in other_strategies.items():
        try:
            eq_curves[name] = run_strategy(trad, s, fees_bps=5.0, ppy=252)
        except Exception as e:
            print(f"  skip {name}: {e}")
            continue
    # BBReversion ran single-asset; equal-weight basket equity curve.
    try:
        bb_eq = run_bb_reversion_on_panel(trad, fees_bps=5.0)
        if not bb_eq.empty:
            eq_curves["bb_reversion"] = bb_eq
    except Exception as e:
        print(f"  skip bb_reversion: {e}")
    rets = pd.DataFrame({k: eq.pct_change() for k, eq in eq_curves.items()}).dropna(how="all")
    corr = rets.corr().round(3)
    out["correlation_matrix"] = corr.to_dict()

    # -------- Section 7: crypto cross-check (BTC + ETH) --------
    print("\n[7] Crypto cross-check ...")
    crypto_strat = TimeSeriesMomentum(
        lookback_days=252,
        skip_days=21,
        vol_window=60,
        target_vol=0.15,
        rebalance_days=21,
        periods_per_year=365,  # crypto is 24/7
        max_gross_exposure=1.0,
    )
    crypto_eq = run_strategy(crypto, crypto_strat, fees_bps=10.0, ppy=365)
    out["crypto_full_sample"] = asdict(Perf.from_equity("TSMOM crypto", crypto_eq, ppy=365))
    crypto_bh_w = pd.DataFrame(0.5, index=crypto.index, columns=crypto.columns)
    crypto_engine = PortfolioEngine(init_cash=100_000.0, fees_bps=10.0, periods_per_year=365)
    crypto_bh_eq = crypto_engine.run(crypto, crypto_bh_w).equity
    out["crypto_buyhold"] = asdict(Perf.from_equity("BTC+ETH 50/50 B&H", crypto_bh_eq, ppy=365))

    # Crypto regime decomposition (BTC dominates so this is mostly to show
    # the strategy doesn't blow up in the 2022 crypto winter).
    crypto_regimes = {}
    for label, (s, e) in REGIMES.items():
        sub = crypto.loc[s:e]
        if len(sub) < 60:
            continue
        prefix_end = crypto.index.get_indexer([sub.index[-1]], method="nearest")[0] + 1
        prefix = crypto.iloc[:prefix_end]
        eq_full = run_strategy(prefix, crypto_strat, fees_bps=10.0, ppy=365)
        eq_w = eq_full.loc[s:e]
        if eq_w.empty:
            continue
        eq_w = eq_w / eq_w.iloc[0]
        crypto_regimes[label] = asdict(Perf.from_equity("TSMOM crypto", eq_w, ppy=365))
    out["crypto_regimes"] = crypto_regimes

    # -------- Save JSON --------
    outpath = Path(__file__).resolve().parent / "tsmom_results.json"
    outpath.write_text(json.dumps(out, indent=2, default=str))
    print(f"\nWrote {outpath}")

    # -------- Pretty-print summary tables --------
    print("\n========== TSMOM validation summary ==========\n")
    print("[FULL SAMPLE, traditional 4-asset basket]")
    print(_perf_row("TSMOM default", out["full_sample_default"]))
    print(_perf_row("EQW B&H", out["full_sample_buyhold"]))

    print("\n[WALK-FORWARD 70/30 (OOS)]")
    print(_perf_row("TSMOM OOS", out["walkforward_70_30_test"]))

    print("\n[5-FOLD EXPANDING WALK-FORWARD]")
    for r in out["walkforward_5fold_expanding"]:
        print(_perf_row(r["name"], r))

    print("\n[REGIME DECOMPOSITION (TSMOM vs EQW B&H)]")
    for label, regime in out["regime_decomposition"].items():
        print(f"  -- {label}")
        print("    " + _perf_row("TSMOM", regime["TSMOM"]))
        print("    " + _perf_row("EQW B&H", regime["EQW B&H"]))

    print("\n[PARAMETER GRID]")
    for label, r in out["parameter_grid"].items():
        print(_perf_row(label, r))

    print("\n[CORRELATION MATRIX (daily returns)]")
    print(corr.to_string())

    print("\n[CRYPTO CROSS-CHECK]")
    print(_perf_row("TSMOM crypto", out["crypto_full_sample"]))
    print(_perf_row("BTC+ETH 50/50", out["crypto_buyhold"]))
    print("\n[CRYPTO REGIMES]")
    for label, r in out["crypto_regimes"].items():
        print(f"  -- {label}")
        print("    " + _perf_row("TSMOM crypto", r))


def _perf_row(label: str, r: dict) -> str:
    sharpe = r.get("sharpe", float("nan"))
    cagr = r.get("cagr", float("nan"))
    mdd = r.get("max_drawdown", float("nan"))
    tr = r.get("total_return", float("nan"))
    return (
        f"  {label[:40]:40s} Sharpe={sharpe:6.3f}  CAGR={cagr:7.2%}  "
        f"MaxDD={mdd:7.2%}  TotalRet={tr:8.2%}  n={r.get('n_bars', 0)}"
    )


if __name__ == "__main__":
    np.set_printoptions(precision=4, suppress=True)
    pd.set_option("display.precision", 3)
    main()
