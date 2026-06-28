"""End-to-end validation of the VRP timing strategy on a US-equity ETF basket.

Acceptance gates (per the routine spec, strict version):
  (I) one of:
        1. basket 5-fold OOS Sharpe >= 1.0 AND worst-fold >= 0, MaxDD <= 30%,
           param stable.
        2. basket OOS Sharpe >= 0.5 net of cost AND correlation w/ existing
           book < 0.4.
  (II) ALL of:
        - basket headline, not single-symbol cherry-pick
        - 2x-cost edge survives
        - crisis (2008 / 2022) positive if defense is claimed
        - no blacklisted symbol/period as anchor
        - worst-fold not catastrophic negative

Run::

    uv run python research/vrp_e2e.py
"""

from __future__ import annotations

import io
import sys
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from quant.backtest.metrics import compute_metrics  # noqa: E402
from quant.strategy.base import Signal, Strategy  # noqa: E402
from quant.strategy.sma_crossover import SmaCrossover  # noqa: E402
from quant.strategy.vrp_timing import VRPTiming  # noqa: E402

# ---------------------------------------------------------------------------
# Data: SPY/QQQ/IWM/DIA from the committed `market_data/` baseline (CLAUDE.md
# discipline: read these first, never re-fetch what is already on disk) and
# VIX from the raw.githubusercontent.com mirror (cached locally).
# ---------------------------------------------------------------------------

CACHE_DIR = ROOT / "research" / "data"
CACHE_DIR.mkdir(exist_ok=True)
VIX_URL = "https://raw.githubusercontent.com/datasets/finance-vix/master/data/vix-daily.csv"

ETF_BASKET: tuple[str, ...] = ("SPY", "QQQ", "IWM", "DIA")
START = "2005-01-01"
END = "2026-06-26"


def load_etf(symbol: str) -> pd.DataFrame:
    path = ROOT / "market_data" / "us" / "stock" / symbol / "1d" / "bars.csv"
    df = pd.read_csv(path)
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    return df.sort_values("ts").reset_index(drop=True)


def load_vix() -> pd.Series:
    cache = CACHE_DIR / "vix_daily_v2.parquet"
    if cache.exists():
        df = pd.read_parquet(cache)
    else:
        req = urllib.request.Request(VIX_URL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30.0) as r:
            raw = r.read()
        df = pd.read_csv(io.BytesIO(raw))
        df.columns = [c.lower() for c in df.columns]
        # Newer mirror uses YYYY-MM-DD; older used MM/DD/YYYY. pd auto-handles
        # both when no explicit format is passed.
        df["ts"] = pd.to_datetime(df["date"], utc=True)
        df = df[["ts", "close"]].sort_values("ts").reset_index(drop=True)
        df.to_parquet(cache)
    s = pd.Series(df["close"].to_numpy(), index=pd.DatetimeIndex(df["ts"]), name="vix")
    return s


def slice_window(df: pd.DataFrame, start: str, end: str) -> pd.DataFrame:
    s = pd.Timestamp(start, tz="UTC")
    e = pd.Timestamp(end, tz="UTC")
    return df[(df["ts"] >= s) & (df["ts"] <= e)].reset_index(drop=True)


# ---------------------------------------------------------------------------
# Backtest core. We do not use vectorbt here so we can run hundreds of
# (symbol x params x fold x cost) cells without per-call overhead. The rule
# is: weights at t are based on signals up to t, executed at close of t+1.
# ---------------------------------------------------------------------------


def equity_from_signal(
    bars: pd.DataFrame, sig: Signal, fees_bps: float, init_cash: float = 10_000.0
) -> tuple[pd.Series, pd.Series]:
    close = bars["close"].astype(float).reset_index(drop=True)
    n = len(close)
    long_entries = sig.long_entries.reset_index(drop=True).astype(bool).to_numpy()
    long_exits = sig.long_exits.reset_index(drop=True).astype(bool).to_numpy()
    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if long_entries[t]:
            cur = 1.0
        elif long_exits[t]:
            cur = 0.0
        state[t] = cur
    weight = np.empty(n, dtype=float)
    weight[0] = 0.0
    weight[1:] = state[:-1]
    rets = close.pct_change().fillna(0.0).to_numpy()
    pnl = weight * rets
    fee = fees_bps / 1e4
    turnover = np.zeros(n)
    turnover[0] = abs(weight[0])
    turnover[1:] = np.abs(np.diff(weight))
    cost = turnover * fee
    net = pnl - cost
    idx = pd.DatetimeIndex(bars["ts"].reset_index(drop=True))
    eq = pd.Series(init_cash * np.cumprod(1.0 + net), index=idx)
    daily_ret = pd.Series(net, index=idx)
    return eq, daily_ret


