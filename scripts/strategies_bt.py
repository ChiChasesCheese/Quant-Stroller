"""Full-sample + walk-forward evaluation of the three crypto strategies,
with v1 (pure crypto) vs v2 (macro regime + cross-asset hedge + vol target)
side-by-side comparison.

Run:
    uv run python scripts/strategies_bt.py

What this script reports (per strategy, per variant):

  1. **Full-sample stats** — Sharpe / Sortino / CAGR / MaxDD / Calmar / turnover.
     Useful, but overfit-prone; mostly for sanity.

  2. **Walk-forward OOS** — for each of ~6 rolling windows, test on the
     next OOS slice with no re-optimization. Report the *distribution* of
     OOS Sharpes and stitched OOS equity.

  3. **Correlation with BTC buy-and-hold** — high corr means the "strategy"
     is really just BTC beta. We want low corr to justify holding it
     alongside spot BTC.

  4. **Turnover + implied cost** — annualized L1 weight turnover x fee_bps
     tells us how much of the Sharpe is fragile to fee assumptions.

v1 vs v2 diff:
  - v1: pure crypto, 10-coin universe
  - v2: 19-coin expanded universe + BTC 50/200 DMA regime filter; in crypto-
       bear, route to SPY+GLD (or GLD-only, or cash); 25% vol target throttle.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
from quant.backtest.evaluation import walk_forward_wide
from quant.backtest.portfolio_engine import PortfolioEngine, buy_and_hold_equity

from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.storage.duckdb_store import DuckDBStore
from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.portfolio_base import PortfolioStrategy
from quant.strategy.regime import HedgedStrategy
from quant.strategy.risk_parity import RiskParity
from quant.strategy.trend_following import TrendFollowing

# Expanded universe — top-20 majors (ex MKR which has no OKX/gate data).
# This reduces but does not eliminate survivorship bias; later-listed coins
# simply have NaN returns before their listing date, which CSMomentum's
# `min_valid_history` filter handles.
CRYPTO_UNIVERSE = [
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

# Cross-asset hedge: US equity broad ETF + gold ETF. These trade only on
# NYSE hours (5 days/week) — we forward-fill onto the crypto daily calendar
# so weekends show prior-Friday close (return = 0 on weekends, which is
# how it would actually be if you held through).
HEDGE_ASSETS = ["SPY", "GLD"]


def load_close_panel() -> pd.DataFrame:
    """Wide close panel for crypto + hedge assets on a unified daily index.

    Crypto is 7-day, SPY/GLD are 5-day. We union the calendars and ffill
    SPY/GLD across weekends. Vol/return on the filled weekend bars is 0,
    which is the correct economic behavior (the market was closed).
    """
    with DuckDBStore() as s:
        frames: dict[str, pd.Series] = {}
        for p in CRYPTO_UNIVERSE:
            sym = Symbol(market="crypto", kind="spot", code=p)
            try:
                df = s.read_bars(sym, "1d")
                if len(df) > 0:
                    frames[p] = df.set_index("ts")["close"]
            except Exception:
                pass
        for p in HEDGE_ASSETS:
            sym = Symbol(market="us", kind="stock", code=p)
            df = s.read_bars(sym, "1d")
            frames[p] = df.set_index("ts")["close"]

    close = pd.DataFrame(frames).sort_index()
    # Normalize index to date-only UTC to reconcile crypto/equity ts tzs.
    close.index = pd.to_datetime(close.index).tz_convert(None) if close.index.tz else close.index
    close.index = close.index.normalize()
    close = close.groupby(close.index).last()

    # Start of usable panel = first date BTC has data (2020-01-01 approx)
    btc_start = close["BTC/USDT"].first_valid_index()
    close = close.loc[btc_start:].copy()
    # Forward-fill SPY/GLD over crypto weekends. ffill is safe (no future info).
    for h in HEDGE_ASSETS:
        close[h] = close[h].ffill()
    return close


@dataclass
class RunStats:
    name: str
    sharpe: float
    sortino: float
    cagr: float
    total_return: float
    max_dd: float
    calmar: float
    turnover_ann: float
    corr_btc: float
    fee_cost_ann: float


def run_portfolio(
    close: pd.DataFrame,
    strat: PortfolioStrategy,
    init_cash: float,
    fees_bps: float,
) -> tuple[RunStats, pd.Series]:
    eng = PortfolioEngine(init_cash=init_cash, fees_bps=fees_bps, periods_per_year=365)
    w = strat.target_weights(close)
    res = eng.run(close, w)

    btc_eq = close["BTC/USDT"] / close["BTC/USDT"].dropna().iloc[0] * init_cash
    btc_rets = btc_eq.pct_change().dropna()
    strat_rets = res.returns.reindex(btc_rets.index).fillna(0.0)
    corr = float(strat_rets.corr(btc_rets))

    turnover_ann = float(res.turnover.sum() * 365 / max(len(res.turnover), 1))

    stats = RunStats(
        name=strat.name,
        sharpe=res.sharpe,
        sortino=res.sortino,
        cagr=res.cagr,
        total_return=res.total_return,
        max_dd=res.max_drawdown,
        calmar=res.calmar,
        turnover_ann=turnover_ann,
        corr_btc=corr,
        fee_cost_ann=turnover_ann * fees_bps / 10_000.0,
    )
    return stats, res.equity


def baseline_btc_hold(close: pd.DataFrame, init_cash: float) -> tuple[RunStats, pd.Series]:
    btc = close["BTC/USDT"].dropna()
    eq = btc / btc.iloc[0] * init_cash
    m = compute_metrics(eq, periods_per_year=365)
    stats = RunStats(
        name="BUY-HOLD BTC",
        sharpe=m.sharpe,
        sortino=m.sortino,
        cagr=m.cagr,
        total_return=m.total_return,
        max_dd=m.max_drawdown,
        calmar=m.calmar,
        turnover_ann=0.0,
        corr_btc=1.0,
        fee_cost_ann=0.0,
    )
    return stats, eq


def baseline_equal_weight(close: pd.DataFrame, init_cash: float) -> tuple[RunStats, pd.Series]:
    # Equal-weight on the CRYPTO subset only, at each asset's first trading
    # day; let it drift (no rebal). Hedge assets not included to keep
    # apples-to-apples with v1 benchmarks.
    crypto_cols = [c for c in CRYPTO_UNIVERSE if c in close.columns]
    weights = {c: 1.0 / len(crypto_cols) for c in crypto_cols}
    eq = buy_and_hold_equity(close[crypto_cols], weights, init_cash=init_cash)
    m = compute_metrics(eq.dropna(), periods_per_year=365)
    btc = close["BTC/USDT"]
    btc_eq = btc / btc.dropna().iloc[0] * init_cash
    corr = float(eq.pct_change().corr(btc_eq.pct_change()))
    stats = RunStats(
        name=f"BUY-HOLD EW crypto-{len(crypto_cols)}",
        sharpe=m.sharpe,
        sortino=m.sortino,
        cagr=m.cagr,
        total_return=m.total_return,
        max_dd=m.max_drawdown,
        calmar=m.calmar,
        turnover_ann=0.0,
        corr_btc=corr,
        fee_cost_ann=0.0,
    )
    return stats, eq


def fmt_stats(s: RunStats) -> str:
    return (
        f"ret={s.total_return:+8.1%}  cagr={s.cagr:+6.1%}  "
        f"sharpe={s.sharpe:+.2f}  sortino={s.sortino:+.2f}  "
        f"maxDD={s.max_dd:+6.1%}  calmar={s.calmar:+.2f}  "
        f"turnover={s.turnover_ann:.1f}x  fee_drag={s.fee_cost_ann:.1%}  "
        f"corrBTC={s.corr_btc:+.2f}"
    )


def walk_forward_stats(
    close: pd.DataFrame,
    strat: PortfolioStrategy,
    train_size: int,
    test_size: int,
    embargo: int,
    init_cash: float,
    fees_bps: float,
) -> tuple[pd.DataFrame, pd.Series]:
    rows = []
    oos_equity_segments: list[pd.Series] = []
    eng = PortfolioEngine(init_cash=init_cash, fees_bps=fees_bps, periods_per_year=365)

    for i, (train, test) in enumerate(
        walk_forward_wide(close, train_size, test_size, embargo=embargo)
    ):
        # Feed train+test into strategy so features at test-start have
        # adequate history. Engine's shift(1) enforces causality.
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
                "test_bars": len(test),
                "sharpe": res.sharpe,
                "cagr": res.cagr,
                "max_dd": res.max_drawdown,
                "total_return": res.total_return,
            }
        )
        oos_equity_segments.append(res.equity)

    df = pd.DataFrame(rows)
    oos = pd.concat(oos_equity_segments) if oos_equity_segments else pd.Series(dtype=float)
    return df, oos


def stitch_oos(oos_eq: pd.Series, init_cash: float) -> pd.Series:
    """Rebase each OOS window so each starts where the previous ended."""
    prior_end = init_cash
    rebased = []
    for _, grp in oos_eq.groupby((oos_eq.index.to_series().diff() > pd.Timedelta(days=5)).cumsum()):
        scale = prior_end / grp.iloc[0]
        seg = grp * scale
        rebased.append(seg)
        prior_end = seg.iloc[-1]
    return pd.concat(rebased) if rebased else pd.Series(dtype=float)


def make_v1_and_v2_strategies(
    crypto_assets: list[str],
) -> list[tuple[str, PortfolioStrategy]]:
    """Return (label, strategy) pairs.

    v1 = pure crypto. v2 = HedgedStrategy wrapping the same crypto core.
    Same hyperparams on the crypto side so the only diff is the regime +
    hedge + vol-target overlay.
    """
    core_csm = CSMomentum(lookback=28, top_k=3, holding_period=7, min_valid_history=60)
    core_trend = TrendFollowing(
        entry_lookback=20, exit_lookback=10, regime_filter=True, trend_period=100
    )
    core_rp = RiskParity(
        vol_window=60, rebalance_days=30, assets=["BTC/USDT", "ETH/USDT", "SOL/USDT"]
    )

    def wrap(core: PortfolioStrategy) -> HedgedStrategy:
        return HedgedStrategy(
            crypto_strategy=core,
            crypto_assets=crypto_assets,
            btc_col="BTC/USDT",
            spy_col="SPY",
            gld_col="GLD",
            regime_fast=50,
            regime_slow=200,
            vol_target=0.25,
            vol_window=30,
        )

    return [
        ("v1-csm", core_csm),
        ("v2-csm", wrap(core_csm)),
        ("v1-trend", core_trend),
        ("v2-trend", wrap(core_trend)),
        ("v1-rp", core_rp),
        ("v2-rp", wrap(core_rp)),
    ]


def main() -> None:
    init_cash = 10_000.0
    # Conservative fee: 10 bps OKX taker + 10 bps slippage/impact = 20 bps.
    # 12 bps (prev default) was optimistic for a retail spot basket.
    fees_bps = 20.0

    close = load_close_panel()
    print(f"Panel: {close.index[0].date()} → {close.index[-1].date()}  ({len(close)} bars)")
    print(f"  crypto: {len([c for c in CRYPTO_UNIVERSE if c in close.columns])} assets")
    print(f"  hedge:  {', '.join(HEDGE_ASSETS)}")
    first_valid = close.apply(lambda c: c.first_valid_index()).dropna().dt.date
    for asset, dt in first_valid.sort_values().items():
        print(f"    {asset:12s}  first trade {dt}")
    print()

    crypto_assets = [c for c in CRYPTO_UNIVERSE if c in close.columns]
    variants = make_v1_and_v2_strategies(crypto_assets)

    # ========== 1. Full sample ==========
    print("=" * 140)
    print(f"FULL SAMPLE (in-sample; fees={fees_bps:.0f} bps)")
    print("=" * 140)

    full_runs: list[tuple[RunStats, pd.Series]] = []
    for label, strat in variants:
        stats, eq = run_portfolio(close, strat, init_cash, fees_bps)
        stats.name = f"{label:12s}"
        full_runs.append((stats, eq))
    full_runs.append(baseline_btc_hold(close, init_cash))
    full_runs.append(baseline_equal_weight(close, init_cash))

    for stats, _ in full_runs:
        print(f"{stats.name:28s}  {fmt_stats(stats)}")

    # ========== 2. Walk-forward ==========
    print()
    print("=" * 140)
    print("WALK-FORWARD OOS  (train 730 / test 180 / embargo 30, non-overlapping)")
    print("=" * 140)
    train_size, test_size, embargo = 730, 180, 30

    for label, strat in variants:
        wf_df, oos_eq = walk_forward_stats(
            close, strat, train_size, test_size, embargo, init_cash, fees_bps
        )
        print(f"\n--- {label} ---")
        print(wf_df.to_string(index=False))
        if len(wf_df) > 0:
            print(
                f"  OOS Sharpe stats:  mean={wf_df['sharpe'].mean():+.2f}  "
                f"median={wf_df['sharpe'].median():+.2f}  "
                f"min={wf_df['sharpe'].min():+.2f}  "
                f"max={wf_df['sharpe'].max():+.2f}  "
                f"pos_windows={int((wf_df['sharpe'] > 0).sum())}/{len(wf_df)}"
            )
            stitched = stitch_oos(oos_eq, init_cash)
            if len(stitched) > 0:
                m = compute_metrics(stitched, periods_per_year=365)
                print(
                    f"  Stitched OOS:      total={m.total_return:+.1%}  "
                    f"sharpe={m.sharpe:+.2f}  maxDD={m.max_drawdown:+.1%}  "
                    f"calmar={m.calmar:+.2f}"
                )

    # ========== 3. Save curves ==========
    out_df = pd.DataFrame({stats.name.strip(): eq for stats, eq in full_runs if eq is not None})
    out_df.to_csv("data/strategy_equity.csv")
    print("\nSaved full-sample equity curves to data/strategy_equity.csv")


if __name__ == "__main__":
    main()
