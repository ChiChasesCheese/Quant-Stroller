"""E2E for compute_metrics(risk_free=...): a net-long strategy's Sharpe is overstated at
risk-free 0; subtracting the risk-free rate gives the fair number. For a self-financing
market-neutral book the risk-free is irrelevant (rf=0 is already correct).

Builds an equal-weight LONG-ONLY basket of the committed US stocks (a net-long, cash-
deploying strategy) and shows its Sharpe at risk_free 0 vs 4%/yr. The drop is exactly the
risk-free you'd otherwise earn by holding T-bills instead.

    uv run python research/risk_free_e2e.py
"""

from __future__ import annotations

import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.provision import baseline_close_panel, resolve_baseline_root
from quant.data.storage.csv_store import CsvBarStore

STORE = CsvBarStore(root=resolve_baseline_root())


def main() -> None:
    # qs-q3dn: 手抄的读盘循环换成单一取数入口。旧目录 market_data/us/stock 于
    # 2026-07-11 退役,列出来的 90 个名字与 config/baseline_universe.yaml 逐字一致,
    # 所以这次替换是**等价**的,不是换了个宇宙。
    names = list(baseline_close_panel().columns)
    cols = {}
    for t in names:
        df = STORE.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if not df.empty:
            cols[t] = df.set_index("ts")["close"]
    close = pd.DataFrame(cols).sort_index()

    # equal-weight long-only basket (net-long, deploys cash) — its daily return then equity
    basket_ret = close.pct_change(fill_method=None).mean(axis=1).dropna()
    equity = (1 + basket_ret).cumprod()
    print(f"equal-weight long-only basket: {close.shape[1]} names, {len(equity)} days\n")

    print(f"{'risk_free':>10}  {'Sharpe':>7}  {'Sortino':>7}  (CAGR / MaxDD unchanged)")
    for rf in (0.0, 0.02, 0.04):
        m = compute_metrics(equity, risk_free=rf)
        print(f"{rf:>10.0%}  {m.sharpe:>7.2f}  {m.sortino:>7.2f}")
    base = compute_metrics(equity)
    print(
        f"\n  CAGR {base.cagr:+.1%}  MaxDD {base.max_drawdown:.1%}  (absolute — risk-free doesn't touch them)"
    )
    print(
        "\n  净多头策略占用现金 → 公平的 Sharpe 要减无风险利率(rf=4% 那行)。\n"
        "  自融资的市场中性策略不占净现金 → rf=0 才是对的(如 G10 FX value)。"
    )


if __name__ == "__main__":
    main()
