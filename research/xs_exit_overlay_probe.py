"""Does per-position exit management help our best cross-sectional factor?

The recurring worry: we only cross-sectionally SELECT and hold to rebalance — no stop-loss /
take-profit / trailing — so names crater in hand. This probe answers it with a number. It
takes the strongest CN lead (guidance-PEAD x momentum, Sharpe ~0.52) and re-runs it through
the SAME honest gate (purged-CV / DSR / cost / A-share structure) with several exit overlays,
reporting Sharpe / MaxDD / skew side by side.

Prior (literature + this repo's macro/52wh findings): stops are TAIL management, not alpha —
on a diversified rebalanced basket they usually don't raise risk-adjusted return net of cost,
because they interrupt mean-reversion and add turnover. If Sharpe rises here, exit management
becomes a default worth engineering; if not, we've pinned "stops reshape the distribution, they
don't create edge" with a number. Either way MaxDD/skew should improve — that's the point of a
stop.

Run on fornax (guidance + jqdata OHLCV live there):
    CN_DATASET=~/dataset/cn_stock PYTHONPATH=src python research/xs_exit_overlay_probe.py
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pandas as pd

from quant.alpha.formulaic import compile_formula
from quant.alpha.providers import GuidanceProvider, OHLCVProvider, resolve_bundle
from quant.backtest.xs_exits import exit_overlay_signal
from quant.experiment.harness import run_experiment
from quant.experiment.vault_gate import panel_signal
from quant.strategy.exits import ExitPolicy

MARKET = "cn.stock"
# the lead: guidance surprise rank + short-term momentum confirmation (BACKLOG 2026-07-07)
FORMULA = "(guidance.rank(axis=1) + (close.shift(1) / close.shift(21) - 1).rank(axis=1))"

# exit configs to compare (name -> policy or None for the raw hold-to-rebalance baseline)
CONFIGS: list[tuple[str, ExitPolicy | None]] = [
    ("baseline (hold to rebalance)", None),
    ("stop -8%", ExitPolicy(stoploss=-0.08)),
    ("stop -15% (catastrophe only)", ExitPolicy(stoploss=-0.15)),
    (
        "stop -8% + trailing 10%/off15%",
        ExitPolicy(
            stoploss=-0.08,
            trailing_stop=True,
            trailing_stop_positive=0.10,
            trailing_stop_positive_offset=0.15,
        ),
    ),
    ("roi +25% + stop -15%", ExitPolicy(stoploss=-0.15, minimal_roi={0: 0.25})),
]


def main() -> None:
    print("resolving bundle (ohlcv + guidance, hs300+zz500)...", flush=True)
    bundle = resolve_bundle(
        ("ohlcv", "guidance"),
        MARKET,
        [OHLCVProvider(start="2010-01-01"), GuidanceProvider(MARKET)],
    )
    close = bundle["close"]
    print(f"bundle: close {close.shape}, panels {sorted(bundle)}", flush=True)

    factor = compile_formula(FORMULA, names=tuple(bundle))(bundle)
    base = panel_signal(factor, long_short=False)  # cn.stock long-only
    n_trials = len(CONFIGS)  # honest: we're searching over exit policies too

    rows = []
    with tempfile.TemporaryDirectory() as tmp:
        for name, policy in CONFIGS:
            sig = base if policy is None else exit_overlay_signal(base, policy)
            res = run_experiment(
                sig,
                bundle,
                family=f"xs_exit_{name.split()[0]}_{'base' if policy is None else 'ovl'}",
                lookback=21,
                holding=21,
                n_trials=n_trials,
                ledger_root=Path(tmp),
                market=MARKET,
                use_ledger_trials=False,
            )
            oos: pd.Series = res.detail["oos_returns"]
            rows.append(
                {
                    "config": name,
                    "sharpe": round(res.sharpe, 3),
                    "max_dd": round(res.detail["max_dd"], 3),
                    "skew": round(float(oos.skew()), 3),
                    "dsr_prob": round(float(res.gates[-2].detail.get("prob", float("nan"))), 3),
                    "verdict": res.verdict,
                }
            )
            print(f"  done: {name}", flush=True)

    df = pd.DataFrame(rows)
    print("\n=== guidance-PEAD x momentum: baseline vs exit overlays (CN, @cost, honest gate) ===")
    print(df.to_string(index=False))
    base_row = df.iloc[0]
    print(
        f"\nbaseline Sharpe {base_row['sharpe']} / MaxDD {base_row['max_dd']} / skew {base_row['skew']}"
    )
    best = df.iloc[1:].sort_values("sharpe", ascending=False).iloc[0]
    print(f"best overlay: {best['config']} -> Sharpe {best['sharpe']} / MaxDD {best['max_dd']}")
    verdict = "EXIT HELPS" if best["sharpe"] > base_row["sharpe"] + 0.05 else "EXIT ≈ TAIL-ONLY"
    print(f"read: {verdict} (Δsharpe {round(best['sharpe'] - base_row['sharpe'], 3)})")


if __name__ == "__main__":
    main()
