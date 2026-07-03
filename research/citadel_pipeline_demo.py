"""citadel_pipeline_demo — the whole F1-F5 layer, end-to-end, on committed data (zero network).

Runs the Citadel-PRD pipeline the way you'd actually use it, so the pieces are shown composing,
not just unit-tested in isolation:

    raw signals  --F2 ensemble-->  one book  --F1 neutralize-->  idiosyncratic book
        |                              |                              |
        +---- each through the gated run_experiment (purged-CV / DSR / truncation) ----+
                                       |
        F3 attribute PnL (factor vs specific) · F4 capacity/turnover/decay · F5 transient factor

Universe = the committed US daily baseline (``market_data/us/stock`` via CsvBarStore, ~89 names,
2010->2026). Everything is causal and routed through the gated chokepoint, so the Sharpes are
purged/embargoed OOS, not in-sample fits.

Run:
    uv run python research/citadel_pipeline_demo.py
"""

from __future__ import annotations

import tempfile
import warnings
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.alpha.cross_section import monthly_long
from quant.backtest.execution import ExecutionModel
from quant.core.symbols import Symbol
from quant.data.ingest import load_bars
from quant.data.liquidity import dollar_volume
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.capacity import annual_turnover, capacity_usd, decay_gate, sharpe_decay
from quant.experiment.harness import run_experiment
from quant.model.ensemble import ensemble_signals, signal_returns
from quant.risk import (
    FactorModel,
    attribute_pnl,
    factor_neutralize,
    propose_transient_factor,
    style_exposures,
)

START = datetime(2010, 1, 1, tzinfo=UTC)
END = datetime(2026, 5, 31, tzinfo=UTC)
FEE_BPS = ExecutionModel.from_market("us.stock", style="taker").cost_bps()  # ~3 bps one-way


def load_baseline() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Committed US daily close + volume panels (date x ticker), cache-first, no network."""
    store = CsvBarStore()
    tickers = sorted(d.name for d in (store.root / "us" / "stock").iterdir() if d.is_dir())
    closes, vols = {}, {}
    for t in tickers:
        df = load_bars(Symbol.parse(f"us.stock.{t}"), START, END, store=store)
        if not df.empty:
            closes[t] = df.set_index("ts")["close"]
            vols[t] = df.set_index("ts")["volume"]
    close = pd.concat(closes, axis=1).sort_index()
    volume = pd.concat(vols, axis=1).reindex_like(close)
    return close, volume


def ls(score: pd.DataFrame, frac: float = 0.2) -> pd.DataFrame:
    """Dollar-neutral long/short: long top ``frac``, short bottom ``frac`` (monthly rebal)."""
    return (monthly_long(score, frac=frac) - monthly_long(score, frac=frac, ascending=True)) / 2.0


def gated_sharpe(panel: pd.DataFrame, bundle: dict, root: Path, tag: str, **kw: object) -> float:
    """OOS gated Sharpe of a precomputed (causal) weight panel through run_experiment."""
    res = run_experiment(
        lambda b: panel.reindex(b["close"].index),
        bundle,
        family=f"pipe_{tag}",
        lookback=252,
        holding=21,
        n_trials=4,
        ledger_root=root,
        fee_bps=FEE_BPS,
        periods_per_year=252,
        **kw,  # type: ignore[arg-type]
    )
    return res.sharpe


def main() -> None:
    warnings.filterwarnings("ignore")
    close, volume = load_baseline()
    returns = close.pct_change(fill_method=None)
    print(
        f"US committed baseline: {close.shape[1]} names, {close.index[0].date()} -> {close.index[-1].date()}"
    )
    print(f"one-way cost = {FEE_BPS:.1f} bps (us.stock taker)\n")

    # --- F1: exposures + risk model ---
    exposures = style_exposures(close, volume=volume)
    fm = FactorModel.fit(returns, exposures)
    print(f"F1 risk model: factors = {fm.factor_names}")

    # --- raw signals (dollar-neutral L/S weight panels) ---
    mom = ls(close.shift(21) / close.shift(252) - 1.0)  # 12-1 momentum
    rev = ls(-(close / close.shift(21) - 1.0))  # 1-month reversal
    signals = {"mom_12_1": mom, "reversal_1m": rev}

    # --- F2: ensemble the raw signals into one book (causal, shrinkage min-variance) ---
    book = ensemble_signals(signals, returns, method="min_variance", window=252, min_periods=120)

    # --- F1 neutralize: strip factor exposure from the book ---
    neutral = factor_neutralize(exposures)(book, {"close": close})

    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        print(f"\n{'stage':<34}{'OOS gated Sharpe':>18}")
        print("-" * 52)
        for tag, panel in signals.items():
            print(f"{tag:<34}{gated_sharpe(panel, {'close': close}, root, tag):>18.2f}")
        print(
            f"{'F2 ensemble (min-var blend)':<34}{gated_sharpe(book, {'close': close}, root, 'ens'):>18.2f}"
        )
        print(
            f"{'F1 ensemble + factor-neutral':<34}"
            f"{gated_sharpe(neutral, {'close': close}, root, 'neu', construct=factor_neutralize(exposures)):>18.2f}"
        )

    # --- F3: attribute the neutral book's realized PnL ---
    attr = attribute_pnl(neutral, returns, fm)
    s = attr.summary()
    print("\nF3 PnL attribution (neutral book):")
    print(f"  total={s['total']:.3f}  factor={s['factor']:.3f}  specific={s['specific']:.3f}")
    fshare = s["factor_share"]
    print(f"  factor share = {fshare:.1%} (lower = more pure stock-picking alpha)")

    # --- F4: capacity / turnover / decay of the neutral book ---
    adv = dollar_volume(close, volume).rolling(60).mean()
    cap = capacity_usd(neutral, adv, participation=0.10)
    turn = annual_turnover(neutral)
    dk = sharpe_decay(signal_returns({"b": neutral}, returns)["b"])
    gate = decay_gate(signal_returns({"b": neutral}, returns)["b"])
    print("\nF4 deployability (neutral book):")
    print(f"  annual one-way turnover = {turn:.1f}x")
    print(f"  capacity @10% ADV       = ${cap:,.0f}")
    print(
        f"  Sharpe decay: {dk['first_half_sharpe']:.2f} -> {dk['second_half_sharpe']:.2f}  gate={gate.severity.value}"
    )

    # --- F5: is there a transient factor the model is missing? ---
    tf = propose_transient_factor(returns, fm, name="regime")
    if tf is None:
        print("\nF5 transient factor: none admitted (no persistent residual driver OOS)")
    else:
        print(
            f"\nF5 transient factor '{tf.name}': OOS explained {tf.oos_explained:.1%} vs baseline {tf.baseline:.1%}"
        )

    print("\nDONE — F1-F5 composed end-to-end on committed data.")


if __name__ == "__main__":
    main()
