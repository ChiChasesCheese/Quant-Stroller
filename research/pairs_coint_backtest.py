"""Validation harness for ``PairsCointegration`` (Engle-Granger pairs trading).

What this script does — and why each piece is here
---------------------------------------------------
1. **Loads** four candidate pairs from the sandbox-friendly data sources:
     - Traditional (anchor):  AUD/USD vs CAD/USD, EUR/USD vs CHF/USD.
     - Crypto (robustness):   BTC vs ETH, LTC vs BTC.

2. **Screens** each pair for cointegration with an in-script
   Engle-Granger ADF test on the regression residuals (no statsmodels in
   the sandbox; we implement the ADF t-stat against the McKinnon 1996
   critical values). A pair is reported as "cointegrated" if the residual
   ADF stat is more negative than the 5 % critical value.

3. **Backtests** the strategy on each pair using a custom close-to-close
   harness that books spread-side PnL with dollar-neutral leg sizing
   (leg-A weight ``+1``, leg-B weight ``-beta``). Costs are applied per
   leg per trade.

4. **Walk-forward OOS**: 70/30 train/test split AND a 5-fold expanding
   walk-forward. We do NOT tune any parameters in the train half — the
   strategy uses the literature defaults (``2.0`` entry, ``0.5`` exit,
   ``4.0`` stop, ``z_window = 30``, ``beta_window = 60``, ``max_hold = 30``).
   The "train" half exists purely so the OOS numbers cannot be accused
   of using the full-sample variance to set z-thresholds.

5. **Parameter grid**: sweeps ``entry_z`` and ``z_window`` over 3x3 = 9
   combinations and reports the spread to demonstrate stability.

6. **Regime breakdown**: splits results into 2020 COVID, 2021 bull,
   2022 bear, 2023-25 recovery and reports per-regime Sharpe.

7. **Correlation matrix**: compares the daily returns of this strategy
   against the existing-strategy reference set built by the BBReversion
   harness (Buy & Hold, SMA crossover, Donchian), so we can score the
   diversification criterion (corr < 0.4).

Run it with: ``uv run python research/pairs_coint_backtest.py``
"""

from __future__ import annotations

import sys
import warnings
from dataclasses import dataclass
from pathlib import Path

warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings("ignore", category=RuntimeWarning)

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from research.data_loader import fetch_coin, fx_pair_panel, slice_window  # noqa: E402

from quant.backtest.metrics import compute_metrics  # noqa: E402
from quant.strategy.pairs_coint import (  # noqa: E402
    PairsCointegration,
    _rolling_hedge_ratio,
)

# ----------------------------- ADF (Engle-Granger) -----------------------------

# McKinnon (1996) finite-sample critical values for the residual ADF test
# in the Engle-Granger two-step procedure (constant-only regression of
# resid_t on lagged resid). These are the canonical values quoted in
# Hamilton "Time Series Analysis" Table B.9.
ADF_EG_CRIT = {0.01: -3.90, 0.05: -3.34, 0.10: -3.04}


def engle_granger_adf(a: pd.Series, b: pd.Series, lags: int = 1) -> tuple[float, float]:
    """Engle-Granger residual ADF test on the regression a = beta*b + epsilon.

    Two-step procedure:
        1. OLS regress a on b (with intercept) to get residuals e_t.
        2. Run an ADF regression on the residuals:
                delta e_t = rho * e_{t-1} + sum(phi_k * delta e_{t-k}) + u_t
           Report t-stat on rho (the unit-root null is rho = 0).

    Returns:
        (adf_stat, beta_hat). Reject cointegration null if adf_stat
        is more negative than the 5 % McKinnon critical value (-3.34).
    """
    df = pd.concat([a.rename("a"), b.rename("b")], axis=1).dropna()
    if len(df) < 30:
        return float("nan"), float("nan")
    x = df["b"].to_numpy()
    y = df["a"].to_numpy()
    X = np.column_stack([np.ones_like(x), x])
    beta_hat, _, _, _ = np.linalg.lstsq(X, y, rcond=None)
    e = y - X @ beta_hat
    de = np.diff(e)
    e_lag = e[:-1]
    # Construct ADF regression matrix.
    rows = len(de) - lags
    if rows <= 5:
        return float("nan"), float(beta_hat[1])
    cols = [e_lag[lags:]]
    for k in range(1, lags + 1):
        cols.append(de[lags - k : -k] if k > 0 else de[lags:])
    Z = np.column_stack(cols)
    yz = de[lags:]
    coef, _, _, _ = np.linalg.lstsq(Z, yz, rcond=None)
    resid = yz - Z @ coef
    rss = float((resid**2).sum())
    sigma2 = rss / max(rows - Z.shape[1], 1)
    try:
        cov = sigma2 * np.linalg.inv(Z.T @ Z)
        se_rho = float(np.sqrt(cov[0, 0]))
    except np.linalg.LinAlgError:
        return float("nan"), float(beta_hat[1])
    adf_stat = float(coef[0] / se_rho) if se_rho > 0 else float("nan")
    return adf_stat, float(beta_hat[1])


