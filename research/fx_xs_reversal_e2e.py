"""C5 · FX cross-sectional short-horizon reversal (5-10d) — the strict, discipline-collar run.

Mechanism: over-reaction to news / order-flow shocks in developed FX partially reverts within
5-10 days. Rank G10 currencies by trailing 5-day log return, LONG the biggest losers, SHORT
the biggest winners, dollar-neutral, rebalanced WEEKLY (daily rebalance is eaten by the cost
wall — the reason cross-sectional reversal is fragile and why FX is a better host than equity:
majors are ~2bps one-side vs equity ~5bps).

Why the FX cross-section instead of equity: BACKLOG rejected equity XS reversal (PR #51 et al.)
because the long side was a "buy-the-dip on a decade of winners" tilt with SPY corr 0.71 and
2022 crash. Developed FX has NO market-beta drift (baseline USD basket ≈ 0 Sharpe long-run) —
so a dollar-neutral L/S cannot smuggle in a beta bet.

Data: Fed H.10 daily via ``raw.githubusercontent.com/datasets/exchange-rates`` (1971→2026).

Blacklist enforced:
- CHF masked 2011-09-01 → 2015-02-28 (SNB EUR/CHF floor and the 2015 un-peg jump).
- Managed / pegged / EM currencies excluded from the panel entirely (China, Hong Kong, India,
  Singapore, Malaysia, Taiwan, Thailand, Korea, Brazil, Mexico, ZAR, Venezuela).
- Headline is the BASKET Sharpe — no single-currency cherry-pick.

Discipline (all four required by the routine):
  1. run_experiment full pipeline: data-quality → truncation-invariance → trade-mode → DSR.
  2. 5-fold CV Sharpe per fold + worst-fold report.
  3. 70/30 forward split for a "hold-out" second view of the same edge.
  4. 2x cost stress (2 → 4bps), parameter stability across the (lookback, frac) grid,
     regime slices (2020-21, 2022, 2023-25), and correlation vs SPY.

Multiple-testing self-audit: the (lookback, frac) grid = 12 trials. That is what we book to
DSR — no hunting for the best cell and reporting it as n=1.

    uv run python research/fx_xs_reversal_e2e.py
"""

from __future__ import annotations

import io
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from quant.alpha.cross_section import xs_reversal_ls
from quant.backtest.engine import VectorEngine
from quant.backtest.metrics import compute_metrics
from quant.experiment.harness import run_experiment

FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/main/data/daily.csv"

# Fed H.10 "Exchange rate" column is FOREIGN per USD for most, USD per FOREIGN for EUR/GBP/AUD/NZD.
# We normalize to "USD-value of one foreign currency" so a rise = foreign appreciation.
DIRECT = {"United Kingdom", "Australia", "New Zealand", "Euro"}
G10 = {  # developed, freely floating — no managed / pegged / EM
    "Australia",
    "Canada",
    "Denmark",
    "Euro",
    "Japan",
    "New Zealand",
    "Norway",
    "Sweden",
    "Switzerland",
    "United Kingdom",
}
SNB_LO = pd.Timestamp("2011-09-01")
SNB_HI = pd.Timestamp("2015-02-28")
CACHE = Path("scratchpad/fed_h10_g10.parquet")
CACHE.parent.mkdir(exist_ok=True, parents=True)


def fetch_g10_panel() -> pd.DataFrame:
    """Fed H.10 (via raw.github Datasets mirror) → G10 panel of foreign-per-USD close."""
    if CACHE.exists():
        return pd.read_parquet(CACHE)
    txt = requests.get(FX_URL, timeout=60).text
    raw = pd.read_csv(io.StringIO(txt), parse_dates=["Date"])
    raw = raw[raw["Country"].isin(G10)].copy()
    wide = raw.pivot(index="Date", columns="Country", values="Exchange rate")
    # Normalize: for DIRECT quote (USD per foreign), it's already USD-value of the foreign.
    # For the rest (foreign per USD), invert.
    for c in wide.columns:
        if c not in DIRECT:
            wide[c] = 1.0 / wide[c]
    wide = wide.sort_index()
    # Mask the SNB peg window for CHF.
    if "Switzerland" in wide.columns:
        wide.loc[(wide.index >= SNB_LO) & (wide.index <= SNB_HI), "Switzerland"] = np.nan
    wide.to_parquet(CACHE)
    return wide


