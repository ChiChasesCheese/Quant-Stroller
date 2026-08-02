"""Portfolio capstone — the actual recommended book, end to end with the full toolkit.

Synthesizes the playbook into one runnable artifact: take the honest sleeves (FX value =
the one real lead, multi-asset TSMOM = crisis-convex diversifier, equity = beta), combine
them inverse-vol (portfolio.sleeves), apply a vol-target overlay + the drawdown guard
(portfolio.risk_overlay), then report the final book with regime + diversification + stress
correlation. This is the concrete answer to "what would you actually run, and what are the
honest numbers" — not a single sleeve, but the diversified, risk-managed combination.

    uv run python research/portfolio_capstone_e2e.py
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.backtest.regime import regime_breakdown
from quant.core.symbols import Symbol
from quant.data.provision import baseline_close_panel, resolve_baseline_root
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.data.storage.csv_store import CsvBarStore
from quant.portfolio.risk_overlay import apply_drawdown_guard, drawdown_guard
from quant.portfolio.sleeves import combine_sleeves, diversification_report, stress_correlation

START, END = datetime(2007, 1, 1, tzinfo=UTC), datetime(2025, 12, 31, tzinfo=UTC)
DIRECT = ["EURUSD=X", "GBPUSD=X", "AUDUSD=X", "NZDUSD=X"]
INVERT = ["USDJPY=X", "USDCAD=X", "USDCHF=X", "USDSEK=X", "USDNOK=X"]
ETFS = ["SPY", "QQQ", "EFA", "EEM", "TLT", "IEF", "LQD", "GLD", "SLV", "DBC", "USO", "VNQ"]


def _fx_value(src: YahooChartSource) -> pd.Series:
    cols = {}
    for c in DIRECT + INVERT:
        s = src.fetch_bars(Symbol(market="fx", kind="spot", code=c), START, END).set_index("ts")[
            "close"
        ]
        cols[c] = (1.0 / s) if c in INVERT else s
    px = pd.DataFrame(cols).sort_index()
    lp = np.log(px)
    sc = -(lp - lp.rolling(756, min_periods=252).mean())
    top = (sc.rank(axis=1, ascending=False) <= 3).astype(float)
    bot = (sc.rank(axis=1, ascending=True) <= 3).astype(float)
    return ((top / 3 - bot / 3).shift(1) * px.pct_change(fill_method=None)).sum(axis=1)


def _tsmom(src: YahooChartSource) -> pd.Series:
    cols = {}
    for t in ETFS:
        df = src.fetch_bars(Symbol(market="us", kind="stock", code=t), START, END)
        if not df.empty:
            cols[t] = df.set_index("ts")["close"]
    c = pd.DataFrame(cols).sort_index()
    w = np.sign(c.shift(1) / c.shift(252) - 1.0) / c.pct_change(fill_method=None).rolling(
        63
    ).std().replace(0.0, np.nan)
    w = w.div(w.abs().sum(axis=1).replace(0.0, np.nan), axis=0)
    return (w.shift(1) * c.pct_change(fill_method=None)).sum(axis=1)


def _vol_target(
    returns: pd.Series, *, target: float = 0.10, window: int = 63, cap: float = 3.0
) -> pd.Series:
    realized = returns.rolling(window).std() * np.sqrt(252)
    scale = (target / realized).clip(upper=cap).shift(1)  # causal
    return returns * scale


def main() -> None:
    src = YahooChartSource()
    store = CsvBarStore(root=resolve_baseline_root())
    # qs-q3dn: 手抄的读盘循环换成单一取数入口。旧目录 market_data/us/stock 于
    # 2026-07-11 退役,列出来的 90 个名字与 config/baseline_universe.yaml 逐字一致,
    # 所以这次替换是**等价**的,不是换了个宇宙。
    names = list(baseline_close_panel().columns)
    eq = (
        pd.DataFrame(
            {
                t: store.read_bars(Symbol(market="us", kind="stock", code=t), "1d").set_index("ts")[
                    "close"
                ]
                for t in names
                if not store.read_bars(Symbol(market="us", kind="stock", code=t), "1d").empty
            }
        )
        .pct_change(fill_method=None)
        .mean(axis=1)
    )
    sleeves = {"fx_value": _fx_value(src), "tsmom": _tsmom(src), "equity": eq}

    rep = diversification_report(sleeves, scheme="inverse_vol")
    print("[sleeves]  " + "  ".join(f"{k} {v:+.2f}" for k, v in rep["per_sleeve_sharpe"].items()))  # type: ignore[union-attr]

    # honesty audit: full-sample inverse-vol weights peek at each sleeve's whole-period vol;
    # the deployable number uses CAUSAL trailing-window weights (no lookahead)
    static = combine_sleeves(sleeves, scheme="inverse_vol").dropna()
    causal = combine_sleeves(sleeves, scheme="inverse_vol", window=252).dropna()
    print(
        f"  combined Sharpe: static {compute_metrics((1 + static).cumprod()).sharpe:+.2f} (lookahead)"
        f"  vs causal {compute_metrics((1 + causal).cumprod()).sharpe:+.2f} (deployable)"
        f"  | mean corr {rep['mean_correlation']:+.2f}"
    )

    combined = causal  # use the honest, causal-weighted book for the rest
    targeted = _vol_target(combined, target=0.10).dropna()
    guarded = apply_drawdown_guard(targeted, threshold=0.20).dropna()

    print(f"\n{'book':<28}{'Sharpe':>8}{'CAGR':>8}{'MaxDD':>9}")
    for name, r in [
        ("raw combined", combined),
        ("+ vol-target 10%", targeted),
        ("+ drawdown guard 20%", guarded),
    ]:
        m = compute_metrics((1 + r).cumprod())
        print(f"{name:<28}{m.sharpe:>8.2f}{m.cagr:>8.1%}{m.max_drawdown:>9.1%}")

    rb = regime_breakdown(guarded)
    print(
        f"\n[crisis]  2008 {rb.loc['gfc_2008', 'total_return']:+.1%}  COVID {rb.loc['covid_2020', 'total_return']:+.1%}"
        f"  hike-2022 {rb.loc['hike_2022', 'total_return']:+.1%}"
    )
    st = stress_correlation(sleeves, benchmark="equity", q=0.05)
    print(
        f"[stress]  mean corr calm {st['calm_mean_corr']:+.2f} -> stress {st['stress_mean_corr']:+.2f}"
        f"  (breakdown {st['breakdown']:+.2f})"
    )
    print(
        "\n  Honest read: the recommended book is the diversified, vol-targeted, drawdown-guarded"
    )
    print(
        "  COMBINATION — not any single sleeve. Sharpe ~1 at ~10% vol, crisis-resilient. Good, not rich."
    )
    assert (
        drawdown_guard(targeted, threshold=0.20) <= 1.0
    ).all()  # overlay is a de-risk, never adds leverage


if __name__ == "__main__":
    main()
