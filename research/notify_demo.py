"""End-to-end demo: run a real OFFLINE experiment, fan its verdict + a data-quality
alert out to multiple notification channels.

This exercises ``quant.notify`` (the freqtrade ``rpc``/webhook subsystem analog) on
top of a genuine research run: it loads the committed daily baseline in
``market_data/`` via ``CsvBarStore`` (cache-first, zero network), builds close/volume
panels, runs a causal cross-sectional 12-1 momentum signal through the mandatory
``run_experiment`` chokepoint, and then pushes the resulting ``ExperimentResult``
verdict plus an ``audit_bars`` data-quality alert through a ``NotificationManager``
wired to a ``ConsoleSink`` and a ``FileSink`` (durable JSONL audit trail).

Run: uv run --extra dev --extra backtest --extra app python research/notify_demo.py
Fully offline; a REJECT verdict is a fine outcome — the point is to drive one real
experiment verdict + one data-quality alert end-to-end out to many channels.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.core.symbols import Symbol
from quant.data.ingest import load_bars
from quant.data.quality import audit_bars
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.notify import (
    ConsoleSink,
    FileSink,
    Level,
    NotificationManager,
    data_quality_alert,
    experiment_verdict,
)

# A small US large-cap slice of the committed baseline keeps the run fast.
SYMBOLS = [
    "AAPL",
    "MSFT",
    "JPM",
    "XOM",
    "JNJ",
    "PG",
    "KO",
    "CVX",
    "WMT",
    "HD",
    "IBM",
    "CSCO",
    "INTC",
    "PFE",
    "MRK",
    "T",
    "VZ",
    "MCD",
    "DIS",
    "BA",
]

START = datetime(2015, 1, 1, tzinfo=UTC)
END = datetime(2022, 12, 31, tzinfo=UTC)
MIN_BARS = 252

SCRATCH = Path(
    "/tmp/claude-0/-home-user-Quant-Stroller/1b098222-1cc5-5ac4-a237-51f127367ad0/scratchpad"
)


def load_bundle() -> dict[str, pd.DataFrame]:
    """Aligned close & volume panels (dates x tickers) from the committed baseline,
    OFFLINE via CsvBarStore (the window is fully covered, so zero network is hit)."""
    store = CsvBarStore()
    closes: dict[str, pd.Series] = {}
    volumes: dict[str, pd.Series] = {}
    for code in SYMBOLS:
        df = load_bars(Symbol.parse(f"us.stock.{code}"), START, END, store=store)
        if len(df) < MIN_BARS:
            continue
        s = df.set_index("ts")
        closes[code] = s["close"]
        volumes[code] = s["volume"]

    close = pd.DataFrame(closes).sort_index()
    volume = pd.DataFrame(volumes).reindex(index=close.index, columns=close.columns)
    enough = close.notna().sum() >= MIN_BARS
    cols = close.columns[enough]
    return {"close": close[cols], "volume": volume[cols]}


def xs_momentum(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Causal cross-sectional 12-1 momentum, dollar-neutral.

    Trailing 12-month return skipping the most recent month (pct_change(231) shifted
    a further 21 bars — no lookahead). Rank each day, long the top names / short the
    bottom names, gross-normalized to 1 per side so the book is dollar-neutral."""
    close = bundle["close"]
    mom = close.pct_change(231, fill_method=None).shift(21)

    n = close.notna().sum(axis=1)
    decile = (n // 5).clip(lower=1)

    rank_hi = mom.rank(axis=1, ascending=False, method="first")
    rank_lo = mom.rank(axis=1, ascending=True, method="first")
    longs = rank_hi.le(decile, axis=0).astype(float)
    shorts = rank_lo.le(decile, axis=0).astype(float)

    raw = longs - shorts
    gross = raw.abs().sum(axis=1).replace(0, np.nan)
    return raw.div(gross, axis=0).fillna(0.0)


def main() -> None:
    bundle = load_bundle()
    close = bundle["close"]
    print(
        f"[data] offline baseline via CsvBarStore: {close.shape[1]} tickers, "
        f"{close.shape[0]} sessions, {close.index.min().date()} -> {close.index.max().date()}"
    )

    # --- run a real experiment through the mandatory chokepoint --------------
    res = run_experiment(
        xs_momentum,
        bundle,
        family="xs_momentum_notify_demo",
        lookback=252,
        holding=21,
        n_trials=10,
        ledger_root=SCRATCH / "notify_demo_ledger",
        exp_id="notify_demo",
    )
    print(
        f"\n[verdict] {res.verdict}  exp_id={res.exp_id}  "
        f"(OOS Sharpe {res.sharpe:+.2f}, MaxDD {res.detail['max_dd']:.1%})"
    )

    # --- audit one symbol's bars for a data-quality alert -------------------
    audit_sym = Symbol.parse(f"us.stock.{SYMBOLS[0]}")
    audit_df = load_bars(audit_sym, START, END, store=CsvBarStore())
    report = audit_bars(audit_df, symbol=audit_sym)
    print(
        f"\n[audit] {audit_sym}: {report.worst.value.upper()} "
        f"({report.n_bars} bars / {report.span_years:.1f}y)"
    )

    # --- fan both events out to console + durable JSONL ---------------------
    jsonl_path = SCRATCH / "notify_demo_events.jsonl"
    if jsonl_path.exists():
        jsonl_path.unlink()  # start with a clean audit trail for the demo
    sinks = [ConsoleSink(), FileSink(path=jsonl_path)]
    mgr = NotificationManager(sinks)

    print("\n[notify] fanning events out to ConsoleSink + FileSink:")
    verdict_event = experiment_verdict(
        exp_id=res.exp_id,
        family=res.detail["family"],
        verdict=res.verdict,
        sharpe=res.sharpe,
    )
    n_verdict = mgr.notify(verdict_event)

    quality_event = data_quality_alert(
        symbol=str(audit_sym),
        status=report.worst.value,
        detail=report.format().splitlines()[0],
    )
    n_quality = mgr.notify(quality_event)

    print(f"\n[notify] experiment_verdict delivered to {n_verdict}/{len(sinks)} sinks")
    print(f"[notify] data_quality_alert delivered to {n_quality}/{len(sinks)} sinks")
    assert n_verdict == len(sinks), "verdict notification did not reach every sink"
    assert n_quality == len(sinks), "data-quality notification did not reach every sink"

    # --- read back the durable JSONL trail to prove FileSink persisted ------
    lines = jsonl_path.read_text(encoding="utf-8").splitlines()
    print(f"\n[audit-trail] FileSink persisted {len(lines)} events at {jsonl_path}:")
    for raw in lines:
        rec = json.loads(raw)
        print(f"  kind={rec['kind']:<13} level={rec['level']:<5} title={rec['title']!r}")
    assert len(lines) == 2, f"expected 2 persisted events, got {len(lines)}"

    kinds = {json.loads(line_)["kind"] for line_ in lines}
    assert kinds == {"experiment", "data_quality"}, f"unexpected kinds: {kinds}"
    # verdict level depends on PASS/REJECT; just confirm it is a valid Level.
    levels = {json.loads(line_)["level"] for line_ in lines}
    assert levels <= {lvl.value for lvl in Level}, f"unexpected levels: {levels}"

    print("\n[done] real experiment verdict + data-quality alert fanned out offline.")


if __name__ == "__main__":
    main()