def _reversal_fn(lookback: int, frac: float) -> object:
    """Bind (lookback, frac) into a signal_fn(bundle) that harness.run_experiment can call."""

    def _fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return xs_reversal_ls(bundle["close"], lookback=lookback, frac=frac, rebalance="weekly")

    return _fn


def per_fold_sharpes(
    signal_fn: object, panel: pd.DataFrame, n_folds: int, fee_bps: float
) -> list[float]:
    """Return the OOS Sharpe of each fold — worst-fold surfacing.

    Uses the same VectorEngine oos_returns iterator as run_experiment but breaks the
    concatenated OOS series back into per-fold blocks by index alignment.
    """
    eng = VectorEngine()
    oos, _, _ = eng.oos_returns(
        signal_fn, {"close": panel}, n_folds=n_folds, embargo=10, fee=fee_bps / 1e4
    )
    # Split the OOS returns into n_folds by contiguous index blocks — each fold contributes
    # a contiguous slice into the concat.
    n = len(oos)
    edges = np.linspace(0, n, n_folds + 1).astype(int)
    out: list[float] = []
    for i in range(n_folds):
        seg = oos.iloc[edges[i] : edges[i + 1]]
        if len(seg) < 20 or seg.std(ddof=0) == 0:
            out.append(float("nan"))
        else:
            out.append(float(seg.mean() / seg.std(ddof=0) * np.sqrt(252)))
    return out


def _train_test(signal_fn: object, panel: pd.DataFrame, split: float, fee_bps: float) -> dict:
    """70/30 chronological split — train ⇒ IS Sharpe, test ⇒ OOS Sharpe (same signal, no fit)."""
    cut = int(len(panel) * split)
    train, test = panel.iloc[:cut], panel.iloc[cut:]
    ret = panel.pct_change(fill_method=None)

    def _pnl(sub: pd.DataFrame) -> pd.Series:
        w = xs_reversal_ls(sub, lookback=5, frac=0.3, rebalance="weekly")
        r = ret.reindex(w.index)
        pnl = (w.shift(1) * r).sum(axis=1) - w.diff().abs().sum(axis=1) * fee_bps / 1e4
        return pnl.dropna()

    def _sr(pnl: pd.Series) -> float:
        if len(pnl) < 20 or pnl.std(ddof=0) == 0:
            return float("nan")
        return float(pnl.mean() / pnl.std(ddof=0) * np.sqrt(252))

    return {"train": _sr(_pnl(train)), "test": _sr(_pnl(test))}


def regime_returns(pnl: pd.Series) -> dict[str, dict[str, float]]:
    """Regime slices for the recent decade, at daily frequency."""
    regimes = {
        "2008 GFC": (pd.Timestamp("2008-01-01"), pd.Timestamp("2009-06-30")),
        "2015 SNB un-peg": (pd.Timestamp("2015-01-01"), pd.Timestamp("2015-06-30")),
        "2020-2021 COVID": (pd.Timestamp("2020-01-01"), pd.Timestamp("2021-12-31")),
        "2022 hike bear": (pd.Timestamp("2022-01-01"), pd.Timestamp("2022-12-31")),
        "2023-2025 rec.": (pd.Timestamp("2023-01-01"), pd.Timestamp("2025-12-31")),
    }
    idx = pd.DatetimeIndex(pnl.index).tz_localize(None) if pnl.index.tz else pnl.index
    out: dict[str, dict[str, float]] = {}
    for name, (lo, hi) in regimes.items():
        m = (idx >= lo) & (idx <= hi)
        seg = pnl[m]
        if seg.empty:
            continue
        yr = float((1 + seg).prod() - 1)
        sr = (
            float(seg.mean() / seg.std(ddof=0) * np.sqrt(252))
            if seg.std(ddof=0) > 0
            else float("nan")
        )
        out[name] = {"cum_ret": yr, "sharpe": sr}
    return out