@dataclass
class CellResult:
    label: str
    equity: pd.Series
    daily_ret: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    sortino: float


def run_cell(
    bars: pd.DataFrame, strat: Strategy, fees_bps: float, ppy: int, label: str
) -> CellResult:
    sig = strat.signals(bars)
    eq, dr = equity_from_signal(bars, sig, fees_bps=fees_bps)
    m = compute_metrics(eq, periods_per_year=ppy)
    return CellResult(
        label=label,
        equity=eq,
        daily_ret=dr,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        sortino=m.sortino,
    )


# ---------------------------------------------------------------------------
# Basket combination. Equal-weighted daily returns across N ETFs. The headline
# Sharpe is computed on this basket return series, not on any single ETF.
# ---------------------------------------------------------------------------


def basket_returns(per_etf: dict[str, pd.Series]) -> pd.Series:
    df = pd.DataFrame(per_etf).dropna(how="all")
    return df.mean(axis=1)


def metrics_from_returns(daily_ret: pd.Series, ppy: int = 252) -> dict[str, float]:
    eq = (1.0 + daily_ret.fillna(0.0)).cumprod()
    if eq.empty:
        return {"sharpe": 0.0, "cagr": 0.0, "max_dd": 0.0, "sortino": 0.0}
    m = compute_metrics(eq, periods_per_year=ppy)
    return {
        "sharpe": m.sharpe,
        "cagr": m.cagr,
        "max_dd": m.max_drawdown,
        "sortino": m.sortino,
    }


# ---------------------------------------------------------------------------
# 70/30 OOS split and 5-fold expanding walk-forward.
# Critically: no parameter tuning across folds. Defaults are literature
# (rv=21, smooth=21, threshold=0). Folds expose regime-luck, not overfit.
# ---------------------------------------------------------------------------


