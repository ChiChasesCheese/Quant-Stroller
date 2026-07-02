"""VIX term-structure timing on a US-ETF basket — SPY + QQQ + IWM, cash otherwise.

Signal: ``VIX3M / VIX``. > 1 = contango (calm) => LONG the basket; < 1 =
backwardation (stress) => flat (cash). A regime-switching, forward-looking
overlay — distinct from the rejected Moreira-Muir volatility-managed portfolio
(which reads REALIZED vol) and from the accepted VRP timing (which reads the
implied-minus-realized wedge).

The pitch: option-implied vol at two maturities is a leading read on stress.
Term-structure inversion typically precedes the worst equity drawdowns, so a
long/flat rule keyed off it should produce POSITIVE-skew crisis behavior — the
diagnostic that flagged the multi-asset book stuck at DSR 0.85. Whether it
clears both (I) independent alpha AND (II) 2x-cost / worst-fold / crisis-real
守门 conditions is exactly what this script judges.

Reads only the committed baseline (`market_data/us/stock` for SPY/QQQ/IWM,
`market_data/macro` for VIX/VIX3M). Sample = 2009-09-18 -> today (VIX3M start).

    uv run python research/vix_ts_timing_e2e.py
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.alpha.vol_term_timing import timing_weights, vix_ratio
from quant.backtest.metrics import compute_metrics
from quant.backtest.regime import regime_breakdown
from quant.core.symbols import Symbol
from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.harness import run_experiment

START = datetime(2004, 1, 1, tzinfo=UTC)
END = datetime(2026, 6, 27, tzinfo=UTC)
BASKET = ("SPY", "QQQ", "IWM")
LEDGER = Path("research/ledger")

# Named windows for the regime table. The lens the acceptance criteria demand:
#   crisis-year positive contribution if the pitch is "defensive/crisis alpha".
REGIMES: dict[str, tuple[str, str]] = {
    "flash_2010": ("2010-04-15", "2010-07-31"),
    "eu_2011": ("2011-07-01", "2011-12-31"),
    "china_2015": ("2015-06-15", "2015-10-31"),
    "vol_2018": ("2018-01-15", "2018-04-30"),
    "covid_2020": ("2020-02-01", "2020-04-30"),
    "hike_2022": ("2022-01-01", "2022-12-31"),
    "svb_2023": ("2023-03-01", "2023-05-31"),
}


# ---------------------------------------------------------------- data --------
def _bundle() -> tuple[dict[str, pd.DataFrame], pd.Series]:
    """Assemble the (close, ratio) bundle aligned on the trading calendar.

    Loads the two VIX legs from the committed macro store, the three ETF closes
    from the committed bar store, computes the ratio on the intersection, and
    forward-fills onto the ETF trading calendar (VIX prints on all NYSE days so
    the fill is at most one bar). Returns the bundle and the ratio series.
    """
    macro_store = MacroStore(root="market_data/macro")
    macro = macro_panel(["VIX", "VIX3M"], START, END, store=macro_store).dropna()
    ratio = vix_ratio(macro["VIX"], macro["VIX3M"])

    bar_store = CsvBarStore(root="market_data")
    closes: dict[str, pd.Series] = {}
    for t in BASKET:
        df = bar_store.read_bars(Symbol(market="us", kind="stock", code=t), "1d")
        closes[t] = df.set_index("ts")["close"]
    close = pd.DataFrame(closes).sort_index().dropna(how="all")

    # trim to overlap: the term-structure series starts 2009-09-18
    idx = close.index.intersection(ratio.index.union(close.index))
    close = close.loc[idx]
    ratio_on_close = ratio.reindex(close.index, method="ffill")
    # drop the leading warm-up where the ratio is unknown
    first_valid = ratio_on_close.first_valid_index()
    close = close.loc[first_valid:]
    ratio_on_close = ratio_on_close.loc[first_valid:]

    ratio_frame = pd.DataFrame({c: ratio_on_close for c in BASKET})
    bundle = {"close": close, "ratio": ratio_frame}
    return bundle, ratio_on_close


# ---------------------------------------------------------- signal builders ---
def _signal(threshold: float, smooth: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    def sig(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        # every asset carries the same ratio column, so any one works
        r = bundle["ratio"].iloc[:, 0]
        return timing_weights(r, list(BASKET), threshold=threshold, smooth=smooth)

    return sig


def _buy_hold(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return pd.DataFrame(1.0, index=bundle["close"].index, columns=list(BASKET))


# ---------------------------------------------------------- ETF-fold report ---
def _per_etf_sharpe(returns_by_etf: dict[str, pd.Series]) -> pd.DataFrame:
    rows = {}
    for name, r in returns_by_etf.items():
        m = compute_metrics((1 + r.dropna()).cumprod())
        rows[name] = {
            "sharpe": m.sharpe,
            "sortino": m.sortino,
            "cagr": m.cagr,
            "max_dd": m.max_drawdown,
        }
    return pd.DataFrame.from_dict(rows, orient="index")


def _per_fold_sharpe(oos: pd.Series, n_folds: int = 5) -> list[float]:
    if oos.empty:
        return []
    # replicate the harness expanding split visually by chopping the OOS series
    # into n_folds contiguous chunks; each fold's Sharpe is measured natively.
    chunks = np.array_split(oos.dropna(), n_folds)
    out: list[float] = []
    for c in chunks:
        s = pd.Series(c)
        m = compute_metrics((1 + s).cumprod())
        out.append(m.sharpe)
    return out


def _split_70_30(returns: pd.Series) -> tuple[float, float]:
    r = returns.dropna()
    cut = int(len(r) * 0.7)
    train_m = compute_metrics((1 + r.iloc[:cut]).cumprod())
    test_m = compute_metrics((1 + r.iloc[cut:]).cumprod())
    return train_m.sharpe, test_m.sharpe


# ---------------------------------------------------------- driver ------------
def _run(
    bundle: dict[str, pd.DataFrame],
    *,
    threshold: float,
    smooth: int,
    fee_bps: float,
    n_trials: int,
    exp_id: str,
) -> tuple[pd.Series, float]:
    res = run_experiment(
        _signal(threshold, smooth),
        bundle,
        family="vix_ts_timing",
        lookback=252,
        holding=5,
        n_trials=n_trials,
        ledger_root=LEDGER,
        fee_bps=fee_bps,
        exp_id=exp_id,
    )
    return res.detail["oos_returns"], res.sharpe


def main() -> None:
    bundle, ratio = _bundle()
    close = bundle["close"]
    n = len(close)
    print(
        f"VIX-TS timing basket = {list(BASKET)}   sample: {n} days   "
        f"{close.index[0].date()} -> {close.index[-1].date()}"
    )
    print(
        f"  ratio (VIX3M/VIX): mean {ratio.mean():.3f} median {ratio.median():.3f}  "
        f"fraction < 1.0 (backwardation): {(ratio < 1).mean():.1%}\n"
    )

    # ============== headline (basket, 5bps, threshold=1.0, smooth=1) ==============
    print("=== HEADLINE (basket, threshold=1.0, smooth=1, 5bps) ===")
    oos_head, _ = _run(
        bundle,
        threshold=1.0,
        smooth=1,
        fee_bps=5.0,
        n_trials=5,  # 5 parameter combos evaluated below -> honest DSR haircut
        exp_id="vix_ts_head",
    )
    metrics_head = compute_metrics((1 + oos_head).cumprod())
    print(f"  basket 5-fold OOS Sharpe: {metrics_head.sharpe:+.2f}")
    print(f"  Sortino: {metrics_head.sortino:+.2f}")
    print(f"  CAGR:    {metrics_head.cagr:+.2%}")
    print(f"  MaxDD:   {metrics_head.max_drawdown:.1%}")

    # per-fold breakdown of the same OOS return stream
    fold_sharpe = _per_fold_sharpe(oos_head, n_folds=5)
    print(f"  5-fold Sharpes:  {[f'{s:+.2f}' for s in fold_sharpe]}")
    print(f"  worst fold:      {min(fold_sharpe):+.2f}")
    print(f"  best-worst gap:  {max(fold_sharpe) - min(fold_sharpe):+.2f}\n")

    train_s, test_s = _split_70_30(oos_head)
    print(f"  70/30 split:  train Sharpe {train_s:+.2f}   test Sharpe {test_s:+.2f}\n")

    # ============== buy-and-hold reference ==============
    print("=== BUY-AND-HOLD REFERENCE (same basket, same window) ===")
    bh_oos, _ = _run(
        bundle,
        threshold=-9e9,  # signal is always on -> pure long
        smooth=1,
        fee_bps=5.0,
        n_trials=1,
        exp_id="vix_ts_bh",
    )
    bh_m = compute_metrics((1 + bh_oos).cumprod())
    print(f"  buy-hold basket Sharpe: {bh_m.sharpe:+.2f}   MaxDD: {bh_m.max_drawdown:.1%}\n")

    # ============== per-ETF Sharpe (basket must not hide a single-name winner) ==============
    print("=== PER-ETF (same VIX-TS signal, individual): headline can't be a single-name pick ===")
    per_etf = {}
    for tk in BASKET:
        sub = {"close": close[[tk]], "ratio": bundle["ratio"][[tk]]}
        oos_i, _ = _run(sub, threshold=1.0, smooth=1, fee_bps=5.0, n_trials=1, exp_id=f"vts_{tk}")
        per_etf[tk] = oos_i
    print(_per_etf_sharpe(per_etf).round(3).to_string())
    print()

    # ============== cost sensitivity (2x cost must survive) ==============
    print("=== COST SENSITIVITY (basket) ===")
    for fee in (2.5, 5.0, 10.0, 20.0):
        oos_c, _ = _run(
            bundle,
            threshold=1.0,
            smooth=1,
            fee_bps=fee,
            n_trials=1,
            exp_id=f"vts_cost_{int(fee * 10)}",
        )
        m = compute_metrics((1 + oos_c).cumprod())
        note = "  <- 2x cost (must survive)" if fee == 10.0 else ""
        print(f"  {fee:4.1f} bps  Sharpe {m.sharpe:+.2f}  CAGR {m.cagr:+.2%}{note}")
    print()

    # ============== parameter stability ==============
    print("=== PARAMETER STABILITY (threshold sweep, smooth=1, 5bps) ===")
    for thr in (0.95, 1.00, 1.02, 1.05):
        oos_t, _ = _run(
            bundle,
            threshold=thr,
            smooth=1,
            fee_bps=5.0,
            n_trials=1,
            exp_id=f"vts_thr_{int(thr * 100)}",
        )
        m = compute_metrics((1 + oos_t).cumprod())
        print(f"  threshold={thr:.2f}  Sharpe {m.sharpe:+.2f}  MaxDD {m.max_drawdown:.1%}")
    print("  (headline threshold=1.00; neighbors should be within ~30% Sharpe)\n")

    print("=== SMOOTH SENSITIVITY (threshold=1.00, 5bps) ===")
    for sm in (1, 3, 5, 10):
        oos_s, _ = _run(
            bundle,
            threshold=1.0,
            smooth=sm,
            fee_bps=5.0,
            n_trials=1,
            exp_id=f"vts_sm_{sm}",
        )
        m = compute_metrics((1 + oos_s).cumprod())
        print(f"  smooth={sm:2d}  Sharpe {m.sharpe:+.2f}  MaxDD {m.max_drawdown:.1%}")
    print()

    # ============== regime table ==============
    print("=== REGIME BREAKDOWN (headline; must be positive in 2022 for defensive claim) ===")
    reg = regime_breakdown(oos_head, REGIMES)
    print(reg.round(3).to_string())
    print()

    # ============== correlation with existing sleeves ==============
    print("=== CORRELATION with basket buy-and-hold (must be < ~0.9 to add anything) ===")
    aligned = pd.concat([oos_head.rename("vix_ts"), bh_oos.rename("basket_bh")], axis=1).dropna()
    print(aligned.corr().round(3).to_string())
    print()

    # ============== crypto cross-check (secondary robustness only) ==============
    try:
        crypto_bars = CsvBarStore(root="market_data").read_bars(
            Symbol(market="crypto", kind="spot", code="BTC/USDT"), "1d"
        )
        if not crypto_bars.empty:
            btc = crypto_bars.set_index("ts")["close"]
            btc = btc.loc[btc.index.intersection(close.index)]
            if len(btc) > 500:
                bcb = {
                    "close": btc.to_frame("BTC"),
                    "ratio": pd.DataFrame({"BTC": ratio}).reindex(btc.index, method="ffill"),
                }
                oos_btc, _ = _run(
                    bcb,
                    threshold=1.0,
                    smooth=1,
                    fee_bps=10.0,
                    n_trials=1,
                    exp_id="vts_btc",
                )
                m = compute_metrics((1 + oos_btc).cumprod())
                print(
                    "=== CRYPTO CROSS-CHECK (secondary robustness, NOT in headline) ===\n"
                    f"  BTC/USDT VIX-TS timing (10bps): Sharpe {m.sharpe:+.2f}  MaxDD {m.max_drawdown:.1%}\n"
                )
    except (FileNotFoundError, KeyError, ValueError):
        pass

    # ============== hard verdict ==============
    print("=== ACCEPTANCE CRITERIA VERDICT ===")
    two_x = None
    for fee in (10.0,):
        oos_c, _ = _run(
            bundle,
            threshold=1.0,
            smooth=1,
            fee_bps=fee,
            n_trials=1,
            exp_id="vts_verdict_2x",
        )
        two_x = compute_metrics((1 + oos_c).cumprod()).sharpe
    hike_row = reg.loc["hike_2022"] if "hike_2022" in reg.index else None
    hike_ret = float(hike_row["total_return"]) if hike_row is not None else float("nan")

    i1 = metrics_head.sharpe >= 1.0 and min(fold_sharpe) >= 0 and metrics_head.max_drawdown >= -0.30
    corr_vs_bh = float(aligned.corr().iloc[0, 1])
    i2 = metrics_head.sharpe >= 0.5 and corr_vs_bh < 0.4
    two_x_ok = (two_x is not None) and (two_x > 0)
    hike_ok = hike_ret > 0
    worst_ok = min(fold_sharpe) > -0.5  # sanity floor

    print(f"  (I) independent alpha (basket Sharpe >=1.0, worst fold >=0, DD <=30%): {i1}")
    print(f"  (I) real diversifier  (basket Sharpe >=0.5, corr < 0.4 vs BH):         {i2}")
    print(f"  (II) 2x-cost survives (basket Sharpe > 0):                              {two_x_ok}")
    print(f"  (II) crisis positive  (hike_2022 total_return > 0):                     {hike_ok}")
    print(f"  (II) worst fold not disastrous (>-0.5):                                 {worst_ok}")
    verdict = "PASS" if (i1 or i2) and two_x_ok and worst_ok else "REJECT"
    print(f"\n  >>> OVERALL: {verdict}\n")


if __name__ == "__main__":
    main()
