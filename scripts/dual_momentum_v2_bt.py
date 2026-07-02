"""DualMomentumV2 — validate multi-lookback + vol target + 1.5x leverage.

Compared to ``dual_momentum_bt.py``, this script evaluates whether the three
upgrades in v2 actually deliver higher risk-adjusted returns *without*
breaking the OOS stability we earned with v1.

Pass criteria (from past mistakes):
  - Bed A (9 ETFs, 16y): v2 OOS Sharpe ≥ v1 (0.76 mean / 0.66 median) AND
    v2 stitched OOS CAGR > v1 (+60.7% / 16y ≈ 3.0%/yr ... we want >6%)
  - Bed B (+ BTC/ETH, 6y): v2 OOS no longer collapses negative (v1 was
    -18.5%). Vol target should auto-cut crypto exposure when its realized
    vol spikes.

Not pass:
  - Any param tuning. Lookbacks, vol target (20%), leverage cap (1.5) are
    all fixed ex-ante from literature. If v2 loses, we log it and move on,
    not tune.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
from quant.backtest.evaluation import walk_forward_wide
from quant.backtest.portfolio_engine import PortfolioEngine, buy_and_hold_equity

from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.storage.duckdb_store import DuckDBStore
from quant.strategy.dual_momentum import DualMomentumRotation
from quant.strategy.dual_momentum_v2 import DualMomentumV2
from quant.strategy.portfolio_base import PortfolioStrategy

BED_A_ETFS = ["SPY", "QQQ", "IWM", "TLT", "IEF", "GLD", "DBC", "EFA", "EEM"]
BED_B_EXTRA = ["BTC/USDT", "ETH/USDT"]


def load_panel(codes_us: list[str], codes_crypto: list[str] | None = None) -> pd.DataFrame:
    codes_crypto = codes_crypto or []
    with DuckDBStore() as s:
        frames: dict[str, pd.Series] = {}
        for c in codes_us:
            sym = Symbol(market="us", kind="stock", code=c)
            df = s.read_bars(sym, "1d")
            frames[c] = df.set_index("ts")["close"]
        for c in codes_crypto:
            sym = Symbol(market="crypto", kind="spot", code=c)
            df = s.read_bars(sym, "1d")
            frames[c] = df.set_index("ts")["close"]
    close = pd.DataFrame(frames).sort_index()
    close.index = pd.to_datetime(close.index).tz_convert(None) if close.index.tz else close.index
    close.index = close.index.normalize()
    close = close.groupby(close.index).last()
    for c in close.columns:
        fv = close[c].first_valid_index()
        if fv is not None:
            close.loc[fv:, c] = close.loc[fv:, c].ffill()
    first = close.apply(lambda s: s.first_valid_index()).max()
    return close.loc[first:].copy()


@dataclass
class Row:
    label: str
    total_return: float
    cagr: float
    sharpe: float
    sortino: float
    max_dd: float
    calmar: float
    turnover: float


def eval_strat(
    close: pd.DataFrame,
    strat: PortfolioStrategy,
    fees_bps: float,
    ppy: int,
    init_cash: float,
    label: str,
) -> Row:
    eng = PortfolioEngine(init_cash=init_cash, fees_bps=fees_bps, periods_per_year=ppy)
    w = strat.target_weights(close)
    res = eng.run(close, w)
    turnover_ann = float(res.turnover.sum() * ppy / max(len(res.turnover), 1))
    return Row(
        label,
        res.total_return,
        res.cagr,
        res.sharpe,
        res.sortino,
        res.max_drawdown,
        res.calmar,
        turnover_ann,
    )


def eval_passive(
    close: pd.DataFrame, label: str, weights: dict[str, float], ppy: int, init_cash: float
) -> Row:
    eq = buy_and_hold_equity(close, weights, init_cash=init_cash)
    m = compute_metrics(eq.dropna(), periods_per_year=ppy)
    return Row(label, m.total_return, m.cagr, m.sharpe, m.sortino, m.max_drawdown, m.calmar, 0.0)


def fmt(r: Row) -> str:
    return (
        f"{r.label:26s}  ret={r.total_return:+9.1%}  cagr={r.cagr:+6.1%}  "
        f"sharpe={r.sharpe:+.2f}  sortino={r.sortino:+.2f}  "
        f"maxDD={r.max_dd:+6.1%}  calmar={r.calmar:+.2f}  "
        f"turnover={r.turnover:4.1f}x"
    )


def stitch_oos(oos_eq: pd.Series, init_cash: float) -> pd.Series:
    prior_end = init_cash
    rebased = []
    for _, grp in oos_eq.groupby((oos_eq.index.to_series().diff() > pd.Timedelta(days=5)).cumsum()):
        scale = prior_end / grp.iloc[0]
        seg = grp * scale
        rebased.append(seg)
        prior_end = seg.iloc[-1]
    return pd.concat(rebased) if rebased else pd.Series(dtype=float)


def walk_forward_eval(
    close: pd.DataFrame,
    strat: PortfolioStrategy,
    train_size: int,
    test_size: int,
    embargo: int,
    fees_bps: float,
    ppy: int,
    init_cash: float,
) -> tuple[pd.DataFrame, pd.Series]:
    eng = PortfolioEngine(init_cash=init_cash, fees_bps=fees_bps, periods_per_year=ppy)
    rows = []
    segs: list[pd.Series] = []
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
                "test_start": test.index[0].date(),
                "test_end": test.index[-1].date(),
                "sharpe": res.sharpe,
                "cagr": res.cagr,
                "max_dd": res.max_drawdown,
                "total_return": res.total_return,
            }
        )
        segs.append(res.equity)
    return pd.DataFrame(rows), pd.concat(segs) if segs else pd.Series(dtype=float)


def run_bed_a(init_cash: float = 10_000.0) -> None:
    ppy, fees_bps = 252, 5.0
    close = load_panel(BED_A_ETFS)
    print(f"\n{'=' * 135}")
    print(f"BED A — 9 ETFs  ({close.index[0].date()}→{close.index[-1].date()}, {len(close)} bars)")
    print(f"Universe: {', '.join(close.columns)}")
    print("=" * 135)

    v1 = DualMomentumRotation(safe_asset="IEF", lookback_days=252, rebalance_days=21, top_k=1)
    v2 = DualMomentumV2(
        safe_asset="IEF",
        lookbacks=(63, 126, 252),
        rebalance_days=21,
        top_k=1,
        target_vol=0.20,
        vol_window=30,
        max_leverage=1.5,
        periods_per_year=ppy,
    )
    v2_no_lev = DualMomentumV2(
        safe_asset="IEF",
        lookbacks=(63, 126, 252),
        rebalance_days=21,
        top_k=1,
        target_vol=0.20,
        vol_window=30,
        max_leverage=1.0,
        periods_per_year=ppy,
    )

    print("\nFULL-SAMPLE (in-sample):")
    print(fmt(eval_strat(close, v1, fees_bps, ppy, init_cash, "v1 DualMomentum(k=1)")))
    print(fmt(eval_strat(close, v2_no_lev, fees_bps, ppy, init_cash, "v2 (no-leverage, 1.0x)")))
    print(fmt(eval_strat(close, v2, fees_bps, ppy, init_cash, "v2 DualMomentumV2 (1.5x)")))
    print(fmt(eval_passive(close, "BH-SPY", {"SPY": 1.0}, ppy, init_cash)))
    ew = {c: 1.0 / len(close.columns) for c in close.columns}
    print(fmt(eval_passive(close, f"BH-EW-{len(close.columns)}", ew, ppy, init_cash)))

    print("\nWALK-FORWARD OOS (3y train / 1y test / 30d embargo):")
    train_size, test_size, embargo = 756, 252, 30
    for label, strat in [
        ("v1 DualMomentum(k=1)", v1),
        ("v2 (no-leverage, 1.0x)", v2_no_lev),
        ("v2 DualMomentumV2 (1.5x)", v2),
    ]:
        df, eq = walk_forward_eval(
            close, strat, train_size, test_size, embargo, fees_bps, ppy, init_cash
        )
        print(f"\n--- {label} ---")
        print(df.to_string(index=False))
        print(
            f"  OOS Sharpe: mean={df['sharpe'].mean():+.2f}  median={df['sharpe'].median():+.2f}  "
            f"min={df['sharpe'].min():+.2f}  max={df['sharpe'].max():+.2f}  "
            f"pos={int((df['sharpe'] > 0).sum())}/{len(df)}"
        )
        stitched = stitch_oos(eq, init_cash)
        if len(stitched) > 0:
            m = compute_metrics(stitched, periods_per_year=ppy)
            print(
                f"  Stitched OOS: total={m.total_return:+.1%}  cagr={m.cagr:+.1%}  "
                f"sharpe={m.sharpe:+.2f}  maxDD={m.max_drawdown:+.1%}  calmar={m.calmar:+.2f}"
            )


def run_bed_b(init_cash: float = 10_000.0) -> None:
    ppy, fees_bps = 365, 10.0
    close = load_panel(BED_A_ETFS, BED_B_EXTRA)
    print(f"\n\n{'=' * 135}")
    print(
        f"BED B — 9 ETFs + BTC + ETH  ({close.index[0].date()}→{close.index[-1].date()}, {len(close)} bars)"
    )
    print(f"Universe: {', '.join(close.columns)}")
    print("=" * 135)

    # 365-day crypto calendar → scale lookbacks: (90, 180, 365)
    v1 = DualMomentumRotation(safe_asset="IEF", lookback_days=365, rebalance_days=30, top_k=1)
    v2 = DualMomentumV2(
        safe_asset="IEF",
        lookbacks=(90, 180, 365),
        rebalance_days=30,
        top_k=1,
        target_vol=0.20,
        vol_window=30,
        max_leverage=1.5,
        periods_per_year=ppy,
    )
    v2_no_lev = DualMomentumV2(
        safe_asset="IEF",
        lookbacks=(90, 180, 365),
        rebalance_days=30,
        top_k=1,
        target_vol=0.20,
        vol_window=30,
        max_leverage=1.0,
        periods_per_year=ppy,
    )

    print("\nFULL-SAMPLE (in-sample):")
    print(fmt(eval_strat(close, v1, fees_bps, ppy, init_cash, "v1 DualMomentum(k=1)")))
    print(fmt(eval_strat(close, v2_no_lev, fees_bps, ppy, init_cash, "v2 (no-leverage, 1.0x)")))
    print(fmt(eval_strat(close, v2, fees_bps, ppy, init_cash, "v2 DualMomentumV2 (1.5x)")))
    print(fmt(eval_passive(close, "BH-SPY", {"SPY": 1.0}, ppy, init_cash)))
    print(fmt(eval_passive(close, "BH-BTC", {"BTC/USDT": 1.0}, ppy, init_cash)))
    ew = {c: 1.0 / len(close.columns) for c in close.columns}
    print(fmt(eval_passive(close, f"BH-EW-{len(close.columns)}", ew, ppy, init_cash)))

    print("\nWALK-FORWARD OOS (540d train / 180d test / 30d embargo):")
    train_size, test_size, embargo = 540, 180, 30
    for label, strat in [
        ("v1 DualMomentum(k=1)", v1),
        ("v2 (no-leverage, 1.0x)", v2_no_lev),
        ("v2 DualMomentumV2 (1.5x)", v2),
    ]:
        df, eq = walk_forward_eval(
            close, strat, train_size, test_size, embargo, fees_bps, ppy, init_cash
        )
        print(f"\n--- {label} ---")
        print(df.to_string(index=False))
        print(
            f"  OOS Sharpe: mean={df['sharpe'].mean():+.2f}  median={df['sharpe'].median():+.2f}  "
            f"min={df['sharpe'].min():+.2f}  max={df['sharpe'].max():+.2f}  "
            f"pos={int((df['sharpe'] > 0).sum())}/{len(df)}"
        )
        stitched = stitch_oos(eq, init_cash)
        if len(stitched) > 0:
            m = compute_metrics(stitched, periods_per_year=ppy)
            print(
                f"  Stitched OOS: total={m.total_return:+.1%}  cagr={m.cagr:+.1%}  "
                f"sharpe={m.sharpe:+.2f}  maxDD={m.max_drawdown:+.1%}  calmar={m.calmar:+.2f}"
            )


def main() -> None:
    run_bed_a()
    run_bed_b()


if __name__ == "__main__":
    main()
