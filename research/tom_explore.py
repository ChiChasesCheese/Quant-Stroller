"""Honest parameter exploration for TOM — no claim that any of these are
'the' defaults. Goal: see if any variant clears OOS Sharpe ≥ 1.0 on a
traditional market without obvious in-sample tuning.

We try (a) longer pre / shorter post, (b) post-only, (c) shorter trend
window. Reports OOS Sharpe on 70/30 split for each variant on SPY, AAPL,
MSFT, JPM, EUR, JPY.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_loader import fetch_fx, fetch_spy, fetch_stat682_stock, slice_window
from tom_backtest import run, walk_forward_oos

from quant.strategy.tom import TurnOfMonth

VARIANTS: list[tuple[str, dict[str, int | bool]]] = [
    ("pre3_post3_t200 (default)", dict(pre_days=3, post_days=3, trend_window=200)),
    ("pre1_post3_t200 (lit min)", dict(pre_days=1, post_days=3, trend_window=200)),
    ("pre5_post3_t200 (long-pre)", dict(pre_days=5, post_days=3, trend_window=200)),
    ("pre0_post4_t200 (post-only)", dict(pre_days=0, post_days=4, trend_window=200)),
    ("pre3_post0_t200 (pre-only)", dict(pre_days=3, post_days=0, trend_window=200)),
    ("pre3_post3_t50 (fast trend)", dict(pre_days=3, post_days=3, trend_window=50)),
    (
        "pre3_post3_NOFILTER",
        dict(pre_days=3, post_days=3, trend_window=200, use_trend_filter=False),
    ),
]


def evaluate_variants(label: str, bars: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    rows = []
    for name, kwargs in VARIANTS:
        strat = TurnOfMonth(**kwargs)  # type: ignore[arg-type]
        full = run(bars, strat, fees_bps, ppy)
        train, test = walk_forward_oos(
            bars,
            lambda kwargs=kwargs: TurnOfMonth(**kwargs),  # type: ignore[arg-type]
            train_frac=0.7,
            fees_bps=fees_bps,
            ppy=ppy,
        )
        rows.append(
            {
                "variant": name,
                "full_Sharpe": full.sharpe,
                "full_CAGR": full.cagr,
                "IS_Sharpe": train.sharpe,
                "OOS_Sharpe": test.sharpe,
                "OOS_MaxDD": test.max_dd,
                "long_frac": full.long_frac,
            }
        )
    df = pd.DataFrame(rows).set_index("variant")
    print(f"\n=== {label} ===")
    print(df.round(3).to_string())
    return df


def main() -> None:
    spy = slice_window(fetch_spy(), "2000-01-01", "2025-06-16")
    aapl = slice_window(fetch_stat682_stock("AAPL"), "2014-01-02", "2024-11-11")
    msft = slice_window(fetch_stat682_stock("MSFT"), "2014-01-02", "2024-11-11")
    jpm = slice_window(fetch_stat682_stock("JPM"), "2014-01-02", "2024-11-11")
    eur = slice_window(fetch_fx("EURUSD"), "2000-01-01", "2026-05-29")
    jpy = slice_window(fetch_fx("USDJPY"), "2000-01-01", "2026-05-29")

    evaluate_variants("SPY (2000-2025)", spy, 5.0, 252)
    evaluate_variants("AAPL (2014-2024)", aapl, 5.0, 252)
    evaluate_variants("MSFT (2014-2024)", msft, 5.0, 252)
    evaluate_variants("JPM (2014-2024)", jpm, 5.0, 252)
    evaluate_variants("EURUSD (2000-2026)", eur, 2.0, 252)
    evaluate_variants("USDJPY (2000-2026)", jpy, 2.0, 252)


if __name__ == "__main__":
    main()
