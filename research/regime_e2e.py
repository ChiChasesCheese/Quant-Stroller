"""End-to-end: regime decomposition on the committed daily OHLCV baseline.

Builds an equal-weight daily-return basket across every ``market_data/us/stock/*``
name (``CsvBarStore(root=resolve_baseline_root())`` — no network), then prints
``regime_breakdown`` so the 2008 GFC / 2020 COVID / 2022 hike windows sit next to
the full-sample number. This is the freqtrade-style per-regime view that
``docs/reference/validation-methodology.md`` (section 6) requires.

    uv run python research/regime_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.backtest.regime import regime_breakdown, worst_regime
from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore

START = datetime(2004, 1, 1, tzinfo=UTC)
END = datetime(2024, 12, 31, tzinfo=UTC)


def stock_codes(root: str = "market_data") -> list[str]:
    """Every committed us.stock ticker directory."""
    base = Path(root) / "us" / "stock"
    return sorted(p.name for p in base.iterdir() if p.is_dir())


def basket_returns(codes: list[str], root: str = "market_data") -> pd.Series:
    """Equal-weight, daily-rebalanced basket return across the committed names.

    Reads each name's close series from the CSV baseline, takes per-name daily
    returns, then equal-weights across whatever names are listed each day
    (mean ignores not-yet-listed NaNs).
    """
    store = CsvBarStore(root=root)
    closes: dict[str, pd.Series] = {}
    for code in codes:
        bars = store.read_bars(Symbol("us", "stock", code), "1d", start=START, end=END)
        if not bars.empty:
            closes[code] = bars.set_index("ts")["close"]
    panel = pd.DataFrame(closes).sort_index()
    return panel.pct_change(fill_method=None).mean(axis=1).dropna()


def main() -> None:
    codes = stock_codes()
    rets = basket_returns(codes)
    print(
        f"equal-weight basket: {len(codes)} names, "
        f"{rets.index[0].date()} .. {rets.index[-1].date()} ({len(rets)} days)\n"
    )

    breakdown = regime_breakdown(rets)
    with pd.option_context("display.float_format", lambda v: f"{v:.4f}"):
        print(breakdown.to_string())

    print(f"\nworst regime by Sharpe: {worst_regime(breakdown)}")


if __name__ == "__main__":
    main()
