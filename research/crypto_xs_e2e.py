"""Crypto cross-sectional momentum on liquid Coinbase pairs — third asset class.

Validates the framework end-to-end on crypto.spot (the default okx exchange is broken in
this ccxt version — `keysort` None<str in load_markets — but coinbase/kucoin work). Crypto
is a genuinely less-efficient market and cross-sectional momentum is one of its few
documented robust factors, so this is a fresh-universe research test, not FX-variant mining.

    uv run python research/crypto_xs_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd

from quant.backtest.report import format_report
from quant.core.symbols import Symbol
from quant.data.sources.ccxt_src import CCXTSource
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

PAIRS = [
    "BTC/USD",
    "ETH/USD",
    "SOL/USD",
    "XRP/USD",
    "ADA/USD",
    "DOGE/USD",
    "AVAX/USD",
    "LINK/USD",
    "LTC/USD",
    "DOT/USD",
    "ATOM/USD",
    "ETC/USD",
]
START, END = datetime(2021, 1, 1, tzinfo=UTC), datetime(2025, 12, 31, tzinfo=UTC)


def _close_panel() -> pd.DataFrame:
    src = CCXTSource(exchange="coinbase")
    cols: dict[str, pd.Series] = {}
    for code in PAIRS:
        try:
            df = src.fetch_bars(Symbol(market="crypto", kind="spot", code=code), START, END)
        except Exception:
            continue
        if not df.empty:
            cols[code] = df.set_index("ts")["close"]
    return pd.DataFrame(cols).sort_index()


def xs_momentum(
    bundle: dict[str, pd.DataFrame], *, lookback: int = 30, frac: float = 0.3
) -> pd.DataFrame:
    score = bundle["close"].pct_change(lookback, fill_method=None)  # trailing 30d return, causal
    k = max(1, int(score.notna().any().sum() * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    return (top / k - bot / k).where(score.notna().any(axis=1), 0.0).fillna(0.0)


def main() -> None:
    close = _close_panel()
    # crypto can have real >50% days; drop only the corrupt-tick extremes (>80%/day)
    bad = close.pct_change(fill_method=None).abs().max() > 0.8
    close = close.loc[:, ~bad]
    print(f"crypto panel: {close.shape}  ({list(close.columns)})  dropped {int(bad.sum())}")
    res = run_experiment(
        xs_momentum,
        {"close": close},
        family="crypto_xs_momentum",
        lookback=30,
        holding=7,
        n_trials=2,
        ledger_root=LedgerRoot.canonical(),
        exp_id="crypto_xs_momentum",
    )
    print("\n" + format_report(res))


if __name__ == "__main__":
    main()
