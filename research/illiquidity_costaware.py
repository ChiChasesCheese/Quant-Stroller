"""Does Amihud illiquidity survive 5bps costs — and is it a real edge or a large-cap artifact?

Context: across every static OHLCV factor on this 89-name large-cap universe, Amihud
illiquidity is the single strongest *gross* long/short signal (full-sample Sharpe ~+0.72,
HIGH illiq = expected outperformance). But short-horizon signals here die net-of-cost; the
binding constraint is turnover. This script attacks turnover and stress-tests realism:

  illiq_raw = |ret| / (close * volume)          # daily Amihud (Kyle-lambda flavour)
  score     = smooth(illiq_raw, window/ewma)     # cross-sectionally ranked, HIGH = long
  weights   = long top frac / short bottom frac, optionally HELD `rebal` days

The harness's `holding` arg only sets the embargo — it does NOT lower turnover. The real
lever is inside signal_fn: longer averaging windows and (decisively) holding the book for
`rebal` days so weights only change on rebalance dates. Each variant goes through
run_experiment (family="illiquidity_costaware") and is gated on Deflated Sharpe.

Honesty sanity checks (diagnostic, not gated):
  * what is the signal economically? rank-correlation of illiq vs -dollar-volume and vs vol
  * which names are chronically long (illiquid) vs short (liquid)?
  * does the gross edge survive excluding the least-liquid quartile? (artifact test)
  * gross long/short Sharpe and per-leg contribution at each averaging window

    uv run python research/illiquidity_costaware.py
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.provision import baseline_close_panel, resolve_baseline_root
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import LedgerRoot

STORE = CsvBarStore(root=resolve_baseline_root())
LEDGER = LedgerRoot.canonical()
FRAC = 0.3  # top/bottom 30% per leg unless overridden (decile uses 0.1)


def _panel(field: str, names: list[str]) -> pd.DataFrame:
    cols = {}
    for t in names:
        df = STORE.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if not df.empty:
            cols[t] = df.set_index("ts")[field]
    return pd.DataFrame(cols).sort_index()


def zscore(f: pd.DataFrame) -> pd.DataFrame:
    """Cross-sectional rank z-score per date — robust, comparable across signals."""
    r = f.rank(axis=1)
    return r.sub(r.mean(axis=1), axis=0).div(r.std(axis=1).replace(0, np.nan), axis=0)


def amihud_raw(c: pd.DataFrame, v: pd.DataFrame) -> pd.DataFrame:
    """Per-day Amihud illiquidity = |return| / dollar-volume. Causal (uses only t)."""
    ret = c.pct_change(fill_method=None)
    return ret.abs() / (c * v)


def smooth(illiq: pd.DataFrame, *, window: int | None, ewm_span: int | None) -> pd.DataFrame:
    if ewm_span is not None:
        return illiq.ewm(span=ewm_span, min_periods=ewm_span).mean()
    assert window is not None
    return illiq.rolling(window).mean()


def cross_sectional_ls(score: pd.DataFrame, frac: float, *, threshold: float = 0.0) -> pd.DataFrame:
    """Long top `frac`, short bottom `frac`, dollar-neutral & equal-weight within a leg.

    `threshold` (in cross-sectional z units) means trade-only-strong: zero a name whose
    |z| is below the threshold even if it falls in the top/bottom bucket."""
    z = zscore(score)
    asc = score.rank(axis=1, ascending=True)
    desc = score.rank(axis=1, ascending=False)
    nvalid = score.notna().sum(axis=1)
    k = (nvalid * frac).clip(lower=2.0)
    strong = z.abs() >= threshold
    long = desc.le(k, axis=0) & (z > 0) & strong
    short = asc.le(k, axis=0) & (z < 0) & strong
    longw = long.astype(float).div(long.sum(axis=1).replace(0, np.nan), axis=0)
    shortw = short.astype(float).div(short.sum(axis=1).replace(0, np.nan), axis=0)
    w = longw.sub(shortw, fill_value=0.0)
    return w.where(score.notna().any(axis=1), 0.0).fillna(0.0)


def hold(w: pd.DataFrame, rebal: int) -> pd.DataFrame:
    """Rebalance only every `rebal` rows; hold target weights constant in between.

    Turnover (what the harness charges) then occurs only on rebalance dates. The grid is
    anchored at index position 0, so a truncated bundle reproduces the same schedule on
    shared dates → truncation-invariance gate stays clean."""
    if rebal <= 1:
        return w
    keep = np.zeros(len(w), dtype=bool)
    keep[::rebal] = True
    mask = pd.Series(keep, index=w.index)
    return w.where(mask, np.nan).ffill().fillna(0.0)


def make_signal_fn(
    *,
    window: int | None,
    ewm_span: int | None = None,
    frac: float = FRAC,
    rebal: int = 1,
    threshold: float = 0.0,
):  # type: ignore[no-untyped-def]
    def signal_fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        illiq = bundle["illiq_raw"]
        score = smooth(illiq, window=window, ewm_span=ewm_span)
        w = cross_sectional_ls(score, frac, threshold=threshold)
        return hold(w, rebal)

    return signal_fn


def gross_ls_sharpe(
    score: pd.DataFrame, ret: pd.DataFrame, frac: float = FRAC
) -> tuple[float, float, float]:
    """Full-sample GROSS (no cost) L/S Sharpe + per-leg Sharpe. Diagnostic only."""
    w = cross_sectional_ls(score, frac).shift(1)
    longw = w.clip(lower=0.0)
    shortw = (-w).clip(lower=0.0)
    ls = (w * ret).sum(axis=1)
    lo = (longw * ret).sum(axis=1)
    sh = (shortw * ret).sum(axis=1)  # return earned by the short leg's longs (we are short these)

    def s(p: pd.Series) -> float:
        return float(compute_metrics((1 + p).cumprod()).sharpe)

    # long leg minus short leg = ls; report long-leg and short-leg raw long-Sharpe
    return s(ls), s(lo), s(sh)


def avg_daily_turnover(signal_fn, bundle) -> float:  # type: ignore[no-untyped-def]
    w = signal_fn(bundle).shift(1).fillna(0.0)
    return float(w.diff().abs().sum(axis=1).mean())


def main() -> None:
    # qs-q3dn: 手抄的读盘循环换成单一取数入口。旧目录 market_data/us/stock 于
    # 2026-07-11 退役,列出来的 90 个名字与 config/baseline_universe.yaml 逐字一致,
    # 所以这次替换是**等价**的,不是换了个宇宙。
    names = list(baseline_close_panel().columns)
    c, v = _panel("close", names), _panel("volume", names)
    ret = c.pct_change(fill_method=None)
    illiq = amihud_raw(c, v)
    bundle = {"close": c, "illiq_raw": illiq}
    print(f"OHLCV panel: {c.shape}  ({len(names)} names)\n")

    # ---- Diagnostic 1: what IS this signal economically? ------------------------------
    dollar_vol = (c * v).rolling(126).mean()
    vol = ret.rolling(126).std()
    score126 = smooth(illiq, window=126, ewm_span=None)

    # cross-sectional rank correlation, averaged over dates
    def xs_rank_corr(a: pd.DataFrame, b: pd.DataFrame) -> float:
        ra, rb = a.rank(axis=1), b.rank(axis=1)
        return float(ra.corrwith(rb, axis=1).mean())

    print("[diagnostic] cross-sectional rank-corr of 126d Amihud illiq vs ...")
    print(
        f"  -dollar_volume (size) : {xs_rank_corr(score126, -dollar_vol):+.3f}  (≈1 ⇒ pure size proxy)"
    )
    print(f"  volatility            : {xs_rank_corr(score126, vol):+.3f}")

    # which names are chronically long (illiquid) vs short (liquid)?
    z126 = zscore(score126)
    mean_z = z126.mean().sort_values()
    print("\n[diagnostic] chronic SHORT leg (most liquid, low illiq):")
    print("  " + ", ".join(mean_z.head(8).index))
    print("[diagnostic] chronic LONG leg (least liquid, high illiq):")
    print("  " + ", ".join(mean_z.tail(8).index) + "\n")

    # ---- Diagnostic 2: gross L/S Sharpe by averaging window ---------------------------
    print("[diagnostic] full-sample GROSS L/S Sharpe (no cost) by window:")
    for w_ in (21, 63, 126):
        sc = smooth(illiq, window=w_, ewm_span=None)
        ls, lo, sh = gross_ls_sharpe(sc, ret)
        print(
            f"  window={w_:3d}: L/S {ls:+.2f}   long-leg {lo:+.2f}   short-leg(as-long) {sh:+.2f}"
        )

    # ---- Diagnostic 3: artifact test — drop least-liquid quartile ---------------------
    med_dv = (c * v).median()
    liquid_names = med_dv[med_dv >= med_dv.quantile(0.25)].index
    sc_full = smooth(illiq, window=126, ewm_span=None)
    sc_cut = smooth(illiq[liquid_names], window=126, ewm_span=None)
    ls_full = gross_ls_sharpe(sc_full, ret)[0]
    ls_cut = gross_ls_sharpe(sc_cut, ret[liquid_names])[0]
    print("\n[diagnostic] artifact test (window=126 gross L/S Sharpe):")
    print(f"  full 89 names           : {ls_full:+.2f}")
    print(f"  drop least-liquid 25%    : {ls_cut:+.2f}  ({len(liquid_names)} names)")
    print("  (edge collapsing here ⇒ it lives in the least-liquid names = artifact risk)")

    # the chronic short leg is index ETFs; is the edge just "long stocks / short the index"?
    etfs = {
        n for n in names if n in {"SPY", "QQQ", "IWM", "DIA", "GLD", "TLT"} or n.startswith("XL")
    }
    stock_names = [n for n in names if n not in etfs]
    sc_nostk = smooth(illiq[stock_names], window=126, ewm_span=None)
    ls_nostk = gross_ls_sharpe(sc_nostk, ret[stock_names])[0]
    print(f"  exclude {len(etfs)} ETFs (stocks only): {ls_nostk:+.2f}  ({len(stock_names)} names)")
    print("  (edge collapsing here ⇒ it was 'short the index ETF' beta, not illiquidity)\n")

    # ---- Gated variants through run_experiment ---------------------------------------
    variants: list[tuple[str, dict]] = [
        ("illiq_w21_daily", dict(window=21, rebal=1)),
        ("illiq_w63_daily", dict(window=63, rebal=1)),
        ("illiq_w126_daily", dict(window=126, rebal=1)),
        ("illiq_w126_hold21", dict(window=126, rebal=21)),
        ("illiq_w126_hold63", dict(window=126, rebal=63)),
        ("illiq_w63_hold21", dict(window=63, rebal=21)),
        ("illiq_ewm63_hold21", dict(window=None, ewm_span=63, rebal=21)),
        ("illiq_w126_hold21_decile", dict(window=126, rebal=21, frac=0.1)),
        ("illiq_w126_hold21_strong", dict(window=126, rebal=21, threshold=1.0)),
    ]
    n_trials = len(variants)  # honest DSR haircut: this is the search size

    print(f"[gated] {n_trials} cost-aware variants through run_experiment (5bps):")
    print(f"  {'exp_id':28} {'turn/day':>8} {'netSharpe':>10} {'maxDD':>7}  verdict / failing gate")
    results = []
    for exp_id, kw in variants:
        signal_fn = make_signal_fn(**kw)
        turn = avg_daily_turnover(signal_fn, bundle)
        res = run_experiment(
            signal_fn,
            bundle,
            family="illiquidity_costaware",
            lookback=kw.get("window") or kw.get("ewm_span"),
            holding=kw.get("rebal", 1),
            n_trials=n_trials,
            ledger_root=LEDGER,
            exp_id=exp_id,
        )
        fails = [g.name for g in res.gates if g.severity.value == "fail"]
        tag = res.verdict if res.verdict == "PASS" else f"REJECT [{','.join(fails)}]"
        print(f"  {exp_id:28} {turn:8.3f} {res.sharpe:+10.2f} {res.detail['max_dd']:7.1%}  {tag}")
        results.append((exp_id, res))

    best = max(results, key=lambda kv: kv[1].sharpe)
    print(f"\n[best] {best[0]}  net OOS Sharpe {best[1].sharpe:+.2f}  verdict {best[1].verdict}")


if __name__ == "__main__":
    main()