# --------------------------- spread-side backtest -----------------------------


@dataclass
class PairBacktestResult:
    pair_name: str
    n_bars: int
    equity: pd.Series
    returns: pd.Series
    sharpe: float
    sortino: float
    max_drawdown: float
    cagr: float
    total_return: float
    n_trades: int
    avg_hold_bars: float


def _signed_positions(
    sig_long_e: pd.Series, sig_long_x: pd.Series, sig_short_e: pd.Series, sig_short_x: pd.Series
) -> np.ndarray:
    """Walk forward through entries/exits and emit the signed position series.

    Position is +1 between long_entry and the next long_exit; -1 between
    short_entry and the next short_exit; 0 elsewhere.
    """
    n = len(sig_long_e)
    pos = np.zeros(n, dtype=np.int8)
    state = 0
    le = sig_long_e.to_numpy()
    lx = sig_long_x.to_numpy()
    se = sig_short_e.to_numpy()
    sx = sig_short_x.to_numpy()
    for t in range(n):
        if state == 0:
            if le[t]:
                state = 1
            elif se[t]:
                state = -1
        elif state == 1:
            if lx[t]:
                state = 0
        elif state == -1:
            if sx[t]:
                state = 0
        pos[t] = state
    return pos


def _spread_pnl(
    a: pd.Series,
    b: pd.Series,
    beta_used: pd.Series,
    position: np.ndarray,
    fee_bps: float = 5.0,
) -> tuple[pd.Series, dict[str, float]]:
    """Book bar-by-bar PnL of a dollar-neutral pair trade.

    Sizing convention — return on gross exposure
    --------------------------------------------
    At each bar, the pair position notionals are normalized so the
    gross book size is ``1``. Concretely:

        w_a =  position * a_{t-1} / (a_{t-1} + |beta| * b_{t-1})
        w_b = -position * beta * b_{t-1} / (a_{t-1} + |beta| * b_{t-1})

    so ``|w_a| + |w_b| = 1`` whenever ``position != 0``. The spread return
    is then ``w_a * ra_t + w_b * rb_t`` — a well-behaved fractional
    return on the gross book, never producing equity wipeout from a
    single ETH move when ``beta = 20``. This is the same convention
    used in Gatev-Goetzmann-Rouwenhorst and in practitioner pairs systems.

    Transaction costs are charged on the gross notional traded per leg
    each time the position flips (open or close).
    """
    ra = a.pct_change().fillna(0.0).to_numpy()
    rb = b.pct_change().fillna(0.0).to_numpy()
    beta_arr = beta_used.fillna(0.0).to_numpy()
    # Use t-1 prices for the leg-weight calculation (causally-anchored
    # notional split; rebalances bar-by-bar as prices move).
    a_lag = a.shift(1).bfill().to_numpy()
    b_lag = b.shift(1).bfill().to_numpy()
    gross_lag = a_lag + np.abs(beta_arr) * b_lag
    gross_lag = np.where(gross_lag > 0, gross_lag, 1.0)  # guard div0 at the head
    w_a_unit = a_lag / gross_lag
    w_b_unit = np.abs(beta_arr) * b_lag / gross_lag

    pos = np.array(position, dtype=float)
    pos_held = np.roll(pos, 1)
    pos_held[0] = 0.0
    spread_ret = pos_held * (w_a_unit * ra - w_b_unit * rb)

    # Costs — fee on each leg whenever the position changes (open / close).
    # Both legs' notionals already sum to gross 1, so per-flip cost is just
    # 2 * fee (one for each leg). Multiplied by |delta_pos| because a
    # double-flip (long -> 0 -> short within one bar is impossible in this
    # state machine, but the formula handles it correctly).
    pos_change = np.abs(np.diff(np.concatenate(([0.0], pos))))
    leg_cost = pos_change * 2.0 * (fee_bps / 1e4)
    spread_ret = spread_ret - leg_cost

    equity = (1.0 + pd.Series(spread_ret, index=a.index)).cumprod()
    n_round_trips = int(np.sum(pos_change > 0)) // 2
    trade_holds = []
    cur = 0
    held = 0
    for p in position:
        if cur == 0 and p != 0:
            cur = p
            held = 1
        elif cur != 0 and p == cur:
            held += 1
        elif cur != 0 and p != cur:
            trade_holds.append(held)
            cur = p
            held = 1 if p != 0 else 0
    avg_hold = float(np.mean(trade_holds)) if trade_holds else 0.0
    return equity, {"n_trades": float(n_round_trips), "avg_hold_bars": avg_hold}


