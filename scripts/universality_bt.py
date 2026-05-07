"""UniversalRP — cross-asset-class robustness test.

Question: is v2-RP actually a good strategy, or did it just ride a crypto
bull market? To answer, we run the same stack (inverse-vol + per-asset
regime filter + portfolio vol target) on *seven distinct test beds*:

    1. Crypto majors     BTC/ETH/SOL                 (original crypto test)
    2. US broad          SPY/QQQ/IWM                 (equity factor-like)
    3. All Weather       SPY/TLT/GLD                 (stocks/bonds/gold)
    4. AW extended       SPY/TLT/GLD/DBC             (adds commodities)
    5. Sector rotation   XLK/XLF/XLE/XLU             (intra-equity)
    6. Commodities       USO/GLD/DBC                 (non-equity)
    7. Single asset      SPY alone  /  BTC alone     (managed-vol overlay)

For each test bed, compare:
    - UniversalRP (the stack under test)
    - Buy-and-hold equal-weight (passive benchmark)
    - Buy-and-hold the #1 asset (e.g., SPY for US broad)

A strategy is "universal" if:
    - Sharpe > passive benchmark on *most* test beds
    - MaxDD materially better on *all* test beds
    - Calmar > passive on most test beds

If it wins only on crypto, it's a crypto-market bet dressed in generic
clothes. If it wins broadly, the primitives (vol-balancing, trend filter,
risk throttling) are doing real work.

Run:
    uv run python scripts/universality_bt.py
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.backtest.portfolio_engine import PortfolioEngine, buy_and_hold_equity
from quant.core.symbols import Symbol
from quant.data.storage.duckdb_store import DuckDBStore
from quant.strategy.universal_rp import UniversalRP

# ------- Test beds -------
TEST_BEDS: list[tuple[str, list[str], list[str], dict]] = [
    # (label, [symbols], [asset-class markers], params_overrides)
    # Using strings of form "us.stock.X" / "crypto.spot.X" so we can key off market.
    ("crypto-3",        ["crypto.spot.BTC/USDT", "crypto.spot.ETH/USDT", "crypto.spot.SOL/USDT"],                   [], {"target_vol": 0.25, "periods_per_year": 365}),
    ("us-broad",        ["us.stock.SPY", "us.stock.QQQ", "us.stock.IWM"],                                           [], {"target_vol": 0.15, "periods_per_year": 252}),
    ("all-weather",     ["us.stock.SPY", "us.stock.TLT", "us.stock.GLD"],                                           [], {"target_vol": 0.12, "periods_per_year": 252}),
    ("aw-extended",     ["us.stock.SPY", "us.stock.TLT", "us.stock.GLD", "us.stock.DBC"],                           [], {"target_vol": 0.12, "periods_per_year": 252}),
    ("sector-rotation", ["us.stock.XLK", "us.stock.XLF", "us.stock.XLE", "us.stock.XLU"],                           [], {"target_vol": 0.15, "periods_per_year": 252}),
    ("commodities",     ["us.stock.USO", "us.stock.GLD", "us.stock.DBC"],                                           [], {"target_vol": 0.15, "periods_per_year": 252}),
    ("single-SPY",      ["us.stock.SPY"],                                                                           [], {"target_vol": 0.15, "periods_per_year": 252}),
    ("single-QQQ",      ["us.stock.QQQ"],                                                                           [], {"target_vol": 0.20, "periods_per_year": 252}),
    ("single-BTC",      ["crypto.spot.BTC/USDT"],                                                                   [], {"target_vol": 0.40, "periods_per_year": 365}),
]


def load_panel(symbol_strings: list[str]) -> pd.DataFrame:
    """Load a wide close panel. Symbols are 'market.kind.code' strings.

    Columns in the returned DataFrame use just the code (last part after
    splitting market.kind — for crypto that's 'BTC/USDT', for US 'SPY'),
    so the strategy's per-asset logic sees clean names.
    """
    with DuckDBStore() as s:
        frames: dict[str, pd.Series] = {}
        for ss in symbol_strings:
            sym = Symbol.parse(ss)
            df = s.read_bars(sym, "1d")
            # Use the code as column name
            frames[sym.code] = df.set_index("ts")["close"]
    close = pd.DataFrame(frames).sort_index()
    close.index = pd.to_datetime(close.index).tz_convert(None) if close.index.tz else close.index
    close.index = close.index.normalize()
    close = close.groupby(close.index).last()
    # Forward-fill per-column so mixed calendars (crypto 7d vs equity 5d)
    # produce a unified daily index. ffill is causal (no look-ahead).
    close = close.ffill()
    # Clip to the panel's common start date (where ALL assets have data).
    first_valid = close.apply(lambda c: c.first_valid_index()).max()
    close = close.loc[first_valid:].copy()
    return close


@dataclass
class BedResult:
    bed: str
    strategy: str
    total_return: float
    cagr: float
    sharpe: float
    sortino: float
    max_dd: float
    calmar: float


def eval_strategy(close: pd.DataFrame, strat, init_cash: float,
                  fees_bps: float, periods_per_year: int) -> BedResult:
    eng = PortfolioEngine(init_cash=init_cash, fees_bps=fees_bps,
                          periods_per_year=periods_per_year)
    w = strat.target_weights(close)
    res = eng.run(close, w)
    return BedResult(
        bed="", strategy="UniversalRP",
        total_return=res.total_return, cagr=res.cagr,
        sharpe=res.sharpe, sortino=res.sortino,
        max_dd=res.max_drawdown, calmar=res.calmar,
    )


def eval_passive(close: pd.DataFrame, label: str, weights: dict[str, float],
                 init_cash: float, periods_per_year: int) -> BedResult:
    eq = buy_and_hold_equity(close, weights, init_cash=init_cash)
    m = compute_metrics(eq.dropna(), periods_per_year=periods_per_year)
    return BedResult(
        bed="", strategy=label,
        total_return=m.total_return, cagr=m.cagr,
        sharpe=m.sharpe, sortino=m.sortino,
        max_dd=m.max_drawdown, calmar=m.calmar,
    )


def fmt_row(r: BedResult) -> str:
    return (
        f"{r.strategy:20s}  "
        f"ret={r.total_return:+8.1%}  cagr={r.cagr:+6.1%}  "
        f"sharpe={r.sharpe:+.2f}  sortino={r.sortino:+.2f}  "
        f"maxDD={r.max_dd:+6.1%}  calmar={r.calmar:+.2f}"
    )


def main() -> None:
    init_cash = 10_000.0
    # Fees: 20 bps for crypto (realistic retail spot), 5 bps for US ETFs
    # (commission-free + a few bps slippage). Per-bed config.
    fee_by_bed = {"crypto": 20.0, "us": 5.0}

    all_rows: list[tuple[str, BedResult]] = []

    for bed_label, syms, _, params in TEST_BEDS:
        # Determine fee/calendar from symbol prefix
        first_sym = Symbol.parse(syms[0])
        market_prefix = first_sym.market
        fees = fee_by_bed.get(market_prefix, 10.0)
        ppy = params["periods_per_year"]

        close = load_panel(syms)
        if len(close) < 300:
            print(f"\n[SKIP] {bed_label}: only {len(close)} bars, need ≥300")
            continue

        print(f"\n{'=' * 110}")
        print(f"TEST BED: {bed_label}   ({', '.join(c.split('.')[-1] for c in syms)})")
        print(f"Panel: {close.index[0].date()} → {close.index[-1].date()}  "
              f"({len(close)} bars)  fees={fees:.0f}bps  periods/yr={ppy}  target_vol={params['target_vol']:.0%}")
        print("=" * 110)

        # --- UniversalRP ---
        strat = UniversalRP(
            vol_window=60,
            rebalance_days=30,
            regime_fast=50,
            regime_slow=200,
            target_vol=params["target_vol"],
            periods_per_year=ppy,
        )
        r_strat = eval_strategy(close, strat, init_cash, fees, ppy)
        r_strat.bed = bed_label
        all_rows.append((bed_label, r_strat))
        print(fmt_row(r_strat))

        # --- Passive benchmark #1: equal-weight buy-and-hold ---
        ew = {c: 1.0 / len(close.columns) for c in close.columns}
        r_ew = eval_passive(close, f"BH-EW-{len(close.columns)}", ew, init_cash, ppy)
        r_ew.bed = bed_label
        all_rows.append((bed_label, r_ew))
        print(fmt_row(r_ew))

        # --- Passive benchmark #2: buy-and-hold the first asset ---
        if len(close.columns) > 1:
            single = {close.columns[0]: 1.0}
            r_single = eval_passive(close, f"BH-{close.columns[0]}", single, init_cash, ppy)
            r_single.bed = bed_label
            all_rows.append((bed_label, r_single))
            print(fmt_row(r_single))

    # ========== Summary ==========
    print(f"\n\n{'=' * 110}")
    print("SUMMARY — UniversalRP vs passive benchmarks, per test bed")
    print("=" * 110)
    for bed_label, _, _, _ in TEST_BEDS:
        rows = [r for b, r in all_rows if b == bed_label]
        if not rows:
            continue
        urp = next((r for r in rows if r.strategy == "UniversalRP"), None)
        ew = next((r for r in rows if r.strategy.startswith("BH-EW")), None)
        if not urp or not ew:
            continue
        verdict = []
        if urp.sharpe > ew.sharpe: verdict.append("sharpe+")
        if urp.calmar > ew.calmar: verdict.append("calmar+")
        if urp.max_dd > ew.max_dd: verdict.append("DD+")   # higher (less negative) = better
        if urp.cagr > ew.cagr: verdict.append("cagr+")
        print(f"  {bed_label:18s}  "
              f"URP: sharpe={urp.sharpe:+.2f} calmar={urp.calmar:+.2f} maxDD={urp.max_dd:+6.1%} cagr={urp.cagr:+5.1%}  | "
              f"EW: sharpe={ew.sharpe:+.2f} calmar={ew.calmar:+.2f} maxDD={ew.max_dd:+6.1%} cagr={ew.cagr:+5.1%}  | "
              f"{','.join(verdict) or 'NONE'}")


if __name__ == "__main__":
    main()