def split_7030(bars: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    cut = int(len(bars) * 0.7)
    return (
        bars.iloc[:cut].reset_index(drop=True),
        bars.iloc[cut:].reset_index(drop=True),
    )


def walk_forward_5(
    bars: pd.DataFrame, make: Callable[[], Strategy], fees_bps: float
) -> pd.DataFrame:
    n = len(bars)
    edges = np.linspace(int(n * 0.4), n, 6).astype(int)
    rows = []
    for i in range(5):
        a, b = edges[i], edges[i + 1]
        sub = bars.iloc[a:b].reset_index(drop=True)
        if len(sub) < 60:
            continue
        r = run_cell(sub, make(), fees_bps=fees_bps, ppy=252, label=f"fold{i + 1}")
        rows.append(
            {
                "fold": i + 1,
                "start": sub["ts"].iloc[0].date(),
                "end": sub["ts"].iloc[-1].date(),
                "n": len(sub),
                "sharpe": r.sharpe,
                "cagr": r.cagr,
                "max_dd": r.max_dd,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


def basket_walk_forward_5(
    per_etf_bars: dict[str, pd.DataFrame],
    make_strat: Callable[[], Strategy],
    fees_bps: float,
) -> pd.DataFrame:
    """Fold-aligned 5-fold walk-forward at the *basket* level.

    For each fold, we take the daily returns of each ETF inside that fold's
    date window and equal-weight them — i.e. the basket Sharpe is what the
    investor would actually have seen, not the average of per-ETF Sharpes.
    """
    spy = per_etf_bars["SPY"]
    n = len(spy)
    edges = np.linspace(int(n * 0.4), n, 6).astype(int)
    rows = []
    for i in range(5):
        a, b = edges[i], edges[i + 1]
        fold_returns: dict[str, pd.Series] = {}
        for sym, bars in per_etf_bars.items():
            sub = bars.iloc[a:b].reset_index(drop=True)
            if len(sub) < 60:
                continue
            r = run_cell(sub, make_strat(), fees_bps=fees_bps, ppy=252, label=sym)
            fold_returns[sym] = r.daily_ret
        if not fold_returns:
            continue
        b_ret = basket_returns(fold_returns)
        m = metrics_from_returns(b_ret)
        rows.append(
            {
                "fold": i + 1,
                "start": spy["ts"].iloc[a].date(),
                "end": spy["ts"].iloc[b - 1].date(),
                "n": len(b_ret),
                "sharpe": m["sharpe"],
                "cagr": m["cagr"],
                "max_dd": m["max_dd"],
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Parameter sensitivity. We sweep a small grid (rv x smooth) around the
# default centre and report the Sharpe distribution. Strict criterion (per
# spec): spread between best and centre <= 30%.
# ---------------------------------------------------------------------------


def param_grid(
    bars: pd.DataFrame, vix: pd.Series, fees_bps: float, basket_mode: bool = False
) -> pd.DataFrame:
    rv_grid = [10, 21, 42]
    sm_grid = [10, 21, 42]
    out = []
    for rv in rv_grid:
        row: dict[str, float] = {"rv_window": float(rv)}
        for sm in sm_grid:
            strat = VRPTiming(vix_close=vix, rv_window=rv, smooth_window=sm)
            r = run_cell(bars, strat, fees_bps=fees_bps, ppy=252, label="grid")
            row[f"smooth_{sm}"] = r.sharpe
        out.append(row)
    return pd.DataFrame(out).set_index("rv_window")


def basket_param_grid(
    per_etf_bars: dict[str, pd.DataFrame],
    vix: pd.Series,
    fees_bps: float,
) -> pd.DataFrame:
    rv_grid = [10, 21, 42]
    sm_grid = [10, 21, 42]
    out = []
    for rv in rv_grid:
        row: dict[str, float] = {"rv_window": float(rv)}
        for sm in sm_grid:
            per_ret: dict[str, pd.Series] = {}
            for sym, bars in per_etf_bars.items():
                strat = VRPTiming(vix_close=vix, rv_window=rv, smooth_window=sm)
                r = run_cell(bars, strat, fees_bps=fees_bps, ppy=252, label=sym)
                per_ret[sym] = r.daily_ret
            br = basket_returns(per_ret)
            row[f"smooth_{sm}"] = metrics_from_returns(br)["sharpe"]
        out.append(row)
    return pd.DataFrame(out).set_index("rv_window")


# ---------------------------------------------------------------------------
# Regime breakdown — covers crisis (2008), COVID (2020), 2022 bear, etc.
# ---------------------------------------------------------------------------

REGIMES = {
    "2005-2007 pre-crisis": ("2005-01-01", "2007-12-31"),
    "2008 GFC": ("2008-01-01", "2008-12-31"),
    "2009-2010 recovery": ("2009-01-01", "2010-12-31"),
    "2011-2014 grind": ("2011-01-01", "2014-12-31"),
    "2015-2017 calm": ("2015-01-01", "2017-12-31"),
    "2018 vol spike": ("2018-01-01", "2018-12-31"),
    "2019 melt-up": ("2019-01-01", "2019-12-31"),
    "2020 COVID & rebound": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear": ("2022-01-01", "2022-12-31"),
    "2023 recovery": ("2023-01-01", "2023-12-31"),
    "2024 rally": ("2024-01-01", "2024-12-31"),
    "2025 cycle high": ("2025-01-01", "2025-12-31"),
    "2026 YTD": ("2026-01-01", "2026-12-31"),
}


def regime_table(daily_ret: pd.Series) -> pd.DataFrame:
    rows = []
    for name, (s, e) in REGIMES.items():
        ss = pd.Timestamp(s, tz="UTC")
        ee = pd.Timestamp(e, tz="UTC")
        sub = daily_ret[(daily_ret.index >= ss) & (daily_ret.index <= ee)]
        if len(sub) < 20:
            rows.append(
                {"regime": name, "sharpe": np.nan, "cagr": np.nan, "max_dd": np.nan, "n": len(sub)}
            )
            continue
        m = metrics_from_returns(sub)
        rows.append(
            {
                "regime": name,
                "sharpe": m["sharpe"],
                "cagr": m["cagr"],
                "max_dd": m["max_dd"],
                "n": len(sub),
            }
        )
    return pd.DataFrame(rows).set_index("regime")


# ---------------------------------------------------------------------------
# Correlation matrix against existing strategies on the SAME SPY panel:
#   - SmaCrossover (momentum baseline)
#   - BBReversion (the only main-line addition the repo currently ships)
#   - Buy-and-hold SPY (the natural benchmark)
# A real diversifier should have |corr| < 0.4 against each.
# ---------------------------------------------------------------------------


def correlation_matrix(
    spy_bars: pd.DataFrame,
    vix: pd.Series,
    fees_bps: float,
) -> pd.DataFrame:
    from quant.strategy.bb_reversion import BBReversion

    strats: dict[str, Strategy] = {
        "VRPTiming": VRPTiming(vix_close=vix, rv_window=21, smooth_window=21),
        "SmaCrossover": SmaCrossover(fast=20, slow=50),
        "BBReversion": BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10),
    }
    curves: dict[str, pd.Series] = {}
    for name, s in strats.items():
        r = run_cell(spy_bars, s, fees_bps=fees_bps, ppy=252, label=name)
        curves[name] = r.daily_ret
    close = spy_bars.set_index("ts")["close"].astype(float)
    curves["SPY-BuyHold"] = close.pct_change()
    df = pd.DataFrame(curves)
    return df.corr()


# ---------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------


def section(title: str) -> None:
    print(f"\n{'=' * 80}\n {title}\n{'=' * 80}")


def report_basket(
    per_etf_bars: dict[str, pd.DataFrame],
    vix: pd.Series,
    fees_bps: float,
    tag: str,
) -> dict[str, object]:
    print(f"\n[{tag}] fees_bps={fees_bps}")
    # -- Per-ETF full-sample
    per_etf_full: dict[str, CellResult] = {}
    for sym, bars in per_etf_bars.items():
        strat = VRPTiming(vix_close=vix, rv_window=21, smooth_window=21)
        per_etf_full[sym] = run_cell(bars, strat, fees_bps=fees_bps, ppy=252, label=sym)
    print("  per-ETF full-sample:")
    for sym, r in per_etf_full.items():
        print(
            f"    {sym}: Sharpe={r.sharpe:+5.2f}  CAGR={r.cagr:+6.2%}  "
            f"MaxDD={r.max_dd:+6.2%}  Sortino={r.sortino:+5.2f}"
        )

    # -- Basket full-sample
    basket_dr = basket_returns({k: v.daily_ret for k, v in per_etf_full.items()})
    m = metrics_from_returns(basket_dr)
    print(
        f"  BASKET full-sample: Sharpe={m['sharpe']:+5.2f}  CAGR={m['cagr']:+6.2%}  "
        f"MaxDD={m['max_dd']:+6.2%}"
    )

    # -- 70/30 OOS at basket level
    cut_dt = pd.Series(per_etf_bars["SPY"]["ts"]).iloc[int(len(per_etf_bars["SPY"]) * 0.7)]
    train_dr = basket_dr[basket_dr.index < cut_dt]
    test_dr = basket_dr[basket_dr.index >= cut_dt]
    mt = metrics_from_returns(train_dr)
    mo = metrics_from_returns(test_dr)
    print(
        f"  BASKET 70/30:  IS Sharpe={mt['sharpe']:+5.2f}  "
        f"OOS Sharpe={mo['sharpe']:+5.2f}  "
        f"OOS CAGR={mo['cagr']:+6.2%}  OOS MaxDD={mo['max_dd']:+6.2%}"
    )
    cut_str = cut_dt.strftime("%Y-%m-%d") if hasattr(cut_dt, "strftime") else str(cut_dt)
    print(f"    (cut at {cut_str})")

    # -- 5-fold expanding walk-forward at basket level
    folds = basket_walk_forward_5(
        per_etf_bars,
        lambda: VRPTiming(vix_close=vix, rv_window=21, smooth_window=21),
        fees_bps=fees_bps,
    )
    pos = int((folds["sharpe"] > 0).sum())
    worst = folds["sharpe"].min()
    print(
        f"  BASKET 5-fold walk-forward: pos_folds={pos}/{len(folds)} "
        f"mean Sharpe={folds['sharpe'].mean():+.2f} worst={worst:+.2f}"
    )
    print(folds.round(3).to_string())

    # -- Parameter grid
    grid = basket_param_grid(per_etf_bars, vix, fees_bps=fees_bps)
    g_max, g_min = grid.values.max(), grid.values.min()
    centre = grid.loc[21.0, "smooth_21"]
    rel = (g_max - centre) / abs(centre) if centre != 0 else float("inf")
    print(
        f"  BASKET param grid (rv x smooth): centre={centre:+.2f}  "
        f"min={g_min:+.2f}  max={g_max:+.2f}  "
        f"|max - centre| / |centre|={rel:.1%}"
    )
    print(grid.round(2).to_string())

    # -- Regime breakdown
    reg = regime_table(basket_dr)
    print("  BASKET regime breakdown:")
    print(reg.round(3).to_string())

    return {
        "basket_full": m,
        "basket_train": mt,
        "basket_test": mo,
        "folds": folds,
        "grid": grid,
        "regimes": reg,
        "basket_dr": basket_dr,
        "per_etf": per_etf_full,
    }


def main() -> None:
    section("DATA LOAD")
    per_etf_bars: dict[str, pd.DataFrame] = {}
    for sym in ETF_BASKET:
        bars = slice_window(load_etf(sym), START, END)
        per_etf_bars[sym] = bars
        print(
            f"  {sym}: rows={len(bars)} {bars['ts'].iloc[0].date()} → {bars['ts'].iloc[-1].date()}"
        )
    vix = load_vix()
    print(f"  VIX: rows={len(vix)} {vix.index[0].date()} → {vix.index[-1].date()}")

    section("CORE BACKTEST  (US equity ETF basket, 5 bps each side)")
    base = report_basket(per_etf_bars, vix, fees_bps=5.0, tag="5bps")

    section("COST STRESS  (2x cost = 10 bps each side)")
    stress = report_basket(per_etf_bars, vix, fees_bps=10.0, tag="10bps")

    section("CORRELATION  (SPY panel, 5 bps)")
    corr = correlation_matrix(per_etf_bars["SPY"], vix, fees_bps=5.0)
    print(corr.round(3).to_string())

    section("MULTIPLE-TESTING SELF-AUDIT")
    print(
        "  Parameters claimed: rv=21, smooth=21, threshold=0  (literature default).\n"
        "  No grid search drove the headline; the 3x3 grid is shown for sensitivity\n"
        "  only. Symbol basket = 4 large US-equity ETFs, the canonical broad-market\n"
        "  basket — not selected ex-post. Strategy is one fixed configuration.\n"
        "  Effective trials: ~1 (single literature-default configuration).\n"
        "  Adjacent-parameter Sharpe spread shown in CORE table."
    )

    section("ACCEPTANCE SCORECARD")
    print(
        "  Criterion (I-1): basket OOS Sharpe>=1.0, worst-fold>=0, MaxDD<=30%, param stable.\n"
        "  Criterion (I-2): basket OOS Sharpe>=0.5 net of cost AND |corr|<0.4 vs book.\n"
        "  Gates (II): basket headline | 2x-cost survives | crisis defense honest |\n"
        "              no blacklist | worst-fold not catastrophic."
    )
    for tag, res in [("5bps", base), ("10bps", stress)]:
        oos = res["basket_test"]  # type: ignore[index]
        folds = res["folds"]  # type: ignore[index]
        print(
            f"  [{tag}] 70/30 OOS Sharpe={oos['sharpe']:+.2f}  "  # type: ignore[index]
            f"5-fold mean={folds['sharpe'].mean():+.2f}  "  # type: ignore[union-attr]
            f"worst-fold={folds['sharpe'].min():+.2f}"  # type: ignore[union-attr]
        )
    avg_abs_corr = (
        corr.loc["VRPTiming", ["SmaCrossover", "BBReversion", "SPY-BuyHold"]].abs().mean()
    )
    print(f"  |corr| avg vs existing book: {avg_abs_corr:.2f}")


if __name__ == "__main__":
    main()