def run_pair_backtest(
    pair_name: str,
    a: pd.Series,
    b: pd.Series,
    strat: PairsCointegration,
    fee_bps: float = 5.0,
) -> PairBacktestResult:
    bars = pd.DataFrame({"ts": a.index, "a": a.values, "b": b.values}).reset_index(drop=True)
    sig = strat.signals(bars)
    diag = strat.compute_spread(bars)
    pos = _signed_positions(
        sig.long_entries,
        sig.long_exits,
        sig.short_entries if sig.short_entries is not None else pd.Series([False] * len(bars)),
        sig.short_exits if sig.short_exits is not None else pd.Series([False] * len(bars)),
    )
    a_idx = a.reset_index(drop=True)
    b_idx = b.reset_index(drop=True)
    a_idx.index = a.index
    b_idx.index = a.index
    beta_aligned = pd.Series(diag["beta"].to_numpy(), index=a.index)
    equity, trade_stats = _spread_pnl(a_idx, b_idx, beta_aligned, pos, fee_bps=fee_bps)
    metrics = compute_metrics(equity, periods_per_year=252)
    return PairBacktestResult(
        pair_name=pair_name,
        n_bars=len(equity),
        equity=equity,
        returns=metrics.returns,
        sharpe=metrics.sharpe,
        sortino=metrics.sortino,
        max_drawdown=metrics.max_drawdown,
        cagr=metrics.cagr,
        total_return=metrics.total_return,
        n_trades=int(trade_stats["n_trades"]),
        avg_hold_bars=trade_stats["avg_hold_bars"],
    )


# ------------------------- walk-forward OOS evaluation ------------------------


def split_70_30(idx: pd.DatetimeIndex) -> tuple[pd.DatetimeIndex, pd.DatetimeIndex]:
    cut = int(0.7 * len(idx))
    return idx[:cut], idx[cut:]


def expanding_walk_forward(
    idx: pd.DatetimeIndex, n_folds: int = 5, min_train_frac: float = 0.4
) -> list[tuple[pd.DatetimeIndex, pd.DatetimeIndex]]:
    """Yield contiguous OOS folds with an expanding train window.

    Fold k uses ``[0 : min_train + k * step]`` as train and
    ``[end_train : end_train + step]`` as test, for k = 0..n_folds-1.
    Each test window is roughly disjoint from the others.
    """
    n = len(idx)
    min_train = int(min_train_frac * n)
    remaining = n - min_train
    step = remaining // n_folds
    folds = []
    for k in range(n_folds):
        end_train = min_train + k * step
        end_test = min(end_train + step, n)
        folds.append((idx[:end_train], idx[end_train:end_test]))
    return folds


# ------------------------- existing-strategy references -----------------------
# These are the same simple references used in BBReversion's harness so the
# correlation matrix is comparable across research notes.


def equity_buy_hold(close: pd.Series) -> pd.Series:
    return close / close.iloc[0]


def equity_sma_cross(
    close: pd.Series, fast: int = 20, slow: int = 50, fee_bps: float = 5.0
) -> pd.Series:
    f = close.rolling(fast).mean()
    s = close.rolling(slow).mean()
    above = (f > s).shift(1)
    pos = above.where(~above.isna(), False).astype(float).to_numpy()
    rets = close.pct_change().fillna(0.0).to_numpy() * pos
    changes = np.abs(np.diff(np.concatenate(([0.0], pos))))
    costs = changes * (fee_bps / 1e4)
    rets = rets - costs
    return (1.0 + pd.Series(rets, index=close.index)).cumprod()


