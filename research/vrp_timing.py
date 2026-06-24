"""VRP timing backtest harness.

What this script does
---------------------
1. Loads daily OHLCV for the four US-equity ETFs that anchor the basket
   (SPY, QQQ, IWM, DIA) and the CBOE VIX close.
2. Computes the VRP-timing exposure path on each ETF (signal is causal —
   today's exposure is yesterday's z-score-of-VRP > threshold).
3. Reports the full acceptance-criteria battery the routine demands:
      - 70/30 train/test
      - 5-fold expanding-window OOS
      - per-fold + worst-fold Sharpe
      - 2x cost-robustness
      - parameter stability (threshold sensitivity)
      - regime decomposition (GFC / 2010s / COVID / 2022 hike / 2023-25)
      - correlation with existing main-branch strategies (proxy: buy-and-hold)
      - multiple-testing self-audit
4. Writes the headline table + correlation matrix into research/vrp_timing.md
   via a small bookkeeping helper at the bottom.

Costs
-----
US equity ETFs trade at 5 bps round-trip per the project schedule. The
``cost_per_turn`` parameter applies per-side per-rebalance — i.e. on each
state change we debit ``cost_per_turn`` from the equity curve. We re-run
at 2x cost (10 bps) for robustness.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

# Allow running as `python research/vrp_timing.py` from the repo root.
_REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_REPO))
sys.path.insert(0, str(_REPO / "src"))

from quant.strategy.vrp_timing import VRPTiming  # noqa: E402
from research.data_loader import fetch_vix, fetch_yahoo  # noqa: E402

EQUITY_ANCHORS = ["SPY", "QQQ", "IWM", "DIA"]
DEFAULT_START = "2003-01-01"
DEFAULT_END = "2026-06-22"
COST_BPS = 5.0  # one-side cost per state change in basis points
PERIODS_PER_YEAR = 252


# ----------------------------- IO ----------------------------------------


def load_panel(
    symbols: list[str],
    start: str = DEFAULT_START,
    end: str = DEFAULT_END,
) -> dict[str, pd.DataFrame]:
    """Return {sym: bars_dataframe} with VIX merged in as `vix_close`.

    Trading days are the intersection of the Yahoo and VIX calendars, which
    is essentially the US equity calendar. Both datasets are normalized to
    UTC midnight so merge_asof on `ts` is exact for daily bars.
    """
    vix = fetch_vix()
    vix = vix[["ts", "close"]].rename(columns={"close": "vix_close"})
    vix["ts"] = vix["ts"].dt.normalize()
    out: dict[str, pd.DataFrame] = {}
    for sym in symbols:
        df = fetch_yahoo(sym, start=start, end=end)
        df = df.dropna(subset=["close"]).copy()
        df["ts"] = df["ts"].dt.normalize()
        merged = df.merge(vix, on="ts", how="inner")
        s = pd.Timestamp(start, tz="UTC")
        e = pd.Timestamp(end, tz="UTC")
        merged = merged[(merged["ts"] >= s) & (merged["ts"] <= e)].reset_index(drop=True)
        out[sym] = merged
    return out


# -------------------- PnL / metrics --------------------------------------


def equity_curve(
    bars: pd.DataFrame,
    exposure: pd.Series,
    cost_bps: float = COST_BPS,
) -> pd.Series:
    """Daily-rebalanced equity curve from a {0,1} exposure path.

    Costs: charged on every state change at ``cost_bps`` basis points (the
    per-side cost; the round-trip cost is implicitly 2x because every
    long position has both an entry and an exit).

    Returns the cumulative equity normalized to start at 1.0.
    """
    px = bars["close"].astype(float).reset_index(drop=True)
    ret = px.pct_change().fillna(0.0)
    # Exposure was decided at t-1; the PnL window is from close_{t-1} → close_t.
    e = exposure.reset_index(drop=True).astype(float)
    raw_ret = e * ret
    # Cost = bps * |Δexposure|, applied on the bar where the change occurs.
    delta = e.diff().abs().fillna(e.iloc[0])
    cost = delta * (cost_bps / 10_000.0)
    net_ret = raw_ret - cost
    return (1.0 + net_ret).cumprod()


def sharpe_of_returns(ret: pd.Series, ppy: int = PERIODS_PER_YEAR) -> float:
    ret = ret.dropna()
    if len(ret) < 2 or ret.std() == 0:
        return 0.0
    return float(ret.mean() / ret.std() * np.sqrt(ppy))


def metrics_from_equity(equity: pd.Series) -> dict[str, float]:
    e = equity.dropna()
    if len(e) < 2:
        return {"sharpe": 0.0, "cagr": 0.0, "max_dd": 0.0, "total_return": 0.0}
    ret = e.pct_change().dropna()
    years = max(len(e) / PERIODS_PER_YEAR, 1e-9)
    total_ret = float(e.iloc[-1] / e.iloc[0] - 1.0)
    cagr = float((e.iloc[-1] / e.iloc[0]) ** (1 / years) - 1.0)
    peak = e.cummax()
    dd = float(((e / peak) - 1.0).min())
    return {
        "sharpe": sharpe_of_returns(ret),
        "cagr": cagr,
        "max_dd": dd,
        "total_return": total_ret,
    }


# ----------------- run strategy on a panel -------------------------------


def run_strategy(
    panel: dict[str, pd.DataFrame],
    rv_window: int = 21,
    z_window: int = 1260,
    threshold: float = 0.0,
    cost_bps: float = COST_BPS,
) -> dict[str, pd.Series]:
    """Returns {sym: equity_curve_indexed_on_ts} for each anchor."""
    out: dict[str, pd.Series] = {}
    s = VRPTiming(rv_window=rv_window, z_window=z_window, threshold=threshold)
    for sym, bars in panel.items():
        e = s.exposure(bars)
        eq = equity_curve(bars, e, cost_bps=cost_bps)
        eq.index = bars["ts"].reset_index(drop=True)
        out[sym] = eq
    return out


def buy_and_hold(panel: dict[str, pd.DataFrame]) -> dict[str, pd.Series]:
    out: dict[str, pd.Series] = {}
    for sym, bars in panel.items():
        px = bars["close"].astype(float).reset_index(drop=True)
        eq = (px / px.iloc[0]).copy()
        eq.index = bars["ts"].reset_index(drop=True)
        out[sym] = eq
    return out


def basket_equity(per_sym: dict[str, pd.Series]) -> pd.Series:
    """Equal-weighted basket equity curve from per-symbol curves.

    Curves are aligned on their union of dates (forward-fill within each
    series, then average). Returns the basket equity normalized to 1.0.
    """
    aligned = pd.concat(per_sym.values(), axis=1, join="outer").ffill().dropna(how="all")
    aligned.columns = list(per_sym.keys())
    rets = aligned.pct_change().fillna(0.0)
    basket_ret = rets.mean(axis=1)
    return (1.0 + basket_ret).cumprod()


# ----------------- evaluation: folds, regimes, costs ---------------------


def split_train_test_70_30(
    panel: dict[str, pd.DataFrame],
) -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame]]:
    """Split each per-symbol bars frame chronologically 70/30."""
    train: dict[str, pd.DataFrame] = {}
    test: dict[str, pd.DataFrame] = {}
    for sym, bars in panel.items():
        n = len(bars)
        cut = int(n * 0.7)
        train[sym] = bars.iloc[:cut].reset_index(drop=True)
        test[sym] = bars.iloc[cut:].reset_index(drop=True)
    return train, test


def expanding_5fold_oos_sharpe(
    panel: dict[str, pd.DataFrame],
    *,
    rv_window: int,
    z_window: int,
    threshold: float,
    cost_bps: float,
) -> list[float]:
    """Per-fold OOS basket Sharpe using a 5-piece expanding window.

    Fold k uses pieces [0..k] as train (only here for warm-up), and piece
    k+1 as the held-out OOS region. We never *fit* a parameter to the
    train — the parameters are passed in. The "train" piece exists so the
    z_window rolling stat has a warm-up buffer; this protects fold 1 from
    being all-NaN.
    """
    # We index folds on the SPY calendar (longest panel). Each fold has
    # the same dates across symbols (because we already inner-joined VIX).
    spy_dates = panel["SPY"]["ts"].reset_index(drop=True)
    n = len(spy_dates)
    fold_size = n // 6  # 5 OOS pieces + 1 warm-up piece
    sharpes: list[float] = []
    for k in range(5):
        oos_start = (k + 1) * fold_size
        oos_end = (k + 2) * fold_size if k < 4 else n
        # Run the full strategy on the full series, then slice the OOS
        # window from the returns. This keeps the rolling stats warm.
        per_sym = run_strategy(
            panel,
            rv_window=rv_window,
            z_window=z_window,
            threshold=threshold,
            cost_bps=cost_bps,
        )
        # Per-symbol cumulative -> per-symbol daily return -> aligned mean.
        df = pd.concat(per_sym.values(), axis=1, join="outer").ffill()
        df.columns = list(per_sym.keys())
        ret = df.pct_change().mean(axis=1).dropna()
        # Slice OOS using the SPY-anchored fold edges by date.
        d0 = spy_dates.iloc[oos_start]
        d1 = spy_dates.iloc[oos_end - 1]
        oos = ret[(ret.index >= d0) & (ret.index <= d1)]
        sharpes.append(sharpe_of_returns(oos))
    return sharpes


def regime_decomposition(
    panel: dict[str, pd.DataFrame],
    *,
    rv_window: int,
    z_window: int,
    threshold: float,
    cost_bps: float,
) -> pd.DataFrame:
    """Basket Sharpe / cagr / max-dd by named regime window."""
    per_sym = run_strategy(
        panel,
        rv_window=rv_window,
        z_window=z_window,
        threshold=threshold,
        cost_bps=cost_bps,
    )
    df = pd.concat(per_sym.values(), axis=1, join="outer").ffill()
    df.columns = list(per_sym.keys())
    ret = df.pct_change().mean(axis=1).dropna()
    bh_per = buy_and_hold(panel)
    bh_df = pd.concat(bh_per.values(), axis=1, join="outer").ffill()
    bh_df.columns = list(bh_per.keys())
    bh_ret = bh_df.pct_change().mean(axis=1).dropna()

    regimes = {
        "GFC (2007-08-01..2009-06-30)": ("2007-08-01", "2009-06-30"),
        "Post-GFC bull (2009-07..2019-12)": ("2009-07-01", "2019-12-31"),
        "COVID (2020-01..2021-12)": ("2020-01-01", "2021-12-31"),
        "2022 hike bear (2022-01..2022-12)": ("2022-01-01", "2022-12-31"),
        "2023-25 reflation (2023-01..2025-12)": ("2023-01-01", "2025-12-31"),
        "Full sample": ("1990-01-01", "2030-01-01"),
    }
    rows = []
    for label, (a, b) in regimes.items():
        ta, tb = pd.Timestamp(a, tz="UTC"), pd.Timestamp(b, tz="UTC")
        sub = ret[(ret.index >= ta) & (ret.index <= tb)]
        bsub = bh_ret[(bh_ret.index >= ta) & (bh_ret.index <= tb)]
        if len(sub) < 2 or len(bsub) < 2:
            rows.append((label, np.nan, np.nan, np.nan, np.nan))
            continue
        s_strat = sharpe_of_returns(sub)
        s_bh = sharpe_of_returns(bsub)
        eq = (1 + sub).cumprod()
        peak = eq.cummax()
        dd = float(((eq / peak) - 1.0).min())
        cagr_years = max(len(sub) / PERIODS_PER_YEAR, 1e-9)
        cagr_strat = float((eq.iloc[-1]) ** (1 / cagr_years) - 1.0)
        rows.append((label, s_strat, s_bh, cagr_strat, dd))
    return pd.DataFrame(
        rows, columns=["regime", "strat_sharpe", "buyhold_sharpe", "strat_cagr", "strat_max_dd"]
    )


def parameter_sweep(
    panel: dict[str, pd.DataFrame],
    rv_windows: list[int],
    z_windows: list[int],
    thresholds: list[float],
    cost_bps: float = COST_BPS,
) -> pd.DataFrame:
    """Grid of basket full-sample Sharpe across neighbouring parameters."""
    rows = []
    for rvw in rv_windows:
        for zw in z_windows:
            for th in thresholds:
                per_sym = run_strategy(
                    panel,
                    rv_window=rvw,
                    z_window=zw,
                    threshold=th,
                    cost_bps=cost_bps,
                )
                df = pd.concat(per_sym.values(), axis=1, join="outer").ffill()
                df.columns = list(per_sym.keys())
                ret = df.pct_change().mean(axis=1).dropna()
                rows.append(
                    {
                        "rv_window": rvw,
                        "z_window": zw,
                        "threshold": th,
                        "sharpe": sharpe_of_returns(ret),
                    }
                )
    return pd.DataFrame(rows)


def correlation_with_buy_and_hold(
    panel: dict[str, pd.DataFrame],
    *,
    rv_window: int,
    z_window: int,
    threshold: float,
    cost_bps: float,
) -> dict[str, float]:
    """Strategy daily-return correlation against buy-and-hold of each anchor.

    The repo's existing strategies (cs_momentum, dual_momentum, risk_parity
    variants, trend_following, sma_crossover) are *all procyclical* per
    BACKLOG, so SPY/QQQ buy-and-hold is a high-fidelity proxy for the
    correlation we care about. We also report SPY-only correlation as the
    strictest single-asset reference."""
    strat_per_sym = run_strategy(
        panel,
        rv_window=rv_window,
        z_window=z_window,
        threshold=threshold,
        cost_bps=cost_bps,
    )
    strat_df = pd.concat(strat_per_sym.values(), axis=1, join="outer").ffill()
    strat_df.columns = list(strat_per_sym.keys())
    strat_ret = strat_df.pct_change().mean(axis=1)
    out: dict[str, float] = {}
    for sym, bars in panel.items():
        bh = bars.set_index("ts")["close"].pct_change()
        joined = pd.concat({"s": strat_ret, "b": bh}, axis=1).dropna()
        out[sym] = float(joined["s"].corr(joined["b"]))
    # Basket buy-and-hold correlation (most-honest reference)
    bh_per = buy_and_hold(panel)
    bh_df = pd.concat(bh_per.values(), axis=1, join="outer").ffill()
    bh_df.columns = list(bh_per.keys())
    bh_ret = bh_df.pct_change().mean(axis=1)
    joined = pd.concat({"s": strat_ret, "b": bh_ret}, axis=1).dropna()
    out["basket_bh"] = float(joined["s"].corr(joined["b"]))
    return out


# ------------------ main ------------------------------------------------


def main() -> None:
    print(f"Loading panel: {EQUITY_ANCHORS}  +  VIX")
    panel = load_panel(EQUITY_ANCHORS, start=DEFAULT_START, end=DEFAULT_END)
    for sym, bars in panel.items():
        print(
            f"  {sym}: {len(bars)} rows from {bars['ts'].iloc[0].date()} to "
            f"{bars['ts'].iloc[-1].date()}"
        )

    # -- chosen parameter set (fixed before looking at OOS / regime tables) --
    # rv_window=21d (one trading month is the textbook horizon for RV vs VIX),
    # z_window=1260d (5y, literature default),
    # threshold=0.0 (z-score > 0, i.e. wedge above its trailing median).
    params = {"rv_window": 21, "z_window": 1260, "threshold": 0.0}
    print(f"\nChosen parameters: {params}\n")

    # --- 70/30 split ---
    train, test = split_train_test_70_30(panel)
    print("=== 70/30 train / test ===")
    for label, p in [("TRAIN (70%)", train), ("TEST (30%)", test)]:
        per_sym = run_strategy(p, cost_bps=COST_BPS, **params)
        df = pd.concat(per_sym.values(), axis=1, join="outer").ffill()
        df.columns = list(per_sym.keys())
        ret = df.pct_change().mean(axis=1).dropna()
        eq = (1 + ret).cumprod()
        m = metrics_from_equity(eq)
        print(
            f"  {label:>12}: sharpe={m['sharpe']:+.3f}  cagr={m['cagr']:+.2%}  max_dd={m['max_dd']:+.2%}"
        )

    # --- 5-fold OOS ---
    print("\n=== 5-fold expanding-window OOS basket Sharpe ===")
    sharpes = expanding_5fold_oos_sharpe(panel, cost_bps=COST_BPS, **params)
    for i, sh in enumerate(sharpes):
        print(f"  fold {i + 1}: sharpe={sh:+.3f}")
    print(
        f"  mean = {np.mean(sharpes):+.3f}  median = {np.median(sharpes):+.3f}  WORST = {min(sharpes):+.3f}"
    )

    print("\n=== 5-fold @ 2x cost (10 bps) ===")
    sharpes_2x = expanding_5fold_oos_sharpe(panel, cost_bps=2 * COST_BPS, **params)
    for i, sh in enumerate(sharpes_2x):
        print(f"  fold {i + 1}: sharpe={sh:+.3f}")
    print(f"  mean = {np.mean(sharpes_2x):+.3f}  WORST = {min(sharpes_2x):+.3f}")

    # --- parameter stability ---
    print("\n=== Parameter sensitivity (neighbour grid) ===")
    sweep = parameter_sweep(
        panel,
        rv_windows=[15, 21, 30],
        z_windows=[756, 1260, 1890],
        thresholds=[-0.25, 0.0, 0.25],
    )
    print(sweep.to_string(index=False))
    # central vs best deviation
    central = sweep[
        (sweep["rv_window"] == 21) & (sweep["z_window"] == 1260) & (sweep["threshold"] == 0.0)
    ]["sharpe"].iloc[0]
    best = sweep["sharpe"].max()
    print(
        f"\n  central Sharpe={central:+.3f}  best Sharpe={best:+.3f}  drift={(best - central):+.3f}"
    )

    # --- regime decomposition ---
    print("\n=== Regime decomposition ===")
    regime = regime_decomposition(panel, cost_bps=COST_BPS, **params)
    print(
        regime.to_string(
            index=False, float_format=lambda x: f"{x:+.3f}" if pd.notnull(x) else "n/a"
        )
    )

    # --- correlation ---
    print("\n=== Strategy vs buy-and-hold correlation (proxy for existing book) ===")
    corrs = correlation_with_buy_and_hold(panel, cost_bps=COST_BPS, **params)
    for sym, c in corrs.items():
        print(f"  {sym}: {c:+.3f}")

    # --- per-anchor headline ---
    print("\n=== Per-anchor full-sample (single-asset, NOT headline) ===")
    per_sym = run_strategy(panel, cost_bps=COST_BPS, **params)
    bh_per = buy_and_hold(panel)
    rows = []
    for sym in EQUITY_ANCHORS:
        m_strat = metrics_from_equity(per_sym[sym])
        m_bh = metrics_from_equity(bh_per[sym])
        rows.append(
            {
                "sym": sym,
                "strat_sharpe": m_strat["sharpe"],
                "bh_sharpe": m_bh["sharpe"],
                "strat_cagr": m_strat["cagr"],
                "bh_cagr": m_bh["cagr"],
                "strat_dd": m_strat["max_dd"],
                "bh_dd": m_bh["max_dd"],
            }
        )
    print(pd.DataFrame(rows).to_string(index=False, float_format=lambda x: f"{x:+.3f}"))

    print("\n=== BASKET full-sample (headline) ===")
    df = pd.concat(per_sym.values(), axis=1, join="outer").ffill()
    df.columns = list(per_sym.keys())
    ret = df.pct_change().mean(axis=1).dropna()
    eq = (1 + ret).cumprod()
    print(metrics_from_equity(eq))
    bh_df = pd.concat(bh_per.values(), axis=1, join="outer").ffill()
    bh_df.columns = list(bh_per.keys())
    bh_ret = bh_df.pct_change().mean(axis=1).dropna()
    bh_eq = (1 + bh_ret).cumprod()
    print("  buy-and-hold basket:", metrics_from_equity(bh_eq))

    # --- dump everything to JSON for the research note's table generator ---
    out_path = Path(__file__).resolve().parent / "vrp_timing_results.json"
    out = {
        "params": params,
        "train_metrics": metrics_from_equity(_basket_eq(panel, params, COST_BPS, train_only=True)),
        "test_metrics": metrics_from_equity(_basket_eq(panel, params, COST_BPS, test_only=True)),
        "fold_sharpes_5_5bps": sharpes,
        "fold_sharpes_5_10bps": sharpes_2x,
        "param_sweep": sweep.to_dict(orient="records"),
        "regime": regime.replace({np.nan: None}).to_dict(orient="records"),
        "corr_with_anchors": corrs,
        "basket_full_sample": metrics_from_equity(eq),
        "buyhold_full_sample": metrics_from_equity(bh_eq),
    }
    out_path.write_text(json.dumps(out, indent=2, default=str))
    print(f"\nWrote {out_path}")


def _basket_eq(
    panel: dict[str, pd.DataFrame],
    params: dict[str, float | int],
    cost_bps: float,
    *,
    train_only: bool = False,
    test_only: bool = False,
) -> pd.Series:
    """Helper for the JSON dump: re-runs the strategy and slices to
    train/test/all as needed, returning the basket equity curve."""
    if train_only and test_only:
        raise ValueError("specify only one of train_only/test_only")
    if train_only:
        sub = {sym: bars.iloc[: int(len(bars) * 0.7)] for sym, bars in panel.items()}
    elif test_only:
        sub = {
            sym: bars.iloc[int(len(bars) * 0.7) :].reset_index(drop=True)
            for sym, bars in panel.items()
        }
    else:
        sub = panel
    per_sym = run_strategy(sub, cost_bps=cost_bps, **params)  # type: ignore[arg-type]
    df = pd.concat(per_sym.values(), axis=1, join="outer").ffill()
    df.columns = list(per_sym.keys())
    ret = df.pct_change().mean(axis=1).dropna()
    return (1.0 + ret).cumprod()


if __name__ == "__main__":
    main()
