"""Sampled portfolio-level e2e fidelity: the gated vol120 book through Nautilus.

BACKLOG 基础设施 "组合级 e2e 闸" pragmatic path, applied to the qlib-lab showcase
book (research/vault ussweep24__vol120, dollar-neutral monthly quantile L/S). The
book's weights are rebuilt deterministically via the same ``panel_signal`` the gate
used; the top-5 held long names by traded dollar volume are replayed through
NautilusEngine's matching (same 10bps per-side cost basis as the vectorized leg)
and the per-name CAGR gap tabulated. Long legs only (v1; shorts need the engine's
short path — see BACKLOG long-short engine item).

Run:  uv run python -m research.sampled_e2e_vol120
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.sampled_e2e import sampled_e2e_check
from quant.experiment.vault_gate import panel_signal
from quant.vault import load_factor_panel

ROOT = Path(__file__).resolve().parents[1]
VAULT = ROOT / "research" / "vault"


def main() -> None:
    panel = load_factor_panel("ussweep24__vol120", root=VAULT)
    store = CsvBarStore()
    bars_by_code: dict[str, pd.DataFrame] = {}
    for code in panel.columns:
        bars = store.read_bars(Symbol.parse(f"us.stock.{code}"), "1d")
        if not bars.empty:
            bars_by_code[str(code)] = bars  # keep UTC-aware ts: Nautilus needs it

    close = pd.DataFrame(
        {c: b.set_index("ts")["close"] for c, b in bars_by_code.items()}
    ).sort_index()
    close.index = pd.DatetimeIndex(close.index).tz_localize(None)
    weights = panel_signal(panel, long_short=True)({"close": close})

    out = sampled_e2e_check(weights, bars_by_code, top=5, fee_bps=10.0)
    with pd.option_context("display.float_format", "{:.4f}".format):
        print(out.table.to_string(index=False))
    print(f"median gap: {out.median_gap_bps:+.0f} bps/yr  -> verdict {out.verdict.upper()}")


if __name__ == "__main__":
    main()
