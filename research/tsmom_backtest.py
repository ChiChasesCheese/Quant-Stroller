"""TSMomentum validation harness — FX panel as the traditional-market anchor.

Per CLAUDE.md the *acceptance* decision must be based on traditional
markets (equities or FX). Crypto can show up as a secondary robustness
table. The sandbox blocks every host except raw.githubusercontent.com,
so the traditional-market data source we use is the Federal Reserve's
H.10 daily FX rates (datasets/exchange-rates on GitHub), spanning 22
country lines back to 1971.

Universe (G10 + DKK + SGD as a near-G10 EM/Asia anchor):
  EUR, JPY, GBP, CAD, CHF, AUD, NZD, SEK, NOK, DKK, SGD

All series are normalized to "USD per 1 unit of foreign currency", so a
rising price means the foreign currency is appreciating vs USD — which
is what TSMOM treats as "the asset went up". Long-only TSMOM then says:
hold currencies whose past 252-day return is positive, equal-risk-weighted
by inverse 60-day vol, capped at ``max_weight_per_asset``, rebalanced
monthly.

What this harness reports
-------------------------
1) Per-symbol single-asset OOS Sharpe + drawdown.
2) Multi-asset basket OOS Sharpe + drawdown.
3) Walk-forward 5-fold expanding window (each fold trains on all bars
   strictly before the test window — there is no parameter tuning, so
   "train" is purely a warm-up requirement and OOS Sharpe is what we
   read).
4) Parameter stability across 3 lookbacks {126, 252, 378}.
5) Regime decomposition: 2020-2021, 2022, 2023-2025.
6) Crypto cross-check (BTC/ETH/SOL) — supplementary, not for acceptance.
7) Correlation matrix vs all existing portfolio strategies on the FX
   universe, on daily returns.

Run with: ``uv run python research/tsmom_backtest.py``.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from data_loader import fetch_coin, fetch_fx_panel

from quant.backtest.metrics import compute_metrics
from quant.strategy.tsmom import TSMomentum

# --------------------------- config ---------------------------

FX_UNIVERSE = [
    "Euro",
    "Japan",
    "United Kingdom",
    "Canada",
    "Switzerland",
    "Australia",
    "New Zealand",
    "Sweden",
    "Norway",
    "Denmark",
    "Singapore",
]

START = "2018-01-01"  # 8+ years of OOS-relevant data given lookback=252
END = "2026-06-10"  # latest available in the Fed CSV at fetch time

# Cost models per CLAUDE.md.
FX_BPS = 2.0
CRYPTO_BPS = 10.0

# Periods per year for annualization.
PPY_BUSINESS = 252  # FX H.10 is a business-day series
PPY_CRYPTO = 365


# --------------------------- helpers ---------------------------


def _equity_from_weights(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    fees_bps: float,
) -> pd.Series:
    """Inline cash-shared backtester for daily target-weight panels.

    Sidesteps the vectorbt PortfolioEngine for two reasons:
      - vectorbt's group-portfolio plumbing forces an int64 index in some
        code paths, which fights tz-aware UTC.
      - We need to repeatedly re-run on sub-panels (walk-forward + per-asset
        + per-regime), and a self-contained two-line implementation is much
        easier to audit for causality than a third-party harness.

    Causality: weights[t] is interpreted as decided by EoD t-1 and filled
    at close t. Engine shifts the weight panel by 1 row before pricing.

    Fees: applied symmetrically to the L1 turnover ``|Δw|`` at each bar.
    """
    if not close.index.equals(weights.index):
        raise ValueError("close and weights must share the same index")
    if not list(close.columns) == list(weights.columns):
        raise ValueError("close and weights must have matching columns")

    daily_ret = close.pct_change(fill_method=None).fillna(0.0)
    w_exec = weights.shift(1).fillna(0.0)
    gross = (w_exec * daily_ret).sum(axis=1)
    turnover = w_exec.diff().abs().sum(axis=1).fillna(0.0)
    cost = turnover * (fees_bps / 10_000.0)
    net = gross - cost
    equity = (1.0 + net).cumprod()
    return equity


def _equity_summary(equity: pd.Series, ppy: int) -> dict[str, float]:
    res = compute_metrics(equity, periods_per_year=ppy)
    return {
        "total_return": float(res.total_return),
        "cagr": float(res.cagr),
        "sharpe": float(res.sharpe),
        "sortino": float(res.sortino),
        "max_drawdown": float(res.max_drawdown),
        "calmar": float(res.calmar),
    }


def _slice(panel: pd.DataFrame, start: str, end: str | None = None) -> pd.DataFrame:
    s = pd.Timestamp(start, tz="UTC")
    e = pd.Timestamp(end, tz="UTC") if end else panel.index.max()
    return panel.loc[(panel.index >= s) & (panel.index <= e)]


# --------------------------- single-asset TSMOM equity ---------------------------


@dataclass(frozen=True)
class Run:
    name: str
    equity: pd.Series
    metrics: dict[str, float]


def _run_tsmom(
    close: pd.DataFrame,
    fees_bps: float,
    ppy: int,
    lookback: int = 252,
    vol_window: int = 60,
    target_vol: float = 0.10,
    max_weight_per_asset: float = 0.30,
    rebalance_period: int = 21,
) -> Run:
    strat = TSMomentum(
        lookback=lookback,
        vol_window=vol_window,
        target_vol=target_vol,
        max_weight_per_asset=max_weight_per_asset,
        rebalance_period=rebalance_period,
        periods_per_year=ppy,
    )
    w = strat.target_weights(close)
    eq = _equity_from_weights(close, w, fees_bps=fees_bps)
    metrics = _equity_summary(eq, ppy=ppy)
    name = (
        f"tsmom_L{lookback}_V{vol_window}_tv{int(target_vol * 100):02d}_"
        f"cap{int(max_weight_per_asset * 100):02d}_R{rebalance_period}"
    )
    return Run(name=name, equity=eq, metrics=metrics)


# --------------------------- walk-forward OOS ---------------------------


def walk_forward_eval(
    close: pd.DataFrame,
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train_frac: float = 0.4,
    **kwargs: object,
) -> pd.DataFrame:
    """Expanding-window walk-forward. Train fold = warm-up window (no tuning).

    Splits the panel into ``n_folds`` equally-sized test slices over the
    "OOS" portion (i.e. bars past ``min_train_frac`` of the total length).
    For each fold, runs the strategy on bars [0 : test_end], then reports
    metrics restricted to the test slice. Because we never tune parameters,
    the "train" portion is just historical context the strategy needs to
    compute the 252-day return at the first test bar.
    """
    n = len(close)
    train_end = int(n * min_train_frac)
    test_bars = n - train_end
    fold_len = test_bars // n_folds
    rows: list[dict[str, object]] = []
    for k in range(n_folds):
        ts = train_end + k * fold_len
        te = train_end + (k + 1) * fold_len if k < n_folds - 1 else n
        sub = close.iloc[:te]
        run = _run_tsmom(sub, fees_bps=fees_bps, ppy=ppy, **kwargs)
        # restrict metrics to the test slice
        eq_oos = run.equity.iloc[ts:te]
        if len(eq_oos) < 5:
            continue
        # Rebase to start at 1.0 so per-fold sharpe is unaffected by prefix.
        eq_oos = eq_oos / eq_oos.iloc[0]
        m = _equity_summary(eq_oos, ppy=ppy)
        rows.append(
            {
                "fold": k + 1,
                "test_start": str(close.index[ts].date()),
                "test_end": str(close.index[te - 1].date()),
                **m,
            }
        )
    return pd.DataFrame(rows)


# --------------------------- regime decomposition ---------------------------


REGIMES: dict[str, tuple[str, str]] = {
    "2020-2021 (COVID)": ("2020-01-01", "2021-12-31"),
    "2022 (bear / hikes)": ("2022-01-01", "2022-12-31"),
    "2023-2025 (recovery)": ("2023-01-01", "2025-12-31"),
}


def regime_metrics(
    close: pd.DataFrame,
    fees_bps: float,
    ppy: int,
    **kwargs: object,
) -> pd.DataFrame:
    run = _run_tsmom(close, fees_bps=fees_bps, ppy=ppy, **kwargs)
    rows: list[dict[str, object]] = []
    for regime_name, (s, e) in REGIMES.items():
        eq = _slice(run.equity.to_frame("equity"), s, e)["equity"]
        if len(eq) < 5:
            continue
        eq = eq / eq.iloc[0]
        m = _equity_summary(eq, ppy=ppy)
        rows.append({"regime": regime_name, **m})
    return pd.DataFrame(rows)


# --------------------------- correlation vs existing strategies ---------------------------


def _existing_strategy_returns(close: pd.DataFrame, ppy: int) -> pd.DataFrame:
    """Run every existing PortfolioStrategy on the same FX panel and return
    a wide frame of daily returns (post-costs at FX_BPS = 2 bps)."""
    from quant.strategy.cs_momentum import CSMomentum
    from quant.strategy.dual_momentum import DualMomentumRotation
    from quant.strategy.momentum_tilted_rp import MomentumTiltedRP
    from quant.strategy.risk_parity import RiskParity
    from quant.strategy.topk_momentum_rp import TopKMomentumRP
    from quant.strategy.universal_rp import UniversalRP

    out: dict[str, pd.Series] = {}

    def _eq(label: str, w: pd.DataFrame) -> None:
        eq = _equity_from_weights(
            close, w.reindex(columns=close.columns).fillna(0.0), fees_bps=FX_BPS
        )
        ret = eq.pct_change(fill_method=None).dropna()
        out[label] = ret

    # All ctors invoked with default args to stay engine-agnostic — any
    # strategy that legitimately doesn't fit FX is simply skipped.
    candidates: list[tuple[str, object]] = [
        ("cs_momentum", CSMomentum(lookback=28, top_k=3, holding_period=21)),
        ("risk_parity", RiskParity()),
        ("universal_rp", UniversalRP()),
        ("momentum_tilted_rp", MomentumTiltedRP()),
        ("topk_momentum_rp", TopKMomentumRP()),
    ]
    for label, strat in candidates:
        try:
            w = strat.target_weights(close)  # type: ignore[attr-defined]
            _eq(label, w)
        except Exception as exc:
            print(f"  [corr] skipping {label}: {type(exc).__name__}: {exc}")
    # DualMomentum needs a safe asset by name; pick CHF (the historical
    # "safe haven" of the G10 FX basket).
    try:
        w = DualMomentumRotation(safe_asset="CHF").target_weights(close)
        _eq("dual_momentum", w)
    except Exception as exc:
        print(f"  [corr] skipping dual_momentum: {type(exc).__name__}: {exc}")

    # Our new strategy
    tsmom_run = _run_tsmom(close, fees_bps=FX_BPS, ppy=ppy)
    out["tsmom_NEW"] = tsmom_run.equity.pct_change(fill_method=None).dropna()
    return pd.DataFrame(out).dropna(how="all")


def correlation_matrix(close: pd.DataFrame, ppy: int) -> pd.DataFrame:
    rets = _existing_strategy_returns(close, ppy=ppy)
    return rets.corr()


# --------------------------- main ---------------------------


def main() -> None:
    pd.set_option("display.float_format", lambda x: f"{x:0.4f}")
    pd.set_option("display.width", 160)
    pd.set_option("display.max_columns", 20)

    # ---- FX panel ----
    fx = fetch_fx_panel(FX_UNIVERSE)
    fx = _slice(fx, START, END)
    # Drop any column that's all-NaN inside the window.
    fx = fx.dropna(axis=1, how="all")
    print("\n=== FX UNIVERSE (USD per FX unit) ===")
    print(
        f"date range: {fx.index.min().date()} → {fx.index.max().date()}  "
        f"({len(fx)} bars, {fx.shape[1]} currencies)"
    )
    print(f"columns: {list(fx.columns)}")
    print()

    # ---- Per-symbol single-asset TSMOM ----
    print("=== TRADITIONAL MARKET: per-currency single-asset TSMOM ===")
    per_sym_rows: list[dict[str, object]] = []
    for col in fx.columns:
        sub = fx[[col]]
        run = _run_tsmom(sub, fees_bps=FX_BPS, ppy=PPY_BUSINESS)
        per_sym_rows.append({"ccy": col, **run.metrics})
    print(pd.DataFrame(per_sym_rows).to_string(index=False))
    print()

    # ---- Multi-asset basket OOS over the full window ----
    basket = _run_tsmom(fx, fees_bps=FX_BPS, ppy=PPY_BUSINESS)
    print("=== TRADITIONAL MARKET: FX basket (full-window, in/OOS combined) ===")
    print(pd.Series(basket.metrics).to_string())
    print()

    # ---- 5-fold walk-forward OOS ----
    print("=== TRADITIONAL MARKET: walk-forward OOS (5 expanding folds, FX basket) ===")
    wf = walk_forward_eval(fx, fees_bps=FX_BPS, ppy=PPY_BUSINESS, n_folds=5)
    print(wf.to_string(index=False))
    print(f"OOS-fold mean Sharpe   : {wf['sharpe'].mean():0.3f}")
    print(f"OOS-fold median Sharpe : {wf['sharpe'].median():0.3f}")
    print(f"OOS-fold worst Sharpe  : {wf['sharpe'].min():0.3f}")
    print(f"OOS-fold worst MaxDD   : {wf['max_drawdown'].min():0.3f}")
    print()

    # ---- Parameter stability ----
    print("=== PARAMETER STABILITY: lookback ∈ {126, 252, 378} on FX basket ===")
    rows = []
    for lb in (126, 252, 378):
        r = _run_tsmom(fx, fees_bps=FX_BPS, ppy=PPY_BUSINESS, lookback=lb)
        rows.append({"lookback": lb, **r.metrics})
    stab = pd.DataFrame(rows)
    print(stab.to_string(index=False))
    print()

    # ---- Regime decomposition ----
    print("=== REGIME DECOMPOSITION: FX basket ===")
    reg = regime_metrics(fx, fees_bps=FX_BPS, ppy=PPY_BUSINESS)
    print(reg.to_string(index=False))
    print()

    # ---- Correlation with existing strategies ----
    print("=== CORRELATION (daily returns) vs existing strategies on FX panel ===")
    corr = correlation_matrix(fx, ppy=PPY_BUSINESS)
    print(corr.round(3).to_string())
    print()
    if "tsmom_NEW" in corr.columns:
        cols = [c for c in corr.columns if c != "tsmom_NEW"]
        print(f"tsmom_NEW max |corr|: {corr.loc['tsmom_NEW', cols].abs().max():0.3f}")
        print(f"tsmom_NEW mean |corr|: {corr.loc['tsmom_NEW', cols].abs().mean():0.3f}")
    print()

    # ---- Crypto cross-check (supplementary, NOT for acceptance) ----
    print("=== SUPPLEMENTARY: crypto cross-check (BTC/ETH/SOL) ===")
    crypto_cols: list[pd.Series] = []
    for c in ["btc", "eth", "sol"]:
        try:
            df = fetch_coin(c)
            s = df.set_index("ts")["close"].sort_index()
            s.name = c.upper()
            crypto_cols.append(s)
        except Exception as exc:
            print(f"  skip {c}: {exc}")
    if crypto_cols:
        crypto = pd.concat(crypto_cols, axis=1).dropna(how="all")
        crypto = _slice(crypto, START, END)
        # Crypto trades 365 days/year → adjust PPY and rebalance period proportionally.
        cr_run = _run_tsmom(
            crypto,
            fees_bps=CRYPTO_BPS,
            ppy=PPY_CRYPTO,
            lookback=365,
            vol_window=60,
            rebalance_period=30,
        )
        print(pd.Series(cr_run.metrics).to_string())
    print()


if __name__ == "__main__":
    main()
