"""Betting-Against-Beta (BAB) on a point-in-time, survivorship-free S&P 500.

Frazzini & Pedersen (2014). This is the *re-run* of the BAB factor on a
de-biased universe. An earlier pass (branch ``agent/strategy-2026-06-26-bab``)
rejected BAB on a narrow current-survivor basket (70 hand-kept large-caps,
full-sample Sharpe -0.33). That universe is contaminated: the "loser" (short
high-beta) leg only ever saw names that *survived* to today, so every delisted
high-beta blow-up (Lehman, Bear Stearns, Wachovia, SVB, ...) was silently
dropped — biasing the long-low/short-high spread. This harness instead reads a
prebuilt **point-in-time-masked** close panel:

  data/pit/close.parquet      (dates x 733 tickers) — NaN on any day a ticker was
                              NOT an S&P 500 member, so non-members / post-exit
                              names are already excluded; ~390 valid names/day.
  data/pit/membership.parquet bool membership mask.
  data/pit/missing.txt        253 historical members with no price (purged
                              bankruptcies + acquisitions Yahoo dropped) — the
                              panel covers ~80% of the true historical index;
                              this slightly understates the losers leg.

Names that exit the index are NaN'd after their last available price (the mask
liquidates them at that price → captures the exit loss, which is the whole BAB
point).

Economic thesis: leverage-constrained investors overweight high-beta assets to
chase return, flattening the Security Market Line; alpha is *decreasing* in beta.
BAB goes long low-beta, short high-beta, each leg leverage-scaled to beta ~1 so
the spread is ex-ante market neutral.

Market proxy for beta estimation is the **cross-sectional equal-weight return of
the panel itself** (self-contained, no ETF dependency). Betas are estimated
strictly causally (info through t-1). ``PortfolioEngine`` is long-only, so the
beta-neutral long-short PnL is simulated in this research harness.

Run::

    uv run python research/bab_pit.py
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics

PPY = 252
US_FEE_BPS = 5.0


def _pit_dir() -> Path:
    """Locate the prebuilt PIT panel. Prefers ``$QUANT_PIT_DIR``, else the repo's
    ``data/pit``. The panel is read-only input — never written into git."""
    env = os.environ.get("QUANT_PIT_DIR")
    if env:
        return Path(env)
    return Path(__file__).resolve().parents[1] / "data" / "pit"


# --------------------------------------------------------------------------- data


def load_pit_panels(clip: float = 0.5) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    """Read the prebuilt PIT close panel; return (close, ret, market_returns).

    The close panel is read *directly* from disk (no fetch, no load_bars) — it is
    already PIT-masked. The market proxy is the cross-sectional equal-weight
    return of the panel (self-contained, no ETF dependency).

    **Bad-tick guard.** The free Yahoo panel carries unadjusted / corrupt prints
    (e.g. TIE close 10100 vs prev 1.4; CFC 126 vs 0.028) — 283 ticker-days print
    a daily return above +100%. A single 7213x return makes that day's
    equal-weight market proxy ~+1500% and blows up every rolling beta, so we
    **winsorize daily returns to ``[-clip, +clip]``** before forming the market
    proxy or any beta. ``clip=0.5`` keeps genuine crisis moves (a -40% day
    survives) while killing the obvious data errors. NaN returns (gap boundaries)
    are preserved.
    """
    close = pd.read_parquet(_pit_dir() / "close.parquet")
    # Normalise to a tz-aware UTC daily index (source is tz-aware local time).
    close.index = pd.to_datetime(close.index, utc=True).normalize()
    close = close.sort_index()
    # Strictly-gapped returns: a re-entry after an NaN gap must NOT print a fake
    # jump, so fill_method=None makes any boundary touching NaN an NaN return.
    ret = close.pct_change(fill_method=None)
    ret = ret.clip(lower=-clip, upper=clip)  # winsorize bad ticks (see docstring)
    market_returns = ret.mean(axis=1, skipna=True)
    return close, ret, market_returns


# --------------------------------------------------------------------------- beta


def beta_panel(
    ret: pd.DataFrame,
    market_returns: pd.Series,
    corr_window: int = 252,
    vol_window: int = 252,
    shrink: float = 0.6,
) -> pd.DataFrame:
    """Causal Frazzini-Pedersen beta panel, vectorised over all assets.

    ``beta_hat = rho * sigma_i / sigma_m``, shrunk toward 1:
    ``beta = shrink * beta_hat + (1 - shrink) * 1``. All rolling stats look
    strictly backward (info through bar t); the backtest adds one more execution
    shift. NaN where an asset lacks a full window of valid returns (causal
    eligibility). When ``corr_window == vol_window`` this reduces to the OLS beta
    ``cov(i, m) / var(m)``, shrunk.
    """
    if corr_window < 2 or vol_window < 2:
        raise ValueError("windows must be >= 2")
    if not 0.0 <= shrink <= 1.0:
        raise ValueError(f"shrink must be in [0, 1], got {shrink}")

    m = market_returns.reindex(ret.index)
    cw, vw = int(corr_window), int(vol_window)

    # Correlation over corr_window (population moments; scale cancels in rho).
    rm = ret.rolling(cw).mean()
    mm = m.rolling(cw).mean()
    r_m_prod = ret.mul(m, axis=0).rolling(cw).mean()
    cov = r_m_prod.sub(rm.mul(mm, axis=0))
    var_r_c = (ret**2).rolling(cw).mean().sub(rm**2)
    var_m_c = (m**2).rolling(cw).mean().sub(mm**2)
    denom = np.sqrt(var_r_c.mul(var_m_c, axis=0))
    rho = cov.div(denom).where(denom > 0)

    # Vols over vol_window.
    sig_i = ret.rolling(vw).std()
    sig_m = m.rolling(vw).std()
    raw = rho.mul(sig_i).div(sig_m.replace(0.0, np.nan), axis=0)
    beta = shrink * raw + (1.0 - shrink) * 1.0
    return beta


# --------------------------------------------------------------------------- weights


def bab_weights(
    betas: pd.DataFrame,
    min_names: int = 50,
    beta_floor: float = 0.25,
) -> pd.DataFrame:
    """Rank-weighted, beta-neutralized BAB weights from a wide beta panel.

    Per rebalance row, among assets with finite beta: rank by beta (ascending),
    Frazzini-Pedersen rank weights ``w ∝ (z - z̄)`` (below-mean rank → long
    low-beta, above → short high-beta), each leg normalised to gross 1, then each
    leg scaled by ``1/beta_leg`` (floored) so both sides are ex-ante beta ~1.
    Caller owns the execution shift; this does no shifting.
    """
    out = pd.DataFrame(0.0, index=betas.index, columns=betas.columns)
    for t, row in betas.iterrows():
        b = row.dropna()
        if len(b) < min_names:
            continue
        ranks = b.rank(method="first", ascending=True) - 1.0  # low beta = 0
        dev = ranks - ranks.mean()
        long_mask = dev < 0
        short_mask = dev > 0
        if not long_mask.any() or not short_mask.any():
            continue
        w_long = -dev[long_mask]
        w_long = w_long / w_long.sum()
        w_short = dev[short_mask]
        w_short = w_short / w_short.sum()
        beta_long = max(float((w_long * b[long_mask]).sum()), beta_floor)
        beta_short = max(float((w_short * b[short_mask]).sum()), beta_floor)
        signed = pd.Series(0.0, index=b.index)
        signed[w_long.index] = w_long / beta_long
        signed[w_short.index] = -w_short / beta_short
        out.loc[t, signed.index] = signed.to_numpy()
    return out


# --------------------------------------------------------------------------- PnL


@dataclass
class BabRun:
    net: pd.Series
    gross: pd.Series
    weights: pd.DataFrame
    equity: pd.Series
    gross_lev: pd.Series


def bab_returns(
    betas: pd.DataFrame,
    ret_panel: pd.DataFrame,
    rebalance: int = 21,
    fee_bps: float = US_FEE_BPS,
    cost_mult: float = 1.0,
    min_names: int = 50,
) -> BabRun:
    """Strictly-causal beta-neutral long-short daily returns, net of cost."""
    reb_idx = np.arange(len(betas)) % rebalance == 0
    reb_betas = betas.loc[reb_idx]
    reb_w = bab_weights(reb_betas, min_names=min_names)
    target = reb_w.reindex(betas.index).ffill().fillna(0.0)
    exec_w = target.shift(1).fillna(0.0)  # decide at t, execute into t+1
    gross = (exec_w * ret_panel.reindex(exec_w.index)).sum(axis=1)
    turnover = (exec_w - exec_w.shift(1).fillna(0.0)).abs().sum(axis=1)
    cost = turnover * (fee_bps / 1e4) * cost_mult
    net = gross - cost
    equity = (1.0 + net).cumprod()
    return BabRun(net, gross, exec_w, equity, exec_w.abs().sum(axis=1))


def tertile_dollar_neutral(
    betas: pd.DataFrame,
    ret_panel: pd.DataFrame,
    rebalance: int = 21,
    fee_bps: float = US_FEE_BPS,
    frac: float = 1.0 / 3.0,
    min_names: int = 50,
) -> pd.Series:
    """Sign-robustness: plain dollar-neutral low-minus-high-beta tertile spread,
    equal-weight, NO inverse-beta leverage. If it agrees in sign with BAB, the
    sign is structural, not a leverage artifact."""
    reb_idx = np.arange(len(betas)) % rebalance == 0
    target = pd.DataFrame(0.0, index=betas.index, columns=betas.columns)
    for t in betas.index[reb_idx]:
        b = betas.loc[t].dropna()
        if len(b) < min_names:
            continue
        k = max(int(len(b) * frac), 1)
        order = b.sort_values()
        target.loc[t, order.index[:k]] = 1.0 / k
        target.loc[t, order.index[-k:]] = -1.0 / k
    target = target.replace(0.0, np.nan).ffill().fillna(0.0)
    exec_w = target.shift(1).fillna(0.0)
    gross = (exec_w * ret_panel.reindex(exec_w.index)).sum(axis=1)
    turnover = (exec_w - exec_w.shift(1).fillna(0.0)).abs().sum(axis=1)
    return gross - turnover * (fee_bps / 1e4)


# --------------------------------------------------------------------------- stats


def sharpe(net: pd.Series, ppy: int = PPY) -> float:
    r = net.dropna()
    if len(r) < 2 or r.std() == 0:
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


def walk_forward(net: pd.Series) -> dict[str, object]:
    """70/30 split + 5-fold expanding walk-forward. The factor is fixed (no
    tuning), so folds are a time-regime robustness test, with worst fold called
    out (routine forbids hiding dispersion behind the mean)."""
    r = net.dropna()
    n = len(r)
    cut = int(n * 0.7)
    is_s, oos_s = sharpe(r.iloc[:cut]), sharpe(r.iloc[cut:])

    # Expanding walk-forward: 5 contiguous OOS blocks over the back 70% of the
    # sample (the front 30% is the first training seed).
    edges = np.linspace(int(n * 0.3), n, 6).astype(int)
    folds = []
    for i in range(5):
        a, b = edges[i], edges[i + 1]
        oos = r.iloc[a:b]
        folds.append(
            {
                "fold": i + 1,
                "oos_start": r.index[a].date(),
                "oos_end": r.index[b - 1].date(),
                "n": len(oos),
                "sharpe": sharpe(oos),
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


def book_correlations(bab_net: pd.Series, close: pd.DataFrame, ret: pd.DataFrame) -> pd.DataFrame:
    """Correlate BAB daily returns vs simple long-only book proxies run on the
    same PIT panel, plus the equal-weight market."""
    from quant.strategy.cs_momentum import CSMomentum
    from quant.strategy.risk_parity import RiskParity
    from quant.strategy.trend_following import TrendFollowing

    def lo(weights: pd.DataFrame) -> pd.Series:
        ew = weights.shift(1).fillna(0.0)
        return (ew * ret.reindex(ew.index)).sum(axis=1)

    series: dict[str, pd.Series] = {"BAB": bab_net}
    try:
        series["CSMomentum"] = lo(
            CSMomentum(lookback=63, top_k=20, holding_period=21).target_weights(close)
        )
        series["TrendFollowing"] = lo(TrendFollowing().target_weights(close))
        series["RiskParity"] = lo(RiskParity().target_weights(close))
    except Exception as exc:  # pragma: no cover - book proxies are best-effort
        print(f"  (book proxy skipped: {exc})")
    series["EW_market"] = ret.mean(axis=1, skipna=True)
    return pd.DataFrame(series).dropna(how="all").corr()


# --------------------------------------------------------------------------- driver


def header(t: str) -> None:
    print(f"\n{'=' * 78}\n{t}\n{'=' * 78}")


def main() -> None:
    close, ret, market_returns = load_pit_panels()
    valid = ret.notna().sum(axis=1)
    end = close.index[-1]
    early = sum(
        (lv := close[c].last_valid_index()) is not None and lv < end - pd.Timedelta(days=365)
        for c in close.columns
    )
    print(
        f"PIT panel: {close.shape[1]} tickers, {close.index[0].date()}→{end.date()} "
        f"({len(close)} bars); valid names/day mean={valid.mean():.0f} "
        f"min={valid.min():.0f} max={valid.max():.0f}"
    )
    print(f"tickers terminating >1y before panel end (delistings/exits present): {early}")

    base_betas = beta_panel(ret, market_returns, 252, 252, 0.6)
    base = bab_returns(base_betas, ret, rebalance=21, fee_bps=US_FEE_BPS)

    header("BASKET HEADLINE — full sample, US 5 bps (whole PIT universe)")
    m = metrics_row(base.net)
    print(
        f"  Sharpe={m['sharpe']:.2f}  CAGR={m['cagr']:.2%}  MaxDD={m['max_dd']:.2%}  "
        f"Sortino={m['sortino']:.2f}  TotRet={m['total_return']:.1%}"
    )
    print(
        f"  avg gross leverage={base.gross_lev.mean():.2f}x  "
        f"avg names/day={(base.weights != 0).sum(axis=1).mean():.0f}"
    )

    header("WALK-FORWARD")
    wf = walk_forward(base.net)
    print(f"  70/30:  IS Sharpe={wf['is_sharpe']:.2f}   OOS Sharpe={wf['oos_sharpe']:.2f}")
    print(f"  5-fold expanding: mean={wf['mean_fold']:.2f}  worst-fold={wf['worst_fold']:.2f}")
    print(wf["folds"].round(3).to_string())  # type: ignore[attr-defined]

    header("COST ROBUSTNESS")
    for mult in (1.0, 2.0):
        r = bab_returns(base_betas, ret, rebalance=21, fee_bps=US_FEE_BPS, cost_mult=mult)
        mm = metrics_row(r.net)
        print(
            f"  {mult:.0f}x ({US_FEE_BPS * mult:.0f}bps): "
            f"Sharpe={mm['sharpe']:.2f} CAGR={mm['cagr']:.2%}"
        )

    header("PARAMETER STABILITY — beta window (corr=vol), monthly reb, 5 bps")
    rows = []
    for w in (126, 189, 252, 378, 504):
        bts = beta_panel(ret, market_returns, w, w, 0.6)
        rows.append({"beta_window": w, "sharpe": sharpe(bab_returns(bts, ret).net)})
    pgrid = pd.DataFrame(rows).set_index("beta_window")
    smin, smax, smean = pgrid["sharpe"].min(), pgrid["sharpe"].max(), pgrid["sharpe"].mean()
    drift = (smax - smin) / abs(smean) * 100 if smean else float("inf")
    print(pgrid.round(3).to_string())
    print(f"  spread = {drift:.0f}% of mean")

    header("REBALANCE / SHRINK SENSITIVITY")
    for reb in (10, 21, 42):
        s = sharpe(bab_returns(base_betas, ret, rebalance=reb).net)
        print(f"  rebalance={reb:>2}d: Sharpe={s:.2f}")
    for sh in (0.4, 0.6, 0.8, 1.0):
        bts = beta_panel(ret, market_returns, 252, 252, sh)
        print(f"  shrink={sh:.1f}:   Sharpe={sharpe(bab_returns(bts, ret).net):.2f}")

    header("CONSTRUCTION ROBUSTNESS — dollar-neutral low-high tertile spread")
    tn = tertile_dollar_neutral(base_betas, ret)
    tm = metrics_row(tn)
    print(
        f"  dollar-neutral tertile: Sharpe={tm['sharpe']:.2f} "
        f"CAGR={tm['cagr']:.2%} MaxDD={tm['max_dd']:.2%}"
    )

    header("REGIME DECOMPOSITION (full sample, 5 bps) — 2008 GFC now in-sample")
    print(regime_table(base.net).round(3).to_string())

    header("CORRELATION vs EXISTING BOOK (daily returns, same PIT panel)")
    corr = book_correlations(base.net, close, ret)
    print(corr.round(3).to_string())
    others = corr["BAB"].drop("BAB").abs()
    print(f"\n  |corr(BAB, book)| max = {others.max():.3f}")


if __name__ == "__main__":
    main()
