"""End-to-end proof that a LEGACY single-asset Strategy passes the 4 gates.

The repo has *two worlds* (``docs/architecture/data-flow.md``): single-asset
``Strategy.signals(bars) -> entries/exits`` (the VBT/BT path) and the
cross-sectional ``run_experiment`` chokepoint (a weight panel run through the
four robustness gates). Historically a legacy timing strategy never reached the
gates. ``strategy_signal_fn`` (``quant.strategy.adapter``) compiles a ``Strategy``
into a one-column ``SignalFn`` so it flows through the very same chokepoint.

This script loads committed daily AAPL bars, wraps the real ``BBReversion``
strategy, and runs it through ``run_experiment``. The truncation-invariance gate
MUST be OK because ``BBReversion`` is causal (rolling indicators + ``shift(1)``),
and the adapter recomputes the signal on future-truncated bars on every call.

    uv run python research/strategy_gated_e2e.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1])
)  # make `research.strategies` importable

from quant.backtest.report import format_report
from quant.core.symbols import Symbol
from quant.data.provision import resolve_baseline_root
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.strategy.adapter import strategy_signal_fn
from research.strategies.bb_reversion import BBReversion


def main() -> None:
    code = "AAPL"
    store = CsvBarStore(root=resolve_baseline_root())
    bars = store.read_bars(Symbol(market="us", kind="stock", code=code), "1d")
    print(
        f"bars: {len(bars)} daily {code} rows, {bars['ts'].min().date()} -> {bars['ts'].max().date()}"
    )

    # One-column close panel keyed by the same ts the adapter truncates on.
    close = bars.set_index("ts")[["close"]].rename(columns={"close": code})

    strat = BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10)
    signal_fn = strategy_signal_fn(strat, bars, code=code)

    res = run_experiment(
        signal_fn,
        {"close": close},
        family="bb_reversion_gated",
        lookback=strat.trend_window,  # longest causal lookback -> embargo
        holding=strat.max_hold,
        n_trials=1,
        ledger_root=LedgerRoot.canonical(),
        exp_id="e2e_bb_reversion_gated",
    )

    print(format_report(res))

    trunc = next(g for g in res.gates if g.name == "truncation_invariance")
    print(f"\n[verdict] {res.verdict}   truncation_invariance: {trunc.severity.value.upper()}")
    assert trunc.severity.value == "ok", "BBReversion is causal -> truncation gate must be OK"


if __name__ == "__main__":
    main()