def equity_bb_reversion(
    close: pd.Series,
    window: int = 20,
    num_std: float = 2.0,
    trend_w: int = 200,
    fee_bps: float = 5.0,
) -> pd.Series:
    """Inline mirror of the BBReversion strategy on a single close series.

    Same signal as src/quant/strategy/bb_reversion.py — kept inline so the
    correlation matrix runs against the canonical mean-reversion strategy
    already on main, without depending on bars-frame conversion plumbing.
    """
    from quant.strategy.bb_reversion import BBReversion

    bars = pd.DataFrame(
        {
            "ts": close.index,
            "open": close.values,
            "high": close.values,
            "low": close.values,
            "close": close.values,
            "volume": 0.0,
        }
    ).reset_index(drop=True)
    sig = BBReversion(
        bb_window=window, bb_num_std=num_std, trend_window=trend_w, max_hold=10
    ).signals(bars)
    state = np.zeros(len(close))
    cur = 0.0
    for t in range(len(close)):
        if sig.long_entries.iloc[t]:
            cur = 1.0
        elif sig.long_exits.iloc[t]:
            cur = 0.0
        state[t] = cur
    pos_held = np.roll(state, 1)
    pos_held[0] = 0.0
    rets = close.pct_change().fillna(0.0).to_numpy() * pos_held
    changes = np.abs(np.diff(np.concatenate(([0.0], state))))
    costs = changes * (fee_bps / 1e4)
    rets = rets - costs
    return (1.0 + pd.Series(rets, index=close.index)).cumprod()


def equity_donchian(
    close: pd.Series, lookback: int = 20, exit_lb: int = 10, fee_bps: float = 5.0
) -> pd.Series:
    hi = close.rolling(lookback).max().shift(1)
    lo = close.rolling(exit_lb).min().shift(1)
    raw = pd.Series(np.nan, index=close.index)
    raw[close > hi] = 1.0
    raw[close < lo] = 0.0
    pos = raw.ffill().fillna(0.0).to_numpy()
    rets = close.pct_change().fillna(0.0).to_numpy() * pos
    changes = np.abs(np.diff(np.concatenate(([0.0], pos))))
    costs = changes * (fee_bps / 1e4)
    rets = rets - costs
    return (1.0 + pd.Series(rets, index=close.index)).cumprod()


# ---------------------------------- regimes -----------------------------------

REGIMES = [
    ("2020 COVID/Vol", "2020-01-01", "2020-12-31"),
    ("2021 Risk-on", "2021-01-01", "2021-12-31"),
    ("2022 Bear/Hike", "2022-01-01", "2022-12-31"),
    ("2023 Recovery", "2023-01-01", "2023-12-31"),
    ("2024 Late-cycle", "2024-01-01", "2024-12-31"),
    ("2025-26 Cycle", "2025-01-01", "2026-12-31"),
]


def regime_breakdown(equity: pd.Series) -> pd.DataFrame:
    rows = []
    for name, start, end in REGIMES:
        s = pd.Timestamp(start, tz="UTC")
        e = pd.Timestamp(end, tz="UTC")
        sub = equity[(equity.index >= s) & (equity.index <= e)]
        if len(sub) < 20:
            rows.append([name, np.nan, np.nan, np.nan])
            continue
        m = compute_metrics(sub)
        rows.append([name, m.sharpe, m.total_return, m.max_drawdown])
    return pd.DataFrame(rows, columns=["regime", "sharpe", "tot_ret", "max_dd"])


# --------------------------------- main loop ----------------------------------


