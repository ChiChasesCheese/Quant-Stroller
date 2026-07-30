"""End-to-end: exposure-constraint constructors on real committed OHLCV.

Runs ONE cross-sectional momentum signal through the mandatory ``run_experiment``
chokepoint twice — once raw, once with a sizing constructor wired into the
``construct=`` hook::

    construct=lambda w, b: cap_position(max_positions(w, k=10), max_weight=0.15)

i.e. hold at most 10 names per date (freqtrade ``max_open_trades``) and cap each
name at 15% (stake sizing). Prints both verdicts, OOS Sharpe, MaxDD and the
trade stats, and the truncation-invariance gate status — the constraints are
purely causal, so truncation must stay OK through the gated pipeline.

    uv run python research/sizing_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import ConstructFn, ExperimentResult, run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.portfolio.sizing import cap_position, max_positions

UNIVERSE = [
    "AAPL",
    "MSFT",
    "AMZN",
    "GOOGL",
    "JPM",
    "XOM",
    "JNJ",
    "PG",
    "CVX",
    "KO",
    "AXP",
    "BAC",
    "CAT",
    "CSCO",
    "DIS",
    "HD",
    "IBM",
    "INTC",
    "MCD",
    "WMT",
]
START = datetime(2010, 1, 1, tzinfo=UTC)
END = datetime(2024, 12, 31, tzinfo=UTC)
LEDGER = LedgerRoot.canonical()


def load_close_panel(symbols: list[str]) -> pd.DataFrame:
    """(dates x tickers) close panel from the committed CSV baseline — no network."""
    store = CsvBarStore(root="market_data")
    series: dict[str, pd.Series] = {}
    for code in symbols:
        bars = store.read_bars(Symbol("us", "stock", code), "1d", start=START, end=END)
        if bars.empty:
            continue
        series[code] = bars.set_index("ts")["close"]
    panel = pd.DataFrame(series).sort_index()
    return panel.dropna(how="any")


def momentum_signal(bundle: dict[str, pd.DataFrame], *, window: int = 126) -> pd.DataFrame:
    """Long-only 6-month momentum TILT: weight ∝ positive trailing return, L1-normalised.

    This deliberately holds every positive-momentum name (up to the whole 20-name
    universe) and concentrates weight on the strongest movers — so the raw book
    routinely breaches both a 10-name cap and a 15% per-name cap, giving the sizing
    constructor something to actually bite on. Causal (only past closes via a trailing
    pct_change), so it — and any causal sizing constructor composed onto it — passes the
    truncation-invariance gate.
    """
    close = bundle["close"]
    past_ret = close.pct_change(window, fill_method=None)
    tilt = past_ret.clip(lower=0.0)  # long-only: drop the losers, keep winners' strength
    gross = tilt.sum(axis=1).replace(0, np.nan)
    return tilt.div(gross, axis=0).fillna(0.0)


def sizer(k: int, max_weight: float) -> ConstructFn:
    """Adapt the sizing transforms to the ``(weights, bundle) -> weights`` hook shape."""

    def _construct(weights: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return cap_position(max_positions(weights, k=k), max_weight=max_weight)

    return _construct


def _truncation(res: ExperimentResult) -> str:
    g = next(g for g in res.gates if g.name == "truncation_invariance")
    return g.severity.value


def _report(tag: str, res: ExperimentResult) -> None:
    trades = res.detail["trades"]
    print(
        f"{tag:16} verdict={res.verdict:7} "
        f"sharpe={res.sharpe:6.2f} "
        f"maxDD={res.detail['max_dd']:7.2%} "
        f"truncation={_truncation(res):3} "
        f"n_trades={trades['n_trades']:.0f} "
        f"avg_bars={trades['avg_bars']:.2f} "
        f"profit_factor={trades['profit_factor']:.2f}"
    )


def main() -> None:
    close = load_close_panel(UNIVERSE)
    print(
        f"committed close panel {close.shape}  "
        f"{close.index[0].date()} .. {close.index[-1].date()}\n"
    )
    bundle = {"close": close}
    common = dict(
        family="xs_momentum_sized",
        lookback=126,
        holding=21,
        n_trials=4,
        periods_per_year=252,
    )

    raw = run_experiment(momentum_signal, bundle, ledger_root=LEDGER, exp_id="sizing_raw", **common)
    sized = run_experiment(
        momentum_signal,
        bundle,
        ledger_root=LEDGER,
        exp_id="sizing_capped",
        construct=sizer(k=10, max_weight=0.15),
        **common,
    )

    _report("raw", raw)
    _report("max10_cap0.15", sized)

    # Independently confirm the constraints actually bite on the real signal panel:
    raw_w = momentum_signal(bundle)
    sized_w = cap_position(max_positions(raw_w, k=10), max_weight=0.15)
    held = (sized_w != 0).sum(axis=1)
    print(
        f"\nconstraints on real data: raw holds up to {int((raw_w != 0).sum(axis=1).max())} "
        f"names/date with max |w|={raw_w.abs().to_numpy().max():.3f}; "
        f"after sizing <= {int(held.max())} names/date and max |w|={sized_w.abs().to_numpy().max():.3f} "
        f"(cap 0.15)."
    )
    print(
        f"truncation gate: raw={_truncation(raw)}, sized={_truncation(sized)} "
        "— causal sizing keeps the pipeline leak-free."
    )


if __name__ == "__main__":
    main()
