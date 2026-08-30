"""Does Directional Change (DC) still work in US equities/ETFs? (it was validated on FX)

DC samples price in intrinsic time: a point is recorded only when price reverses by more than
a threshold theta from the running extreme. On FX the empirical SCALING LAW holds tightly --
mean overshoot after a confirmed reversal is about theta (overshoot_ratio ~ 1.0), and that
post-confirmation continuation is the tradeable edge. The user's note warns DC is less stable
on stocks (higher idiosyncratic vol, fatter tails, strong long drift). This script tests that
honestly on a liquid US ETF + large-cap panel, 2007-2025, through the gated chokepoint.

Pipeline:
  1. scaling-law table: cross-asset mean overshoot_ratio for theta in (0.01,0.02,0.04,0.08).
     Does ~1.0 hold in equities, or break down?
  2. multi-threshold DC strategy (headline): per asset average the CAUSAL dc_trend across
     thetas -> cross-sectionally gross-1 position panel -> run_experiment (truncation-gated).
  3. single vs multi: best single theta vs the multi-scale blend (cross-scale diversification?).
  4. sleeve check: correlation of {dc_equity OOS, equity basket, FX value} -- real diversifier
     or just repackaged long equity beta?

    uv run python research/dc_equity_e2e.py
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent / "pods" / "_shared"))

from directional_change import dc_events, dc_trend, overshoot_ratio

from quant.backtest.report import format_report
from quant.core.symbols import Symbol
from quant.data.provision import baseline_close_panel, resolve_baseline_root
from quant.data.sources.yahoo_chart_src import YahooChartSource
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.portfolio.sleeves import correlation_matrix, diversification_report

# Liquid macro ETFs (committed: SPY/QQQ/TLT/GLD; fetched: EFA/EEM) + a dozen committed
# large caps that all have full 2007 coverage. Equities are higher-vol / trendier than FX,
# so thetas are nudged up vs the classic FX 0.5-2% band.
ETFS_COMMITTED = ["SPY", "QQQ", "TLT", "GLD"]
ETFS_FETCH = ["EFA", "EEM"]
LARGE_CAPS = ["AAPL", "MSFT", "AMZN", "GOOGL", "JPM", "JNJ", "XOM", "KO", "PG", "WMT", "CVX", "HD"]
THETAS = (0.01, 0.02, 0.04, 0.08)

FX_DIRECT = ["EURUSD=X", "GBPUSD=X", "AUDUSD=X", "NZDUSD=X"]
FX_INVERT = ["USDJPY=X", "USDCAD=X", "USDCHF=X", "USDSEK=X", "USDNOK=X"]

START, END = datetime(2007, 1, 1, tzinfo=UTC), datetime(2025, 12, 31, tzinfo=UTC)
LEDGER = LedgerRoot.canonical()


def _close_panel() -> pd.DataFrame:
    """2007-2025 close panel: committed names from the git baseline, EFA/EEM fetched live."""
    store = CsvBarStore(root=resolve_baseline_root())
    cols: dict[str, pd.Series] = {}
    for t in ETFS_COMMITTED + LARGE_CAPS:
        df = store.read_bars(Symbol(market="us", kind="stock", code=t), "1d", START, END)
        if not df.empty:
            cols[t] = df.set_index("ts")["close"]
    src = YahooChartSource()
    for t in ETFS_FETCH:
        df = src.fetch_bars(Symbol(market="us", kind="stock", code=t), START, END)
        if not df.empty:
            cols[t] = df.set_index("ts")["close"]
    return pd.DataFrame(cols).sort_index().loc[START:END]


def _dc_positions(close: pd.DataFrame, thetas: tuple[float, ...]) -> pd.DataFrame:
    """Per asset: average the CAUSAL dc_trend over `thetas`, then normalize the row
    cross-sectionally to gross 1 (directional, long-biased). Causal -> truncation-safe."""
    blend = {c: sum(dc_trend(close[c], th) for th in thetas) / len(thetas) for c in close.columns}
    pos = pd.DataFrame(blend, index=close.index)
    gross = pos.abs().sum(axis=1).replace(0.0, np.nan)
    return pos.div(gross, axis=0).fillna(0.0)


def _make_signal(thetas: tuple[float, ...]):  # type: ignore[no-untyped-def]
    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return _dc_positions(bundle["close"], thetas)

    return signal


def _scaling_law(close: pd.DataFrame) -> None:
    """Cross-asset mean overshoot_ratio per theta -- the FX scaling law predicts ~1.0."""
    print("\n[scaling-law check]  overshoot_ratio = mean overshoot / theta  (FX: ~1.0)")
    print(f"  {'theta':>6}  {'mean_OR':>8}  {'median_OR':>9}  {'std_OR':>7}  {'avg_events':>10}")
    for th in THETAS:
        ratios = np.array([overshoot_ratio(close[c].dropna(), th) for c in close.columns])
        n_ev = np.array([len(dc_events(close[c].dropna(), th)) for c in close.columns])
        print(
            f"  {th:>6.2f}  {np.nanmean(ratios):>8.2f}  {np.nanmedian(ratios):>9.2f}  "
            f"{np.nanstd(ratios):>7.2f}  {n_ev.mean():>10.0f}"
        )


def _fx_value_returns() -> pd.Series:
    """G10 FX value daily returns -- construction copied from fx_value_full_e2e.py
    (log price below its 3yr mean = cheap = long; top/bottom 30% by score, gross 1)."""
    src = YahooChartSource()
    cols: dict[str, pd.Series] = {}
    for code in FX_DIRECT + FX_INVERT:
        df = src.fetch_bars(Symbol(market="fx", kind="spot", code=code), START, END)
        if not df.empty:
            s = df.set_index("ts")["close"]
            cols[code] = (1.0 / s) if code in FX_INVERT else s
    px = pd.DataFrame(cols).sort_index()
    log_p = np.log(px)
    score = -(log_p - log_p.rolling(756, min_periods=252).mean())
    k = max(1, int(score.notna().any().sum() * 0.3))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    w = (top / k - bot / k).where(score.notna().any(axis=1), 0.0).fillna(0.0)
    return (w.shift(1) * px.pct_change(fill_method=None)).sum(axis=1)


def _equity_basket() -> pd.Series:
    """Equal-weight daily return of the whole committed US large-cap baseline (long beta proxy)."""
    store = CsvBarStore(root=resolve_baseline_root())
    # qs-q3dn: 手抄的读盘循环换成单一取数入口。旧目录 market_data/us/stock 于
    # 2026-07-11 退役,列出来的 90 个名字与 config/baseline_universe.yaml 逐字一致,
    # 所以这次替换是**等价**的,不是换了个宇宙。
    names = list(baseline_close_panel().columns)
    cols: dict[str, pd.Series] = {}
    for t in names:
        df = store.read_bars(Symbol(market="us", kind="stock", code=t), "1d", START, END)
        if not df.empty:
            cols[t] = df.set_index("ts")["close"]
    return pd.DataFrame(cols).sort_index().pct_change(fill_method=None).mean(axis=1)


def main() -> None:
    close = _close_panel()
    print(f"DC equity universe: {close.shape}  {list(close.columns)}")
    print(f"  span {str(close.index[0])[:10]} -> {str(close.index[-1])[:10]}")

    # 1. scaling law -- does the FX ~1.0 law survive in equities?
    _scaling_law(close)

    # 2. headline: multi-threshold DC blend across all thetas
    multi = run_experiment(
        _make_signal(THETAS),
        {"close": close},
        family="dc_equity",
        lookback=252,
        holding=5,
        n_trials=5,
        ledger_root=LEDGER,
        exp_id="dc_equity",
    )
    print("\n" + format_report(multi))

    # 3. single vs multi -- is the multi-scale blend better than the best single theta?
    print("\n[single theta vs multi-threshold blend]  (n_trials=5: 4 singles + 1 multi)")
    singles: dict[float, float] = {}
    for th in THETAS:
        res = run_experiment(
            _make_signal((th,)),
            {"close": close},
            family="dc_equity",
            lookback=252,
            holding=5,
            n_trials=5,
            ledger_root=LEDGER,
            exp_id=f"dc_equity_single_t{int(th * 100):02d}",
        )
        singles[th] = res.sharpe
        print(f"  single theta={th:.2f}  Sharpe {res.sharpe:+.2f}  [{res.verdict}]")
    best_th = max(singles, key=lambda k: singles[k])
    print(f"  best single  theta={best_th:.2f}  Sharpe {singles[best_th]:+.2f}")
    print(f"  multi-thresh           Sharpe {multi.sharpe:+.2f}  [{multi.verdict}]")
    beats = multi.sharpe > singles[best_th]
    print(
        f"  -> multi {'BEATS' if beats else 'does NOT beat'} best single "
        f"(cross-scale diversification {'confirmed' if beats else 'NOT seen'})"
    )

    # 4. sleeve check -- real diversifier, or dressed-up equity beta?
    sleeves = {
        "dc_equity": multi.detail["oos_returns"],
        "equity": _equity_basket(),
        "fx_value": _fx_value_returns(),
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
