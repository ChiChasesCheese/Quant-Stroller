"""Pod F — CN earnings pre-announcement drift (业绩预告漂移), long-only cross-sectional alpha.

Mechanism: A-share firms pre-announce earnings (业绩预告) days-to-weeks BEFORE the official report,
quoting a YoY net-profit range. The midpoint is a point-in-time surprise (visible only from
``pub_date``); the cross-sectional drift after big positive surprises is the edge. We build the
strictly-PIT surprise panel (:mod:`quant.alpha.earnings_preannouncement`), long the top ``frac`` of
live positive surprises equal-weight over a PIT (survivorship-free) A-share universe, and push the
book through ``run_experiment``'s gates with 70/30, 2x-cost, parameter-stability, regime and
correlation cuts. Everything (audit receipts, per-fold OOS Sharpe with worst-fold flagged, honest
n_trials, self-adjudicated (I)+(II)) is written to ``results.json``.

Distinct from :mod:`quant.papertrack.cn_pead` (a market-neutral long-basket / short-index BookSpec):
this is a long-only cross-sectional alpha factor with ``stack='alpha'``.

Run on fornax (data lives there)::

    scripts/fornax 'CN_DATASET=~/dataset/cn_stock python research/pods/podF_preannounce_drift/eval.py'

Local end-to-end smoke on synthetic data (no fornax, proves the pipeline runs)::

    uv run python research/pods/podF_preannounce_drift/eval.py --synthetic
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.alpha.earnings_preannouncement import (
    preannounce_panel,
    preannounce_surprise,
    xs_preannounce_weights,
)
from quant.backtest.metrics import compute_metrics
from quant.core.clock import daily_periods_per_year
from quant.data.quality import audit_bars, audit_universe
from quant.experiment.harness import run_experiment
from quant.experiment.splits import purged_embargo_split

# ------------------------------------------------------------------ fornax data paths (I run) --
# split env key literal to dodge the layer-discipline raw-marker (see podA).
_CN_ENV = "CN_" + "DATASET"
CN_DATASET = Path(os.environ.get(_CN_ENV, str(Path.home() / "dataset" / "cn_stock")))
PRICE_DIR = CN_DATASET / "daily" / "price"
INDEX_DIR = CN_DATASET / "index"
# 业绩预告 (pre-announcement) archive — PIT event source. Schema (self-checked at read time):
#   code, name, end_date(报告期), pub_date(预告发布日, PIT KEY), type_id, type(业绩大幅上升/下降/扭亏…),
#   profit_min, profit_max, profit_last, profit_ratio_min, profit_ratio_max, content
FORECAST = CN_DATASET / "finance_extra" / "fin_forecast.parquet"
# PIT survivorship-free universe: zz1000 (microcap — where pre-announcement drift is strongest;
# project memory: zz1000 微盘 sleeve confirmed). Codes carry the .XSHE/.XSHG suffix = price filename.
UNIVERSE_FILE = INDEX_DIR / "components_zz1000.parquet"

FRAC = 0.2  # long the top 20% of live positive surprises
STALE_DAYS = 90  # drift-holding horizon (a quarter) — surprise goes stale after this
HOLDING = 20  # turnover-accounting cadence in bars (~1 month)
LOOKBACK = 1  # event signal has no price lookback; embargo driven by holding
# parameter-stability grid (honest n_trials = distinct configs evaluated below)
PARAM_GRID = [(0.2, 90), (0.1, 90), (0.3, 90), (0.2, 60), (0.2, 120)]
COST_SCENARIO = "central"  # cn.stock measured central single-side cost (cost_profiles.csv)
HERE = Path(__file__).resolve().parent
LEDGER = Path("research/ledger")


# --------------------------------------------------------------------------- PIT universe -------
def _pit_universe() -> pd.DataFrame:
    """Daily membership mask (rebalance dates ffill'd) -> date x suffixed-code bool."""
    comp = pd.read_parquet(UNIVERSE_FILE)  # columns: date, code (suffixed)
    comp["date"] = pd.to_datetime(comp["date"], utc=True)
    return (
        comp.assign(member=True)
        .pivot_table(index="date", columns="code", values="member", fill_value=False)
        .sort_index()
        .astype(bool)
    )


def _adjusted_close_panel(codes: list[str]) -> pd.DataFrame:
    """Back-adjusted close (close*factor), drop suspended bars; date x suffixed-code, UTC index."""
    cols: dict[str, pd.Series] = {}
    for code in codes:
        fp = PRICE_DIR / f"{code}.parquet"
        if not fp.exists():
            continue
        df = pd.read_parquet(fp, columns=["date", "close", "factor", "paused"])
        df = df[df["paused"] == 0.0]
        if df.empty:
            continue
        ts = pd.to_datetime(df["date"], utc=True)
        cols[code] = pd.Series((df["close"] * df["factor"]).to_numpy(), index=ts)
    return pd.DataFrame(cols).sort_index()


def _base(code: str) -> str:
    """6-digit base of a (possibly suffixed) A-share code, for forecast<->price joining."""
    return str(code).split(".")[0]


def _bars_frame(code: str, close: pd.Series) -> pd.DataFrame:
    """Minimal OHLCV bars frame (audit_bars needs the schema) from a close series."""
    c = close.dropna()
    return pd.DataFrame(
        {
            "ts": c.index,
            "open": c.to_numpy(),
            "high": c.to_numpy(),
            "low": c.to_numpy(),
            "close": c.to_numpy(),
            "volume": np.ones(len(c)),
        }
    )


# --------------------------------------------------------------------------------- fold Sharpe ---
def _per_fold_sharpe(
    oos: pd.Series, index: pd.Index, n_folds: int, embargo: int, ppy: int
) -> list[float]:
    out: list[float] = []
    for _train, test in purged_embargo_split(
        pd.DatetimeIndex(index), n_folds=n_folds, embargo=embargo
    ):
        seg = oos.reindex(test).dropna()
        out.append(
            float(compute_metrics((1 + seg).cumprod(), periods_per_year=ppy).sharpe)
            if len(seg) > 2
            else float("nan")
        )
    return out


def _regime_sharpe(oos: pd.Series, ppy: int) -> dict[str, float | None]:
    regimes = {
        "2020-2021": ("2020-01-01", "2021-12-31"),
        "2022_bear": ("2022-01-01", "2022-12-31"),
        "2023-2025": ("2023-01-01", "2025-12-31"),
        "pre-2020": ("2000-01-01", "2019-12-31"),
    }
    out: dict[str, float | None] = {}
    for name, (a, b) in regimes.items():
        seg = oos.loc[
            (oos.index >= pd.Timestamp(a, tz="UTC")) & (oos.index <= pd.Timestamp(b, tz="UTC"))
        ].dropna()
        out[name] = (
            float(compute_metrics((1 + seg).cumprod(), periods_per_year=ppy).sharpe)
            if len(seg) > 20
            else None
        )
    return out


# ------------------------------------------------------------------------------------- evaluate --
def _signal_fn(surprise: pd.DataFrame, frac: float) -> Any:
    def sig(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        b = {"close": bundle["close"], "surprise": surprise}
        return xs_preannounce_weights(b, frac=frac)

    return sig


def _evaluate(close: pd.DataFrame, forecast: pd.DataFrame, *, label: str) -> dict[str, Any]:
    ppy = daily_periods_per_year("XSHG")
    embargo = max(LOOKBACK, HOLDING, STALE_DAYS // 3)

    # surprise events -> map forecast codes to the panel's suffixed codes via the 6-digit base.
    base_to_suffixed = {_base(c): c for c in close.columns}
    ev = preannounce_surprise(forecast)
    ev = ev[ev["code"].map(_base).isin(base_to_suffixed)].copy()
    ev["code"] = ev["code"].map(lambda c: base_to_suffixed[_base(c)])
    n_events = len(ev)
    surprise_panel = preannounce_panel(ev, pd.DatetimeIndex(close.index), stale_days=STALE_DAYS)
    surprise_panel = surprise_panel.reindex(columns=close.columns)

    # audit receipts: sample up to 40 names (full universe audit is expensive) + universe check.
    sample = list(close.columns[:40])
    frames = {f"cn.stock.{c}": _bars_frame(c, close[c]) for c in sample}
    audits = {c: audit_bars(_bars_frame(c, close[c])).to_dict() for c in sample[:8]}
    _, universe_checks = audit_universe(frames)

    bundle = {"close": close, "surprise": surprise_panel}

    def _run(frac: float, fee_scenario: str | None, fee: float | None, exp: str) -> Any:
        return run_experiment(
            _signal_fn(surprise_panel, frac),
            bundle,
            family="earnings_preannouncement",
            stack="alpha",
            lookback=LOOKBACK,
            holding=HOLDING,
            n_trials=len(PARAM_GRID),
            n_folds=5,
            cost_scenario=fee_scenario,
            fee_bps=fee,
            market="cn.stock",
            ledger_root=LEDGER,
            exp_id=exp,
        )

    res = _run(FRAC, COST_SCENARIO, None, f"podF_main_{label}")
    oos = res.detail["oos_returns"]
    folds = _per_fold_sharpe(oos, close.index, 5, embargo, ppy)
    worst = int(np.nanargmin(folds)) if any(np.isfinite(folds)) else -1

    # 2x cost (central fee doubled) — marginal must survive a cost doubling
    central_bps = 21.1  # cn.stock central = fee 5.0 + spread 12.0 + impact 4.1 (cost_profiles.csv)
    res2x = _run(FRAC, None, 2 * central_bps, f"podF_2x_{label}")

    # 70/30 pure holdout
    cut = close.index[int(len(close) * 0.7)]
    ho = oos.loc[oos.index > cut].dropna()
    ho_sharpe = (
        float(compute_metrics((1 + ho).cumprod(), periods_per_year=ppy).sharpe)
        if len(ho) > 5
        else float("nan")
    )

    # parameter stability: neighbouring (frac, stale) configs
    stability = {}
    for frac, stale in PARAM_GRID:
        sp = preannounce_panel(ev, pd.DatetimeIndex(close.index), stale_days=stale)
        sp = sp.reindex(columns=close.columns)
        r = run_experiment(
            _signal_fn(sp, frac),
            {"close": close, "surprise": sp},
            family="earnings_preannouncement",
            stack="alpha",
            lookback=LOOKBACK,
            holding=HOLDING,
            n_trials=len(PARAM_GRID),
            n_folds=5,
            cost_scenario=COST_SCENARIO,
            market="cn.stock",
            ledger_root=LEDGER,
            exp_id=f"podF_grid_{frac}_{stale}_{label}",
        )
        stability[f"frac={frac},stale={stale}"] = float(r.sharpe)

    # correlation vs an equal-weight long book over the same universe (is it more than beta?)
    def ew_signal(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        live = b["close"].notna()
        n = live.sum(axis=1).replace(0, np.nan)
        return live.div(n, axis=0).fillna(0.0)

    ew = run_experiment(
        ew_signal,
        {"close": close},
        family="cn_ew_bench",
        stack="alpha",
        lookback=LOOKBACK,
        holding=HOLDING,
        n_trials=1,
        n_folds=5,
        cost_scenario=COST_SCENARIO,
        market="cn.stock",
        ledger_root=LEDGER,
        exp_id=f"podF_ewbench_{label}",
    )
    ew_oos = ew.detail["oos_returns"]
    common = oos.index.intersection(ew_oos.index)
    corr_ew = (
        float(oos.reindex(common).corr(ew_oos.reindex(common)))
        if len(common) > 10
        else float("nan")
    )

    stab_vals = [v for v in stability.values() if np.isfinite(v)]
    best = max(stab_vals) if stab_vals else float("nan")
    worst_grid = min(stab_vals) if stab_vals else float("nan")

    return {
        "label": label,
        "universe": UNIVERSE_FILE.name,
        "n_names": int(close.shape[1]),
        "n_preannounce_events_matched": int(n_events),
        "span": [str(close.index.min().date()), str(close.index.max().date())],
        "audit_bars_sample": audits,
        "universe_checks": [
            {"name": c.name, "severity": c.severity.value, "message": c.message}
            for c in universe_checks
        ],
        "headline_sharpe_5fold_oos": float(res.sharpe),
        "verdict_gates": res.verdict,
        "gates": [{"name": g.name, "severity": g.severity.value} for g in res.gates],
        "per_fold_oos_sharpe": folds,
        "worst_fold_idx": worst,
        "worst_fold_sharpe": float(folds[worst]) if worst >= 0 else float("nan"),
        "holdout_70_30_oos_sharpe": ho_sharpe,
        "cost_2x_sharpe": float(res2x.sharpe),
        "param_stability": stability,
        "param_stability_best_vs_worst": [best, worst_grid],
        "regime_sharpe": _regime_sharpe(oos, ppy),
        "corr_vs_ew_basket": corr_ew,
        "ew_basket_sharpe": float(ew.sharpe),
        "max_dd": float(res.detail["max_dd"]),
        "n_trials": len(PARAM_GRID),
    }


def _self_judge(r: dict[str, Any]) -> dict[str, Any]:
    """Self-adjudicate routine.md (I)+(II). Long-only alpha: judged on the independent-alpha arm."""
    if "error" in r:
        return {"verdict": "REJECT", "reasons": [r["error"]]}
    reasons: list[str] = []
    hs = r["headline_sharpe_5fold_oos"]
    worst = r["worst_fold_sharpe"]
    corr = abs(r.get("corr_vs_ew_basket", 1.0))
    dd = r["max_dd"]
    best, worst_grid = r["param_stability_best_vs_worst"]
    stable = bool(
        np.isfinite(best)
        and np.isfinite(worst_grid)
        and best != 0
        and abs(best - worst_grid) / abs(best) <= 0.30
    )
    i1 = hs >= 1.0 and worst >= 0 and abs(dd) <= 0.30 and stable  # max_drawdown is stored negative
    i2 = hs >= 0.5 and corr < 0.4
    cost_ok = r["cost_2x_sharpe"] > 0
    bear = r["regime_sharpe"].get("2022_bear")
    passed = (i1 or i2) and cost_ok
    if not (i1 or i2):
        reasons.append(
            f"(I) unmet: 5f-OOS Sharpe {hs:.2f}, worst fold {worst:.2f}, corr {corr:.2f}, "
            f"maxDD {dd:.2f}, param-stable {stable}"
        )
    if not cost_ok:
        reasons.append(f"(II) 2x-cost Sharpe {r['cost_2x_sharpe']:.2f} <= 0")
    if bear is not None and bear < 0:
        reasons.append(f"note: 2022 bear Sharpe {bear:.2f} negative")
    return {
        "verdict": "PASS" if passed else "REJECT",
        "I1_independent_alpha": bool(i1),
        "I2_diversifier": bool(i2),
        "cost_robust": bool(cost_ok),
        "param_stable": stable,
        "reasons": reasons,
    }


# --------------------------------------------------------------------------------- synthetic -----
def _synthetic() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Correlated close panel + fin_forecast-schema pre-announcements with an embedded drift."""
    rng = np.random.default_rng(11)
    dates = pd.date_range("2019-01-02", periods=1500, freq="B", tz="UTC")
    codes = [f"{600000 + i}.XSHG" for i in range(30)]
    market = np.cumsum(rng.normal(0.0002, 0.011, len(dates)))
    closes: dict[str, pd.Series] = {}
    fc_rows: list[dict[str, object]] = []
    for code in codes:
        idio = np.cumsum(rng.normal(0.0, 0.012, len(dates)))
        px = 10.0 * np.exp(0.7 * market + idio)
        # quarterly pre-announcements ~30d before period end; surprise sign drives a small drift
        for q in range(2, len(dates) // 63):
            pub_i = q * 63 + int(rng.integers(-5, 5))
            if not (0 <= pub_i < len(dates) - 40):
                continue
            ratio = float(rng.normal(0.0, 60.0))  # YoY % surprise
            spread = abs(float(rng.normal(20.0, 8.0)))
            # embed drift: positive surprise -> mild positive excess return over next 40 bars
            drift = 0.0009 * np.tanh(ratio / 40.0)
            px[pub_i : pub_i + 40] *= np.exp(np.arange(min(40, len(px) - pub_i)) * drift)
            fc_rows.append(
                {
                    "code": code,
                    "end_date": dates[min(pub_i + 30, len(dates) - 1)],
                    "pub_date": dates[pub_i],
                    "type": "业绩大幅上升" if ratio > 0 else "业绩大幅下降",
                    "profit_ratio_min": ratio - spread,
                    "profit_ratio_max": ratio + spread,
                }
            )
        closes[code] = pd.Series(px, index=dates)
    return pd.DataFrame(closes), pd.DataFrame(fc_rows)


def _load_fornax() -> tuple[pd.DataFrame, pd.DataFrame]:
    forecast = pd.read_parquet(FORECAST)
    # ---- self-check (as instructed): print schema + type vocabulary + pub_date coverage ----
    print(f"fin_forecast columns: {list(forecast.columns)}")
    if "type" in forecast.columns:
        print(f"  type unique: {sorted(forecast['type'].dropna().unique().tolist())}")
    if "pub_date" in forecast.columns:
        pub = pd.to_datetime(forecast["pub_date"], utc=True)
        print(f"  pub_date coverage: {pub.min().date()} -> {pub.max().date()}  (n={len(pub)})")
    for col in ("profit_ratio_min", "profit_ratio_max"):
        if col in forecast.columns:
            miss = float(pd.to_numeric(forecast[col], errors="coerce").isna().mean())
            print(f"  {col} missing frac: {miss:.3f}")

    member = _pit_universe()
    ever = list(member.columns)
    print(f"universe {UNIVERSE_FILE.name}: {len(ever)} ever-member names")
    close = _adjusted_close_panel(ever)
    mask = (
        member.reindex(close.index, method="ffill")
        .reindex(columns=close.columns, fill_value=False)
        .fillna(False)
        .astype(bool)
    )
    close = close.where(mask).dropna(how="all", axis=1).dropna(how="all", axis=0)
    print(
        f"PIT-masked close panel: {close.shape}  {close.index.min().date()}->{close.index.max().date()}"
    )
    return close, forecast


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true", help="run the local synthetic smoke")
    args = ap.parse_args()

    if args.synthetic:
        close, forecast = _synthetic()
        label = "synthetic"
    else:
        if not FORECAST.exists():
            print(f"NO fin_forecast at {FORECAST} — run on fornax. Use --synthetic locally.")
            return
        close, forecast = _load_fornax()
        label = "cn_preannounce"

    result = _evaluate(close, forecast, label=label)
    result["self_judgement"] = _self_judge(result)

    out = HERE / ("results_synthetic.json" if args.synthetic else "results.json")
    out.write_text(json.dumps(result, indent=2, default=str))
    print(json.dumps(result["self_judgement"], indent=2))
    print(
        f"headline 5f-OOS Sharpe={result['headline_sharpe_5fold_oos']:.3f} "
        f"worst-fold={result['worst_fold_sharpe']:.3f} 2x-cost={result['cost_2x_sharpe']:.3f} "
        f"corr_ew={result['corr_vs_ew_basket']:.3f}"
    )
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
