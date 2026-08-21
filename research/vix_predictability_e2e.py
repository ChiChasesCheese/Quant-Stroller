"""Can VIX be *predicted* and *traded* with what the repo already has? (VIX as the asset, not
the signal.)

Every prior VIX study in this repo (``vrp_timing``, ``vrp_term_structure``, ``macro_vol_target``)
used VIX as a *signal to time SPX*. This is the first to put the VIX complex itself on the
other side of the trade. Two honest questions, one script:

A. **Predictability** — rank IC and expanding-window OOS R² of the repo's macro/vol features
   (term structure VIX9D/VIX/VIX3M/VIX6M, VRP, VVIX, z-scores, SPX momentum/drawdown, HYG-LQD
   credit, UST slope, DXY) against the forward 1/5/21-day change in (i) the VIX *index* and
   (ii) VIXY, the tradable 1x long short-term VIX-futures ETF. The index is famously
   mean-reverting; the ETF is what you can actually hold — the gap between the two is the
   roll yield and it is the whole point.

B. **Tradability** — seven causal long/flat/short rules on VIXY (the long-vol proxy; its short
   is the daily-rebalanced -1x, i.e. pre-2018 SVXY) through ``run_experiment`` with honest
   ``n_trials``, full-sample 2011-2026, one-way cost swept at 10 / 25 bps.

Data: macro store (``market_data/macro``) + VIXY daily closes via yfinance (opt-in vendor,
cached under ``--cache``). No options, no futures chain — this is the *cheapest* possible VIX
trade the repo can express today.

    uv run python research/vix_predictability_e2e.py [--cache DIR] [--ledger DIR]
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.regime import regime_breakdown
from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.experiment.harness import run_experiment
from quant.macro.indicators import realized_variance, rolling_z, variance_risk_premium

START = datetime(2004, 1, 1, tzinfo=UTC)
MACRO_IDS = [
    "SPX",
    "VIX",
    "VIX9D",
    "VIX3M",
    "VIX6M",
    "VVIX",
    "HYG",
    "LQD",
    "UST10Y",
    "UST3M",
    "DXY",
]
TICKER = "VIXY"
OOS_START = "2016-01-01"  # expanding-window forecasts scored from here (2011-2015 = warm-up)


# ----------------------------------------------------------------------------- data


def _load_etf(cache: Path) -> pd.Series:
    path = cache / f"{TICKER}.csv"
    if path.exists():
        s = pd.read_csv(path, index_col=0, parse_dates=True)["close"]
        s.index = pd.to_datetime(s.index, utc=True)
        return s
    import yfinance as yf

    df = yf.download(TICKER, start="2010-01-01", progress=False, auto_adjust=True)
    close = df["Close"]
    if isinstance(close, pd.DataFrame):
        close = close.iloc[:, 0]
    close = close.rename("close")
    close.index = pd.to_datetime(close.index).tz_localize("UTC")
    cache.mkdir(parents=True, exist_ok=True)
    close.to_frame().to_csv(path)
    return close


def _panel(cache: Path) -> pd.DataFrame:
    store = MacroStore(root="market_data/macro")
    macro = macro_panel(MACRO_IDS, START, datetime.now(tz=UTC), store=store, offline=True)
    macro.index = pd.to_datetime(macro.index, utc=True).normalize()
    etf = _load_etf(cache)
    etf.index = etf.index.normalize()
    panel = macro.join(etf.rename(TICKER), how="outer").sort_index().ffill()
    return panel.dropna(subset=["VIX", "SPX", TICKER])


def features(panel: pd.DataFrame) -> pd.DataFrame:
    """All causal at the close of t (no look-ahead); NaN where a series has not started."""
    vix = panel["VIX"]
    spx = panel["SPX"]
    spx_ret = spx.pct_change(fill_method=None)
    f = pd.DataFrame(index=panel.index)
    f["ts_3m"] = panel["VIX3M"] / vix - 1.0  # contango > 0
    f["ts_9d"] = panel["VIX9D"] / vix - 1.0  # short end (inverted when > 0)
    f["ts_6m3m"] = panel["VIX6M"] / panel["VIX3M"] - 1.0
    f["vrp"] = variance_risk_premium(vix, realized_variance(spx_ret, window=21))
    f["vvix_ratio"] = panel["VVIX"] / vix
    f["vix_z252"] = rolling_z(np.log(vix), window=252)
    f["vix_mom5"] = np.log(vix).diff(5)
    f["vix_mom21"] = np.log(vix).diff(21)
    f["spx_mom21"] = np.log(spx).diff(21)
    f["spx_dd252"] = spx / spx.rolling(252).max() - 1.0
    f["credit_21"] = np.log(panel["HYG"] / panel["LQD"]).diff(21)
    f["ust_slope"] = panel["UST10Y"] - panel["UST3M"]
    f["dxy_mom21"] = np.log(panel["DXY"]).diff(21)
    f["etf_mom21"] = np.log(panel[TICKER]).diff(21)
    return f


def targets(panel: pd.DataFrame) -> dict[str, pd.Series]:
    lv = np.log(panel["VIX"])
    le = np.log(panel[TICKER])
    out: dict[str, pd.Series] = {}
    for h in (1, 5, 21):
        out[f"VIX_fwd{h}"] = lv.shift(-h) - lv
        out[f"{TICKER}_fwd{h}"] = le.shift(-h) - le
    return out


# ----------------------------------------------------------------------------- part A


def _ic_table(f: pd.DataFrame, tg: dict[str, pd.Series]) -> pd.DataFrame:
    rows = {}
    for name, y in tg.items():
        rows[name] = {c: f[c].corr(y, method="spearman") for c in f.columns}
    return pd.DataFrame(rows)


def _oos_r2(
    f: pd.DataFrame, y: pd.Series, horizon: int, ridge: float = 1.0
) -> tuple[float, pd.Series]:
    """Expanding-window ridge, refit monthly, embargo = horizon. Returns (OOS R² vs zero
    forecast, the forecast series). R² < 0 means the model is worse than predicting 0."""
    df = f.join(y.rename("y")).dropna()
    x = df.drop(columns="y")
    mu, sd = x.expanding(252).mean(), x.expanding(252).std()
    xz = ((x - mu) / sd).clip(-4, 4)
    yv = df["y"]
    pred = pd.Series(np.nan, index=df.index)
    refit_days = df.index[df.index >= pd.Timestamp(OOS_START, tz="UTC")]
    month_starts = refit_days[pd.Series(refit_days.month).diff().fillna(1).ne(0).to_numpy()]
    beta = None
    for i, t0 in enumerate(month_starts):
        t1 = (
            month_starts[i + 1]
            if i + 1 < len(month_starts)
            else df.index[-1] + pd.Timedelta(1, "D")
        )
        train_end = df.index[df.index.get_loc(t0) - horizon]  # embargo the overlapping targets
        tr = xz.loc[:train_end].dropna()
        ytr = yv.loc[tr.index]
        a = tr.to_numpy()
        beta = np.linalg.solve(a.T @ a + ridge * len(a) * np.eye(a.shape[1]), a.T @ ytr.to_numpy())
        te = xz.loc[t0 : t1 - pd.Timedelta(1, "D")].dropna()
        pred.loc[te.index] = te.to_numpy() @ beta
    m = pred.notna()
    e = yv[m] - pred[m]
    r2 = 1.0 - float((e**2).sum() / (yv[m] ** 2).sum())
    return r2, pred[m]


def part_a(panel: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, pd.Series]]:
    f = features(panel)
    tg = targets(panel)
    ic = _ic_table(f, tg)
    rows = []
    preds: dict[str, pd.Series] = {}
    for name, y in tg.items():
        h = int(name.rsplit("fwd", 1)[1])
        r2_all, p = _oos_r2(f, y, h)
        r2_mr, _ = _oos_r2(f[["vix_z252", "vix_mom5"]], y, h)
        r2_ts, _ = _oos_r2(f[["ts_3m", "ts_9d", "ts_6m3m"]], y, h)
        ic_oos = p.corr(y.loc[p.index], method="spearman")
        hit = float((np.sign(p) == np.sign(y.loc[p.index])).mean())
        rows.append(
            {
                "target": name,
                "oos_r2_all": r2_all,
                "oos_r2_meanrev": r2_mr,
                "oos_r2_termstruct": r2_ts,
                "oos_ic": ic_oos,
                "hit": hit,
                "n_oos": len(p),
            }
        )
        preds[name] = p
    return ic, pd.DataFrame(rows).set_index("target"), preds


# ----------------------------------------------------------------------------- part B


def _w(sig: pd.Series, bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return pd.DataFrame({TICKER: sig}).reindex(bundle["close"].index).fillna(0.0)


def rule_short_always(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return _w(pd.Series(-1.0, index=b["close"].index), b)


def rule_contango_short(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return _w(-(b["feat"]["ts_3m"] > 0).astype(float), b)


def rule_contango_ls(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    ts = b["feat"]["ts_3m"]
    return _w(pd.Series(np.where(ts > 0, -1.0, np.where(ts < 0, 1.0, 0.0)), index=ts.index), b)


def rule_vrp_short(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    return _w(-(b["feat"]["vrp"] > 0).astype(float), b)


def rule_vix_z_ls(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Spike regime: VIX > +1.5 sigma above its 1y log-mean → long vol (momentum); calm → short."""
    z = b["feat"]["vix_z252"]
    return _w(pd.Series(np.where(z > 1.5, 1.0, np.where(z < 0.5, -1.0, 0.0)), index=z.index), b)