def _pnl_series(panel: pd.DataFrame, lookback: int, frac: float, fee_bps: float) -> pd.Series:
    """Full-sample rolling P&L for a given (lookback, frac) at ``fee_bps``. NOT the OOS pnl —
    used only for correlation / regime tables where a stable series-over-time is what's wanted."""
    w = xs_reversal_ls(panel, lookback=lookback, frac=frac, rebalance="weekly")
    ret = panel.pct_change(fill_method=None)
    pnl = (w.shift(1) * ret).sum(axis=1) - w.diff().abs().sum(axis=1) * fee_bps / 1e4
    return pnl.dropna()


def try_spy_returns(start: pd.Timestamp, end: pd.Timestamp) -> pd.Series | None:
    """SPY daily returns for correlation table — via the SteelCerberus SPY raw mirror (2000-)."""
    urls = [
        "https://raw.githubusercontent.com/datasets/s-and-p-500/main/data/data.csv",
    ]
    for url in urls:
        try:
            txt = requests.get(url, timeout=30).text
            df = pd.read_csv(io.StringIO(txt))
            date_col = next(
                (c for c in df.columns if c.lower() in ("date", "day", "period")), df.columns[0]
            )
            price_col = next(
                (c for c in df.columns if "sp500" in c.lower() or c.lower() == "close"),
                None,
            )
            if price_col is None:
                continue
            df[date_col] = pd.to_datetime(df[date_col])
            s = df.set_index(date_col)[price_col].sort_index().pct_change().dropna().loc[start:end]
            if len(s) < 100:
                continue
            return s
        except Exception:
            continue
    return None


