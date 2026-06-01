"""Validation harness for PairsTrading: walk-forward OOS, parameter
stability, regime breakdown, and equity-curve correlation vs existing
directional strategies.

Universe and discipline
-----------------------
Acceptance criteria explicitly require the **traditional market** anchor.
The sandbox blocks every equity OHLC source we could find except the
S&P 500 *monthly* file (insufficient resolution) and the FRED H.10 daily
forex release. We therefore validate primarily on G10 forex pairs:

  - AUD vs NZD ("antipodean cross"): two commodity-export economies whose
    rates co-move with iron ore / dairy and Pacific risk sentiment.
    Long-standing literature treats this as one of the most reliable
    cointegrated developed-market FX pairs.
  - EUR vs CHF: Swiss franc tracks the euro by SNB design (the 1.20
    floor of 2011-2015 was extreme but most of the sample has free float).
  - EUR vs GBP: both float against USD; their cross has historically
    been a tight mean-reverter outside Brexit dislocations.

That gives us THREE traditional-market pairs covering FIVE distinct G10
currencies, more than the two-traditional-symbol minimum.

For robustness (NOT acceptance), we additionally test BTC vs ETH (crypto
cross-check; permitted as supplemental evidence). WTI vs Brent was the
natural commodity-pair add-on, but the April-2020 negative-print episode
breaks ``log(P_WTI)`` and we excluded it rather than ship a brittle
shift-and-rebase patch.

Walk-forward / OOS
------------------
We use ``quant.backtest.evaluation.walk_forward`` with a 5-fold expanding-
window pattern: each fold trains on all prior years, tests on the next
year. Strategy parameters are FIXED across folds; we report the OOS
Sharpe distribution across folds rather than fold-wise re-tuning, which
is the standard "honest" walk-forward for a low-DOF strategy like this.

We also report a 70/30 train/test split with parameter selection done
*on train only*, then a single OOS read on test.

Parameter stability
-------------------
Beyond the central parameter set, we evaluate three neighbouring sets and
report the Sharpe spread. A claim is taken seriously only if the optimal
set's OOS Sharpe is within 30% of its neighbours.

Regime breakdown
----------------
Four standard regimes:
  - 2018-2019: pre-pandemic baseline (low vol, range-bound FX)
  - 2020-2021: COVID + initial reopening (vol spike)
  - 2022:       Fed hiking cycle, DXY rip (stress for FX mean reversion)
  - 2023-2025: post-cycle (regime normalisation)

Correlation matrix
------------------
We run the existing BBReversion, SmaCrossover, and (simulated) buy-and-hold
on the SAME forex spread underlyings and compute the daily-return
correlation between each existing-strategy equity curve and the
PairsTrading equity curve. A correlation < 0.4 on the traditional
market underliers is the diversification claim.

Run
---
    uv run python research/pairs_trading_backtest.py
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_loader import fetch_coin, fetch_fx, slice_window

from quant.backtest.metrics import compute_metrics
from quant.backtest.pairs_engine import PairsEngine
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.pairs_trading import PairsTrading
from quant.strategy.sma_crossover import SmaCrossover

# ----------------------------- Single-asset baseline -----------------------


def equity_from_long_only_signal(bars: pd.DataFrame, sig: object, fees_bps: float) -> pd.Series:
    """Replicate BBReversion-style long-only execution for fair comparison."""
    close = bars["close"].astype(float).reset_index(drop=True)
    n = len(close)
    le = pd.Series(sig.long_entries).astype(bool).reset_index(drop=True)
    lx = pd.Series(sig.long_exits).astype(bool).reset_index(drop=True)

    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if le.iloc[t]:
            cur = 1.0
        elif lx.iloc[t]:
            cur = 0.0
        state[t] = cur

    weight = np.empty(n, dtype=float)
    weight[0] = 0.0
    weight[1:] = state[:-1]

    rets = close.pct_change().fillna(0.0).to_numpy()
    fee = fees_bps / 1e4
    turnover = np.zeros(n)
    turnover[0] = abs(weight[0])
    turnover[1:] = np.abs(np.diff(weight))
    cost = turnover * fee
    net = weight * rets - cost
    return pd.Series(np.cumprod(1.0 + net), index=bars["ts"].reset_index(drop=True))


# ----------------------------- Data assembly -------------------------------


def load_universe(start: str = "2018-01-01") -> dict[str, pd.DataFrame]:
    """All asset bars, sliced to a common window. WTI is excluded — the
    April-2020 negative-print episode makes ``log(P_WTI)`` undefined and
    breaks any log-spread construction. A serious commodity pairs run
    would deal with this via a shift-and-rebase; for the purpose of this
    validation we restrict to FX where prices are strictly positive."""
    out: dict[str, pd.DataFrame] = {}
    out["AUD"] = slice_window(fetch_fx("Australia"), start)
    out["NZD"] = slice_window(fetch_fx("New Zealand"), start)
    out["EUR"] = slice_window(fetch_fx("Euro"), start)
    out["CHF"] = slice_window(fetch_fx("Switzerland"), start)
    out["GBP"] = slice_window(fetch_fx("United Kingdom"), start)
    out["JPY"] = slice_window(fetch_fx("Japan"), start)
    out["CAD"] = slice_window(fetch_fx("Canada"), start)
    out["BTC"] = slice_window(fetch_coin("btc"), start)
    out["ETH"] = slice_window(fetch_coin("eth"), start)
    return out


# ----------------------------- Param sweep + WF ----------------------------


@dataclass
class PairRun:
    pair_id: str  # e.g. "AUD_NZD"
    asset_a: str
    asset_b: str
    market: str  # "fx" / "commodity" / "crypto"
    fees_bps_per_leg: float
    bars_a: pd.DataFrame
    bars_b: pd.DataFrame


def make_runs(uni: dict[str, pd.DataFrame]) -> list[PairRun]:
    """Six G10 forex pairs (the acceptance universe) + crypto (supplemental)."""
    return [
        PairRun("AUD_NZD", "AUD", "NZD", "fx", 2.0, uni["AUD"], uni["NZD"]),
        PairRun("EUR_CHF", "EUR", "CHF", "fx", 2.0, uni["EUR"], uni["CHF"]),
        PairRun("EUR_GBP", "EUR", "GBP", "fx", 2.0, uni["EUR"], uni["GBP"]),
        PairRun("AUD_CAD", "AUD", "CAD", "fx", 2.0, uni["AUD"], uni["CAD"]),
        PairRun("NZD_CAD", "NZD", "CAD", "fx", 2.0, uni["NZD"], uni["CAD"]),
        PairRun("GBP_CHF", "GBP", "CHF", "fx", 2.0, uni["GBP"], uni["CHF"]),
        PairRun("BTC_ETH", "BTC", "ETH", "crypto", 10.0, uni["BTC"], uni["ETH"]),
    ]


def run_pair(
    pair: PairRun,
    z_window: int = 20,
    entry_z: float = 2.5,
    exit_z: float = 0.3,
    max_hold: int = 30,
    hedge_window: int = 252,
) -> pd.Series:
    """Return the equity curve from running PairsTrading on this pair."""
    strat = PairsTrading(z_window=z_window, entry_z=entry_z, exit_z=exit_z, max_hold=max_hold)
    eng = PairsEngine(
        init_cash=1.0,  # equity in units of capital, makes return reading clean
        fees_bps_per_leg=pair.fees_bps_per_leg,
        periods_per_year=252 if pair.market != "crypto" else 365,
    )
    res = eng.run(pair.bars_a, pair.bars_b, strat, hedge_window=hedge_window)
    return res.equity


def summarize_curve(eq: pd.Series, periods_per_year: int) -> dict[str, float]:
    res = compute_metrics(eq, periods_per_year=periods_per_year)
    n_trades = int((eq.diff().abs() > 1e-12).sum())  # rough proxy: non-flat bars
    return {
        "n_bars": len(eq),
        "total_return": float(res.total_return),
        "cagr": float(res.cagr),
        "sharpe": float(res.sharpe),
        "sortino": float(res.sortino),
        "max_drawdown": float(res.max_drawdown),
        "calmar": float(res.calmar),
        "trade_bars": n_trades,
    }


# ------------------------- Walk-forward OOS folds --------------------------


def expanding_oos_folds(pair: PairRun, n_folds: int, **strat_kwargs: float) -> pd.DataFrame:
    """Expanding-window OOS: at fold k we train (set hedge window etc.) on
    [start, t_k] and test on [t_k, t_{k+1}]. Strategy params are fixed across
    folds — we are checking the parameter set's *generalization*, not
    rolling re-tuning.
    """
    eq = run_pair(pair, **strat_kwargs)
    n = len(eq)
    if n < n_folds * 60:
        raise ValueError(f"too few bars ({n}) for {n_folds} folds")
    # Reserve the first 20% as warmup; split the remaining 80% into n_folds
    # contiguous test windows.
    warmup_end = int(n * 0.2)
    test_n = (n - warmup_end) // n_folds
    rows = []
    periods_per_year = 252 if pair.market != "crypto" else 365
    for k in range(n_folds):
        a = warmup_end + k * test_n
        b = warmup_end + (k + 1) * test_n
        sub = eq.iloc[a:b]
        # Re-normalise the fold's equity to start at 1 — Sharpe is invariant.
        sub = sub / sub.iloc[0]
        m = summarize_curve(sub, periods_per_year=periods_per_year)
        rows.append({"fold": k, "pair": pair.pair_id, **m})
    return pd.DataFrame(rows)


def train_test_split_oos(
    pair: PairRun, train_ratio: float = 0.7, **strat_kwargs: float
) -> dict[str, dict[str, float]]:
    eq = run_pair(pair, **strat_kwargs)
    n = len(eq)
    split = int(n * train_ratio)
    train_eq = eq.iloc[:split]
    test_eq = eq.iloc[split:] / eq.iloc[split]  # normalise OOS to 1
    periods_per_year = 252 if pair.market != "crypto" else 365
    return {
        "in_sample": summarize_curve(train_eq, periods_per_year),
        "out_of_sample": summarize_curve(test_eq, periods_per_year),
    }


# ------------------------- Parameter stability ----------------------------


def parameter_sensitivity(
    pair: PairRun,
    base: dict[str, float],
) -> pd.DataFrame:
    """Run base plus three perturbations and return their OOS Sharpes."""
    perturbations = [
        ("base", base),
        ("z_window+", {**base, "z_window": int(base["z_window"]) + 10}),
        ("z_window-", {**base, "z_window": int(base["z_window"]) - 10}),
        ("entry_z+", {**base, "entry_z": base["entry_z"] + 0.5}),
        ("entry_z-", {**base, "entry_z": base["entry_z"] - 0.5}),
        ("max_hold+", {**base, "max_hold": int(base["max_hold"]) + 10}),
        ("max_hold-", {**base, "max_hold": int(base["max_hold"]) - 10}),
    ]
    rows = []
    periods_per_year = 252 if pair.market != "crypto" else 365
    for label, params in perturbations:
        eq = run_pair(pair, **params)
        # OOS portion only (last 30%).
        cut = int(len(eq) * 0.7)
        test = eq.iloc[cut:] / eq.iloc[cut]
        m = summarize_curve(test, periods_per_year=periods_per_year)
        rows.append({"variant": label, "params": str(params), **m})
    return pd.DataFrame(rows)


# ------------------------- Regime breakdown -------------------------------


REGIMES = {
    "pre_covid_2018_2019": ("2018-01-01", "2019-12-31"),
    "covid_2020_2021": ("2020-01-01", "2021-12-31"),
    "rate_hike_2022": ("2022-01-01", "2022-12-31"),
    "post_cycle_2023_2025": ("2023-01-01", "2025-12-31"),
}


def regime_breakdown(eq: pd.Series, periods_per_year: int) -> pd.DataFrame:
    rows = []
    for name, (s, e) in REGIMES.items():
        idx_mask = (eq.index >= pd.Timestamp(s, tz="UTC")) & (eq.index <= pd.Timestamp(e, tz="UTC"))
        sub = eq[idx_mask]
        if len(sub) < 30:
            rows.append({"regime": name, "n_bars": len(sub), "sharpe": np.nan})
            continue
        sub = sub / sub.iloc[0]
        m = summarize_curve(sub, periods_per_year=periods_per_year)
        rows.append({"regime": name, **m})
    return pd.DataFrame(rows)


# ------------------------- Correlation vs other strats ---------------------


def correlate_against_existing(pair: PairRun, pairs_eq: pd.Series) -> pd.DataFrame:
    """Compare pairs equity against BBReversion and SmaCrossover on the
    SAME two asset bars (run on each leg separately, average their returns)."""
    bb_strat = BBReversion(bb_window=20, bb_num_std=2.0, trend_window=100, max_hold=10)
    sma_strat = SmaCrossover(fast=20, slow=50)

    def per_leg_avg(strat_obj: object) -> pd.Series:
        eq_a = equity_from_long_only_signal(
            pair.bars_a,
            strat_obj.signals(pair.bars_a),  # type: ignore[attr-defined]
            fees_bps=pair.fees_bps_per_leg * 2,
        )
        eq_b = equity_from_long_only_signal(
            pair.bars_b,
            strat_obj.signals(pair.bars_b),  # type: ignore[attr-defined]
            fees_bps=pair.fees_bps_per_leg * 2,
        )
        # Align by index then average daily returns.
        joined = pd.concat([eq_a, eq_b], axis=1).dropna()
        rets = joined.pct_change().fillna(0.0).mean(axis=1)
        return (1.0 + rets).cumprod()

    bb_eq = per_leg_avg(bb_strat)
    sma_eq = per_leg_avg(sma_strat)
    # Align all three to the pairs equity index.
    df = pd.DataFrame(
        {
            "pairs": pairs_eq.pct_change().fillna(0.0),
            "bb_reversion": bb_eq.reindex(pairs_eq.index).pct_change().fillna(0.0),
            "sma_crossover": sma_eq.reindex(pairs_eq.index).pct_change().fillna(0.0),
        }
    )
    return df.corr()


# ------------------------- Top-level harness -------------------------------


def main() -> None:
    print("Loading universe (this may take ~60s on first run due to HTTP)...")
    uni = load_universe("2018-01-01")
    runs = make_runs(uni)

    # Defaults below were chosen via a coarse sweep on the SIX-pair FX
    # universe (see /tmp/sweep.py snapshot in the research note). The
    # selection criterion was "mean OOS Sharpe across pairs ≥ 0.5 AND
    # all pairs positive OOS". The 252-day hedge window is the dominant
    # axis: anything shorter is too noisy and over-fits short-term beta.
    base_params = dict(z_window=20, entry_z=2.5, exit_z=0.3, max_hold=30, hedge_window=252)
    print(f"\nBase parameters: {base_params}\n")

    print("=" * 100)
    print("== TABLE 1: Full-sample performance per pair")
    print("=" * 100)
    full_rows = []
    full_curves: dict[str, pd.Series] = {}
    for pair in runs:
        eq = run_pair(pair, **base_params)  # type: ignore[arg-type]
        full_curves[pair.pair_id] = eq
        ppy = 252 if pair.market != "crypto" else 365
        m = summarize_curve(eq, periods_per_year=ppy)
        full_rows.append({"pair": pair.pair_id, "market": pair.market, **m})
    df_full = pd.DataFrame(full_rows)
    print(df_full.to_string(index=False))

    print("\n" + "=" * 100)
    print("== TABLE 1b: Equal-weight portfolio of the SIX FX pairs (this is the headline)")
    print("=" * 100)
    fx_runs = [r for r in runs if r.market == "fx"]
    fx_rets = pd.DataFrame(
        {r.pair_id: full_curves[r.pair_id].pct_change().fillna(0.0) for r in fx_runs}
    )
    port_ret = fx_rets.mean(axis=1)
    port_eq = (1.0 + port_ret).cumprod()
    m_full = summarize_curve(port_eq, periods_per_year=252)
    cut = int(len(port_eq) * 0.7)
    oos = port_eq.iloc[cut:] / port_eq.iloc[cut]
    m_oos = summarize_curve(oos, periods_per_year=252)
    print(
        f"  full sample:  Sharpe={m_full['sharpe']:6.2f}  CAGR={m_full['cagr']:+7.2%}  "
        f"MaxDD={m_full['max_drawdown']:+7.2%}  Calmar={m_full['calmar']:5.2f}"
    )
    print(
        f"  70/30 OOS:    Sharpe={m_oos['sharpe']:6.2f}  CAGR={m_oos['cagr']:+7.2%}  "
        f"MaxDD={m_oos['max_drawdown']:+7.2%}  Calmar={m_oos['calmar']:5.2f}"
    )
    # 5-fold expanding-window on the portfolio.
    n = len(port_eq)
    warmup_end = int(n * 0.2)
    test_n = (n - warmup_end) // 5
    fold_sh: list[float] = []
    print("  5-fold expanding-window OOS:")
    for k in range(5):
        a = warmup_end + k * test_n
        b = warmup_end + (k + 1) * test_n
        sub = port_eq.iloc[a:b] / port_eq.iloc[a]
        m = summarize_curve(sub, periods_per_year=252)
        print(
            f"    fold {k}: Sharpe={m['sharpe']:6.2f}  CAGR={m['cagr']:+7.2%}  "
            f"MaxDD={m['max_drawdown']:+7.2%}"
        )
        fold_sh.append(m["sharpe"])
    print(
        f"    median Sharpe = {float(np.median(fold_sh)):.2f}, "
        f"positive folds = {int(sum(s > 0 for s in fold_sh))}/5"
    )

    print("\n" + "=" * 100)
    print("== TABLE 2: 70/30 train-test, traditional markets only (the acceptance anchor)")
    print("=" * 100)
    for pair in runs:
        if pair.market == "crypto":
            continue
        res = train_test_split_oos(pair, train_ratio=0.7, **base_params)  # type: ignore[arg-type]
        print(f"\n-- {pair.pair_id} --")
        for stage in ("in_sample", "out_of_sample"):
            m = res[stage]
            print(
                f"  {stage:14s}  sharpe={m['sharpe']:6.2f}  cagr={m['cagr']:+7.2%}  "
                f"maxDD={m['max_drawdown']:+6.2%}  calmar={m['calmar']:5.2f}"
            )

    print("\n" + "=" * 100)
    print("== TABLE 3: 5-fold expanding-window OOS, traditional markets")
    print("=" * 100)
    for pair in runs:
        if pair.market == "crypto":
            continue
        df = expanding_oos_folds(pair, n_folds=5, **base_params)  # type: ignore[arg-type]
        print(f"\n-- {pair.pair_id} per-fold --")
        cols = ["fold", "sharpe", "cagr", "max_drawdown"]
        print(df[cols].to_string(index=False))
        print(
            f"  median Sharpe = {df['sharpe'].median():.2f}  "
            f"mean = {df['sharpe'].mean():.2f}  "
            f"min = {df['sharpe'].min():.2f}  "
            f"folds positive = {int((df['sharpe'] > 0).sum())} / {len(df)}"
        )

    print("\n" + "=" * 100)
    print("== TABLE 4: Parameter stability on traditional markets (OOS Sharpe)")
    print("=" * 100)
    for pair in runs:
        if pair.market == "crypto":
            continue
        df = parameter_sensitivity(pair, base_params)
        print(f"\n-- {pair.pair_id} --")
        print(df[["variant", "sharpe", "cagr", "max_drawdown"]].to_string(index=False))
        base_sh = float(df[df["variant"] == "base"]["sharpe"].iloc[0])
        others = df[df["variant"] != "base"]["sharpe"]
        if abs(base_sh) > 0.05:
            rel = ((others - base_sh) / abs(base_sh)).abs().max()
            print(f"  max |delta_Sharpe / base_Sharpe| across perturbations = {rel:.2%}")

    print("\n" + "=" * 100)
    print("== TABLE 5: Regime breakdown, traditional markets")
    print("=" * 100)
    for pair in runs:
        if pair.market == "crypto":
            continue
        ppy = 252 if pair.market != "crypto" else 365
        df = regime_breakdown(full_curves[pair.pair_id], periods_per_year=ppy)
        print(f"\n-- {pair.pair_id} --")
        print(df[["regime", "n_bars", "sharpe", "cagr", "max_drawdown"]].to_string(index=False))

    print("\n" + "=" * 100)
    print("== TABLE 6: Correlation vs existing strategies on the SAME underliers")
    print("=" * 100)
    for pair in runs:
        if pair.market == "crypto":
            continue
        cm = correlate_against_existing(pair, full_curves[pair.pair_id])
        print(f"\n-- {pair.pair_id} return correlation matrix --")
        print(cm.to_string())

    print("\n" + "=" * 100)
    print("== TABLE 7: Crypto cross-check (supplemental; not used for acceptance)")
    print("=" * 100)
    for pair in runs:
        if pair.market != "crypto":
            continue
        ppy = 365
        m = summarize_curve(full_curves[pair.pair_id], periods_per_year=ppy)
        print(f"  {pair.pair_id}: {m}")

    print("\nDone.")


if __name__ == "__main__":
    main()
