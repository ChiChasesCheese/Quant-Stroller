"""E2E for portfolio.vol_target via the new PortfolioConstructor hook.

Runs a cross-sectional 12-1 momentum signal through run_experiment twice — raw, and with
`construct=vol_target` (scale positions so trailing realized vol ≈ target). Confirms the
risk-scaling constructor works on real data through the gated pipeline and tames the
drawdown. Causality is validated for free by the truncation gate (the constructor is
composed with the signal).

    uv run python research/vol_target_e2e.py
"""

from __future__ import annotations

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.provision import baseline_close_panel, resolve_baseline_root
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.portfolio.construction import vol_target

STORE = CsvBarStore(root=resolve_baseline_root())


def _close(names: list[str]) -> pd.DataFrame:
    cols = {}
    for t in names:
        df = STORE.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if not df.empty:
            cols[t] = df.set_index("ts")["close"]
    return pd.DataFrame(cols).sort_index()


def momentum_signal(bundle: dict[str, pd.DataFrame], *, frac: float = 0.25) -> pd.DataFrame:
    c = bundle["close"]
    score = c.shift(21) / c.shift(252) - 1.0  # 12-1 momentum, causal
    k = max(2, int(score.notna().any().sum() * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    return (top / k - bot / k).where(score.notna().any(axis=1), 0.0).fillna(0.0)


def vt_construct(weights: pd.DataFrame, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return vol_target(weights, bundle["close"].pct_change(fill_method=None), target_vol=0.10)


def main() -> None:
    # qs-q3dn: 手抄的读盘循环换成单一取数入口。旧目录 market_data/us/stock 于
    # 2026-07-11 退役,列出来的 90 个名字与 config/baseline_universe.yaml 逐字一致,
    # 所以这次替换是**等价**的,不是换了个宇宙。
    names = list(baseline_close_panel().columns)
    c = _close(names)
    print(f"close panel: {c.shape}\n")

    for tag, construct in [("raw", None), ("vol_target 10%", vt_construct)]:
        res = run_experiment(
            momentum_signal,
            {"close": c},
            family="xs_momentum_vt",
            lookback=252,
            holding=21,
            n_trials=3,
            ledger_root=LedgerRoot.canonical(),
            exp_id=f"e2e_vt_{tag.split()[0]}",
            construct=construct,
        )
        trunc = next(
            (g.severity.value for g in res.gates if g.name == "truncation_invariance"), "?"
        )
        print(
            f"  {tag:16} {res.verdict:7} Sharpe {res.sharpe:+.2f}  "
            f"MaxDD {res.detail['max_dd']:+.1%}  truncation:{trunc}"
        )
    print(
        "\n(vol_target should tame MaxDD by scaling down in high-vol regimes; both REJECT "
        "is fine — this validates the risk-scaling machinery, not alpha.)"
    )


if __name__ == "__main__":
    main()
