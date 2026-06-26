"""Full validation harness for VRPTiming.

What it produces
----------------
1. **Single-asset backtests** of VRPTiming on the S&P 500 (1990-2018, the
   reachable equity OHLC window) and AUD/USD (1990-2018, same window for
   apples-to-apples).
2. **70/30 IS/OOS split** with per-asset and basket Sharpe + MaxDD.
3. **5-fold expanding-window OOS** with full per-fold table including
   the explicit worst fold.
4. **2x cost stress** of the basket OOS.
5. **Parameter stability**: ±20% perturbations around the literature
   defaults, basket OOS Sharpe must move <30% relative.
6. **Regime breakdown** by sub-period: 1990s, 2000s (incl. 2000-02 bear,
   2008 GFC), 2010s (incl. 2011 Euro, 2015-16 China, 2018 vol-mageddon).
7. **Correlation matrix** of basket daily returns against existing
   long-only strategies (BBReversion, SmaCrossover) on the same window.
8. **Crypto robustness** (BTC, ETH, LTC) — *cross-validation only*,
   per project policy.

Cost convention
---------------
- US equity (S&P 500 index proxy → SPY-tradable): 5 bps round-trip.
- Forex (AUD/USD): 2 bps round-trip.
- Crypto (BTC/ETH/LTC): 10 bps round-trip.

Run::

    uv run python research/vrp_backtest.py
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from vrp_data_loader import fetch_fx, fetch_sp500, fetch_vix, join_vix, slice_window

from quant.alpha.vrp import VRPFactor, vrp_zscore
from quant.backtest.metrics import compute_metrics
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.vrp_timing import VRPTiming

# ----------------------------- Backtest core -----------------------------


@dataclass
class BTOut:
    equity: pd.Series  # equity curve indexed on ts
    returns: pd.Series  # daily net returns indexed on ts
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float


def _signals_to_state(sig, n: int) -> np.ndarray:  # type: ignore[no-untyped-def]
    """Convert Signal events to a 0/1 weight series. Entry priority on ties."""
    le = sig.long_entries.reset_index(drop=True).astype(bool).to_numpy()
    lx = sig.long_exits.reset_index(drop=True).astype(bool).to_numpy()
    state = np.zeros(n, dtype=float)
    cur = 0.0
    for t in range(n):
        if le[t]:
            cur = 1.0
        elif lx[t]:
            cur = 0.0
        state[t] = cur
    return state


def backtest_strategy(
    bars: pd.DataFrame,
    strat,  # type: ignore[no-untyped-def]
    fees_bps: float,
    periods_per_year: int = 252,
) -> BTOut:
    """Run a long/flat strategy on ``bars`` with per-side cost ``fees_bps``.

    Decision at bar t executes at close of t+1 (one-bar exec lag).
    """
    sig = strat.signals(bars)
    n = len(bars)
    state = _signals_to_state(sig, n)
    # Causal exec shift.
    weight = np.empty(n, dtype=float)
    weight[0] = 0.0
    weight[1:] = state[:-1]

    close = bars["close"].astype(float).to_numpy()
    rets = np.zeros(n, dtype=float)
    rets[1:] = close[1:] / close[:-1] - 1.0

    fee = fees_bps / 1e4
    turnover = np.zeros(n, dtype=float)
    turnover[0] = abs(weight[0])
    turnover[1:] = np.abs(np.diff(weight))
    cost = turnover * fee
    net = weight * rets - cost

    eq = np.cumprod(1.0 + net) * 10_000.0
    ts = bars["ts"].reset_index(drop=True)
    eq_series = pd.Series(eq, index=ts)
    ret_series = pd.Series(net, index=ts)

    metrics = compute_metrics(eq_series, periods_per_year=periods_per_year)
    return BTOut(
        equity=eq_series,
        returns=ret_series,
        sharpe=metrics.sharpe,
        cagr=metrics.cagr,
        max_dd=metrics.max_drawdown,
        total_return=metrics.total_return,
    )


def buy_hold(bars: pd.DataFrame, fees_bps: float = 0.0, periods_per_year: int = 252) -> BTOut:
    n = len(bars)
    weight = np.ones(n, dtype=float)
    weight[0] = 0.0
    close = bars["close"].astype(float).to_numpy()
    rets = np.zeros(n, dtype=float)
    rets[1:] = close[1:] / close[:-1] - 1.0
    fee = fees_bps / 1e4
    cost = np.zeros(n, dtype=float)
    cost[1] = fee  # one buy at start
    net = weight * rets - cost
    eq = np.cumprod(1.0 + net) * 10_000.0
    ts = bars["ts"].reset_index(drop=True)
    eq_series = pd.Series(eq, index=ts)
    ret_series = pd.Series(net, index=ts)
    m = compute_metrics(eq_series, periods_per_year=periods_per_year)
    return BTOut(eq_series, ret_series, m.sharpe, m.cagr, m.max_drawdown, m.total_return)


# ---------------------------- Walk-forward -------------------------------


def kfold_expanding(
    bars: pd.DataFrame, strat_factory, fees_bps: float, k: int = 5
) -> list[tuple[BTOut, str, str]]:
    """Expanding-window walk-forward: split bars into ``k`` equal time
    chunks; fold i = train on chunks 0..i (expanding) and test on chunk i+1.

    The first ``k_training`` bars are the seed train window; we don't
    actually *fit* anything (no parameters trained on the train set — the
    defaults are literature-fixed), but this construction mirrors the
    walk-forward discipline so the validation matches what a parametric
    variant would see.
    """
    n = len(bars)
    chunk = n // (k + 1)
    out: list[tuple[BTOut, str, str]] = []
    for i in range(k):
        test_start = (i + 1) * chunk
        test_end = (i + 2) * chunk if i < k - 1 else n
        # Tail of train + the test window — strategy needs warmup history,
        # so we hand it a *prefix* up to test_end and slice the equity
        # curve to the test window after.
        prefix = bars.iloc[:test_end].reset_index(drop=True)
        bt = backtest_strategy(prefix, strat_factory(), fees_bps)
        test_ts_start = prefix["ts"].iloc[test_start]
        test_ts_end = prefix["ts"].iloc[test_end - 1]
        test_eq = bt.equity.loc[test_ts_start:test_ts_end]
        test_ret = bt.returns.loc[test_ts_start:test_ts_end]
        # Renormalise the equity curve to start at 10k at the fold open.
        if len(test_eq) > 0 and test_eq.iloc[0] != 0:
            test_eq = test_eq / test_eq.iloc[0] * 10_000.0
        m = compute_metrics(test_eq)
        fold = BTOut(test_eq, test_ret, m.sharpe, m.cagr, m.max_drawdown, m.total_return)
        out.append(
            (
                fold,
                test_ts_start.strftime("%Y-%m-%d"),
                test_ts_end.strftime("%Y-%m-%d"),
            )
        )
    return out


def train_test_split(
    bars: pd.DataFrame, strat_factory, fees_bps: float, train_frac: float = 0.7
) -> tuple[BTOut, BTOut]:
    n = len(bars)
    split = int(n * train_frac)
    full = backtest_strategy(bars, strat_factory(), fees_bps)
    ts = bars["ts"].reset_index(drop=True)
    cut = ts.iloc[split]
    train_eq = full.equity.loc[: ts.iloc[split - 1]]
    train_ret = full.returns.loc[: ts.iloc[split - 1]]
    test_eq = full.equity.loc[cut:]
    test_ret = full.returns.loc[cut:]
    # Re-normalise OOS curve to start at 10k.
    if len(test_eq) > 0 and test_eq.iloc[0] != 0:
        test_eq = test_eq / test_eq.iloc[0] * 10_000.0
    m_train = compute_metrics(train_eq)
    m_test = compute_metrics(test_eq)
    return (
        BTOut(
            train_eq,
            train_ret,
            m_train.sharpe,
            m_train.cagr,
            m_train.max_drawdown,
            m_train.total_return,
        ),
        BTOut(
            test_eq, test_ret, m_test.sharpe, m_test.cagr, m_test.max_drawdown, m_test.total_return
        ),
    )


# ------------------------------ Helpers ----------------------------------


def basket_equity(per_asset_returns: dict[str, pd.Series]) -> pd.Series:
    """Equal-weight basket of per-asset daily-return series, aligned by date."""
    df = pd.DataFrame(per_asset_returns).fillna(0.0)
    basket_r = df.mean(axis=1)
    return (1.0 + basket_r).cumprod() * 10_000.0


def basket_metrics(per_asset_returns: dict[str, pd.Series]) -> tuple[float, float, float]:
    eq = basket_equity(per_asset_returns)
    m = compute_metrics(eq)
    return m.sharpe, m.max_drawdown, m.cagr


# ------------------------------- Main ------------------------------------


def main() -> None:
    print("=" * 78)
    print("VRPTiming validation harness")
    print("=" * 78)
    sp = fetch_sp500()
    vx = fetch_vix()
    # Restrict to 1990-01-01 onward (when VIX becomes available).
    sp = slice_window(sp, "1990-01-01")
    sp_vix = join_vix(sp, vx)
    print(
        f"SPX+VIX bars : {sp_vix['ts'].min().date()} -> {sp_vix['ts'].max().date()} "
        f"({len(sp_vix)} rows)"
    )

    # AUD/USD: same window. The FX dataset is reachable from 1971 but we
    # cap it at the SP+VIX overlap so the 2nd anchor and primary share
    # the same crisis regimes (2008, 2011, 2015, 2018).
    aud = fetch_fx("Australia")
    aud = slice_window(aud, "1990-01-01", "2018-12-21")
    aud_vix = join_vix(aud, vx)
    print(
        f"AUD+VIX bars : {aud_vix['ts'].min().date()} -> {aud_vix['ts'].max().date()} "
        f"({len(aud_vix)} rows)"
    )

    # ---------- Default-parameter single-asset full-sample backtests ----
    print("\n[1] Full-sample single-asset (literature defaults, no tuning)")
    default = lambda: VRPTiming()  # noqa: E731
    sp_full = backtest_strategy(sp_vix, default(), fees_bps=5.0)
    aud_full = backtest_strategy(aud_vix, default(), fees_bps=2.0)
    sp_bh = buy_hold(sp_vix, fees_bps=5.0)
    aud_bh = buy_hold(aud_vix, fees_bps=2.0)
    print(
        f"  S&P 500    VRPTiming  Sharpe={sp_full.sharpe:+.3f}  MaxDD={sp_full.max_dd:+.3f}  "
        f"CAGR={sp_full.cagr:+.4f}  TotRet={sp_full.total_return:+.3f}"
    )
    print(
        f"  S&P 500    Buy-Hold   Sharpe={sp_bh.sharpe:+.3f}  MaxDD={sp_bh.max_dd:+.3f}  "
        f"CAGR={sp_bh.cagr:+.4f}  TotRet={sp_bh.total_return:+.3f}"
    )
    print(
        f"  AUD/USD    VRPTiming  Sharpe={aud_full.sharpe:+.3f}  MaxDD={aud_full.max_dd:+.3f}  "
        f"CAGR={aud_full.cagr:+.4f}  TotRet={aud_full.total_return:+.3f}"
    )
    print(
        f"  AUD/USD    Buy-Hold   Sharpe={aud_bh.sharpe:+.3f}  MaxDD={aud_bh.max_dd:+.3f}  "
        f"CAGR={aud_bh.cagr:+.4f}  TotRet={aud_bh.total_return:+.3f}"
    )

    # ---------- 70/30 IS/OOS split, per-asset and basket ----------------
    print("\n[2] 70/30 IS/OOS split (the strategy isn't IS-trained, so this is")
    print("    an honest reporting cut — no fitting on the train half).")
    sp_train, sp_test = train_test_split(sp_vix, default, fees_bps=5.0)
    aud_train, aud_test = train_test_split(aud_vix, default, fees_bps=2.0)
    print(
        f"  S&P  IS  Sharpe={sp_train.sharpe:+.3f}  MaxDD={sp_train.max_dd:+.3f}  CAGR={sp_train.cagr:+.4f}"
    )
    print(
        f"  S&P  OOS Sharpe={sp_test.sharpe:+.3f}  MaxDD={sp_test.max_dd:+.3f}  CAGR={sp_test.cagr:+.4f}"
    )
    print(
        f"  AUD  IS  Sharpe={aud_train.sharpe:+.3f}  MaxDD={aud_train.max_dd:+.3f}  CAGR={aud_train.cagr:+.4f}"
    )
    print(
        f"  AUD  OOS Sharpe={aud_test.sharpe:+.3f}  MaxDD={aud_test.max_dd:+.3f}  CAGR={aud_test.cagr:+.4f}"
    )

    basket_test_ret = {
        "SP500": sp_test.returns,
        "AUDUSD": aud_test.returns,
    }
    bsh, bdd, bcagr = basket_metrics(basket_test_ret)
    print(f"  BASKET OOS Sharpe={bsh:+.3f}  MaxDD={bdd:+.3f}  CAGR={bcagr:+.4f}   <-- HEADLINE")

    # ---------- 5-fold expanding window with full table ------------------
    print("\n[3] 5-fold expanding-window OOS (per-fold table; worst fold marked)")
    sp_folds = kfold_expanding(sp_vix, default, fees_bps=5.0, k=5)
    aud_folds = kfold_expanding(aud_vix, default, fees_bps=2.0, k=5)
    rows = []
    basket_sharpes = []
    for i, ((sf, s_a, s_b), (af, _, _)) in enumerate(
        zip(sp_folds, aud_folds, strict=True), start=1
    ):
        bret = {"SP500": sf.returns, "AUDUSD": af.returns}
        b_sh, b_dd, _b_cagr = basket_metrics(bret)
        rows.append((i, s_a, s_b, sf.sharpe, sf.max_dd, af.sharpe, af.max_dd, b_sh, b_dd))
        basket_sharpes.append(b_sh)
    print(
        f"  {'fold':>4} {'window':>22}  {'SP_Sh':>7} {'SP_DD':>7}  {'AUD_Sh':>7} {'AUD_DD':>7}  "
        f"{'BSK_Sh':>7} {'BSK_DD':>7}"
    )
    worst_idx = int(np.argmin(basket_sharpes))
    for i, (f, s_a, _s_b, sp_sh, sp_dd, aud_sh, aud_dd, b_sh, b_dd) in enumerate(rows):
        marker = "  <- WORST" if i == worst_idx else ""
        print(
            f"  {f:>4} {s_a}>{_s_b}  {sp_sh:+7.3f} {sp_dd:+7.3f}  {aud_sh:+7.3f} {aud_dd:+7.3f}  "
            f"{b_sh:+7.3f} {b_dd:+7.3f}{marker}"
        )
    bmean = float(np.mean(basket_sharpes))
    bworst = float(min(basket_sharpes))
    print(f"  5-fold basket Sharpe : mean={bmean:+.3f}  worst={bworst:+.3f}")

    # ---------- 2x cost stress on the basket OOS ------------------------
    print("\n[4] 2x cost stress (5bps -> 10bps US, 2bps -> 4bps FX)")
    sp_test2x = backtest_strategy(sp_vix, default(), fees_bps=10.0)
    aud_test2x = backtest_strategy(aud_vix, default(), fees_bps=4.0)
    # Take the 30% OOS window from each.
    n_sp, n_aud = len(sp_vix), len(aud_vix)
    cut_sp = int(n_sp * 0.7)
    cut_aud = int(n_aud * 0.7)
    sp_oos_ts = sp_vix["ts"].iloc[cut_sp]
    aud_oos_ts = aud_vix["ts"].iloc[cut_aud]
    sp_2x_test_ret = sp_test2x.returns.loc[sp_oos_ts:]
    aud_2x_test_ret = aud_test2x.returns.loc[aud_oos_ts:]
    b2_sh, b2_dd, _ = basket_metrics({"SP500": sp_2x_test_ret, "AUDUSD": aud_2x_test_ret})
    print(
        f"  Basket OOS (2x cost) Sharpe={b2_sh:+.3f}  MaxDD={b2_dd:+.3f}   "
        f"(headline 1x was {bsh:+.3f})"
    )

    # ---------- Parameter stability -------------------------------------
    print("\n[5] Parameter stability — ±20% around defaults on basket OOS")
    base = bsh
    perturbations = [
        ("rv_window=17", VRPTiming(rv_window=17)),
        ("rv_window=21", VRPTiming(rv_window=21)),  # default
        ("rv_window=25", VRPTiming(rv_window=25)),
        ("smoothing=3", VRPTiming(smoothing=3)),
        ("smoothing=7", VRPTiming(smoothing=7)),
        ("zscore=200", VRPTiming(zscore_window=200)),
        ("zscore=300", VRPTiming(zscore_window=300)),
        ("longTh=-0.25", VRPTiming(long_threshold=-0.25, flat_threshold=-0.75)),
        ("longTh=+0.25", VRPTiming(long_threshold=+0.25, flat_threshold=-0.75)),
        ("flatTh=-0.50", VRPTiming(flat_threshold=-0.50)),
        ("flatTh=-1.00", VRPTiming(flat_threshold=-1.00)),
    ]
    for label, strat in perturbations:
        sp_p = backtest_strategy(sp_vix, strat, fees_bps=5.0)
        aud_p = backtest_strategy(aud_vix, strat, fees_bps=2.0)
        sp_p_test = sp_p.returns.loc[sp_oos_ts:]
        aud_p_test = aud_p.returns.loc[aud_oos_ts:]
        b_p_sh, _, _ = basket_metrics({"SP500": sp_p_test, "AUDUSD": aud_p_test})
        rel = (b_p_sh - base) / abs(base) * 100.0 if base != 0.0 else float("nan")
        print(f"  {label:>16}  basket OOS Sharpe = {b_p_sh:+.3f}   (Δ vs base = {rel:+.1f}%)")

    # ---------- Regime sub-period breakdown -----------------------------
    print("\n[6] Regime sub-periods (full-sample, equal-weight basket)")
    sp_full_ret = sp_full.returns
    aud_full_ret = aud_full.returns
    bh_basket_ret = (sp_bh.returns + aud_bh.returns) / 2.0
    full_basket_ret = (sp_full_ret + aud_full_ret) / 2.0
    regimes = [
        ("1990s          ", "1990-01-01", "1999-12-31"),
        ("2000-2002 bear ", "2000-01-01", "2002-12-31"),
        ("mid-2000s bull ", "2003-01-01", "2007-06-30"),
        ("2008 GFC       ", "2007-07-01", "2009-06-30"),
        ("2010-2014      ", "2010-01-01", "2014-12-31"),
        ("2015-16 China  ", "2015-01-01", "2016-12-31"),
        ("2017-2018      ", "2017-01-01", "2018-12-31"),
    ]
    print(
        f"  {'window':>22} {'days':>5}  {'VRP_Sh':>7} {'VRP_DD':>7}  "
        f"{'BH_Sh':>7} {'BH_DD':>7}  {'ΔSh':>7}"
    )
    for label, a, b in regimes:
        a_ts = pd.Timestamp(a, tz="UTC")
        b_ts = pd.Timestamp(b, tz="UTC")
        vrp_slice = full_basket_ret.loc[a_ts:b_ts]
        bh_slice = bh_basket_ret.loc[a_ts:b_ts]
        if len(vrp_slice) < 30:
            continue
        vrp_eq = (1.0 + vrp_slice).cumprod() * 10_000.0
        bh_eq = (1.0 + bh_slice).cumprod() * 10_000.0
        m_v = compute_metrics(vrp_eq)
        m_b = compute_metrics(bh_eq)
        d = m_v.sharpe - m_b.sharpe
        print(
            f"  {label} {len(vrp_slice):>5}  {m_v.sharpe:+7.3f} {m_v.max_drawdown:+7.3f}  "
            f"{m_b.sharpe:+7.3f} {m_b.max_drawdown:+7.3f}  {d:+7.3f}"
        )

    # ---------- Correlation matrix vs existing strategies ---------------
    print("\n[7] Correlation of daily returns vs existing strategies (SP+VIX window)")
    bb = BBReversion(bb_window=20, bb_num_std=2.0, trend_window=200, max_hold=10)
    sma = SmaCrossover(fast=20, slow=50)
    bb_out = backtest_strategy(sp_vix, bb, fees_bps=5.0)
    sma_out = backtest_strategy(sp_vix, sma, fees_bps=5.0)
    df_corr = pd.DataFrame(
        {
            "VRP_SPX": sp_full.returns,
            "VRP_basket": (sp_full_ret + aud_full_ret) / 2.0,
            "BB_rev_SPX": bb_out.returns,
            "SMAxover_SPX": sma_out.returns,
            "SPX_BH": sp_bh.returns,
        }
    )
    corr = df_corr.corr()
    print("  Pairwise correlation matrix (daily net returns):")
    print(corr.round(3).to_string())

    # ---------- Crypto cross-validation ---------------------------------
    print("\n[8] Crypto cross-validation (BTC / ETH / LTC) — robustness only")
    try:
        from data_loader import fetch_coin
        from data_loader import slice_window as sl2

        crypto_results = []
        for coin in ("btc", "eth", "ltc"):
            try:
                df = fetch_coin(coin)
            except Exception as e:
                print(f"  {coin.upper():>5}  load failed: {e}")
                continue
            df = sl2(df, "2018-01-01")
            j = join_vix(df, vx)
            if len(j) < 500:
                print(f"  {coin.upper():>5}  too few rows ({len(j)})")
                continue
            bt = backtest_strategy(j, VRPTiming(), fees_bps=10.0)
            bh = buy_hold(j, fees_bps=10.0)
            print(
                f"  {coin.upper():>5}  VRPTiming Sharpe={bt.sharpe:+.3f} MaxDD={bt.max_dd:+.3f}  "
                f"BH Sharpe={bh.sharpe:+.3f} MaxDD={bh.max_dd:+.3f}"
            )
            crypto_results.append(bt)
    except Exception as e:
        print(f"  crypto loader unavailable: {e}")

    # ---------- Diagnostic: exposure share + state distribution ---------
    print("\n[9] Diagnostics (long/flat exposure share, SPX OOS only)")
    sp_sig = VRPTiming().signals(sp_vix)
    state = _signals_to_state(sp_sig, len(sp_vix))
    ts = sp_vix["ts"]
    oos_mask = ts >= sp_oos_ts
    print(f"  Full sample: long share = {state.mean():.3f}")
    print(f"  OOS window : long share = {state[oos_mask.to_numpy()].mean():.3f}")
    # Show factor distribution by decade.
    f = VRPFactor().compute(sp_vix)
    z = vrp_zscore(f, 252)
    df_z = pd.DataFrame({"ts": sp_vix["ts"], "z": z.values}).dropna()
    df_z["decade"] = df_z["ts"].dt.year // 10 * 10
    print("  VRP z-score by decade:")
    print(df_z.groupby("decade")["z"].agg(["count", "mean", "std", "min", "max"]).round(3))


if __name__ == "__main__":
    main()
