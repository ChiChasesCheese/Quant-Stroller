"""Walk-forward OOS stability test for TopKMomentumRP on crypto-19.

The in-sample result (Sharpe 0.89, Calmar 0.80 on full 2020-2026) looks
great. But crypto has only 6 years of data, so the sample size is ~1.5
"regime cycles" (bull-bear-bull). Walk-forward is the only defense
against "the whole backtest is one regime".

We use a tight walk-forward schedule because of the short history:
  train_size = 540 (~18 months — enough for 6-1 momentum + 200-day MA)
  test_size  = 180 (~6 months OOS)
  embargo    = 30  (cover longest feature lookback safely)
  step       = test_size (non-overlapping)

This gives ~7 OOS windows. We report per-window Sharpe + stitched OOS
Calmar. Pass criteria:
  - OOS Sharpe median > UniversalRP's OOS Sharpe median (or ≥ tie)
  - No window with Sharpe < -1.5 (catastrophic failure)
  - Stitched OOS MaxDD materially better than BH-EW-19
"""

from __future__ import annotations

import pandas as pd

from quant.backtest.evaluation import walk_forward_wide
from quant.backtest.metrics import compute_metrics
from quant.backtest.portfolio_engine import PortfolioEngine, buy_and_hold_equity
from quant.core.symbols import Symbol
from quant.data.storage.duckdb_store import DuckDBStore
from quant.strategy.topk_momentum_rp import TopKMomentumRP
from quant.strategy.universal_rp import UniversalRP

CRYPTO_19 = [
    "BTC/USDT",
    "ETH/USDT",
    "XRP/USDT",
    "ADA/USDT",
    "DOGE/USDT",
    "DOT/USDT",
    "AVAX/USDT",
    "LINK/USDT",
    "LTC/USDT",
    "SOL/USDT",
    "ATOM/USDT",
    "UNI/USDT",
    "NEAR/USDT",
    "AAVE/USDT",
    "FIL/USDT",
    "APT/USDT",
    "ARB/USDT",
    "OP/USDT",
    "SUI/USDT",
]


def load_panel() -> pd.DataFrame:
    with DuckDBStore() as s:
        frames: dict[str, pd.Series] = {}
        for code in CRYPTO_19:
            sym = Symbol(market="crypto", kind="spot", code=code)
            try:
                df = s.read_bars(sym, "1d")
                if len(df) > 0:
                    frames[code] = df.set_index("ts")["close"]
            except Exception:
                pass
    close = pd.DataFrame(frames).sort_index()
    close.index = pd.to_datetime(close.index).tz_convert(None) if close.index.tz else close.index
    close.index = close.index.normalize()
    close = close.groupby(close.index).last()
    # Per-column ffill after listing only
    for c in close.columns:
        fv = close[c].first_valid_index()
        if fv is not None:
            close.loc[fv:, c] = close.loc[fv:, c].ffill()
    first = close.apply(lambda s: s.first_valid_index()).min()
    return close.loc[first:].copy()


def stitch_oos(oos_eq: pd.Series, init_cash: float) -> pd.Series:
    prior_end = init_cash
    rebased = []
    for _, grp in oos_eq.groupby((oos_eq.index.to_series().diff() > pd.Timedelta(days=5)).cumsum()):
        scale = prior_end / grp.iloc[0]
        seg = grp * scale
        rebased.append(seg)
        prior_end = seg.iloc[-1]
    return pd.concat(rebased) if rebased else pd.Series(dtype=float)


def main() -> None:
    init_cash = 10_000.0
    fees_bps = 20.0
    ppy = 365
    target_vol = 0.25
    train_size, test_size, embargo = 540, 180, 30

    close = load_panel()
    print(
        f"crypto-19 panel: {close.index[0].date()}→{close.index[-1].date()}  "
        f"({len(close)} bars, {len(close.columns)} assets)"
    )
    print(f"WF schedule: train={train_size}d / test={test_size}d / embargo={embargo}d")
    print()

    eng = PortfolioEngine(init_cash=init_cash, fees_bps=fees_bps, periods_per_year=ppy)

    for label, strat in [
        (
            "UniversalRP",
            UniversalRP(
                vol_window=60,
                rebalance_days=30,
                regime_fast=50,
                regime_slow=200,
                target_vol=target_vol,
                periods_per_year=ppy,
            ),
        ),
        (
            "TopKMomentum(k=6)",
            TopKMomentumRP(
                top_k=6,
                vol_window=60,
                rebalance_days=30,
                regime_fast=50,
                regime_slow=200,
                mom_lookback=126,
                mom_skip=21,
                target_vol=target_vol,
                periods_per_year=ppy,
            ),
        ),
    ]:
        rows = []
        oos_segs: list[pd.Series] = []
        for i, (train, test) in enumerate(
            walk_forward_wide(close, train_size, test_size, embargo=embargo)
        ):
            window = pd.concat([train, test])
            w = strat.target_weights(window)
            test_w = w.loc[test.index]
            res = eng.run(test.copy(), test_w)
            rows.append(
                {
                    "window": i,
                    "train_start": train.index[0].date(),
                    "test_start": test.index[0].date(),
                    "test_end": test.index[-1].date(),
                    "sharpe": res.sharpe,
                    "cagr": res.cagr,
                    "max_dd": res.max_drawdown,
                    "total_return": res.total_return,
                }
            )
            oos_segs.append(res.equity)
        df = pd.DataFrame(rows)
        print(f"--- {label} ---")
        print(df.to_string(index=False))
        print(
            f"  OOS Sharpe: mean={df['sharpe'].mean():+.2f}  median={df['sharpe'].median():+.2f}  "
            f"min={df['sharpe'].min():+.2f}  max={df['sharpe'].max():+.2f}  "
            f"pos={int((df['sharpe'] > 0).sum())}/{len(df)}"
        )
        if oos_segs:
            stitched = stitch_oos(pd.concat(oos_segs), init_cash)
            m = compute_metrics(stitched, periods_per_year=ppy)
            print(
                f"  Stitched OOS: total={m.total_return:+.1%}  sharpe={m.sharpe:+.2f}  "
                f"maxDD={m.max_drawdown:+.1%}  calmar={m.calmar:+.2f}"
            )
        print()

    # BH-EW-19 baseline on full sample for reference
    ew = {c: 1.0 / len(close.columns) for c in close.columns}
    eq = buy_and_hold_equity(close, ew, init_cash=init_cash)
    m = compute_metrics(eq.dropna(), periods_per_year=ppy)
    print("--- BH-EW-19 (full sample reference) ---")
    print(
        f"  total={m.total_return:+.1%}  sharpe={m.sharpe:+.2f}  "
        f"maxDD={m.max_drawdown:+.1%}  calmar={m.calmar:+.2f}"
    )


if __name__ == "__main__":
    main()