def main() -> None:
    panel = fetch_g10_panel()
    panel.index = pd.DatetimeIndex(panel.index).tz_localize("UTC")
    print(f"FX G10 panel: {panel.shape}  {list(panel.columns)}")
    print(f"  coverage {panel.index.min().date()} → {panel.index.max().date()}")

    # ---- 1. Headline gated run at the canonical (5d, 30%) cell ----
    lookback, frac, fee = 5, 0.3, 2.0
    n_trials = 12  # 4 lookbacks x 3 fracs = 12 -- the honest multiple-testing count.
    res = run_experiment(
        _reversal_fn(lookback, frac),
        {"close": panel},
        family="fx_xs_reversal",
        lookback=lookback,
        holding=5,
        n_trials=n_trials,
        ledger_root=Path("research/ledger"),
        exp_id="fx_xs_reversal_g10_headline",
        fee_bps=fee,
        market="fx.spot",
        use_ledger_trials=False,  # standalone honest count for the note; ledger add-on is a bonus
    )

    print("\n=== HEADLINE (5d lookback, 30% quantile, 2bps, weekly rebal) ===")
    print(f"verdict={res.verdict}  Sharpe={res.sharpe:+.3f}")
    for g in res.gates:
        print(f"  gate {g.name:32s} {g.severity.value:6s}  {g.detail}")

    # ---- 2. 5-fold per-fold Sharpe (worst-fold surfacing) ----
    folds5 = per_fold_sharpes(_reversal_fn(lookback, frac), panel, n_folds=5, fee_bps=fee)
    print("\n=== 5-fold OOS per-fold Sharpe (2bps) ===")
    for i, s in enumerate(folds5, 1):
        print(f"  fold {i}: {s:+.3f}")
    print(
        f"  mean={np.nanmean(folds5):+.3f}  median={np.nanmedian(folds5):+.3f}  "
        f"worst={np.nanmin(folds5):+.3f}"
    )

    # ---- 3. 70/30 forward split ----
    tt = _train_test(_reversal_fn(lookback, frac), panel, split=0.7, fee_bps=fee)
    print("\n=== 70/30 forward split (2bps) ===")
    print(f"  train Sharpe: {tt['train']:+.3f}   test Sharpe: {tt['test']:+.3f}")

    # ---- 4. 2x cost stress ----
    res2x = run_experiment(
        _reversal_fn(lookback, frac),
        {"close": panel},
        family="fx_xs_reversal",
        lookback=lookback,
        holding=5,
        n_trials=n_trials,
        ledger_root=Path("research/ledger"),
        exp_id="fx_xs_reversal_g10_2x_cost",
        fee_bps=2 * fee,
        market="fx.spot",
        use_ledger_trials=False,
    )
    print(f"\n=== 2x cost stress (4bps): Sharpe {res2x.sharpe:+.3f} verdict {res2x.verdict} ===")

    # ---- 5. Parameter-stability grid (headline is 5d/30%) ----
    grid: list[dict] = []
    for lb in (3, 5, 7, 10):
        for fr in (0.2, 0.3, 0.4):
            r = run_experiment(
                _reversal_fn(lb, fr),
                {"close": panel},
                family="fx_xs_reversal_grid",
                lookback=lb,
                holding=5,
                n_trials=n_trials,
                ledger_root=Path("research/ledger"),
                exp_id=f"fx_xs_reversal_g10_lb{lb}_fr{int(fr * 100)}",
                fee_bps=fee,
                market="fx.spot",
                use_ledger_trials=False,
            )
            grid.append({"lookback": lb, "frac": fr, "sharpe": r.sharpe, "verdict": r.verdict})
    gdf = pd.DataFrame(grid).sort_values("sharpe", ascending=False)
    print("\n=== parameter-stability grid ===")
    print(gdf.to_string(index=False))
    best = gdf.iloc[0]
    nbrs = gdf[
        (gdf["lookback"].between(best["lookback"] - 2, best["lookback"] + 2))
        & (gdf["frac"].between(best["frac"] - 0.1, best["frac"] + 0.1))
    ]
    if len(nbrs) >= 3:
        rel_dev = float(
            abs(nbrs["sharpe"].mean() - best["sharpe"]) / max(abs(best["sharpe"]), 0.05)
        )
        print(f"  neighbour mean vs best: rel-dev {rel_dev:.2%} (target ≤30%)")

    # ---- 6. Regime slices at the headline cell ----
    pnl = _pnl_series(panel, lookback, frac, fee)
    regimes = regime_returns(pnl)
    print("\n=== regime slices (2bps, 5d/30%) ===")
    for name, rec in regimes.items():
        print(f"  {name:20s} cum_ret {rec['cum_ret']:+.2%}  Sharpe {rec['sharpe']:+.2f}")

    # ---- 7. Correlation vs SPY (traditional beta) ----
    spy = try_spy_returns(pnl.index.min().tz_localize(None), pnl.index.max().tz_localize(None))
    if spy is not None:
        p_local = pnl.copy()
        p_local.index = pd.DatetimeIndex(p_local.index).tz_localize(None)
        joined = pd.concat([p_local.rename("strategy"), spy.rename("SPY")], axis=1).dropna()
        corr = float(joined.corr().iloc[0, 1])
        print(f"\n=== correlation vs SPY ({len(joined)} joint days) corr = {corr:+.3f} ===")
    else:
        print("\n=== correlation vs SPY: SPY series unavailable (network) ===")

    # ---- 8. Full-sample summary metrics ----
    m = compute_metrics((1 + pnl).cumprod(), periods_per_year=252)
    print(
        f"\n=== full-sample (headline params, weekly, 2bps) ===\n"
        f"  Sharpe {m.sharpe:+.3f}  CAGR {100 * m.summary().get('cagr', 0):+.2f}%  "
        f"MaxDD {100 * m.max_drawdown:.1f}%  Sortino {m.sortino:+.2f}"
    )

    # ---- 9. Multiple-testing self-audit ----
    print(
        f"\n=== multiple-testing self-audit ===\n"
        f"  parameter grid size = {len(grid)} → DSR was charged with n_trials={n_trials}\n"
        f"  headline = pre-registered (5d, 30%); grid table is transparency, not selection"
    )


if __name__ == "__main__":
    main()
