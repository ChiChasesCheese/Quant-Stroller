"""MomentumTiltedRP — cross-asset universality + walk-forward OOS test.

Three critical questions:
  Q1. Does adding cross-sectional momentum tilt beat UniversalRP
      in-sample on multiple asset classes? (Or just cherry-picked ones?)
  Q2. Does the advantage hold OOS on walk-forward windows, or is it
      in-sample curve-fitting?
  Q3. Is the turnover / fee drag eating the momentum premium?

Setup:
  - 6 multi-asset test beds (no single-asset, per instructions).
  - Same fees / target_vol per asset class as UniversalRP test.
  - Walk-forward: 3y train / 1y test / 30d embargo on the longest-
    history bed (sector-rotation, 16y data) to stress-test stability.

Run:  uv run python scripts/momentum_tilt_bt.py
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
from quant.backtest.evaluation import walk_forward_wide
from quant.backtest.portfolio_engine import PortfolioEngine, buy_and_hold_equity

from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.storage.duckdb_store import DuckDBStore
from quant.strategy.momentum_tilted_rp import MomentumTiltedRP
from quant.strategy.portfolio_base import PortfolioStrategy
from quant.strategy.universal_rp import UniversalRP

TEST_BEDS: list[tuple[str, list[str], dict]] = [
    (
        "crypto-3",
        ["crypto.spot.BTC/USDT", "crypto.spot.ETH/USDT", "crypto.spot.SOL/USDT"],
        {"target_vol": 0.25, "periods_per_year": 365, "fees_bps": 20.0},
    ),
    (
        "us-broad",
        ["us.stock.SPY", "us.stock.QQQ", "us.stock.IWM"],
        {"target_vol": 0.15, "periods_per_year": 252, "fees_bps": 5.0},
    ),
    (
        "all-weather",
        ["us.stock.SPY", "us.stock.TLT", "us.stock.GLD"],
        {"target_vol": 0.12, "periods_per_year": 252, "fees_bps": 5.0},
    ),
    (
        "aw-extended",
        ["us.stock.SPY", "us.stock.TLT", "us.stock.GLD", "us.stock.DBC"],
        {"target_vol": 0.12, "periods_per_year": 252, "fees_bps": 5.0},
    ),
    (
        "sector-rotation",
        ["us.stock.XLK", "us.stock.XLF", "us.stock.XLE", "us.stock.XLU"],
        {"target_vol": 0.15, "periods_per_year": 252, "fees_bps": 5.0},
    ),
    (
        "commodities",
        ["us.stock.USO", "us.stock.GLD", "us.stock.DBC"],
        {"target_vol": 0.15, "periods_per_year": 252, "fees_bps": 5.0},
    ),
]


def load_panel(symbol_strings: list[str]) -> pd.DataFrame:
    with DuckDBStore() as s:
        frames: dict[str, pd.Series] = {}
        for ss in symbol_strings:
            sym = Symbol.parse(ss)
            df = s.read_bars(sym, "1d")
            frames[sym.code] = df.set_index("ts")["close"]
    close = pd.DataFrame(frames).sort_index()
    close.index = pd.to_datetime(close.index).tz_convert(None) if close.index.tz else close.index
    close.index = close.index.normalize()
    close = close.groupby(close.index).last().ffill()
    first_valid = close.apply(lambda c: c.first_valid_index()).max()
    return close.loc[first_valid:].copy()


@dataclass
class Row:
    bed: str
    strategy: str
    total_return: float
    cagr: float
    sharpe: float
    sortino: float
    max_dd: float
    calmar: float
    turnover: float


def eval_strat(
    close: pd.DataFrame, strat: PortfolioStrategy, fees_bps: float, ppy: int, init_cash: float
) -> Row:
    eng = PortfolioEngine(init_cash=init_cash, fees_bps=fees_bps, periods_per_year=ppy)
    w = strat.target_weights(close)
    res = eng.run(close, w)
    turnover_ann = float(res.turnover.sum() * ppy / max(len(res.turnover), 1))
    return Row(
        "",
        strat.name,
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
    return Row(
        "", label, m.total_return, m.cagr, m.sharpe, m.sortino, m.max_drawdown, m.calmar, 0.0
    )


def fmt(r: Row) -> str:
    return (
        f"{r.strategy:24s}  ret={r.total_return:+8.1%}  cagr={r.cagr:+6.1%}  "
        f"sharpe={r.sharpe:+.2f}  sortino={r.sortino:+.2f}  "
        f"maxDD={r.max_dd:+6.1%}  calmar={r.calmar:+.2f}  "
        f"turnover={r.turnover:4.1f}x"
    )


def run_cross_asset_comparison(init_cash: float = 10_000.0) -> list[Row]:
    all_rows: list[Row] = []
    for bed, syms, params in TEST_BEDS:
        close = load_panel(syms)
        if len(close) < 300:
            continue

        codes = [Symbol.parse(s).code for s in syms]
        print(f"\n{'=' * 120}")
        print(
            f"BED: {bed}   ({', '.join(codes)})   "
            f"{close.index[0].date()}→{close.index[-1].date()}  ({len(close)} bars)"
        )
        print("=" * 120)

        ppy, fees_bps = params["periods_per_year"], params["fees_bps"]

        # UniversalRP
        urp = UniversalRP(
            vol_window=60,
            rebalance_days=30,
            regime_fast=50,
            regime_slow=200,
            target_vol=params["target_vol"],
            periods_per_year=ppy,
        )
        r_urp = eval_strat(close, urp, fees_bps, ppy, init_cash)
        r_urp.bed = bed
        r_urp.strategy = "UniversalRP"
        all_rows.append(r_urp)
        print(fmt(r_urp))

        # MomentumTiltedRP (standard Jegadeesh-Titman 6-1)
        mtr = MomentumTiltedRP(
            vol_window=60,
            rebalance_days=30,
            regime_fast=50,
            regime_slow=200,
            mom_lookback=126,
            mom_skip=21,
            target_vol=params["target_vol"],
            periods_per_year=ppy,
        )
        r_mtr = eval_strat(close, mtr, fees_bps, ppy, init_cash)
        r_mtr.bed = bed
        r_mtr.strategy = "MomentumTiltedRP"
        all_rows.append(r_mtr)
        print(fmt(r_mtr))

        # Passive EW
        ew_w = {c: 1.0 / len(close.columns) for c in close.columns}
        r_ew = eval_passive(close, f"BH-EW-{len(close.columns)}", ew_w, ppy, init_cash)
        r_ew.bed = bed
        all_rows.append(r_ew)
        print(fmt(r_ew))

    return all_rows


def run_walk_forward_stability(init_cash: float = 10_000.0) -> None:
    """Walk-forward on the LONGEST-history bed (sector-rotation, 16y)
    to stress-test whether the momentum tilt survives OOS.

    If MomentumTiltedRP's OOS Sharpe dist > UniversalRP's OOS Sharpe dist
    consistently (median higher, no window catastrophically worse), the
    extra complexity is earning its keep. If they're similar or worse,
    we're looking at in-sample curve-fit.
    """
    print(f"\n\n{'=' * 120}")
    print(
        "WALK-FORWARD OOS STABILITY  (sector-rotation: 16y data, 3y train / 1y test / 30d embargo)"
    )
    print("=" * 120)

    syms = ["us.stock.XLK", "us.stock.XLF", "us.stock.XLE", "us.stock.XLU"]
    close = load_panel(syms)
    ppy, fees_bps = 252, 5.0
    target_vol = 0.15
    train_size, test_size, embargo = 756, 252, 30  # 3y / 1y / 30d

    eng = PortfolioEngine(init_cash=init_cash, fees_bps=fees_bps, periods_per_year=ppy)

    for strat_name, strat_factory in [
        (
            "UniversalRP",
            lambda: UniversalRP(
                vol_window=60,
                rebalance_days=30,
                regime_fast=50,
                regime_slow=200,
                target_vol=target_vol,
                periods_per_year=ppy,
            ),
        ),
        (
            "MomentumTiltedRP",
            lambda: MomentumTiltedRP(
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
        strat = strat_factory()
        rows = []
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
        df = pd.DataFrame(rows)
        print(f"\n--- {strat_name} ---")
        print(df.to_string(index=False))
        print(
            f"  OOS Sharpe: mean={df['sharpe'].mean():+.2f}  median={df['sharpe'].median():+.2f}  "
            f"min={df['sharpe'].min():+.2f}  max={df['sharpe'].max():+.2f}  "
            f"pos={int((df['sharpe'] > 0).sum())}/{len(df)}"
        )


def print_summary(rows: list[Row]) -> None:
    print(f"\n\n{'=' * 120}")
    print("SUMMARY — MomentumTiltedRP vs UniversalRP vs EW buy-hold")
    print("=" * 120)
    header = f"  {'bed':18s}  {'strat':20s}  sharpe   calmar   maxDD     cagr   turnover"
    print(header)
    for bed, _, _ in TEST_BEDS:
        bed_rows = [r for r in rows if r.bed == bed]
        for r in bed_rows:
            print(
                f"  {r.bed:18s}  {r.strategy:20s}  {r.sharpe:+.2f}    "
                f"{r.calmar:+.2f}   {r.max_dd:+6.1%}  {r.cagr:+5.1%}  {r.turnover:4.1f}x"
            )
        print()


def main() -> None:
    rows = run_cross_asset_comparison()
    print_summary(rows)
    run_walk_forward_stability()


if __name__ == "__main__":
    main()