def main() -> int:
    # FX (traditional) — pure mean-reversion pairs with strong economic
    # cointegration stories.
    fx_panel = fx_pair_panel(
        ["AUD/USD", "CAD/USD", "EUR/USD", "CHF/USD", "GBP/USD"],
        start="2019-01-01",
        end="2026-04-30",
    )
    # Crypto (robustness only — not in the acceptance table)
    btc = fetch_coin("btc").set_index("ts")["close"]
    eth = fetch_coin("eth").set_index("ts")["close"]
    ltc = fetch_coin("ltc").set_index("ts")["close"]
    crypto = pd.concat([btc.rename("BTC"), eth.rename("ETH"), ltc.rename("LTC")], axis=1).dropna()
    crypto = slice_window(crypto.reset_index(), "2019-01-01", "2026-04-30").set_index("ts")

    fx_pairs = [
        ("AUD/USD - CAD/USD", "AUD/USD", "CAD/USD", 2.0),  # commodity dollars
        ("EUR/USD - CHF/USD", "EUR/USD", "CHF/USD", 2.0),  # european
        ("EUR/USD - GBP/USD", "EUR/USD", "GBP/USD", 2.0),  # european
    ]
    crypto_pairs = [
        ("BTC - ETH", "BTC", "ETH", 10.0),
        ("LTC - BTC", "LTC", "BTC", 10.0),
    ]

    print("=" * 78)
    print(" Engle-Granger cointegration screen (residual ADF stat; reject if < -3.34)")
    print("=" * 78)
    for label, a_n, b_n, _fee in fx_pairs:
        stat, beta = engle_granger_adf(fx_panel[a_n], fx_panel[b_n])
        verdict = (
            "COINTEGRATED"
            if stat < -3.34
            else ("borderline" if stat < -3.0 else "NOT cointegrated")
        )
        print(f"  {label:30s}  ADF={stat:+.3f}  beta={beta:+.3f}  -> {verdict}")
    for label, a_n, b_n, _fee in crypto_pairs:
        stat, beta = engle_granger_adf(crypto[a_n], crypto[b_n])
        verdict = (
            "COINTEGRATED"
            if stat < -3.34
            else ("borderline" if stat < -3.0 else "NOT cointegrated")
        )
        print(f"  {label:30s}  ADF={stat:+.3f}  beta={beta:+.3f}  -> {verdict}")

    # ---------------- full-sample + 70/30 OOS ----------------
    strat_default = PairsCointegration(
        beta_window=60, z_window=30, entry_z=2.0, exit_z=0.5, stop_z=4.0, max_hold=30
    )

    print()
    print("=" * 78)
    print(" Full-sample and 70/30 OOS performance (default params, literature values)")
    print("=" * 78)
    print(
        f" {'Pair':30s} {'Mkt':>4s}  {'FullS':>6s} {'OOS_S':>6s} {'OOS_DD':>7s} {'OOS_CAGR':>9s} {'#Tr':>5s}"
    )
    print("-" * 78)

    summary_rows = []
    eq_curves: dict[str, pd.Series] = {}
    for label, a_n, b_n, fee in fx_pairs + crypto_pairs:
        is_crypto = a_n in ("BTC", "ETH", "LTC") or b_n in ("BTC", "ETH", "LTC")
        src = crypto if is_crypto else fx_panel
        a = src[a_n]
        b = src[b_n]
        full = run_pair_backtest(label, a, b, strat_default, fee_bps=fee)
        train_idx, test_idx = split_70_30(a.index)
        a_test = a.loc[test_idx]
        b_test = b.loc[test_idx]
        oos = run_pair_backtest(label, a_test, b_test, strat_default, fee_bps=fee)
        mkt = "CRY" if is_crypto else "FX"
        print(
            f" {label:30s} {mkt:>4s}  {full.sharpe:+6.2f} {oos.sharpe:+6.2f} "
            f"{oos.max_drawdown:+7.2%} {oos.cagr:+9.2%} {oos.n_trades:>5d}"
        )
        summary_rows.append(
            {
                "pair": label,
                "market": mkt,
                "full_sharpe": full.sharpe,
                "oos_sharpe": oos.sharpe,
                "oos_dd": oos.max_drawdown,
                "oos_cagr": oos.cagr,
                "n_trades": oos.n_trades,
            }
        )
        eq_curves[label] = full.equity

    summary = pd.DataFrame(summary_rows)
    fx_rows = summary[summary["market"] == "FX"]
    print()
    print("Traditional (FX) median OOS Sharpe: {:+.2f}".format(fx_rows["oos_sharpe"].median()))
    print("Traditional (FX) max  OOS Sharpe: {:+.2f}".format(fx_rows["oos_sharpe"].max()))

    # ---------------- expanding walk-forward (5 folds) ----------------
    print()
    print("=" * 78)
    print(" Expanding walk-forward (5 folds; no parameter tuning)")
    print("=" * 78)
    print(
        f" {'Pair':30s} {'Mkt':>4s}  {'F1':>5s}  {'F2':>5s}  {'F3':>5s}  {'F4':>5s}  {'F5':>5s}   {'Med':>5s}"
    )
    print("-" * 78)
    wf_records = []
    for label, a_n, b_n, fee in fx_pairs + crypto_pairs:
        is_crypto = a_n in ("BTC", "ETH", "LTC") or b_n in ("BTC", "ETH", "LTC")
        src = crypto if is_crypto else fx_panel
        a = src[a_n]
        b = src[b_n]
        folds = expanding_walk_forward(a.index, n_folds=5)
        sharpes = []
        for _train, test in folds:
            if len(test) < 30:
                sharpes.append(float("nan"))
                continue
            r = run_pair_backtest(label, a.loc[test], b.loc[test], strat_default, fee_bps=fee)
            sharpes.append(r.sharpe)
        med = float(np.nanmedian(sharpes))
        mkt = "CRY" if is_crypto else "FX"
        formatted = "  ".join(f"{s:+5.2f}" for s in sharpes)
        print(f" {label:30s} {mkt:>4s}  {formatted}   {med:+5.2f}")
        wf_records.append(
            {"pair": label, "median_oos_sharpe": med, "min": float(np.nanmin(sharpes))}
        )

    # ---------------- parameter grid ----------------
    print()
    print("=" * 78)
    print(" Parameter stability: entry_z x z_window (FX pairs only)")
    print("=" * 78)
    entries = [1.5, 2.0, 2.5]
    z_windows = [20, 30, 45]
    for label, a_n, b_n, fee in fx_pairs:
        src = fx_panel
        a = src[a_n]
        b = src[b_n]
        train_idx, test_idx = split_70_30(a.index)
        a_test = a.loc[test_idx]
        b_test = b.loc[test_idx]
        print(f" {label}  (OOS Sharpe)")
        print(f"          {'  '.join(f'z_w={w:>3d}' for w in z_windows)}")
        for ez in entries:
            row = []
            for zw in z_windows:
                s = PairsCointegration(
                    beta_window=60,
                    z_window=zw,
                    entry_z=ez,
                    exit_z=0.5,
                    stop_z=max(4.0, 2 * ez),
                    max_hold=30,
                )
                r = run_pair_backtest(label, a_test, b_test, s, fee_bps=fee)
                row.append(r.sharpe)
            print(f"  e_z={ez:.1f}  " + "  ".join(f"{v:+6.2f}" for v in row))

    # ---------------- regime breakdown ----------------
    print()
    print("=" * 78)
    print(" Regime breakdown (full-sample equity, default params, per regime)")
    print("=" * 78)
    for label in eq_curves:
        print(f" {label}")
        rb = regime_breakdown(eq_curves[label])
        for _, row in rb.iterrows():
            print(
                f"    {row['regime']:18s}  Sharpe={row['sharpe']:+5.2f}  "
                f"TotRet={row['tot_ret']:+6.2%}  MaxDD={row['max_dd']:+6.2%}"
            )

    # ---------------- correlation matrix vs reference strategies ----------------
    # Build reference equity curves on a representative anchor (we use the
    # AUD/USD price as the underlying for SMA/Donchian on the FX side, and
    # BTC for the crypto side). The point is to score how *orthogonal* the
    # pairs equity is to a long-only directional strategy on the same
    # market — that's what criterion 2 measures.
    print()
    print("=" * 78)
    print(" Daily-return correlation: PairsCoint vs reference directional strategies")
    print("=" * 78)
    refs_fx = {
        "BuyHold(AUD)": equity_buy_hold(fx_panel["AUD/USD"]),
        "SmaCross(AUD)": equity_sma_cross(fx_panel["AUD/USD"]),
        "Donchian(AUD)": equity_donchian(fx_panel["AUD/USD"]),
        "BBReversion(AUD)": equity_bb_reversion(fx_panel["AUD/USD"]),
    }
    refs_crypto = {
        "BuyHold(BTC)": equity_buy_hold(crypto["BTC"]),
        "SmaCross(BTC)": equity_sma_cross(crypto["BTC"]),
        "Donchian(BTC)": equity_donchian(crypto["BTC"]),
        "BBReversion(BTC)": equity_bb_reversion(crypto["BTC"]),
    }
    for label in eq_curves:
        is_crypto_pair = "BTC" in label or "ETH" in label or "LTC" in label
        refs = refs_crypto if is_crypto_pair else refs_fx
        pc_ret = eq_curves[label].pct_change().dropna()
        print(f" {label}")
        for ref_name, ref_eq in refs.items():
            ref_ret = ref_eq.pct_change().dropna()
            both = pd.concat([pc_ret.rename("pc"), ref_ret.rename("ref")], axis=1).dropna()
            corr = float(both["pc"].corr(both["ref"]))
            mark = "  PASS" if abs(corr) < 0.4 else "  FAIL"
            print(f"    corr(PC, {ref_name:14s}) = {corr:+.3f} {mark}")

    # ---------------- exit code ----------------
    return 0


if __name__ == "__main__":
    sys.exit(main())
