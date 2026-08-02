"""End-to-end: a parameter sweep with the anti-overfitting haircut baked in.

This is freqtrade's hyperopt done our way. We sweep a cross-sectional momentum signal over
a 6-point grid ({lookback} x {frac}) on the committed OHLCV baseline, through the mandatory
``run_experiment`` chokepoint. The differentiator: ``sweep`` charges EVERY run the full grid
size (6) as ``n_trials`` in the deflated-Sharpe gate — so the significance bar rises with the
size of the search, mechanically, not on the honour system. We print the ranked table and ask
``best()`` whether anything actually survived that haircut.

    uv run python research/search_e2e.py
"""

from __future__ import annotations

import pandas as pd

from quant.backtest.engine import SignalFn
from quant.core.symbols import Symbol
from quant.data.provision import baseline_close_panel, resolve_baseline_root
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.ledger import LedgerRoot
from quant.experiment.search import best, sweep

STORE = CsvBarStore(root=resolve_baseline_root())
LEDGER = LedgerRoot.canonical()


def load_close_panel() -> pd.DataFrame:
    """(dates x tickers) close panel from the committed CSV baseline — no network."""
    # qs-q3dn: 手抄的读盘循环换成单一取数入口。旧目录 market_data/us/stock 于
    # 2026-07-11 退役,列出来的 90 个名字与 config/baseline_universe.yaml 逐字一致,
    # 所以这次替换是**等价**的,不是换了个宇宙。
    names = list(baseline_close_panel().columns)
    series: dict[str, pd.Series] = {}
    for code in names:
        bars = STORE.read_bars(Symbol("us", "stock", code), "1d")
        if not bars.empty:
            series[code] = bars.set_index("ts")["close"]
    return pd.DataFrame(series).sort_index().dropna(how="any")


def momentum_factory(lookback: int, frac: float) -> SignalFn:
    """Build a causal cross-sectional momentum signal: long the top ``frac`` of names by
    trailing ``lookback``-day return, short the bottom ``frac``, equal weight each side."""

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        c = bundle["close"]
        score = c.pct_change(lookback, fill_method=None)  # uses only past closes
        valid = score.notna().any(axis=1)
        k = max(2, int(c.shape[1] * frac))
        top = (score.rank(axis=1, ascending=False) <= k).astype(float)
        bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
        w = top / k - bot / k
        return w.where(valid, 0.0).fillna(0.0)

    return signal


def main() -> None:
    close = load_close_panel()
    print(
        f"committed close panel {close.shape}  "
        f"{close.index[0].date()} .. {close.index[-1].date()}\n"
    )

    grid = {"lookback": [126, 189, 252], "frac": [0.2, 0.3]}
    results = sweep(
        momentum_factory,
        {"close": close},
        grid=grid,
        family="xs_momentum_sweep",
        lookback=252,  # harness embargo: cover the longest momentum window in the grid
        holding=21,
        ledger_root=LEDGER,
    )

    n_combos = len(results)
    print(
        f"swept {n_combos} combos — every run charged n_trials == {n_combos} (the honest haircut)"
    )
    print(
        f"\n{'lookback':>9} {'frac':>5} {'verdict':>8} {'sharpe':>7} {'n_trials':>9}  failing_gate"
    )
    for _, row in results.iterrows():
        print(
            f"{int(row['lookback']):>9} {row['frac']:>5} {row['verdict']:>8} "
            f"{row['sharpe']:>7.2f} {int(row['n_trials']):>9}  {row['failing_gate']}"
        )

    assert (results["n_trials"] == n_combos).all(), "haircut must be the full grid size everywhere"

    winner = best(results)
    if winner is None:
        print(
            f"\nbest(): None — nothing survived the deflation for {n_combos} trials. "
            "An honest REJECT beats a hyperopt 'winner' that only looked good in-sample."
        )
    else:
        print(
            f"\nbest(): lookback={int(winner['lookback'])} frac={winner['frac']} "
            f"PASSED at Sharpe {winner['sharpe']:.2f} — survived the {n_combos}-trial haircut."
        )


if __name__ == "__main__":
    main()
