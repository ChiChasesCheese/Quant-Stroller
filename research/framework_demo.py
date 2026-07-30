"""Full strategy-dev flow through the experiment framework.

Takes the survivorship-free PIT S&P 500 panel (which contains the unadjusted-split
corrupt ticks that fooled earlier ad-hoc agents into a fake +0.67 Sharpe), builds a
cleaned versioned artifact, and runs a cross-sectional momentum signal through the
mandatory run_experiment chokepoint. The framework auto-cleans the corrupt ticks,
checks for lookahead, deflates the Sharpe for multiple testing, and writes a ledger row.

Run: uv run python research/framework_demo.py
(needs data/pit/close.parquet — rebuild via the PIT prefetch if absent.)
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.data.artifacts import build_artifact, load_artifact
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot, load_ledger


def xs_momentum(
    bundle: dict[str, pd.DataFrame], *, lookback: int = 126, top_k: int = 40
) -> pd.DataFrame:
    """Causal cross-sectional 6-month momentum: long the top_k by trailing return,
    equal weight. pct_change(lookback) at t uses only close[t-lookback..t]."""
    r = bundle["close"].pct_change(lookback, fill_method=None)
    rank = r.rank(axis=1, ascending=False)
    sel = (rank <= top_k).astype(float)
    return sel.div(sel.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


def main() -> None:
    pit = Path("data/pit/close.parquet")
    if not pit.exists():
        raise SystemExit("data/pit/close.parquet missing — run the PIT prefetch first.")
    raw = pd.read_parquet(pit)

    art_root = Path("data/artifacts")
    manifest = build_artifact(raw, name="sp500_pit_close", root=art_root)
    print(
        f"[artifact] version={manifest['version']} rows={manifest['rows']} "
        f"cols={manifest['cols']} corrupt_ticks_removed={manifest['n_removed']}"
    )
    clean = load_artifact("sp500_pit_close", manifest["version"], root=art_root)

    ledger_root = LedgerRoot.canonical()
    res = run_experiment(
        xs_momentum,
        {"close": clean},
        family="xs_momentum",
        lookback=126,
        holding=21,
        n_trials=10,
        ledger_root=ledger_root,
        exp_id="demo_xs_momentum_pit",
    )

    print(
        f"\n[verdict] {res.verdict}  (OOS Sharpe {res.sharpe:+.2f}, MaxDD {res.detail['max_dd']:.1%})"
    )
    print("[gates]")
    for g in res.gates:
        print(f"  {g.severity.value.upper():4} {g.name}: {g.message}")

    print("\n[ledger] queryable record of every run:")
    df = load_ledger(ledger_root)
    cols = [c for c in ["exp_id", "family", "verdict", "sharpe", "gate_deflated_sharpe"] if c in df]
    print(df[cols].to_string(index=False))


if __name__ == "__main__":
    main()
