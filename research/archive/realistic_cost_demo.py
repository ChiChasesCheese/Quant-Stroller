"""Do the live OHLCV signals survive REALISTIC costs (vs the blunt flat 5bps)?

The fan-out found real gross signals (clv_reversal +1.18, intraday reversal +0.61) that
all died at a flat 5bps. But 5bps is conservative for mega-liquid large-caps. This reruns
each signal through run_experiment twice — flat 5bps vs the realistic per-asset cost panel
(Corwin-Schultz spread + sqrt impact, $10M book) — to see whether the wall is real or an
artifact of the conservative flat fee.

    uv run python research/realistic_cost_demo.py
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.costs import realistic_cost_bps
from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

STORE = CsvBarStore(root="market_data")
LEDGER = LedgerRoot.canonical()


def _panel(field: str, names: list[str]) -> pd.DataFrame:
    cols = {}
    for t in names:
        df = STORE.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if not df.empty:
            cols[t] = df.set_index("ts")[field]
    return pd.DataFrame(cols).sort_index()


def _ls(score: pd.DataFrame, frac: float = 0.3) -> pd.DataFrame:
    k = max(2, int(score.notna().any().sum() * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    return (top / k - bot / k).where(score.notna().any(axis=1), 0.0).fillna(0.0)


def main() -> None:
    names = sorted(p.name for p in Path("market_data/us/stock").iterdir() if p.is_dir())
    o, h, low, c, v = (_panel(f, names) for f in ("open", "high", "low", "close", "volume"))

    cost_cs = realistic_cost_bps(h, low, c, v, aum=1e7)  # Corwin-Schultz spread (biased high)
    cost_taq = realistic_cost_bps(h, low, c, v, aum=1e7, spread_bps=1.5)  # TAQ large-cap calib
    print(
        f"cost (bps): Corwin-Schultz mean {cost_cs.mean().mean():.1f} (biased high for "
        f"liquid) | TAQ-calibrated mean {cost_taq.mean().mean():.2f} | flat 5.00\n"
    )

    clv = ((c - low) / (h - low)).replace([np.inf, -np.inf], np.nan)
    signals = {
        "clv_reversal": -clv.rolling(5).mean(),  # close near low -> bounce
        "intraday_reversal": -(c / o - 1.0).rolling(5).sum(),  # intraday returns reverse
    }

    for name, score in signals.items():
        bundle = {"close": c, "score": score}

        def sig(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
            return _ls(b["score"])

        print(f"=== {name} ===")
        for tag, fee in [("flat 5bps", 5.0), ("CS spread", cost_cs), ("TAQ ~1.5bps", cost_taq)]:
            res = run_experiment(
                sig,
                bundle,
                family=f"{name}_{tag.split()[0]}",
                lookback=5,
                holding=5,
                n_trials=2,
                ledger_root=LEDGER,
                exp_id=f"rc_{name}_{tag.split()[0]}",
                fee_bps=fee,
            )
            gate = next((g.name for g in res.gates if g.severity.value == "fail"), "—")
            print(
                f"  {tag:11} {res.verdict:7} OOS Sharpe {res.sharpe:+.2f}  "
                f"MaxDD {res.detail['max_dd']:+.1%}  fail:{gate}"
            )
        print()


if __name__ == "__main__":
    main()
