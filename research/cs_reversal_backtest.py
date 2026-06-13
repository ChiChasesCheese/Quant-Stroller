"""Validation harness for CSReversal — full traditional-market backtest.

Acceptance criteria reminder (per task spec — at least one must hold *on
traditional markets*; crypto is only a robustness supplement):

  1. OOS Sharpe >= 1.0, MaxDD <= 30%, parameters stable around the default.
  2. Equity-curve correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance with a clean economic story.

Universe (traditional markets, the binding acceptance scope):

  SPY                          -- regime gauge (not tradable inside CSReversal)
  AAPL, GOOGL, AMZN, META,     -- mega-cap equity cross-section
  NVDA, TSLA, BAC

Window: 2018-01-02 -> 2026-03-20 from raw.githubusercontent.com (8.2 years,
2065 daily bars). Costs: 5 bps per trade per task spec for US equities.

Usage::

    uv run python research/cs_reversal_backtest.py
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_loader import fetch_equity_panel

from quant.backtest.metrics import compute_metrics
from quant.backtest.portfolio_engine import (
    PortfolioEngine,
    buy_and_hold_equity,
)
from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.cs_reversal import CSReversal
from quant.strategy.portfolio_base import PortfolioStrategy
from quant.strategy.risk_parity import RiskParity

# ----------------------------------------------------------------------------
# Constants & universe
# ----------------------------------------------------------------------------

UNIVERSE = ["SPY", "AAPL", "GOOGL", "AMZN", "META", "NVDA", "TSLA", "BAC"]
REGIME_ASSET = "SPY"
TRADABLE = [c for c in UNIVERSE if c != REGIME_ASSET]
START = "2018-01-02"
END = "2026-03-20"
FEES_BPS_US = 5.0  # task spec for US equities
PPY_DAILY = 252


# ----------------------------------------------------------------------------
# Container types
# ----------------------------------------------------------------------------


@dataclass
class Result:
    name: str
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float

    @classmethod
    def from_equity(cls, name: str, equity: pd.Series, ppy: int = PPY_DAILY) -> Result:
        m = compute_metrics(equity, periods_per_year=ppy)
        return cls(
            name=name,
            equity=equity,
            sharpe=m.sharpe,
            cagr=m.cagr,
            max_dd=m.max_drawdown,
            total_return=m.total_return,
            sortino=m.sortino,
        )


# ----------------------------------------------------------------------------
# Pipeline helpers
# ----------------------------------------------------------------------------


def run_strategy(
    close: pd.DataFrame,
    strat: PortfolioStrategy,
    fees_bps: float = FEES_BPS_US,
    init_cash: float = 100_000.0,
    ppy: int = PPY_DAILY,
) -> Result:
    w = strat.target_weights(close)
    res = PortfolioEngine(init_cash=init_cash, fees_bps=fees_bps, periods_per_year=ppy).run(
        close=close, weights=w
    )
    return Result.from_equity(getattr(strat, "name", strat.__class__.__name__), res.equity, ppy)


def split_70_30(close: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    cut = int(len(close) * 0.70)
    return close.iloc[:cut].copy(), close.iloc[cut:].copy()


def expanding_folds(
    close: pd.DataFrame,
    strat_factory: callable,  # type: ignore[type-arg]
    n_folds: int = 5,
    min_train_frac: float = 0.30,
) -> pd.DataFrame:
    """Expanding-window walk-forward, no parameter tuning between folds.

    Fold i:  train (warmup only -- strategy is rule-based, not fit)
             test  = bars[edges[i] : edges[i+1]]
    """
    n = len(close)
    min_train = int(n * min_train_frac)
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    rows = []
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        sub = close.iloc[a:b].copy()
        if len(sub) < 30:
            continue
        # We feed the *entire history up to b* so rolling windows have proper
        # warmup, then take metrics on bars [a:b] only.
        full_to_b = close.iloc[:b].copy()
        strat = strat_factory()
        w = strat.target_weights(full_to_b)
        res = PortfolioEngine(
            init_cash=100_000.0, fees_bps=FEES_BPS_US, periods_per_year=PPY_DAILY
        ).run(close=full_to_b, weights=w)
        eq_fold = res.equity.iloc[a:b]
        m = compute_metrics(eq_fold, periods_per_year=PPY_DAILY)
        rows.append(
            {
                "fold": i + 1,
                "start": sub.index[0].date(),
                "end": sub.index[-1].date(),
                "n": len(sub),
                "sharpe": m.sharpe,
                "cagr": m.cagr,
                "max_dd": m.max_drawdown,
                "total_return": m.total_return,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


def regime_breakdown(equity: pd.Series, name: str) -> pd.DataFrame:
    """Sub-period metrics across the task-spec regimes."""
    regs = [
        ("2018-2019 pre-COVID", "2018-01-02", "2019-12-31"),
        ("2020-2021 COVID+bull", "2020-01-02", "2021-12-31"),
        ("2022 hike bear", "2022-01-02", "2022-12-31"),
        ("2023-2025 recovery", "2023-01-02", "2026-03-31"),
    ]
    rows = []
    for label, s, e in regs:
        s_ts = pd.Timestamp(s, tz="UTC")
        e_ts = pd.Timestamp(e, tz="UTC")
        sub = equity.loc[(equity.index >= s_ts) & (equity.index <= e_ts)]
        if len(sub) < 30:
            continue
        m = compute_metrics(sub, periods_per_year=PPY_DAILY)
        rows.append(
            {
                "regime": label,
                "n": len(sub),
                "sharpe": m.sharpe,
                "cagr": m.cagr,
                "max_dd": m.max_drawdown,
                "total_return": m.total_return,
            }
        )
    return pd.DataFrame(rows)


def daily_returns(equity: pd.Series) -> pd.Series:
    return equity.pct_change().dropna()


def correlation_matrix(curves: dict[str, pd.Series]) -> pd.DataFrame:
    rets = pd.DataFrame({k: daily_returns(v) for k, v in curves.items()})
    rets = rets.dropna(how="any")
    return rets.corr()


# ----------------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------------


def main() -> None:
    print("=" * 80)
    print("CSReversal validation — traditional US equity universe")
    print("=" * 80)
    close = fetch_equity_panel(UNIVERSE, START, END)
    print(f"\nPanel shape: {close.shape}  range: {close.index[0]} -> {close.index[-1]}")
    print(f"Tradable universe (7): {TRADABLE}")
    print(f"Regime gauge: {REGIME_ASSET}")

    # ------- 1. Full-sample headline -------
    print("\n1. Full-sample on default parameters (lookback=5, top_k=2, hold=3)")
    default = CSReversal(
        lookback=5,
        top_k=2,
        holding_period=3,
        vol_window=60,
        trend_window=200,
        regime_asset=REGIME_ASSET,
        use_regime=True,
        min_valid_history=60,
    )
    full = run_strategy(close, default)
    print(
        f"  Sharpe={full.sharpe:+.2f}  CAGR={full.cagr * 100:+.1f}%  "
        f"MaxDD={full.max_dd * 100:+.1f}%  Sortino={full.sortino:+.2f}  "
        f"TotRet={full.total_return * 100:+.1f}%"
    )

    # ------- 2. 70/30 OOS split (literature defaults; no in-sample tuning) -------
    print("\n2. 70/30 in-sample / out-of-sample split (no params fit on either side)")
    train, test = split_70_30(close)
    # Note: for OOS, we still need warmup on the test side. Solution: feed
    # the engine the full panel up to a given end-index and slice metrics.
    print(f"   Train: {train.index[0].date()} -> {train.index[-1].date()} (n={len(train)})")
    print(f"   Test:  {test.index[0].date()} -> {test.index[-1].date()} (n={len(test)})")
    res_train = run_strategy(train, default)
    # OOS: run on full panel, slice equity to test window
    w_full = default.target_weights(close)
    full_res = PortfolioEngine(
        init_cash=100_000.0, fees_bps=FEES_BPS_US, periods_per_year=PPY_DAILY
    ).run(close=close, weights=w_full)
    eq_test = full_res.equity.loc[full_res.equity.index >= test.index[0]]
    res_test = Result.from_equity("cs_reversal_oos", eq_test)
    print(
        f"   IS Sharpe={res_train.sharpe:+.2f}  CAGR={res_train.cagr * 100:+.1f}%  "
        f"MaxDD={res_train.max_dd * 100:+.1f}%"
    )
    print(
        f"   OOS Sharpe={res_test.sharpe:+.2f}  CAGR={res_test.cagr * 100:+.1f}%  "
        f"MaxDD={res_test.max_dd * 100:+.1f}%"
    )

    # ------- 3. 5-fold expanding walk-forward -------
    print("\n3. Expanding walk-forward (5 folds, no parameter tuning)")
    folds = expanding_folds(
        close,
        lambda: CSReversal(
            lookback=5,
            top_k=2,
            holding_period=3,
            vol_window=60,
            trend_window=200,
            regime_asset=REGIME_ASSET,
            use_regime=True,
            min_valid_history=60,
        ),
        n_folds=5,
    )
    print(folds.to_string(float_format=lambda x: f"{x:+.3f}"))
    print(
        f"   Mean OOS Sharpe across folds: {folds['sharpe'].mean():+.2f}  "
        f"Median: {folds['sharpe'].median():+.2f}  "
        f"Positive folds: {(folds['sharpe'] > 0).sum()}/{len(folds)}"
    )

    # ------- 4. Parameter grid (stability around the default) -------
    print("\n4. Parameter grid (3 lookbacks x 3 top_k, holding=3, trend=200) — full-sample Sharpe")
    grid = pd.DataFrame(
        index=pd.Index([3, 5, 7], name="lookback"),
        columns=pd.Index([1, 2, 3], name="top_k"),
        dtype=float,
    )
    for lb in [3, 5, 7]:
        for k in [1, 2, 3]:
            strat = CSReversal(
                lookback=lb,
                top_k=k,
                holding_period=3,
                vol_window=60,
                trend_window=200,
                regime_asset=REGIME_ASSET,
                use_regime=True,
                min_valid_history=60,
            )
            r = run_strategy(close, strat)
            grid.loc[lb, k] = r.sharpe
    print(grid.to_string(float_format=lambda x: f"{x:+.2f}"))
    spread = grid.values.max() - grid.values.min()
    print(
        f"   Default cell (lb=5, k=2) = {grid.loc[5, 2]:+.2f}.  "
        f"Grid spread = {spread:.2f}  Mean = {np.nanmean(grid.values):+.2f}"
    )

    # ------- 5. Regime decomposition (full sample, default params) -------
    print("\n5. Regime decomposition (full sample, default params)")
    reg = regime_breakdown(full.equity, "cs_reversal")
    print(reg.to_string(index=False, float_format=lambda x: f"{x:+.3f}"))

    # ------- 6. Correlation matrix vs existing strategies + benchmarks -------
    print("\n6. Daily-return correlation matrix on the same equity universe")
    cs_mom = CSMomentum(lookback=28, top_k=2, holding_period=7)
    rp = RiskParity(vol_window=60, rebalance_days=30, assets=TRADABLE)
    res_mom = run_strategy(close, cs_mom)
    res_rp = run_strategy(close, rp)
    bh_eq = buy_and_hold_equity(close[TRADABLE], {t: 1 / len(TRADABLE) for t in TRADABLE})
    bh = Result.from_equity("buy_and_hold_eqw", bh_eq)
    curves = {
        "CSReversal": full.equity,
        "CSMomentum": res_mom.equity,
        "RiskParity": res_rp.equity,
        "BuyHold_EW": bh.equity,
    }
    print("\n  Headline numbers for the same window")
    print(
        pd.DataFrame(
            {
                k: [r.sharpe, r.cagr, r.max_dd, r.total_return]
                for k, r in zip(
                    ["CSReversal", "CSMomentum", "RiskParity", "BuyHold_EW"],
                    [full, res_mom, res_rp, bh],
                    strict=False,
                )
            },
            index=["Sharpe", "CAGR", "MaxDD", "TotRet"],
        ).to_string(float_format=lambda x: f"{x:+.3f}")
    )
    corr = correlation_matrix(curves)
    print("\n  Correlation matrix")
    print(corr.to_string(float_format=lambda x: f"{x:+.3f}"))
    print(
        "\n  CSReversal absolute correlation vs CSMomentum / RiskParity / BuyHold: "
        f"{abs(corr.loc['CSReversal', 'CSMomentum']):.3f}, "
        f"{abs(corr.loc['CSReversal', 'RiskParity']):.3f}, "
        f"{abs(corr.loc['CSReversal', 'BuyHold_EW']):.3f}"
    )

    # ------- 7. Ablation: no regime filter -------
    print("\n7. Ablation: regime filter on vs off")
    no_regime = CSReversal(
        lookback=5,
        top_k=2,
        holding_period=3,
        vol_window=60,
        trend_window=200,
        regime_asset=REGIME_ASSET,
        use_regime=False,
        min_valid_history=60,
    )
    r_nf = run_strategy(close, no_regime)
    print(
        f"  Regime ON:  Sharpe={full.sharpe:+.2f}  CAGR={full.cagr * 100:+.1f}%  "
        f"MaxDD={full.max_dd * 100:+.1f}%"
    )
    print(
        f"  Regime OFF: Sharpe={r_nf.sharpe:+.2f}  CAGR={r_nf.cagr * 100:+.1f}%  "
        f"MaxDD={r_nf.max_dd * 100:+.1f}%"
    )

    # ------- 8. Crypto cross-check (robustness supplement, not acceptance) -------
    # Per task spec: crypto is allowed as additional robustness evidence but
    # cannot decide acceptance. We sanity-check the alpha exists outside the
    # equity universe on a parallel cross-section.
    print("\n8. Crypto cross-check (robustness supplement only — not acceptance)")
    try:
        from data_loader import fetch_coin

        coins = ["btc", "eth", "ltc", "sol"]
        coin_series = []
        for c in coins:
            try:
                df = fetch_coin(c)
                df = df[df["ts"] >= pd.Timestamp("2019-01-01", tz="UTC")]
                s = pd.Series(
                    df["close"].values,
                    index=pd.DatetimeIndex(df["ts"]),
                    name=c.upper(),
                )
                coin_series.append(s)
            except Exception as e:
                print(f"  skipped {c}: {e}")
        if len(coin_series) >= 3:
            crypto_close = pd.concat(coin_series, axis=1).dropna(how="all")
            crypto_close.index.name = "ts"
            # Use BTC as the regime gauge (most-mature crypto, ~the SPY of crypto).
            crypto_default = CSReversal(
                lookback=5,
                top_k=1,
                holding_period=3,
                vol_window=60,
                trend_window=200,
                regime_asset="BTC",
                use_regime=True,
                min_valid_history=60,
            )
            res_crypto = run_strategy(
                crypto_close,
                crypto_default,
                fees_bps=10.0,  # task spec for crypto
                ppy=365,
            )
            print(
                f"  Crypto (BTC regime, alts tradable): "
                f"Sharpe={res_crypto.sharpe:+.2f}  CAGR={res_crypto.cagr * 100:+.1f}%  "
                f"MaxDD={res_crypto.max_dd * 100:+.1f}%"
            )
        else:
            print("  not enough crypto data — skipping cross-check")
    except Exception as e:
        print(f"  crypto cross-check skipped: {e}")

    print("\n" + "=" * 80)
    print("Done")
    print("=" * 80)


if __name__ == "__main__":
    main()
