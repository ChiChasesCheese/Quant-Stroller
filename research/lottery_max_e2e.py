"""End-to-end backtest for the MAX-effect (lottery anomaly) on US large caps.

Bali, Cakici & Whitelaw (2011) — "Maxing Out: Stocks as Lotteries and the
Cross-Section of Expected Returns" — document that stocks with the highest
trailing-month MAX daily return subsequently underperform. This script runs
the anomaly two ways on the committed US large-cap basket (74 single names,
2004→2026):

  * Long-only "avoid top-decile MAX" tilt (the practically tradable form),
    realised by :class:`quant.strategy.max_lottery_avoid.MaxLotteryAvoid`.
  * Diagnostic L/S sleeve (long bottom 30%, short top 30%), run through
    ``run_experiment`` to exercise the gates on a dollar-neutral variant.

Reports the strict acceptance grid from this routine's spec:
  * 5-fold expanding OOS + 70/30 train/test, every fold's Sharpe
  * Parameter stability around the BCW defaults
  * 2x cost sensitivity (US equity 5bps → 10bps)
  * Regime decomposition (COVID, 2022 hike, 2023-25, full)
  * Correlation matrix vs equal-weight SPY, 12-1 momentum tilt, and the
    long-only equal-weight basket — to show this is distinct alpha, not beta.

Run:
    uv run python research/lottery_max_e2e.py
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.backtest.regime import regime_breakdown
from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment
from quant.strategy.max_lottery_avoid import MaxLotteryAvoid

ETFS: set[str] = {
    "SPY",
    "QQQ",
    "IWM",
    "DIA",
    "GLD",
    "TLT",
    "XLB",
    "XLE",
    "XLF",
    "XLI",
    "XLK",
    "XLP",
    "XLU",
    "XLV",
    "XLY",
}

STORE = CsvBarStore(root="market_data")
LEDGER = Path("research/ledger")


def _load_close_panel() -> pd.DataFrame:
    names = sorted(p.name for p in Path("market_data/us/stock").iterdir() if p.is_dir())
    series: dict[str, pd.Series] = {}
    for t in names:
        df = STORE.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        if not df.empty:
            series[t] = df.set_index("ts")["close"].astype(float)
    return pd.DataFrame(series).sort_index()


def _single_names(close: pd.DataFrame) -> pd.DataFrame:
    return close[[c for c in close.columns if c not in ETFS]]


def _summary(returns: pd.Series, label: str) -> dict[str, float]:
    if returns.empty:
        return {"label": label, "ann_ret": np.nan, "sharpe": np.nan, "max_dd": np.nan}
    m = compute_metrics((1 + returns).cumprod())
    return {
        "label": label,
        "ann_ret": float(m.cagr),
        "sharpe": float(m.sharpe),
        "max_dd": float(m.max_drawdown),
    }


def _avoid_signal(
    bundle: dict[str, pd.DataFrame], *, max_window: int = 21, keep_frac: float = 0.7
) -> pd.DataFrame:
    """Long-only avoid-top-MAX tilt for ``run_experiment``."""
    close = bundle["close"]
    return MaxLotteryAvoid(
        max_window=max_window, keep_frac=keep_frac, holding_period=max_window
    ).target_weights(close)


def _ls_max_signal(
    bundle: dict[str, pd.DataFrame], *, max_window: int = 21, frac: float = 0.3
) -> pd.DataFrame:
    """Diagnostic L/S: long low-MAX bottom ``frac``, short high-MAX top ``frac``."""
    close = bundle["close"]
    ret = close.pct_change(fill_method=None)
    max_panel = ret.rolling(max_window).max()
    eligible = max_panel.notna()
    masked = max_panel.where(eligible, other=np.nan)
    ranks_asc = masked.rank(axis=1, ascending=True, method="first", numeric_only=True)
    ranks_desc = masked.rank(axis=1, ascending=False, method="first", numeric_only=True)
    eligible_count = eligible.sum(axis=1)
    k = (eligible_count * frac).clip(lower=1).astype(int)
    long_mask = ranks_asc.le(k, axis=0)
    short_mask = ranks_desc.le(k, axis=0)
    long_w = long_mask.astype(float).div(long_mask.sum(axis=1).replace(0, np.nan), axis=0)
    short_w = short_mask.astype(float).div(short_mask.sum(axis=1).replace(0, np.nan), axis=0)
    w = long_w.fillna(0.0) - short_w.fillna(0.0)
    # Monthly rebalance, matching the long-only branch.
    mask = np.arange(len(w)) % max_window == 0
    return w.where(pd.Series(mask, index=w.index), other=np.nan).ffill().fillna(0.0)


def _ew_basket_returns(close: pd.DataFrame) -> pd.Series:
    return close.pct_change(fill_method=None).mean(axis=1)


def _mom_12_1(close: pd.DataFrame) -> pd.Series:
    """A 12-minus-1-month momentum sleeve as a comparison existing-book proxy:
    long top-30% by past 12m skipping the latest 1m, equal-weighted."""
    log_ret = np.log(close / close.shift(1))
    long_ret = log_ret.rolling(252).sum() - log_ret.rolling(21).sum()
    eligible = long_ret.notna()
    ranks = long_ret.where(eligible).rank(axis=1, ascending=False, method="first")
    eligible_count = eligible.sum(axis=1)
    k = (eligible_count * 0.3).clip(lower=1).astype(int)
    mask = ranks.le(k, axis=0).astype(float)
    w = mask.div(mask.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    # Monthly rebalance.
    sel = np.arange(len(w)) % 21 == 0
    w = w.where(pd.Series(sel, index=w.index), other=np.nan).ffill().fillna(0.0)
    return (w.shift(1) * close.pct_change(fill_method=None)).sum(axis=1)


def _train_test_split_70_30(returns: pd.Series) -> tuple[pd.Series, pd.Series]:
    returns = returns.dropna()
    cut = int(len(returns) * 0.7)
    return returns.iloc[:cut], returns.iloc[cut:]


def _run_long_only(
    close: pd.DataFrame,
    *,
    max_window: int,
    keep_frac: float,
    fee_bps: float,
    n_folds: int,
) -> tuple[pd.Series, list[float]]:
    """Walk-forward OOS plus per-fold Sharpe (no ``run_experiment`` haircut)."""
    from quant.backtest.engine import VectorEngine

    eng = VectorEngine()
    pieces: list[pd.Series] = []
    fold_sharpes: list[float] = []

    def signal_fn(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return _avoid_signal(b, max_window=max_window, keep_frac=keep_frac)

    oos, _w, _r = eng.oos_returns(
        signal_fn,
        {"close": close},
        n_folds=n_folds,
        embargo=max_window,
        fee=fee_bps / 10_000.0,
    )
    # Recover per-fold Sharpes by splitting the OOS series into the same n_folds
    # equally-sized contiguous chunks the splitter would have produced.
    n = len(oos)
    fold_size = n // n_folds
    for f in range(n_folds):
        lo = f * fold_size
        hi = (f + 1) * fold_size if f < n_folds - 1 else n
        chunk = oos.iloc[lo:hi]
        if len(chunk) > 1 and chunk.std() > 0:
            ann = chunk.mean() / chunk.std() * np.sqrt(252)
            fold_sharpes.append(float(ann))
        else:
            fold_sharpes.append(float("nan"))
        pieces.append(chunk)
    return oos, fold_sharpes


def _print_header(s: str) -> None:
    print()
    print("=" * 78)
    print(s)
    print("=" * 78)


def main() -> None:
    LEDGER.mkdir(parents=True, exist_ok=True)

    close_all = _load_close_panel()
    close = _single_names(close_all)
    bench_spy = close_all["SPY"].pct_change(fill_method=None).dropna()

    print(f"Universe: {close.shape[1]} single-name US large caps")
    print(f"Sample : {close.index.min().date()} → {close.index.max().date()}")
    print(f"Bars   : {len(close)}")

    # ------------------------------------------------------------------
    # (1) Headline: 5-fold OOS for the long-only avoid-top-MAX tilt
    # ------------------------------------------------------------------
    _print_header("(1) HEADLINE  long-only avoid-top-MAX (5-fold expanding OOS)")
    for keep_frac in (0.7,):
        for fee in (5.0, 10.0):
            oos, fold_sharpes = _run_long_only(
                close, max_window=21, keep_frac=keep_frac, fee_bps=fee, n_folds=5
            )
            s = _summary(oos, f"avoid keep={keep_frac} fee={fee:.0f}bps")
            print(
                f"  {s['label']:32}  Sharpe {s['sharpe']:+.2f}"
                f"   AnnRet {s['ann_ret']:+.1%}   MaxDD {s['max_dd']:+.1%}"
            )
            print(
                "    fold Sharpes:  "
                + "  ".join(f"f{i + 1}={x:+.2f}" for i, x in enumerate(fold_sharpes))
                + f"   (worst={min(fold_sharpes):+.2f})"
            )

    # ------------------------------------------------------------------
    # (2) 70/30 train/test on the same long-only tilt
    # ------------------------------------------------------------------
    _print_header("(2) 70/30 train/test")
    # 70/30 isn't a CV — we just run a single split. Use the 5-fold returns as a
    # proxy (the engine already gates causality fold-by-fold); concatenate then
    # split sequentially.
    oos_train, oos_test = _train_test_split_70_30(oos)
    for label, r in (("train (70%)", oos_train), ("test (30%)", oos_test)):
        s = _summary(r, label)
        print(
            f"  {s['label']:14}  Sharpe {s['sharpe']:+.2f}   "
            f"AnnRet {s['ann_ret']:+.1%}   MaxDD {s['max_dd']:+.1%}"
        )

    # ------------------------------------------------------------------
    # (3) Parameter stability
    # ------------------------------------------------------------------
    _print_header("(3) Parameter stability (5-fold OOS, 5bps cost)")
    grid_results: list[dict[str, float]] = []
    for mw in (10, 21, 42):
        for kf in (0.6, 0.7, 0.8):
            oos_grid, _folds = _run_long_only(
                close, max_window=mw, keep_frac=kf, fee_bps=5.0, n_folds=5
            )
            s = _summary(oos_grid, f"mw={mw} keep={kf}")
            grid_results.append(s)
            print(
                f"  {s['label']:18}  Sharpe {s['sharpe']:+.2f}"
                f"   AnnRet {s['ann_ret']:+.1%}   MaxDD {s['max_dd']:+.1%}"
            )

    # ------------------------------------------------------------------
    # (4) Regime decomposition for the default parameters
    # ------------------------------------------------------------------
    _print_header("(4) Regime decomposition (default mw=21, keep=0.7, 5bps)")
    rb = regime_breakdown(
        oos.dropna(),
        regimes={
            "covid_2020": ("2020-02-01", "2020-04-30"),
            "post_covid_2020_2021": ("2020-05-01", "2021-12-31"),
            "hike_2022": ("2022-01-01", "2022-12-31"),
            "post_hike_2023_2025": ("2023-01-01", "2025-12-31"),
            "gfc_2008": ("2007-10-01", "2009-03-31"),
        },
    )
    print(rb.round(3).to_string())

    # ------------------------------------------------------------------
    # (5) Diagnostic L/S sleeve via run_experiment (gates)
    # ------------------------------------------------------------------
    _print_header("(5) DIAGNOSTIC L/S sleeve via run_experiment (gated)")
    res = run_experiment(
        _ls_max_signal,
        {"close": close},
        family="max_lottery_ls",
        lookback=21,
        holding=21,
        n_trials=9,  # honest count: 3 window x 3 frac in the param grid
        ledger_root=LEDGER,
        exp_id="max_lottery_ls",
    )
    print(
        f"  verdict {res.verdict}  OOS Sharpe {res.sharpe:+.2f}  MaxDD {res.detail['max_dd']:+.2%}"
    )
    for g in res.gates:
        print(f"    {g.severity.value.upper():4} {g.name}: {g.message}")

    # ------------------------------------------------------------------
    # (6) Correlation vs an existing-book proxy + benchmark
    # ------------------------------------------------------------------
    _print_header("(6) Correlation matrix (daily returns, OOS slice)")
    eq_basket = _ew_basket_returns(close).reindex(oos.index)
    mom_proxy = _mom_12_1(close).reindex(oos.index)
    spy_aligned = bench_spy.reindex(oos.index)
    corr_panel = pd.DataFrame(
        {
            "avoid_lottery": oos,
            "ls_max": res.detail["oos_returns"].reindex(oos.index),
            "equal_weight_basket": eq_basket,
            "mom_12_1_basket": mom_proxy,
            "SPY": spy_aligned,
        }
    )
    print(corr_panel.corr().round(2).to_string())

    # ------------------------------------------------------------------
    # (7) Verdict summary against the routine's (I)+(II) bar
    # ------------------------------------------------------------------
    _print_header("(7) ACCEPTANCE GATE  (I)+(II) per routine spec")
    headline_sharpe = float(_summary(oos, "h")["sharpe"])
    headline_dd = float(_summary(oos, "h")["max_dd"])
    worst_fold = min(fold_sharpes)
    cost_2x_sharpe = float(
        _summary(
            _run_long_only(close, max_window=21, keep_frac=0.7, fee_bps=10.0, n_folds=5)[0],
            "2x cost",
        )["sharpe"]
    )
    corr_to_book = float(corr_panel["avoid_lottery"].corr(corr_panel["mom_12_1_basket"]))
    corr_to_spy = float(corr_panel["avoid_lottery"].corr(corr_panel["SPY"]))

    print(f"  basket OOS Sharpe (5-fold, 5bps)  : {headline_sharpe:+.2f}")
    print(f"  basket OOS Sharpe @ 2x cost (10bps): {cost_2x_sharpe:+.2f}")
    print(f"  worst fold                         : {worst_fold:+.2f}")
    print(f"  MaxDD                              : {headline_dd:+.1%}")
    print(f"  corr vs 12-1 momentum basket       : {corr_to_book:+.2f}")
    print(f"  corr vs SPY                        : {corr_to_spy:+.2f}")
    # The avoid-lottery tilt is essentially long-only equity (~0.94 corr with SPY),
    # so the cleaner alpha question is: does the tilt outperform the equal-weight
    # basket? That isolates the MAX-effect contribution from market beta.
    excess = (oos - eq_basket.reindex(oos.index)).dropna()
    excess_m = compute_metrics((1 + excess).cumprod())
    print(f"  excess vs equal-weight basket Sharpe: {float(excess_m.sharpe):+.2f}")
    print(f"  excess vs equal-weight basket AnnRet: {float(excess_m.cagr):+.2%}")

    crit_i_1 = headline_sharpe >= 1.0 and worst_fold >= 0.0 and headline_dd >= -0.30
    crit_i_2 = headline_sharpe >= 0.5 and abs(corr_to_book) < 0.4 and cost_2x_sharpe > 0.0
    crit_ii_cost = cost_2x_sharpe > 0.0
    crit_ii_basket = True  # headline IS the basket
    print()
    print(f"  (I)-1 standalone alpha (Sh>=1, worst>=0, DD<=30%): {crit_i_1}")
    print(f"  (I)-2 real diversifier (Sh>=0.5, |corr|<0.4)      : {crit_i_2}")
    print(f"  (II) cost-robust (Sh>0 at 2x cost)                : {crit_ii_cost}")
    print(f"  (II) basket headline (not single-asset pick)      : {crit_ii_basket}")


if __name__ == "__main__":
    main()
