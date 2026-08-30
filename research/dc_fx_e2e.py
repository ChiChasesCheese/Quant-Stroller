"""Directional Change (DC) in FX -- does Olsen's intrinsic-time edge survive on his home turf?

DC samples price on *events* (a theta reversal from the running extreme) instead of on the
clock. Olsen's scaling law, first measured on FX tick data, says the post-confirmation
overshoot averages ~theta (`overshoot_ratio` ~ 1.0). If that regularity holds, the causal
`dc_trend` (a trend-follow that flips only at the CONFIRMATION bar, so it is lookahead-free)
should carry a tradeable edge. We test it on G10 + majors daily FX (2003-2025):

  1. scaling-law check  -- is cross-asset mean overshoot/theta ~ 1.0 across thetas in FX?
  2. headline strategy  -- multi-threshold DC: average dc_trend over 4 thetas per pair, then
                           normalize the row to gross 1 (directional, TSMOM-style), gated.
  3. single vs multi    -- thesis: blending thetas captures ~uncorrelated scales -> multi > best single.
  4. new sleeve?        -- correlation of DC-FX OOS returns vs FX value and an equity basket.

Honest trial budget = 4 single thetas + the multi blend ~ 5 (n_trials=5). A REJECT here is a
fine, informative outcome -- thetas are NOT tuned to force a PASS.

    uv run python research/dc_fx_e2e.py
"""

from __future__ import annotations

import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent / "pods" / "_shared"))

from directional_change import dc_trend, overshoot_ratio

from quant.backtest.engine import SignalFn
from quant.backtest.report import format_report
from quant.core.symbols import Symbol
from quant.data.provision import baseline_close_panel, resolve_baseline_root
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.portfolio.sleeves import correlation_matrix, diversification_report

DIRECT = ["EURUSD=X", "GBPUSD=X", "AUDUSD=X", "NZDUSD=X"]
INVERT = ["USDJPY=X", "USDCAD=X", "USDCHF=X", "USDSEK=X", "USDNOK=X"]
THETAS = (0.005, 0.01, 0.02, 0.04)
START, END = datetime(2003, 1, 1, tzinfo=UTC), datetime(2025, 12, 31, tzinfo=UTC)
LEDGER = LedgerRoot.canonical()


def _foreign_in_usd() -> pd.DataFrame:
    """Close panel in foreign-per-USD terms: invert USDxxx quotes so a rising series always
    means the *foreign* currency is appreciating (same convention as fx_value_full_e2e)."""
    src = YahooChartSource()
    cols: dict[str, pd.Series] = {}
    for code in DIRECT + INVERT:
        df = src.fetch_bars(Symbol(market="fx", kind="spot", code=code), START, END)
        if not df.empty:
            s = df.set_index("ts")["close"]
            cols[code] = (1.0 / s) if code in INVERT else s
    return pd.DataFrame(cols).sort_index()


def _dc_positions(close: pd.DataFrame, thetas: Sequence[float]) -> pd.DataFrame:
    """Average the CAUSAL dc_trend across `thetas` per asset, then normalize each row to gross
    1 (cross-sectional, directional like TSMOM). Positions are zeroed where price is missing."""
    trends = [
        pd.DataFrame({c: dc_trend(close[c], th) for c in close.columns}, index=close.index)
        for th in thetas
    ]
    avg = sum(trends[1:], trends[0]) / len(trends)
    avg = avg.where(close.notna(), 0.0)
    gross = avg.abs().sum(axis=1).replace(0.0, np.nan)
    return avg.div(gross, axis=0).fillna(0.0)


def _signal(thetas: Sequence[float]) -> SignalFn:
    def f(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return _dc_positions(bundle["close"], thetas)

    return f


def _fx_value_returns(px: pd.DataFrame) -> pd.Series:
    """FX value sleeve (cheap-vs-3yr-mean long / rich short), built on the SAME panel -- copied
    from multiasset_tsmom_e2e / fx_value_full_e2e so the comparison is apples-to-apples."""
    lp = np.log(px)
    score = -(lp - lp.rolling(756, min_periods=252).mean())
    top = (score.rank(axis=1, ascending=False) <= 3).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= 3).astype(float)
    return ((top / 3 - bot / 3).shift(1) * px.pct_change(fill_method=None)).sum(axis=1)


