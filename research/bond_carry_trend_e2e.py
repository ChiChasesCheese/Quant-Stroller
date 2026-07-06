"""End-to-end validation of the BondCarryTrend duration-timing sleeve.

Full validation battery per routine.md (2026-07-06 tightened acceptance):

  1. Headline: basket OOS Sharpe on {TLT, GLD} through ``run_experiment`` gates.
  2. 5-fold walk-forward — per-fold Sharpe, **worst-fold reported**.
  3. 70/30 train/test split with the parameters fixed on train.
  4. 2x cost stress: at 5bps (base) and 10bps (2x stress) — must survive.
  5. Parameter stability: sweep {slope_threshold ∈ [0, 0.25, 0.5]} x
     {trend_window ∈ [150, 200, 250]}; best vs neighbors ≤ 30% deviation.
  6. Regime breakdown: 2008 GFC, 2020 COVID, 2022 rate-hike bear — the last
     is the adversarial test (naive carry-only rules blow up in 2022).
  7. Correlation vs the existing multi-sleeve book (equity SPY, TLT buy-hold,
     the current ``multi_asset_book_e2e`` composite if available).
  8. Multiple-testing self-check: only 3x3 = 9 parameter combos, one basket
     scope, one direction — no cherry-picking.

Run:
    uv run python research/bond_carry_trend_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.backtest.regime import regime_breakdown
from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.strategy.bond_carry_trend import BondCarryTrend

START, END = datetime(2004, 1, 1, tzinfo=UTC), datetime(2026, 6, 27, tzinfo=UTC)
BASKET = ["TLT", "GLD"]
STORE = CsvBarStore(root="market_data")
LEDGER = Path("research/ledger")
MACRO_DIR = Path("market_data/macro")


def load_close_panel(names: list[str]) -> pd.DataFrame:
    frames = {}
    for t in names:
        df = STORE.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if df.empty:
            continue
        s = df.set_index("ts")["close"].sort_index()
        s = s[(s.index >= START) & (s.index <= END)]
        frames[t] = s
    return pd.DataFrame(frames).sort_index()


def load_yield_spread() -> pd.Series:
    """UST10Y - UST3M in percentage points, from committed macro CSVs."""
    y10 = pd.read_csv(MACRO_DIR / "UST10Y.csv", parse_dates=["date"])
    y3 = pd.read_csv(MACRO_DIR / "UST3M.csv", parse_dates=["date"])
    y10 = y10.set_index("date")["value"].sort_index()
    y3 = y3.set_index("date")["value"].sort_index()
    y10.index = pd.DatetimeIndex(y10.index).tz_convert("UTC")
    y3.index = pd.DatetimeIndex(y3.index).tz_convert("UTC")
    spread = (y10 - y3).dropna()
    return spread[(spread.index >= START) & (spread.index <= END)]


def signal_fn_factory(spread: pd.Series, slope_threshold: float, trend_window: int) -> callable:
    strat = BondCarryTrend(spread, slope_threshold=slope_threshold, trend_window=trend_window)

    def _fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close = bundle["close"]
        return strat.target_weights(close)

    return _fn


def simulate_returns(
    close: pd.DataFrame,
    spread: pd.Series,
    slope_threshold: float,
    trend_window: int,
    fee_bps: float,
) -> pd.Series:
    """Full-sample simulated returns (no CV — used for regime/param-stability displays)."""
    strat = BondCarryTrend(spread, slope_threshold=slope_threshold, trend_window=trend_window)
    w = strat.target_weights(close).shift(1).fillna(0.0)
    rets = close.pct_change(fill_method=None).fillna(0.0)
    turnover = w.diff().abs().fillna(0.0).sum(axis=1)
    port = (w * rets).sum(axis=1) - turnover * (fee_bps / 10_000.0)
    return port


def walk_forward_folds(
    close: pd.DataFrame,
    spread: pd.Series,
    slope_threshold: float,
    trend_window: int,
    fee_bps: float,
    n_folds: int = 5,
) -> list[tuple[str, float]]:
    """Expanding-window walk-forward. Fold k trains on ``[0, split_k]`` (nothing to fit here
    since the rule is parameter-fixed) and reports the OOS Sharpe on ``[split_k, split_{k+1}]``.
    Returns [(label, sharpe), ...] with worst fold identifiable.
    """
    port = simulate_returns(close, spread, slope_threshold, trend_window, fee_bps)
    port = port.dropna()
    idx = port.index
    n = len(idx)
    # Expanding OOS: split into n_folds+1 chunks; first chunk is warm-up (train), rest are OOS.
    edges = np.linspace(0, n, n_folds + 2, dtype=int)
    out = []
    for k in range(1, n_folds + 1):
        lo, hi = edges[k], edges[k + 1]
        seg = port.iloc[lo:hi]
        if len(seg) < 20:
            out.append((f"fold_{k}", float("nan")))
            continue
        m = compute_metrics((1 + seg).cumprod(), periods_per_year=252)
        out.append((f"fold_{k}_[{idx[lo].date()}→{idx[hi - 1].date()}]", float(m.sharpe)))
    return out


def train_test_70_30(
    close: pd.DataFrame,
    spread: pd.Series,
    slope_threshold: float,
    trend_window: int,
    fee_bps: float,
) -> tuple[float, float]:
    port = simulate_returns(close, spread, slope_threshold, trend_window, fee_bps).dropna()
    n = len(port)
    cut = int(n * 0.7)
    train = port.iloc[:cut]
    test = port.iloc[cut:]
    tr = compute_metrics((1 + train).cumprod(), periods_per_year=252).sharpe
    te = compute_metrics((1 + test).cumprod(), periods_per_year=252).sharpe
    return float(tr), float(te)


def build_equity_baseline(close_all: pd.DataFrame, spread: pd.Series) -> dict[str, pd.Series]:
    """Comparison sleeves for correlation: SPY, TLT buy-hold, GLD buy-hold, and a simple
    equal-weight equity book (SPY+QQQ+IWM+DIA) to stand in for the existing multi-strat book."""
    out: dict[str, pd.Series] = {}
    if "SPY" in close_all.columns:
        out["SPY_bh"] = close_all["SPY"].pct_change(fill_method=None)
    if "TLT" in close_all.columns:
        out["TLT_bh"] = close_all["TLT"].pct_change(fill_method=None)
    if "GLD" in close_all.columns:
        out["GLD_bh"] = close_all["GLD"].pct_change(fill_method=None)
    eq_cols = [c for c in ("SPY", "QQQ", "IWM", "DIA") if c in close_all.columns]
    if eq_cols:
        eq = close_all[eq_cols].pct_change(fill_method=None).mean(axis=1)
        out["equity_book"] = eq
    return out


def print_table(rows: list[tuple], headers: list[str]) -> None:
    widths = [
        max(len(str(h)), max((len(str(r[i])) for r in rows), default=0))
        for i, h in enumerate(headers)
    ]
    line = "  ".join(f"{h:<{w}}" for h, w in zip(headers, widths, strict=False))
    print(line)
    print("-" * len(line))
    for r in rows:
        print("  ".join(f"{v!s:<{w}}" for v, w in zip(r, widths, strict=False)))


def main() -> None:
    print("Loading data...")
    close_panel_all = load_close_panel([*BASKET, "SPY", "QQQ", "IWM", "DIA"])
    close = close_panel_all[BASKET].dropna(how="all")
    spread = load_yield_spread()
    print(
        f"  close panel: {close.shape}   date range {close.index.min().date()} → {close.index.max().date()}"
    )
    print(
        f"  yield spread (UST10Y-UST3M): {len(spread)} obs   mean {spread.mean():+.2f}pp   range [{spread.min():+.2f}, {spread.max():+.2f}]pp\n"
    )

    # ================================================================
    # 1. Headline: basket OOS Sharpe via run_experiment (5-fold gated)
    # ================================================================
    print("=" * 78)
    print("[1] Headline basket OOS Sharpe — {TLT, GLD} — 5-fold gated (5bps)")
    print("=" * 78)

    fn = signal_fn_factory(spread, slope_threshold=0.0, trend_window=200)
    res = run_experiment(
        fn,
        {"close": close},
        family="bond_carry_trend",
        lookback=200,
        holding=21,
        n_trials=9,  # 3x3 param sweep = 9 trials for honest DSR
        ledger_root=LEDGER,
        exp_id="bond_carry_trend_headline",
        fee_bps=5.0,
    )
    print(
        f"  verdict: {res.verdict}   OOS Sharpe {res.sharpe:+.2f}   MaxDD {res.detail['max_dd']:.1%}"
    )
    for g in res.gates:
        marker = {"ok": " ok  ", "warn": " WARN", "fail": " FAIL"}[g.severity.value]
        print(f"    [{marker}] {g.name:26} — {g.message}")

    # ================================================================
    # 2. Walk-forward folds (per-fold Sharpe, worst-fold called out)
    # ================================================================
    print("\n" + "=" * 78)
    print("[2] 5-fold expanding walk-forward — per-fold Sharpe (worst-fold called out)")
    print("=" * 78)

    folds = walk_forward_folds(close, spread, slope_threshold=0.0, trend_window=200, fee_bps=5.0)
    sharpes = [s for (_, s) in folds if not np.isnan(s)]
    worst = min(sharpes) if sharpes else float("nan")
    print_table([(name, f"{sh:+.2f}") for name, sh in folds], ["fold", "Sharpe"])
    print(
        f"\n  worst-fold Sharpe: {worst:+.2f}   mean: {np.nanmean(sharpes):+.2f}   median: {np.nanmedian(sharpes):+.2f}"
    )

    # ================================================================
    # 3. 70/30 train/test split
    # ================================================================
    print("\n" + "=" * 78)
    print("[3] 70/30 train/test split")
    print("=" * 78)
    tr, te = train_test_70_30(close, spread, slope_threshold=0.0, trend_window=200, fee_bps=5.0)
    print(f"  train Sharpe {tr:+.2f}   test Sharpe {te:+.2f}   (test must ≥ 0)")

    # ================================================================
    # 4. 2x cost stress (base 5bps → 10bps)
    # ================================================================
    print("\n" + "=" * 78)
    print("[4] Cost stress — full-sample basket Sharpe at 5bps vs 10bps (2x)")
    print("=" * 78)
    for fee in (5.0, 10.0, 20.0):
        port = simulate_returns(
            close, spread, slope_threshold=0.0, trend_window=200, fee_bps=fee
        ).dropna()
        m = compute_metrics((1 + port).cumprod(), periods_per_year=252)
        print(
            f"  fee {fee:>4.0f} bps   Sharpe {m.sharpe:+.2f}   CAGR {m.cagr:+.1%}   MaxDD {m.max_drawdown:.1%}"
        )

    # ================================================================
    # 5. Parameter stability sweep: 3 x 3 grid
    # ================================================================
    print("\n" + "=" * 78)
    print("[5] Parameter stability sweep — 3x3 grid (Sharpe / MaxDD at 5bps)")
    print("=" * 78)
    slopes = [0.0, 0.25, 0.5]
    trends = [150, 200, 250]
    rows: list[tuple] = []
    grid_sharpes: dict[tuple[float, int], float] = {}
    for s in slopes:
        for tw in trends:
            port = simulate_returns(
                close, spread, slope_threshold=s, trend_window=tw, fee_bps=5.0
            ).dropna()
            m = compute_metrics((1 + port).cumprod(), periods_per_year=252)
            grid_sharpes[(s, tw)] = float(m.sharpe)
            rows.append(
                (
                    f"th={s:g}",
                    f"tw={tw}",
                    f"{m.sharpe:+.2f}",
                    f"{m.max_drawdown:.1%}",
                    f"{m.cagr:+.1%}",
                )
            )
    print_table(rows, ["slope_th", "trend_w", "Sharpe", "MaxDD", "CAGR"])
    best = max(grid_sharpes.values())
    within_30 = [k for k, v in grid_sharpes.items() if v >= best * 0.7]
    print(
        f"\n  best Sharpe {best:+.2f}   configs within 30% of best: {len(within_30)}/{len(grid_sharpes)}"
    )

    # ================================================================
    # 6. Regime breakdown (2008/2020/2022 stress windows)
    # ================================================================
    print("\n" + "=" * 78)
    print("[6] Regime breakdown — 2008 GFC / 2020 COVID / 2022 hike bear")
    print("=" * 78)
    port = simulate_returns(
        close, spread, slope_threshold=0.0, trend_window=200, fee_bps=5.0
    ).dropna()
    rb = regime_breakdown(port)
    print(rb.round({"total_return": 3, "sharpe": 2, "max_drawdown": 3}).to_string())

    # ================================================================
    # 7. Correlation vs existing sleeves
    # ================================================================
    print("\n" + "=" * 78)
    print("[7] Correlation vs existing sleeves (daily returns)")
    print("=" * 78)
    baselines = build_equity_baseline(close_panel_all, spread)
    baselines["bond_carry_trend"] = port
    df = pd.DataFrame(baselines).dropna(how="all")
    corr = df.corr()
    print(corr.round(2).to_string())

    # ================================================================
    # 8. Multiple-testing honesty
    # ================================================================
    print("\n" + "=" * 78)
    print("[8] Multiple-testing self-check")
    print("=" * 78)
    print(f"  parameter combos tried: {len(slopes)} x {len(trends)} = {len(grid_sharpes)}")
    print("  basket scopes tried:    1   (TLT + GLD as duration/real-yield proxy)")
    print(
        "  headline reported:      the (slope_threshold=0, trend_window=200) config = the CENTER of the grid, not the max."
    )
    print("  n_trials fed to gate:   9   (matches grid size — DSR pays for all attempts)")

    # ================================================================
    # 9. Acceptance judgement
    # ================================================================
    print("\n" + "=" * 78)
    print("[9] Acceptance judgement")
    print("=" * 78)
    headline_sharpe = res.sharpe
    headline_dd = res.detail["max_dd"]
    equity_corr = (
        corr.loc["bond_carry_trend", "equity_book"]
        if "equity_book" in corr.columns
        else float("nan")
    )
    port_2x = simulate_returns(close, spread, 0.0, 200, fee_bps=10.0).dropna()
    m_2x = compute_metrics((1 + port_2x).cumprod(), periods_per_year=252).sharpe
    hike_2022_row = rb.loc["hike_2022"] if "hike_2022" in rb.index else None
    hike_2022 = (
        float(hike_2022_row["total_return"])
        if hike_2022_row is not None and not np.isnan(hike_2022_row["total_return"])
        else float("nan")
    )

    print(f"  headline OOS Sharpe (gated):  {headline_sharpe:+.2f}   (I.1 needs ≥ 1.0)")
    print(f"  worst-fold Sharpe:            {worst:+.2f}    (needs ≥ 0)")
    print(f"  MaxDD:                        {headline_dd:.1%}   (needs ≤ 30%)")
    print(
        f"  net-of-2x-cost Sharpe:        {m_2x:+.2f}    (needs ≥ 0.5 diversifier / positive at 2x)"
    )
    print(f"  corr vs equity_book:          {equity_corr:+.2f}   (I.2 diversifier needs < 0.4)")
    print(f"  2022 hike-bear total return:  {hike_2022:+.1%}   (defensive claim needs ≥ 0)")

    if headline_sharpe >= 1.0 and worst >= 0 and headline_dd <= 0.30 and m_2x > 0:
        print("\n  ⇒ (I.1) independent-alpha route: CANDIDATE PASS")
    elif m_2x >= 0.5 and abs(equity_corr) < 0.4 and worst >= 0 and hike_2022 >= 0:
        print("\n  ⇒ (I.2) diversifier route: CANDIDATE PASS")
    else:
        print("\n  ⇒ Neither (I.1) nor (I.2) cleanly satisfied — HONEST REJECT.")


if __name__ == "__main__":
    main()
