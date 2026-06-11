"""Validation harness for PairsTrading + PairsBacktestEngine.

Per the round's discipline, *traditional* markets (US equity, forex) are
the acceptance anchor; crypto is included only as cross-check.

Pairs evaluated:

    Traditional (must pass):
      - AAPL / AMZN       — mega-cap consumer-spending tech
      - AMD  / NVDA       — chip-cycle semis
      - EUR  / GBP        — European FX (both quoted per-USD; cointegrated
                            via shared USD/risk-off drivers)

    Crypto (cross-check):
      - BTC  / ETH        — the canonical crypto pair

Outputs:
  - Headline full-sample + walk-forward (5 expanding folds, 70/30 split) Sharpes
  - Parameter-stability grid around the chosen (z_entry, z_exit) defaults
  - Regime breakdown: 2020 COVID / 2021 bull / 2022 bear / 2023-2025 recovery
  - Strategy-vs-existing-strategies correlation matrix
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import pandas as pd
from data_loader import fetch_coin, fetch_fx, fetch_spy, fetch_us_stock, slice_window

from quant.backtest.metrics import compute_metrics
from quant.backtest.pairs_engine import PairsBacktestEngine
from quant.backtest.vbt_engine import VBTEngine
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.pairs_trading import PairsTrading
from quant.strategy.sma_crossover import SmaCrossover

# Default parameters — chosen on prior grounds (literature/standard practice),
# not via in-sample fit. Documented as such in research/pairs_trading.md.
DEFAULT_HEDGE_LOOKBACK = 60  # 3 months — standard stat-arb cadence
DEFAULT_Z_WINDOW = 60  # same as hedge — z-score over same period
DEFAULT_Z_ENTRY = 2.0  # 2-sigma deviation
DEFAULT_Z_EXIT = 0.5  # exit near mean (hysteresis band)
DEFAULT_MAX_HOLD = 30  # ~6 trading weeks, longer than the median
# mean-reversion half-life on these pairs

PAIRS_TRAD = [
    ("AAPL/AMZN", "us_stock", "AAPL", "AMZN", 5.0, 252),
    ("AMD/NVDA", "us_stock", "AMD", "NVDA", 5.0, 252),
    ("EUR/GBP", "fx", "EUR", "GBP", 2.0, 260),
]
PAIRS_CRYPTO = [("BTC/ETH", "crypto", "btc", "eth", 10.0, 365)]


def _load_pair(kind: str, a: str, b: str, start: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    if kind == "us_stock":
        bars_a = fetch_spy() if a == "SPY" else fetch_us_stock(a)
        bars_b = fetch_us_stock(b) if b != "SPY" else fetch_spy()
    elif kind == "fx":
        bars_a = fetch_fx(a)
        bars_b = fetch_fx(b)
    elif kind == "crypto":
        bars_a = fetch_coin(a)
        bars_b = fetch_coin(b)
    else:
        raise ValueError(kind)
    return slice_window(bars_a, start), slice_window(bars_b, start)


def _run(
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    fees_bps: float,
    periods_per_year: int,
    z_entry: float = DEFAULT_Z_ENTRY,
    z_exit: float = DEFAULT_Z_EXIT,
    max_hold: int = DEFAULT_MAX_HOLD,
    hedge_lookback: int = DEFAULT_HEDGE_LOOKBACK,
    z_window: int = DEFAULT_Z_WINDOW,
) -> object:
    eng = PairsBacktestEngine(
        hedge_lookback=hedge_lookback,
        z_window=z_window,
        init_cash=100_000.0,
        fees_bps=fees_bps,
        periods_per_year=periods_per_year,
    )
    strat = PairsTrading(z_entry=z_entry, z_exit=z_exit, max_hold=max_hold)
    return eng.run(bars_a, bars_b, strat)


def _split_oos(bars: pd.DataFrame, frac: float = 0.7) -> tuple[pd.DataFrame, pd.DataFrame]:
    cut = int(len(bars) * frac)
    return bars.iloc[:cut].reset_index(drop=True), bars.iloc[cut:].reset_index(drop=True)


# ----------------------------------------------------------------------
# Sections
# ----------------------------------------------------------------------


def section_headline(
    pair_label: str, bars_a: pd.DataFrame, bars_b: pd.DataFrame, fees: float, ppy: int
) -> dict[str, float]:
    res = _run(bars_a, bars_b, fees, ppy)
    s = res.summary()
    print(f"\n## {pair_label} — full-sample")
    print(
        f"  Sharpe {s['sharpe']:+.2f}  Sortino {s['sortino']:+.2f}  "
        f"MaxDD {s['max_drawdown'] * 100:+.1f}%  CAGR {s['cagr'] * 100:+.1f}%  "
        f"TotRet {s['total_return'] * 100:+.1f}%"
    )
    return s


def section_train_test_oos(
    pair_label: str, bars_a: pd.DataFrame, bars_b: pd.DataFrame, fees: float, ppy: int
) -> dict[str, float]:
    # 70/30 split by overlap timestamps.
    # We split independently on each side then re-inner-join inside the engine.
    _, a_test = _split_oos(bars_a, 0.7)
    _, b_test = _split_oos(bars_b, 0.7)
    res_test = _run(a_test, b_test, fees, ppy)
    s = res_test.summary()
    print(f"\n## {pair_label} — 70/30 hold-out (last 30%)")
    print(
        f"  OOS Sharpe {s['sharpe']:+.2f}  OOS MaxDD {s['max_drawdown'] * 100:+.1f}%  "
        f"OOS CAGR {s['cagr'] * 100:+.1f}%"
    )
    return s


def section_walkforward(
    pair_label: str,
    bars_a: pd.DataFrame,
    bars_b: pd.DataFrame,
    fees: float,
    ppy: int,
    n_folds: int = 5,
) -> list[dict[str, float]]:
    """Expanding-window walk-forward: each OOS fold uses parameters frozen
    at the literature defaults — no in-sample tuning, period."""
    n = min(len(bars_a), len(bars_b))
    # Reserve the first 30% as initial training; split the remaining 70% into
    # ``n_folds`` contiguous OOS folds.
    train_end = int(n * 0.3)
    oos = n - train_end
    fold_len = oos // n_folds
    print(f"\n## {pair_label} — expanding walk-forward ({n_folds} OOS folds)")
    print("  | Fold | Sharpe | MaxDD | CAGR | Window (approx) |")
    print("  |------|-------:|------:|-----:|----------------|")
    results = []
    for k in range(n_folds):
        start = train_end + k * fold_len
        end = train_end + (k + 1) * fold_len if k < n_folds - 1 else n
        a_fold = bars_a.iloc[start:end].reset_index(drop=True)
        b_fold = bars_b.iloc[start:end].reset_index(drop=True)
        if len(a_fold) < DEFAULT_HEDGE_LOOKBACK + DEFAULT_Z_WINDOW + 10:
            print(f"  | {k + 1}    | (insufficient bars) |")
            continue
        res = _run(a_fold, b_fold, fees, ppy)
        s = res.summary()
        win = f"{bars_a['ts'].iloc[start].date()} - {bars_a['ts'].iloc[end - 1].date()}"
        print(
            f"  | {k + 1}    | {s['sharpe']:+.2f} | {s['max_drawdown'] * 100:+.1f}% | "
            f"{s['cagr'] * 100:+.1f}% | {win} |"
        )
        results.append(s)
    return results


def section_param_grid(
    pair_label: str, bars_a: pd.DataFrame, bars_b: pd.DataFrame, fees: float, ppy: int
) -> None:
    z_entries = [1.5, 1.75, 2.0, 2.25, 2.5]
    z_exits = [0.0, 0.25, 0.5, 0.75]
    print(f"\n## {pair_label} — parameter stability (full-sample Sharpe)")
    print(
        f"  z_entry x z_exit (hedge_lookback={DEFAULT_HEDGE_LOOKBACK}, "
        f"z_window={DEFAULT_Z_WINDOW}, max_hold={DEFAULT_MAX_HOLD})"
    )
    header = "         " + "  ".join(f"zx={ze:>4.2f}" for ze in z_exits)
    print("  " + header)
    for ze in z_entries:
        row = []
        for zx in z_exits:
            if zx >= ze:
                row.append("     -")
                continue
            res = _run(bars_a, bars_b, fees, ppy, z_entry=ze, z_exit=zx)
            row.append(f"{res.summary()['sharpe']:>+6.2f}")
        print(f"  ze={ze:>4.2f}  " + "  ".join(row))


def section_regime(
    pair_label: str, bars_a: pd.DataFrame, bars_b: pd.DataFrame, fees: float, ppy: int
) -> None:
    regimes = [
        ("2020 COVID", "2020-01-01", "2020-12-31"),
        ("2021 bull", "2021-01-01", "2021-12-31"),
        ("2022 bear", "2022-01-01", "2022-12-31"),
        ("2023-2025 rec", "2023-01-01", "2025-12-31"),
    ]
    print(f"\n## {pair_label} — regime breakdown")
    print("  | Regime          | Sharpe | TotRet | MaxDD |")
    print("  |-----------------|-------:|-------:|------:|")
    res_full = _run(bars_a, bars_b, fees, ppy)
    ret = res_full.returns.copy()
    ret.index = (
        bars_a.set_index("ts")
        .join(bars_b.set_index("ts"), how="inner", lsuffix="_a", rsuffix="_b")
        .index[: len(ret)]
    )
    for label, start, end in regimes:
        mask = (ret.index >= pd.Timestamp(start, tz="UTC")) & (
            ret.index <= pd.Timestamp(end, tz="UTC")
        )
        sub = ret[mask]
        if len(sub) < 20:
            print(f"  | {label:<15} | (insufficient bars) |")
            continue
        cur = (1 + sub).cumprod()
        m = compute_metrics(cur, periods_per_year=ppy)
        print(
            f"  | {label:<15} | {m.sharpe:+.2f} | "
            f"{(cur.iloc[-1] - 1) * 100:+.1f}% | {m.max_drawdown * 100:+.1f}% |"
        )


def section_correlation(
    pair_label: str, bars_a: pd.DataFrame, bars_b: pd.DataFrame, fees: float, ppy: int
) -> None:
    """Daily-return correlation of PairsTrading equity vs existing strategies
    (SmaCrossover, BBReversion, buy-and-hold of leg A) on the same date index."""
    res_pairs = _run(bars_a, bars_b, fees, ppy)
    pairs_ret = res_pairs.returns.copy()  # DatetimeIndex from the engine's joined index.

    # Restrict the anchor bars to the same dates the engine actually backtested,
    # so SMA/BB run on identical bars.
    common_dates = pairs_ret.index
    bars_anchor = bars_a[bars_a["ts"].isin(common_dates)].reset_index(drop=True)
    if bars_anchor.empty:
        print(f"\n## {pair_label} — correlation: no common dates")
        return

    # Buy-and-hold of leg A (the directional anchor).
    bh_ret = bars_anchor.set_index("ts")["close"].pct_change().fillna(0.0)

    try:
        sma_res = VBTEngine(init_cash=100_000.0, fees_bps=fees).run(
            bars_anchor, SmaCrossover(20, 50), periods_per_year=ppy
        )
        sma_ret = sma_res.equity.pct_change().fillna(0.0)
    except Exception:
        sma_ret = pd.Series(0.0, index=bh_ret.index)

    try:
        bb_res = VBTEngine(init_cash=100_000.0, fees_bps=fees).run(
            bars_anchor,
            BBReversion(bb_window=20, trend_window=200, max_hold=10),
            periods_per_year=ppy,
        )
        bb_ret = bb_res.equity.pct_change().fillna(0.0)
    except Exception:
        bb_ret = pd.Series(0.0, index=bh_ret.index)

    df = pd.concat(
        {
            "PairsTrading": pairs_ret,
            "SmaCrossover": sma_ret,
            "BBReversion": bb_ret,
            "BuyHoldA": bh_ret,
        },
        axis=1,
    ).fillna(0.0)
    # Drop bars before pairs_ret is non-zero (initial window) so leading
    # zeros don't dominate the correlation.
    df = df.loc[df["PairsTrading"] != 0.0]
    corr = df.corr()
    print(f"\n## {pair_label} — daily-return correlation vs existing strategies")
    print(corr.round(3).to_string())


# ----------------------------------------------------------------------
# Main
# ----------------------------------------------------------------------


def run_pair(
    label: str, kind: str, a: str, b: str, fees: float, ppy: int, start: str = "2019-01-01"
) -> None:
    bars_a, bars_b = _load_pair(kind, a, b, start)
    print("=" * 78)
    print(f"# {label}  ({kind})   bars_a={len(bars_a)}  bars_b={len(bars_b)}")
    section_headline(label, bars_a, bars_b, fees, ppy)
    section_train_test_oos(label, bars_a, bars_b, fees, ppy)
    section_walkforward(label, bars_a, bars_b, fees, ppy)
    section_param_grid(label, bars_a, bars_b, fees, ppy)
    section_regime(label, bars_a, bars_b, fees, ppy)
    section_correlation(label, bars_a, bars_b, fees, ppy)


def main() -> None:
    pd.set_option("display.width", 140)
    pd.set_option("display.max_columns", 50)
    print("Traditional markets (acceptance anchor)")
    for label, kind, a, b, fees, ppy in PAIRS_TRAD:
        run_pair(label, kind, a, b, fees, ppy)
    print("\n\nCrypto (cross-check; not part of acceptance)")
    for label, kind, a, b, fees, ppy in PAIRS_CRYPTO:
        run_pair(label, kind, a, b, fees, ppy)


if __name__ == "__main__":
    main()
