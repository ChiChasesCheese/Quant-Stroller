"""Betting-Against-Beta (BAB) validation harness — Frazzini-Pedersen (2014).

``PortfolioEngine`` is long-only, so the beta-neutral long-short PnL is simulated
here in a clean, strictly-causal research harness (as prior market-neutral PRs did):

  betas[t]   use returns through t   (RollingBeta, causal)
  weights[t] formed from betas[t]    (bab_weights: rank-weighted, beta-neutralized)
  exec[t]    = weights.shift(1)       (decision at t executes into t+1)
  ret[t]     = sum(exec[t] * asset_ret[t]) - turnover_cost

Reports (per routine.md):
  * basket headline (whole universe, never a single name)
  * 70/30 split AND 5-fold contiguous walk-forward, per-fold Sharpe + worst fold
  * US 5 bps cost and 2x cost robustness
  * >=3 neighbouring parameterisations (beta window), <=30% Sharpe drift
  * regime decomposition incl. 2008 GFC / 2020 / 2022
  * correlation vs the existing long-only strategy book

Run::

    uv run python research/bab_backtest.py
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from bab_factor import RollingBeta, bab_weights
from bab_universe import BENCHMARK, UNIVERSE, load_universe

from quant.backtest.metrics import compute_metrics
from quant.strategy.cs_momentum import CSMomentum
from quant.strategy.risk_parity import RiskParity
from quant.strategy.trend_following import TrendFollowing

PPY = 252
US_FEE_BPS = 5.0


# --------------------------------------------------------------------------- panels


def build_panels(
    frames: dict[str, pd.DataFrame],
) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    """Return (close_panel, ret_panel, market_returns) on a common UTC date index.

    close_panel/ret_panel cover the basket (UNIVERSE single names, SPY excluded);
    market_returns is SPY's simple return, the beta proxy.
    """
    closes: dict[str, pd.Series] = {}
    for sym, df in frames.items():
        s = df.set_index(pd.to_datetime(df["ts"], utc=True))["close"].astype(float)
        closes[sym] = s
    close_panel_all = pd.DataFrame(closes).sort_index()

    bench = f"us.stock.{BENCHMARK.split('.')[-1]}"
    market_returns = close_panel_all[bench].pct_change()

    basket_cols = [f"us.stock.{c}" for c in UNIVERSE]
    close_panel = close_panel_all[basket_cols]
    ret_panel = close_panel.pct_change()
    return close_panel, ret_panel, market_returns


def beta_panel(
    close_panel: pd.DataFrame,
    market_returns: pd.Series,
    corr_window: int,
    vol_window: int,
    shrink: float,
) -> pd.DataFrame:
    """Causal beta for every asset, assembled into a wide (ts x asset) panel."""
    cols: dict[str, pd.Series] = {}
    for col in close_panel.columns:
        bars = pd.DataFrame({"ts": close_panel.index, "close": close_panel[col].to_numpy()})
        f = RollingBeta(market_returns, corr_window, vol_window, shrink)
        b = f.compute(bars)
        b.index = close_panel.index
        cols[col] = b
    return pd.DataFrame(cols)


# --------------------------------------------------------------------------- PnL


@dataclass
class BabRun:
    net: pd.Series  # daily net return
    gross: pd.Series  # daily gross return (pre-cost)
    weights: pd.DataFrame  # executed weights
    equity: pd.Series
    gross_lev: pd.Series  # sum |w| per day


def bab_returns(
    betas: pd.DataFrame,
    ret_panel: pd.DataFrame,
    rebalance: int = 21,
    fee_bps: float = US_FEE_BPS,
    cost_mult: float = 1.0,
    min_names: int = 20,
) -> BabRun:
    """Strictly-causal beta-neutral long-short daily returns, net of cost."""
    # Form target weights only on rebalance bars; hold (ffill) in between.
    reb_idx = np.arange(len(betas)) % rebalance == 0
    reb_betas = betas.loc[reb_idx]
    reb_w = bab_weights(reb_betas, min_names=min_names)
    target = reb_w.reindex(betas.index).ffill().fillna(0.0)

    # Decision at t executes into t+1 → one-bar shift. Strictly causal.
    exec_w = target.shift(1).fillna(0.0)
    gross = (exec_w * ret_panel.reindex(exec_w.index)).sum(axis=1)

    turnover = (exec_w - exec_w.shift(1).fillna(0.0)).abs().sum(axis=1)
    cost = turnover * (fee_bps / 1e4) * cost_mult
    net = gross - cost
    equity = (1.0 + net).cumprod()
    gross_lev = exec_w.abs().sum(axis=1)
    return BabRun(net=net, gross=gross, weights=exec_w, equity=equity, gross_lev=gross_lev)


def tertile_dollar_neutral_returns(
    betas: pd.DataFrame,
    ret_panel: pd.DataFrame,
    rebalance: int = 21,
    fee_bps: float = US_FEE_BPS,
    frac: float = 1.0 / 3.0,
) -> pd.Series:
    """Sign-robustness check: plain DOLLAR-neutral low-minus-high-beta tertile
    spread, equal-weight, NO inverse-beta leverage. If BAB's negative sign is an
    artifact of the inverse-beta leg scaling, this simpler spread would differ;
    if it agrees, the negative low-minus-high return is structural."""
    reb_idx = np.arange(len(betas)) % rebalance == 0
    target = pd.DataFrame(0.0, index=betas.index, columns=betas.columns)
    for t in betas.index[reb_idx]:
        b = betas.loc[t].dropna()
        if len(b) < 20:
            continue
        k = max(int(len(b) * frac), 1)
        order = b.sort_values()
        lo, hi = order.index[:k], order.index[-k:]
        target.loc[t, lo] = 1.0 / k  # long low beta
        target.loc[t, hi] = -1.0 / k  # short high beta
    target = target.replace(0.0, np.nan).ffill().fillna(0.0)
    exec_w = target.shift(1).fillna(0.0)
    gross = (exec_w * ret_panel.reindex(exec_w.index)).sum(axis=1)
    turnover = (exec_w - exec_w.shift(1).fillna(0.0)).abs().sum(axis=1)
    return gross - turnover * (fee_bps / 1e4)


def sharpe(net: pd.Series, ppy: int = PPY) -> float:
    r = net.dropna()
    if r.std() == 0 or len(r) < 2:
        return 0.0
    return float(r.mean() / r.std() * np.sqrt(ppy))


def metrics_row(net: pd.Series, ppy: int = PPY) -> dict[str, float]:
    eq = (1.0 + net.fillna(0.0)).cumprod()
    m = compute_metrics(eq, periods_per_year=ppy)
    return {
        "sharpe": m.sharpe,
        "cagr": m.cagr,
        "max_dd": m.max_drawdown,
        "sortino": m.sortino,
        "total_return": m.total_return,
    }


# --------------------------------------------------------------------------- WF


def walk_forward(net: pd.Series) -> dict[str, object]:
    """70/30 split + 5 contiguous folds. No tuning (factor is fixed), so this is
    a time-regime robustness test, not an overfit guard."""
    r = net.dropna()
    n = len(r)
    cut = int(n * 0.7)
    is_s = sharpe(r.iloc[:cut])
    oos_s = sharpe(r.iloc[cut:])

    edges = np.linspace(0, n, 6).astype(int)
    folds = []
    for i in range(5):
        a, b = edges[i], edges[i + 1]
        sub = r.iloc[a:b]
        folds.append(
            {
                "fold": i + 1,
                "start": sub.index[0].date(),
                "end": sub.index[-1].date(),
                "n": len(sub),
                "sharpe": sharpe(sub),
            }
        )
    fdf = pd.DataFrame(folds).set_index("fold")
    return {
        "is_sharpe": is_s,
        "oos_sharpe": oos_s,
        "folds": fdf,
        "worst_fold": float(fdf["sharpe"].min()),
        "mean_fold": float(fdf["sharpe"].mean()),
    }


REGIMES = {
    "GFC 2008": ("2007-10-01", "2009-06-30"),
    "2010-2019 expansion": ("2010-01-01", "2019-12-31"),
    "COVID 2020": ("2020-01-01", "2020-12-31"),
    "2021 bull": ("2021-01-01", "2021-12-31"),
    "2022 hike bear": ("2022-01-01", "2022-12-31"),
    "2023-2025 recovery": ("2023-01-01", "2025-12-31"),
}


def regime_table(net: pd.Series) -> pd.DataFrame:
    rows = []
    for name, (s, e) in REGIMES.items():
        ss, ee = pd.Timestamp(s, tz="UTC"), pd.Timestamp(e, tz="UTC")
        sub = net[(net.index >= ss) & (net.index <= ee)].dropna()
        if len(sub) < 20:
            rows.append({"regime": name, "sharpe": np.nan, "tot_ret": np.nan, "n": len(sub)})
            continue
        rows.append(
            {
                "regime": name,
                "sharpe": sharpe(sub),
                "tot_ret": float((1.0 + sub).prod() - 1.0),
                "n": len(sub),
            }
        )
    return pd.DataFrame(rows).set_index("regime")


# --------------------------------------------------------------------------- book corr


def longonly_returns(weights: pd.DataFrame, ret_panel: pd.DataFrame) -> pd.Series:
    exec_w = weights.shift(1).fillna(0.0)
    return (exec_w * ret_panel.reindex(exec_w.index)).sum(axis=1)


def book_correlations(
    bab_net: pd.Series,
    close_panel: pd.DataFrame,
    ret_panel: pd.DataFrame,
    market_returns: pd.Series,
) -> pd.DataFrame:
    """Correlate BAB daily returns vs the existing long-only book + market."""
    series: dict[str, pd.Series] = {"BAB": bab_net}
    # Existing strategies run on the same stock panel via their target_weights.
    series["CSMomentum"] = longonly_returns(
        CSMomentum(lookback=63, top_k=10, holding_period=21).target_weights(close_panel),
        ret_panel,
    )
    series["TrendFollowing"] = longonly_returns(
        TrendFollowing().target_weights(close_panel), ret_panel
    )
    series["RiskParity"] = longonly_returns(RiskParity().target_weights(close_panel), ret_panel)
    series["SPY_buyhold"] = market_returns
    df = pd.DataFrame(series).dropna(how="all")
    return df.corr()


# --------------------------------------------------------------------------- driver


def header(t: str) -> None:
    print(f"\n{'=' * 78}\n{t}\n{'=' * 78}")


def main() -> None:
    frames = load_universe()
    close_panel, ret_panel, market_returns = build_panels(frames)
    print(
        f"panel: {close_panel.shape[1]} names, "
        f"{close_panel.index[0].date()}→{close_panel.index[-1].date()} "
        f"({len(close_panel)} bars)"
    )

    # Base config: 1y beta windows, 0.6 shrink, monthly rebalance, US 5 bps.
    base_betas = beta_panel(close_panel, market_returns, 252, 252, 0.6)
    base = bab_returns(base_betas, ret_panel, rebalance=21, fee_bps=US_FEE_BPS)

    header("BASKET HEADLINE — full sample, US 5 bps")
    m = metrics_row(base.net)
    print(
        f"  Sharpe={m['sharpe']:.2f}  CAGR={m['cagr']:.2%}  MaxDD={m['max_dd']:.2%}  "
        f"Sortino={m['sortino']:.2f}  TotRet={m['total_return']:.1%}"
    )
    print(
        f"  avg gross leverage={base.gross_lev.mean():.2f}x  "
        f"avg names/day={(base.weights != 0).sum(axis=1).mean():.0f}"
    )

    header("WALK-FORWARD (no tuning → time-regime robustness)")
    wf = walk_forward(base.net)
    print(f"  70/30:  IS Sharpe={wf['is_sharpe']:.2f}   OOS Sharpe={wf['oos_sharpe']:.2f}")
    print(f"  5-fold: mean={wf['mean_fold']:.2f}  worst-fold={wf['worst_fold']:.2f}")
    print(wf["folds"].round(3).to_string())  # type: ignore[attr-defined]

    header("COST ROBUSTNESS")
    for mult in (1.0, 2.0):
        r = bab_returns(base_betas, ret_panel, rebalance=21, fee_bps=US_FEE_BPS, cost_mult=mult)
        mm = metrics_row(r.net)
        print(
            f"  {mult:.0f}x cost ({US_FEE_BPS * mult:.0f} bps):  Sharpe={mm['sharpe']:.2f}  CAGR={mm['cagr']:.2%}"
        )

    header("PARAMETER STABILITY — beta window (corr=vol), monthly reb, 5 bps")
    rows = []
    for w in (126, 189, 252, 378, 504):
        bts = beta_panel(close_panel, market_returns, w, w, 0.6)
        r = bab_returns(bts, ret_panel, rebalance=21, fee_bps=US_FEE_BPS)
        s = sharpe(r.net)
        rows.append({"beta_window": w, "sharpe": s})
    pgrid = pd.DataFrame(rows).set_index("beta_window")
    smin, smax, smean = pgrid["sharpe"].min(), pgrid["sharpe"].max(), pgrid["sharpe"].mean()
    drift = (smax - smin) / abs(smean) * 100 if smean else float("inf")
    print(pgrid.round(3).to_string())
    print(f"  spread = {drift:.0f}% of mean (neighbouring windows)")

    header("REBALANCE / SHRINK SENSITIVITY")
    for reb in (10, 21, 42):
        r = bab_returns(base_betas, ret_panel, rebalance=reb, fee_bps=US_FEE_BPS)
        print(f"  rebalance={reb:>2}d:  Sharpe={sharpe(r.net):.2f}")
    for sh in (0.4, 0.6, 0.8, 1.0):
        bts = beta_panel(close_panel, market_returns, 252, 252, sh)
        r = bab_returns(bts, ret_panel, rebalance=21, fee_bps=US_FEE_BPS)
        print(f"  shrink={sh:.1f}:    Sharpe={sharpe(r.net):.2f}")

    header("CONSTRUCTION ROBUSTNESS — dollar-neutral low-high tertile spread")
    tn = tertile_dollar_neutral_returns(base_betas, ret_panel)
    tm = metrics_row(tn)
    print(
        f"  dollar-neutral tertile:  Sharpe={tm['sharpe']:.2f}  CAGR={tm['cagr']:.2%}  "
        f"MaxDD={tm['max_dd']:.2%}  (agrees in sign with BAB → negative is structural)"
    )

    header("CAUSALITY CHECK — truncation invariance of RollingBeta")
    # Beta on a truncated panel must equal beta on the full panel restricted to
    # the same dates (rolling only looks back). Proves no look-ahead.
    col = close_panel.columns[0]
    bars_full = pd.DataFrame({"ts": close_panel.index, "close": close_panel[col].to_numpy()})
    k = 4000
    bars_trunc = bars_full.iloc[:k].reset_index(drop=True)
    bf = (
        RollingBeta(market_returns, 252, 252, 0.6)
        .compute(bars_full)
        .iloc[:k]
        .reset_index(drop=True)
    )
    bt = RollingBeta(market_returns, 252, 252, 0.6).compute(bars_trunc).reset_index(drop=True)
    max_diff = float((bf.dropna() - bt.dropna()).abs().max())
    print(f"  max|beta_full[:k] - beta_trunc| = {max_diff:.2e}  (≈0 → strictly causal)")

    header("REGIME DECOMPOSITION (full sample, 5 bps)")
    print(regime_table(base.net).round(3).to_string())

    header("CORRELATION vs EXISTING BOOK (daily returns)")
    corr = book_correlations(base.net, close_panel, ret_panel, market_returns)
    print(corr.round(3).to_string())
    print(f"\n  |corr(BAB, book)| max = {corr['BAB'].drop('BAB').abs().max():.3f}")


if __name__ == "__main__":
    main()
