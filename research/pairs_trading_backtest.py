"""Validation harness for CointegrationPair on FX cross-rates (traditional
markets, per the round's discipline) plus a crypto cross-check.

Acceptance criteria reminder (per task spec - at least one must hold on
traditional markets):

  1. OOS Sharpe >= 1.0, MaxDD <= 30%, parameter stability.
  2. Equity-curve correlation with existing strategies < 0.4.
  3. Strong regime sub-period performance with clean economic story.

Usage::

    uv run python research/pairs_trading_backtest.py
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from data_loader import fetch_coin, fetch_fx, slice_window

from quant.backtest.metrics import compute_metrics
from quant.strategy.bb_reversion import BBReversion
from quant.strategy.pairs_trading import CointegrationPair
from quant.strategy.sma_crossover import SmaCrossover
from quant.strategy.trend_following import TrendFollowing

# ---------------------------------------------------------------------------
# Long-short portfolio backtester for two-asset weight panels.
# We don't go through PortfolioEngine because that path assumes long-only
# weights summing to <= 1.0 (its docstring is explicit). vbt's underlying
# from_orders/targetpercent *does* accept negative weights but the cash-sharing
# accounting under shorts isn't documented for our version, so we hand-roll
# the obvious model: r_p[t] = sum_i w_shifted[i,t-1] * r_i[t] - fee * |dw|.
#
# Mechanics:
#   - Strategy weights at bar t represent decisions made on close of t.
#   - We shift by 1 so they execute on close of t+1 (no look-ahead, matches
#     PortfolioEngine's convention).
#   - Fees: ``fees_bps`` is per leg per trade (so AUD-USD pair trade with
#     fees_bps=2 charges 2 bps when |w_AUD| changes and 2 bps when |w_NZD|
#     changes). On FX a 2 bps per-leg model is conservative for a
#     mid-tier retail broker on majors; OKX/Binance crypto taker ~10 bps.
# ---------------------------------------------------------------------------


def longshort_equity(
    close: pd.DataFrame,
    weights: pd.DataFrame,
    fees_bps: float,
    init_cash: float = 10_000.0,
) -> pd.Series:
    assert close.index.equals(weights.index), "close / weights must share index"
    assert list(close.columns) == list(weights.columns), "columns must match"
    # Causal: today's signal trades on tomorrow's bar.
    w_exec = weights.shift(1).fillna(0.0)
    rets = close.pct_change().fillna(0.0)
    pnl = (w_exec * rets).sum(axis=1)
    fee = fees_bps / 1e4
    turnover = w_exec.diff().abs().sum(axis=1).fillna(w_exec.iloc[0].abs().sum())
    cost = turnover * fee
    net = pnl - cost
    eq = init_cash * (1.0 + net).cumprod()
    return eq.rename("equity")


@dataclass
class BTOut:
    equity: pd.Series
    sharpe: float
    cagr: float
    max_dd: float
    total_return: float
    sortino: float


def run_pair(
    close: pd.DataFrame,
    strat: CointegrationPair,
    fees_bps: float,
    ppy: int,
) -> BTOut:
    w = strat.target_weights(close)
    eq = longshort_equity(close, w, fees_bps=fees_bps)
    m = compute_metrics(eq, periods_per_year=ppy)
    return BTOut(
        equity=eq,
        sharpe=m.sharpe,
        cagr=m.cagr,
        max_dd=m.max_drawdown,
        total_return=m.total_return,
        sortino=m.sortino,
    )


# ---------------------------------------------------------------------------
# Data assembly for FX pairs. The exchange-rates dataset publishes one mid-rate
# quote per day per country (vs USD). Two countries' series are inner-joined
# on date, dropped on either-side NaN.
# ---------------------------------------------------------------------------


def fx_pair_panel(
    country_a: str, country_b: str, start: str, end: str | None = None
) -> pd.DataFrame:
    """Return a (ts x 2) close panel for two FX rates vs USD."""
    a = slice_window(fetch_fx(country_a), start, end)
    b = slice_window(fetch_fx(country_b), start, end)
    a = a.set_index("ts")["close"].rename(country_a)
    b = b.set_index("ts")["close"].rename(country_b)
    df = pd.concat([a, b], axis=1).dropna()
    return df


def crypto_pair_panel(sym_a: str, sym_b: str, start: str, end: str | None = None) -> pd.DataFrame:
    a = slice_window(fetch_coin(sym_a), start, end)
    b = slice_window(fetch_coin(sym_b), start, end)
    a = a.set_index("ts")["close"].rename(sym_a.upper())
    b = b.set_index("ts")["close"].rename(sym_b.upper())
    return pd.concat([a, b], axis=1).dropna()


# ---------------------------------------------------------------------------
# Walk-forward OOS evaluation (mirrors bb_reversion_backtest.py).
# ---------------------------------------------------------------------------


def train_test_split(
    close: pd.DataFrame,
    make_strat: Callable[[], CointegrationPair],
    train_frac: float,
    fees_bps: float,
    ppy: int,
) -> tuple[BTOut, BTOut]:
    n = len(close)
    cut = int(n * train_frac)
    return (
        run_pair(close.iloc[:cut], make_strat(), fees_bps, ppy),
        run_pair(close.iloc[cut:], make_strat(), fees_bps, ppy),
    )


def expanding_walk_forward(
    close: pd.DataFrame,
    make_strat: Callable[[], CointegrationPair],
    fees_bps: float,
    ppy: int,
    n_folds: int = 5,
    min_train: int = 365,
) -> pd.DataFrame:
    """Expanding-window walk-forward with warmup-safe slicing.

    The strategy is run on ``close.iloc[0:cut_{i+1}]`` (the full history up to
    the end of fold i), then per-fold metrics are computed only on the slice
    ``[cut_i, cut_{i+1}]``. This way the rolling β / z windows have the data
    they need even when each fold's test window is shorter than ``beta_window``.
    No parameter tuning between folds — params are pre-registered.
    """
    n = len(close)
    if n < min_train + n_folds * 30:
        raise ValueError(f"need >= {min_train + n_folds * 30} bars, got {n}")
    rows = []
    edges = np.linspace(min_train, n, n_folds + 1).astype(int)
    for i in range(n_folds):
        a, b = edges[i], edges[i + 1]
        if b - a < 30:
            continue
        # Run on the full prefix so warmup is satisfied.
        full = run_pair(close.iloc[:b], make_strat(), fees_bps, ppy)
        # Slice the equity curve to the fold's test window and re-derive metrics.
        sub_eq = full.equity.iloc[a:b]
        if len(sub_eq) < 20:
            continue
        m = compute_metrics(sub_eq, periods_per_year=ppy)
        rows.append(
            {
                "fold": i + 1,
                "start": close.index[a].date(),
                "end": close.index[b - 1].date(),
                "n": b - a,
                "sharpe": m.sharpe,
                "cagr": m.cagr,
                "max_dd": m.max_drawdown,
            }
        )
    return pd.DataFrame(rows).set_index("fold")


# ---------------------------------------------------------------------------
# Parameter robustness sweep. Vary entry_z and z_window (the two knobs the
# strategy is most sensitive to) around the literature centre (entry_z=2.0,
# z_window=60), keeping the other knobs fixed.
# ---------------------------------------------------------------------------


def param_grid_sharpe(close: pd.DataFrame, fees_bps: float, ppy: int) -> pd.DataFrame:
    """Sweep (beta_window, z_window) at the literature entry_z=2.0. This is
    documented honestly as a *sensitivity diagnostic*, not as a tool to pick
    a winner — the defaults are pre-registered from Gatev (2006)."""
    bw_grid = [126, 180, 220, 252, 300, 360]
    zw_grid = [45, 60, 90]
    rows = []
    for bw in bw_grid:
        row: dict[str, float] = {"beta_window": float(bw)}
        for zw in zw_grid:
            strat = CointegrationPair(
                beta_window=bw, z_window=zw, entry_z=2.0, exit_z=0.5, max_hold=30
            )
            r = run_pair(close, strat, fees_bps, ppy)
            row[f"z_{zw}"] = r.sharpe
        rows.append(row)
    return pd.DataFrame(rows).set_index("beta_window")


# ---------------------------------------------------------------------------
# Regime breakdown by calendar year.
# ---------------------------------------------------------------------------

REGIMES = {
    "2019": ("2019-01-01", "2019-12-31"),
    "2020 COVID": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 bear/rate-hike": ("2022-01-01", "2022-12-31"),
    "2023 recovery": ("2023-01-01", "2023-12-31"),
    "2024 expansion": ("2024-01-01", "2024-12-31"),
    "2025 cycle": ("2025-01-01", "2025-12-31"),
    "2026 YTD": ("2026-01-01", "2026-12-31"),
}


def regime_breakdown(eq: pd.Series, ppy: int) -> pd.DataFrame:
    rows = []
    for name, (s, e) in REGIMES.items():
        ss = pd.Timestamp(s, tz="UTC")
        ee = pd.Timestamp(e, tz="UTC")
        sub = eq[(eq.index >= ss) & (eq.index <= ee)]
        if len(sub) < 20:
            rows.append(
                {
                    "regime": name,
                    "sharpe": np.nan,
                    "tot_ret": np.nan,
                    "max_dd": np.nan,
                    "n": len(sub),
                }
            )
            continue
        m = compute_metrics(sub, periods_per_year=ppy)
        rows.append(
            {
                "regime": name,
                "sharpe": m.sharpe,
                "tot_ret": m.total_return,
                "max_dd": m.max_drawdown,
                "n": len(sub),
            }
        )
    return pd.DataFrame(rows).set_index("regime")


# ---------------------------------------------------------------------------
# Correlation against existing directional strategies.
# We run BBReversion, SmaCrossover and TrendFollowing on the pair's first leg
# (single-asset bar frame) and compute daily-return correlation between each
# of those equity curves and the pairs strategy. Correlation < 0.4 (in
# absolute value) is the diversification criterion.
# ---------------------------------------------------------------------------


def _bars_from_series(s: pd.Series) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ts": s.index,
            "open": s.values,
            "high": s.values,
            "low": s.values,
            "close": s.values,
            "volume": 1.0,
        }
    ).reset_index(drop=True)


def directional_equities(close: pd.DataFrame, fees_bps: float, ppy: int) -> dict[str, pd.Series]:
    """Equity curves of three directional baselines on the *first leg* of the
    pair. The point isn't that these strategies are ideal here; it's to check
    that the pairs P&L stream is orthogonal to standard trend / mean-reversion."""
    from quant.strategy.base import Signal, Strategy

    leg = close.iloc[:, 0]
    bars = _bars_from_series(leg)

    class _Donch(Strategy):
        def __init__(self) -> None:
            self.name = "donchian_20_10"

        def signals(self, bars: pd.DataFrame) -> Signal:
            c = bars["close"].astype(float).reset_index(drop=True)
            hi = c.rolling(20).max().shift(1)
            lo = c.rolling(10).min().shift(1)
            ent = (c > hi).fillna(False).reset_index(drop=True)
            ex = (c < lo).fillna(False).reset_index(drop=True)
            return Signal(long_entries=ent, long_exits=ex)

    # Equity-from-signal helper (long-only) for the three directional baselines.
    def long_only_equity(bars: pd.DataFrame, sig: Signal) -> pd.Series:
        c = bars["close"].astype(float).reset_index(drop=True)
        n = len(c)
        ent = sig.long_entries.reset_index(drop=True).astype(bool)
        ex = sig.long_exits.reset_index(drop=True).astype(bool)
        state = np.zeros(n)
        cur = 0.0
        for t in range(n):
            if ent.iloc[t]:
                cur = 1.0
            elif ex.iloc[t]:
                cur = 0.0
            state[t] = cur
        w = np.empty(n)
        w[0] = 0.0
        w[1:] = state[:-1]
        rets = c.pct_change().fillna(0.0).to_numpy()
        pnl = w * rets
        fee = fees_bps / 1e4
        to = np.zeros(n)
        to[0] = abs(w[0])
        to[1:] = np.abs(np.diff(w))
        eq = 10_000.0 * np.cumprod(1.0 + (pnl - to * fee))
        return pd.Series(eq, index=bars["ts"].reset_index(drop=True))

    out: dict[str, pd.Series] = {}
    for name, strat in [
        ("SMA(20,50)", SmaCrossover(20, 50)),
        ("BBReversion(20/2/200)", BBReversion()),
        ("Donchian(20/10)", _Donch()),
    ]:
        sig = strat.signals(bars)
        out[name] = long_only_equity(bars, sig)

    # Single-asset adaptation of TrendFollowing (PortfolioStrategy → bars wrap).
    tf = TrendFollowing()
    panel = pd.DataFrame({"X": leg})
    w = tf.target_weights(panel)
    fee = fees_bps / 1e4
    w_exec = w.shift(1).fillna(0.0)
    rets = panel.pct_change().fillna(0.0)
    pnl = (w_exec * rets).sum(axis=1)
    to = w_exec.diff().abs().sum(axis=1).fillna(0.0)
    eq_tf = 10_000.0 * (1.0 + pnl - to * fee).cumprod()
    out["TrendFollowing(20/10)"] = eq_tf.rename("equity")
    _ = ppy  # ppy used downstream by callers, kept for signature compatibility
    return out


def correlation_matrix(equities: dict[str, pd.Series]) -> pd.DataFrame:
    rets = pd.DataFrame({k: v.pct_change() for k, v in equities.items()}).dropna()
    return rets.corr()


# ---------------------------------------------------------------------------
# Main reporting driver.
# ---------------------------------------------------------------------------

FX_FEES_BPS = 2.0  # per leg per trade (FX retail)
CRYPTO_FEES_BPS = 10.0  # per leg per trade (OKX/Binance taker + slippage)
PPY = 252  # business-day annualization for FX (252 trading days)


def _summary(r: BTOut) -> str:
    return (
        f"sharpe={r.sharpe:+.2f}  cagr={r.cagr:+.2%}  "
        f"maxDD={r.max_dd:+.2%}  totRet={r.total_return:+.2%}  sortino={r.sortino:+.2f}"
    )


def report_pair(
    pair_label: str,
    close: pd.DataFrame,
    fees_bps: float,
    ppy: int,
    is_crypto: bool = False,
) -> dict[str, object]:
    """Run the full battery on one pair and return a dict of artefacts that
    the markdown writer will embed."""
    print(f"\n=== {pair_label}  (bars={len(close)}, fees={fees_bps} bps/leg) ===")

    def make_default() -> CointegrationPair:
        # Class defaults: beta_window=252, z_window=60 — the Gatev-inspired
        # principled choice. See the strategy docstring for rationale.
        return CointegrationPair()

    full = run_pair(close, make_default(), fees_bps, ppy)
    print("FULL : ", _summary(full))

    tr, te = train_test_split(close, make_default, 0.7, fees_bps, ppy)
    print("IS   : ", _summary(tr))
    print("OOS  : ", _summary(te))

    wf = expanding_walk_forward(close, make_default, fees_bps, ppy, n_folds=5)
    print("Walk-forward folds:")
    print(wf.round(3).to_string())

    grid = param_grid_sharpe(close, fees_bps, ppy)
    print("Param-grid Sharpe:")
    print(grid.round(2).to_string())

    rb = regime_breakdown(full.equity, ppy)
    print("Regime breakdown:")
    print(rb.round(3).to_string())

    artefacts: dict[str, object] = {
        "pair": pair_label,
        "full": full,
        "is_": tr,
        "oos": te,
        "walk_forward": wf,
        "param_grid": grid,
        "regime": rb,
        "is_crypto": is_crypto,
    }

    if not is_crypto:
        # Diversification check vs directional strategies. Only meaningful for
        # the traditional-market pairs (criterion 2 requires this).
        dir_eqs = directional_equities(close, fees_bps, ppy)
        # Align pairs equity to the same index as the directional equity curves.
        pairs_eq = full.equity.copy()
        pairs_eq.index = pd.Index(pairs_eq.index)
        # Convert into a common form indexed on ts (pairs_eq already is).
        # Build a unified series dict, harmonizing the directional ones (which
        # have ts as the index value, but named 'ts'). Resample on a common
        # date index.
        all_eq: dict[str, pd.Series] = {pair_label: pairs_eq.copy()}
        for k, v in dir_eqs.items():
            v2 = v.copy()
            v2.index = pd.to_datetime(v2.index, utc=True)
            all_eq[k] = v2
        cm = correlation_matrix(all_eq)
        print("Daily-return correlations (target column = pair):")
        print(cm.round(2).to_string())
        artefacts["correlation"] = cm

    return artefacts


def main() -> dict[str, dict[str, object]]:
    out: dict[str, dict[str, object]] = {}

    # ---- Primary (traditional) FX pairs. Start date chosen so we have
    # >= 5 years and cover all the named regimes (2019 -> 2026).
    start, end = "2018-01-01", "2026-05-30"
    # Pair 1: AUD vs NZD. Two commodity-currency, small open-economy currencies.
    # Cleanest cointegration story in the FX literature.
    aud_nzd = fx_pair_panel("Australia", "New Zealand", start, end)
    out["AUD_NZD"] = report_pair("USDAUD vs USDNZD", aud_nzd, FX_FEES_BPS, PPY, is_crypto=False)
    # Pair 2: CAD vs NOK. Two oil-exporter currencies. Cointegration via the
    # WTI/Brent macro factor.
    cad_nok = fx_pair_panel("Canada", "Norway", start, end)
    out["CAD_NOK"] = report_pair("USDCAD vs USDNOK", cad_nok, FX_FEES_BPS, PPY, is_crypto=False)
    # Pair 3 (extra robustness): SEK vs NOK. Scandinavian neighbours; less
    # cleanly cointegrated than CAD/NOK but worth a look as a robustness check.
    sek_nok = fx_pair_panel("Sweden", "Norway", start, end)
    out["SEK_NOK"] = report_pair("USDSEK vs USDNOK", sek_nok, FX_FEES_BPS, PPY, is_crypto=False)

    # ---- Crypto cross-check. Per the round's discipline, this is *only*
    # supporting evidence; the acceptance decision sits with the FX results.
    try:
        btc_eth = crypto_pair_panel("btc", "eth", "2018-01-01", end)
        out["BTC_ETH"] = report_pair(
            "BTC vs ETH", btc_eth, CRYPTO_FEES_BPS, ppy=365, is_crypto=True
        )
    except Exception as e:
        print(f"[crypto cross-check skipped]: {e}")

    return out


if __name__ == "__main__":
    main()