def _equity_basket() -> pd.Series:
    """Equal-weight daily return of the committed US equity baseline (the existing sleeve)."""
    store = CsvBarStore(root=resolve_baseline_root())
    # qs-q3dn: 手抄的读盘循环换成单一取数入口。旧目录 market_data/us/stock 于
    # 2026-07-11 退役,列出来的 90 个名字与 config/baseline_universe.yaml 逐字一致,
    # 所以这次替换是**等价**的,不是换了个宇宙。
    names = list(baseline_close_panel().columns)
    frames: dict[str, pd.Series] = {}
    for t in names:
        df = store.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if not df.empty:
            frames[t] = df.set_index("ts")["close"]
    return pd.DataFrame(frames).pct_change(fill_method=None).mean(axis=1)


def main() -> None:
    panel = _foreign_in_usd()
    print(f"FX panel: {panel.shape}  {str(panel.index[0])[:10]} -> {str(panel.index[-1])[:10]}")
    print(f"pairs: {list(panel.columns)}")

    # 1) scaling law -- is mean overshoot / theta ~ 1.0 in FX?
    print("\n[scaling law] cross-asset overshoot / theta  (Olsen predicts ~1.0)")
    print(f"  {'theta':>7}  {'mean':>6}  {'min':>6}  {'max':>6}")
    for th in THETAS:
        r = np.array([overshoot_ratio(panel[c], th) for c in panel.columns])
        print(f"  {th:>7.3f}  {np.nanmean(r):>6.2f}  {np.nanmin(r):>6.2f}  {np.nanmax(r):>6.2f}")

    # 2) headline -- multi-threshold DC through the gated chokepoint
    multi = run_experiment(
        _signal(THETAS),
        {"close": panel},
        family="dc_fx",
        lookback=252,
        holding=5,
        n_trials=5,
        ledger_root=LEDGER,
        exp_id="dc_fx",
    )
    print("\n" + format_report(multi))

    # 3) single theta vs multi -- does blending scales beat the best single?
    print("\n[single theta vs multi-threshold]")
    singles: dict[float, float] = {}
    for th in THETAS:
        r = run_experiment(
            _signal((th,)),
            {"close": panel},
            family="dc_fx",
            lookback=252,
            holding=5,
            n_trials=5,
            ledger_root=LEDGER,
            exp_id=f"dc_fx_th{th}",
        )
        singles[th] = r.sharpe
        print(f"  theta={th:<6} Sharpe {r.sharpe:+.2f}  {r.verdict}")
    best_th = max(singles, key=lambda k: singles[k])
    print(
        f"  best single = theta {best_th} (Sharpe {singles[best_th]:+.2f})  "
        f"vs multi Sharpe {multi.sharpe:+.2f}"
    )

    # 4) is DC-FX a genuinely NEW sleeve, or repackaged FX?
    sleeves = {
        "dc_fx": multi.detail["oos_returns"],
        "fx_value": _fx_value_returns(panel),
        "equity": _equity_basket(),
    }
    print("\n[correlation with existing sleeves]")
    print(correlation_matrix(sleeves).round(2).to_string())
    rep = diversification_report(sleeves)
    print("\n[per-sleeve Sharpe]")
    for k, v in rep["per_sleeve_sharpe"].items():  # type: ignore[union-attr]
        print(f"  {k:10} {v:+.2f}")
    print(
        f"  combined {rep['combined_sharpe']:+.2f}  | mean corr {rep['mean_correlation']:+.2f}"
        f"  | div ratio {rep['div_ratio']:.2f}"
    )


if __name__ == "__main__":
    main()