def rule_composite(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    f = b["feat"]
    votes = (
        (f["ts_3m"] > 0).astype(float)
        + (f["vrp"] > 0).astype(float)
        + (f["ts_9d"] < 0).astype(float)
        + (f["vix_mom5"] < 0).astype(float)
    )
    # all four calm → full short; ≤1 → long; else flat
    w = pd.Series(np.where(votes >= 4, -1.0, np.where(votes <= 1, 1.0, 0.0)), index=f.index)
    return _w(w, b)


def rule_ridge_forecast(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Sign of the part-A expanding-window 5d VIXY forecast (zero before OOS_START)."""
    p = b["pred"][f"{TICKER}_fwd5"].reindex(b["close"].index).fillna(0.0)
    return _w(np.sign(p), b)


RULES = {
    "short_always": rule_short_always,
    "contango_short": rule_contango_short,
    "contango_ls": rule_contango_ls,
    "vrp_short": rule_vrp_short,
    "vix_z_ls": rule_vix_z_ls,
    "composite4": rule_composite,
    "ridge_fwd5": rule_ridge_forecast,
}


def part_b(panel: pd.DataFrame, preds: dict[str, pd.Series], ledger: Path) -> pd.DataFrame:
    f = features(panel)
    pred = pd.DataFrame(preds).reindex(panel.index)  # NaN before OOS_START → flat
    bundle = {"close": panel[[TICKER]], "feat": f, "pred": pred}
    n_trials = len(RULES)
    rows = []
    for fee in (10.0, 25.0):
        for tag, fn in RULES.items():
            res = run_experiment(
                fn,
                bundle,
                family="vix_etn_timing",
                lookback=63,
                holding=1,
                n_trials=n_trials,
                ledger_root=ledger,
                exp_id=f"e2e_vix_etn_{tag}_fee{int(fee)}",
                fee_bps=fee,
                periods_per_year=252,
            )
            oos = res.detail["oos_returns"]
            bd = regime_breakdown(oos)
            row = {
                "rule": tag,
                "fee_bps": fee,
                "verdict": res.verdict,
                "sharpe": res.sharpe,
                "max_dd": res.detail.get("max_dd", np.nan),
                "ann_ret": float(oos.mean() * 252),
                "n_days": len(oos),
            }
            for rg in ("covid_2020", "hike_2022"):
                if rg in bd.index:
                    row[f"{rg}_ret"] = bd.loc[rg, "total_return"]
            gates = [g for g in res.gates if g.severity.name != "OK"] if res.gates else []
            row["failed_gates"] = ";".join(g.name for g in gates)
            rows.append(row)
    return pd.DataFrame(rows)


# ----------------------------------------------------------------------------- main


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", type=Path, default=Path("research/data_cache/vix_etn"))
    ap.add_argument("--ledger", type=Path, default=Path("research/ledger"))
    ap.add_argument("--out", type=Path, default=Path("research/logs/vix_predictability"))
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    panel = _panel(args.cache)
    print(f"panel: {len(panel)} days {panel.index[0].date()} -> {panel.index[-1].date()}")
    print("series start:", {c: str(panel[c].first_valid_index().date()) for c in panel.columns})

    ic, oos, preds = part_a(panel)
    pd.set_option("display.width", 200)
    print("\n=== A1. full-sample Spearman IC (feature @t vs forward log change) ===")
    print(ic.round(3).to_string())
    print(f"\n=== A2. expanding-window ridge, OOS from {OOS_START}, monthly refit, embargo=h ===")
    print(oos.round(3).to_string())
    ic.to_csv(args.out / "ic_table.csv")
    oos.to_csv(args.out / "oos_r2.csv")

    print("\n=== B. tradable rules on VIXY through run_experiment (family vix_etn_timing) ===")
    res = part_b(panel, preds, args.ledger)
    print(res.round(3).to_string(index=False))
    res.to_csv(args.out / "rules.csv", index=False)


if __name__ == "__main__":
    main()
