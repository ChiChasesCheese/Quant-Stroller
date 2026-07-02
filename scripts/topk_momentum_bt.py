"""TopKMomentumRP — large-universe cross-asset + walk-forward test.

We learned that cross-sectional z-score tilt failed on N=3-4 universes
because the z-score estimate itself was noise-dominated. The textbook
fix is **rank-based top-K selection** on a large enough universe.

Test beds (all large-N):
    1. sector-11       11 SPDR sectors (XLK/XLF/XLE/XLU/XLY/XLP/XLV/
                       XLI/XLB/XLRE/XLC). XLRE starts 2015, XLC 2018 —
                       they join the panel automatically as momentum
                       becomes computable.
    2. crypto-19       19 top-market-cap majors. top_k=6.
    3. mixed-asset-7   SPY/QQQ/TLT/IEF/GLD/DBC/USO. Mid-size; shows
                       whether momentum generalizes across asset classes.

Comparisons per bed:
    - TopKMomentumRP  (the new strategy)
    - UniversalRP     (pure vol-balanced baseline)
    - EW buy-hold     (passive benchmark)

Walk-forward: on the longest-history bed (sector with full XLK/XLF/XLE/
XLU/XLY/XLP/XLV/XLI/XLB from 2010). 3y train / 1y test / 30d embargo.

Run:  uv run python scripts/topk_momentum_bt.py
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd
from quant.backtest.evaluation import walk_forward_wide
from quant.backtest.portfolio_engine import PortfolioEngine, buy_and_hold_equity

from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.storage.duckdb_store import DuckDBStore
from quant.strategy.portfolio_base import PortfolioStrategy
from quant.strategy.topk_momentum_rp import TopKMomentumRP
from quant.strategy.universal_rp import UniversalRP

ALL_SECTORS = ["XLK", "XLF", "XLE", "XLU", "XLY", "XLP", "XLV", "XLI", "XLB", "XLRE", "XLC"]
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
MIXED_7 = ["SPY", "QQQ", "TLT", "IEF", "GLD", "DBC", "USO"]

TEST_BEDS: list[tuple[str, list[str], dict]] = [
    (
        "sector-11",
        [f"us.stock.{c}" for c in ALL_SECTORS],
        {"top_k": 4, "target_vol": 0.15, "periods_per_year": 252, "fees_bps": 5.0},
    ),
    (
        "crypto-19",
        [f"crypto.spot.{c}" for c in CRYPTO_19],
        {"top_k": 6, "target_vol": 0.25, "periods_per_year": 365, "fees_bps": 20.0},
    ),
    (
        "mixed-asset-7",
        [f"us.stock.{c}" for c in MIXED_7],
        {"top_k": 3, "target_vol": 0.15, "periods_per_year": 252, "fees_bps": 5.0},
    ),
]


def load_panel(symbol_strings: list[str]) -> pd.DataFrame:
    with DuckDBStore() as s:
        frames: dict[str, pd.Series] = {}
        for ss in symbol_strings:
            sym = Symbol.parse(ss)
            try:
                df = s.read_bars(sym, "1d")
                if len(df) > 0:
                    frames[sym.code] = df.set_index("ts")["close"]
            except Exception:
                pass
    close = pd.DataFrame(frames).sort_index()
    close.index = pd.to_datetime(close.index).tz_convert(None) if close.index.tz else close.index
    close.index = close.index.normalize()
    close = close.groupby(close.index).last()
    # Forward-fill each column independently so equity 5d weekends get
    # the Friday close. But DON'T ffill pre-listing NaNs (they should stay
    # NaN so momentum excludes unlisted assets).
    # Per-column approach: find each col's first_valid_index, ffill only
    # after that.
    for c in close.columns:
        fv = close[c].first_valid_index()
        if fv is not None:
            close.loc[fv:, c] = close.loc[fv:, c].ffill()
    # Clip to the date where the *first* asset has data (so panel starts
    # when anything is tradable).
    first = close.apply(lambda s: s.first_valid_index()).min()
    return close.loc[first:].copy()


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
        f"{r.strategy:24s}  ret={r.total_return:+9.1%}  cagr={r.cagr:+6.1%}  "
        f"sharpe={r.sharpe:+.2f}  sortino={r.sortino:+.2f}  "
        f"maxDD={r.max_dd:+6.1%}  calmar={r.calmar:+.2f}  "
        f"turnover={r.turnover:4.1f}x"
    )


def run_in_sample() -> list[Row]:
    all_rows: list[Row] = []
    init_cash = 10_000.0
    for bed, syms, params in TEST_BEDS:
        close = load_panel(syms)
        if len(close) < 300:
            continue
        print(f"\n{'=' * 125}")
        print(
            f"BED: {bed}   ({len(close.columns)} assets)   "
            f"{close.index[0].date()}→{close.index[-1].date()}  ({len(close)} bars)"
        )
        print("=" * 125)

        ppy, fees_bps = params["periods_per_year"], params["fees_bps"]

        urp = UniversalRP(
            vol_window=60,
            rebalance_days=30,
            regime_fast=50,
            regime_slow=200,
            target_vol=params["target_vol"],
            periods_per_year=ppy,
        )
        r = eval_strat(close, urp, fees_bps, ppy, init_cash)
        r.bed, r.strategy = bed, "UniversalRP"
        all_rows.append(r)
        print(fmt(r))

        tk = TopKMomentumRP(
            top_k=params["top_k"],
            vol_window=60,
            rebalance_days=30,
            regime_fast=50,
            regime_slow=200,
            mom_lookback=126,
            mom_skip=21,
            target_vol=params["target_vol"],
            periods_per_year=ppy,
        )
        r = eval_strat(close, tk, fees_bps, ppy, init_cash)
        r.bed, r.strategy = bed, f"TopKMomentum(k={params['top_k']})"
        all_rows.append(r)
        print(fmt(r))

        ew = {c: 1.0 / len(close.columns) for c in close.columns}
        r = eval_passive(close, f"BH-EW-{len(close.columns)}", ew, ppy, init_cash)
        r.bed = bed
        all_rows.append(r)
        print(fmt(r))

    return all_rows


def run_walk_forward() -> None:
    print(f"\n\n{'=' * 125}")
    print("WALK-FORWARD OOS  (sector-9 from 2010, 3y train / 1y test / 30d embargo)")
    print("  — limited to 9 early sectors so we have full 16y history for robust WF")
    print("=" * 125)

    # Use the 9 sectors available since 2010 (excl XLRE 2015, XLC 2018)
    early_sectors = [
        f"us.stock.{c}" for c in ["XLK", "XLF", "XLE", "XLU", "XLY", "XLP", "XLV", "XLI", "XLB"]
    ]
    close = load_panel(early_sectors)
    ppy, fees_bps = 252, 5.0
    target_vol, init_cash = 0.15, 10_000.0
    train_size, test_size, embargo = 756, 252, 30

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
            "TopKMomentum(k=3)",
            TopKMomentumRP(
                top_k=3,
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
        print(f"\n--- {label} ---")
        print(df.to_string(index=False))
        print(
            f"  OOS Sharpe: mean={df['sharpe'].mean():+.2f}  median={df['sharpe'].median():+.2f}  "
            f"min={df['sharpe'].min():+.2f}  max={df['sharpe'].max():+.2f}  "
            f"pos={int((df['sharpe'] > 0).sum())}/{len(df)}"
        )


def print_summary(rows: list[Row]) -> None:
    print(f"\n\n{'=' * 125}")
    print("SUMMARY")
    print("=" * 125)
    print(f"  {'bed':16s}  {'strat':26s}  sharpe   calmar   maxDD     cagr   turnover")
    for bed, _, _ in TEST_BEDS:
        for r in [r for r in rows if r.bed == bed]:
            print(
                f"  {r.bed:16s}  {r.strategy:26s}  {r.sharpe:+.2f}    "
                f"{r.calmar:+.2f}   {r.max_dd:+6.1%}  {r.cagr:+5.1%}  {r.turnover:4.1f}x"
            )
        print()


def main() -> None:
    rows = run_in_sample()
    print_summary(rows)
    run_walk_forward()


if __name__ == "__main__":
    main()
