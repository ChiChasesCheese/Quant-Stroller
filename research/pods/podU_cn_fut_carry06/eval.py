"""pod U -- CN commodity futures cross-sectional term-structure carry, 2006+ (qs-2ytu.2).

ONE pre-registered arm (``README.md`` is the pre-registration, committed before any real-data
run): rank the commodity lineages by the settle-based annualised slope between their two
largest-OI holdable contracts, long the most backwardated third / short the most contangoed
third, monthly, gross 1. Family ``cn_fut_carry`` continues: k = 14 inherited + 1 = **15**,
passed with ``use_ledger_trials=False``.

Data: per-contract files only, through :func:`quant.data.crossasset.cn_futures_contracts`
(never the 8888/9999 vendor splices -- podR run 1 died on that leak).

Run on fornax (data host)::

    FORNAX_DIR=workspace/zc/pods-run-podU_cn_fut_carry06 scripts/pod_fleet.sh run podU_cn_fut_carry06

Local offline controls (positive + negative synthetic market)::

    uv run python research/pods/podU_cn_fut_carry06/eval.py --synthetic
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from carry_curve import (
    CarryBookCost,
    LineageCurve,
    apply_limit_locks,
    build_lineage,
    cs_thirds_ls,
    hold_every,
    sane_band_halfwidth,
)

from quant.backtest.engine import VectorEngine
from quant.backtest.metrics import compute_metrics
from quant.core.financing import CarryConvention
from quant.data.crossasset import cn_futures_contracts
from quant.data.quality import Severity, audit_universe
from quant.experiment.harness import run_experiment
from quant.experiment.splits import purged_embargo_split
from quant.experiment.stats import breakeven_sharpe

HERE = Path(__file__).resolve().parent
LEDGER = HERE / "ledger"  # pod scratch ledger; the PM promotes rows into the canonical ledger

# ------------------------------------------------------------------ pre-registered (README) -----
FAMILY = "cn_fut_carry"
ARM = "xs_carry_settle"
N_TRIALS = 15  # 14 inherited (cn_fut_carry + carrymom + xsmom + podK arms) + this one arm
N_INHERITED = 14
N_FOLDS = 5
PPY = 243  # CN futures sessions / year
START = "2006-01-04"  # fixed; 2005 only warms up the trailing liquidity median
HOLDING = 21  # monthly rebalance, anchored at the panel's first row
LOOKBACK = 250  # longest trailing window feeding the signal (liquidity median)
SMOOTH = 5  # carry = 5-session mean of daily readings (min 3)
SMOOTH_MIN = 3
LIQ_WINDOW = 250
LIQ_MIN_PERIODS = 120
MIN_MONEY = 1e8  # ¥1亿 trailing-median daily lineage turnover
MIN_NAMES = 6
COMMISSION_BPS = 1.5  # per leg, exchange fee + broker add-on
TICKS = 1.0  # slippage per leg
ADMIT_BREAKEVEN = 0.753  # breakeven_sharpe(15, 20.6y)
ADMIT_FLOOR = 0.603
TICKET_2015_FLOOR = 0.46
MAX_ABS_CORR_EW = 0.4
REGIME_SPLIT = "2016-01-01"


# ------------------------------------------------------------------------------------ helpers ---
def _sharpe(r: pd.Series) -> float:
    r = r.dropna()
    if len(r) < 20 or float(r.std()) == 0.0:
        return float("nan")
    return float(compute_metrics((1 + r).cumprod(), periods_per_year=PPY).sharpe)


def _ann(r: pd.Series) -> dict[str, float]:
    r = r.dropna()
    if len(r) < 20:
        return {"sharpe": float("nan"), "ann_ret": float("nan"), "ann_vol": float("nan")}
    return {
        "sharpe": _sharpe(r),
        "ann_ret": float(r.mean() * PPY),
        "ann_vol": float(r.std() * np.sqrt(PPY)),
    }


def _r(x: float, nd: int = 4) -> float | None:
    return None if x is None or not np.isfinite(x) else round(float(x), nd)


# ------------------------------------------------------------------------------ bundle build ---
def _exchange_halfwidths(long: pd.DataFrame) -> dict[str, dict[int, float]]:
    """Median sane stated limit half-width per (exchange, year) -- the band-rebuild fallback."""
    hw = sane_band_halfwidth(long)
    f = pd.DataFrame({"exch": long["exch"], "y": long["date"].dt.year, "hw": hw}).dropna()
    out: dict[str, dict[int, float]] = {}
    for (ex, y), v in f.groupby(["exch", "y"])["hw"]:
        out.setdefault(str(ex), {})[int(y)] = float(v.median())
    return out


def build_bundle(long: pd.DataFrame) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    """Long contract rows -> the (date x lineage) bundle the engine trades + receipts."""
    t0 = time.time()
    exch_hw = _exchange_halfwidths(long)
    curves: dict[str, LineageCurve] = {}
    exch_of: dict[str, str] = {}
    for lin, rows in long.groupby("lineage", sort=True):
        ex = str(rows["exch"].mode().iloc[0])
        c = build_lineage(rows, exch_halfwidth=exch_hw.get(ex))
        if c.price.notna().sum() < 60:
            continue
        curves[str(lin)] = c
        exch_of[str(lin)] = ex
    print(f"lineages built: {len(curves)} ({time.time() - t0:.0f}s)", flush=True)

    cal = pd.DatetimeIndex(sorted(set().union(*[set(c.price.index) for c in curves.values()])))

    def panel(get: Any, *, ffill_span: bool = False) -> pd.DataFrame:
        cols = {}
        for k, c in curves.items():
            s = get(c).reindex(cal)
            if ffill_span:
                live = c.price.reindex(cal)
                span = live.ffill().notna() & live.bfill().notna()
                s = s.ffill().where(span)
            cols[k] = s
        return pd.DataFrame(cols, index=cal)

    price = panel(lambda c: c.price, ffill_span=True)
    carry_daily = panel(lambda c: c.carry)
    money = panel(lambda c: c.money)
    # trailing liquidity on each lineage's OWN sessions, then aligned to the calendar
    liq = pd.DataFrame(
        {
            k: (
                c.money.fillna(0.0).rolling(LIQ_WINDOW, min_periods=LIQ_MIN_PERIODS).median()
                >= MIN_MONEY
            ).reindex(cal)
            for k, c in curves.items()
        },
        index=cal,
    )
    carry_s = carry_daily.rolling(SMOOTH, min_periods=SMOOTH_MIN).mean()
    bundle_full = {
        "close": price,
        "volume": money,
        "carry_s": carry_s,
        "liquid": liq.astype(float),
        "lock_up": panel(lambda c: c.lock_up.astype(float)),
        "lock_dn": panel(lambda c: c.lock_dn.astype(float)),
        "roll": panel(lambda c: c.roll).fillna(0.0),
        "tick_bps": panel(lambda c: c.tick_bps).ffill().bfill(),
    }
    start = pd.Timestamp(START, tz="UTC")
    bundle = {k: v.loc[v.index >= start] for k, v in bundle_full.items()}
    bundle["close"] = bundle["close"].dropna(how="all", axis=1)
    cols = list(bundle["close"].columns)
    bundle = {k: v.reindex(columns=cols) for k, v in bundle.items()}

    years = bundle["close"].index.year
    rankable = bundle["carry_s"].shift(1).where(bundle["liquid"].shift(1) > 0).notna().sum(axis=1)
    diag: dict[str, Any] = {
        "span": [str(bundle["close"].index.min().date()), str(bundle["close"].index.max().date())],
        "n_sessions": len(bundle["close"]),
        "n_lineages": len(cols),
        "lineages": {k: exch_of[k] for k in cols},
        "rankable_names_per_year_mean": {
            str(y): round(float(v), 1) for y, v in rankable.groupby(years).mean().items()
        },
        "rolls_total": int(sum(curves[k].n_rolls for k in cols)),
        "rolls_per_lineage_year": round(
            float(bundle["roll"].sum().sum()) / max(len(cols), 1) / (len(years) / PPY), 2
        ),
        "filled_gap_sessions": {k: curves[k].n_filled_gaps for k in cols},
        "band_rows": int(sum(c.n_band_rows for c in curves.values())),
        "band_rebuilt_rows": int(sum(c.n_band_rebuilt for c in curves.values())),
        "band_rebuilt_pre2016_share_by_exch": _rebuild_share(long),
        "carry_pairs_discarded_unit_artefact": int(
            sum(c.n_carry_discarded for c in curves.values())
        ),
        "lock_days_up": int((bundle["lock_up"] > 0).sum().sum()),
        "lock_days_dn": int((bundle["lock_dn"] > 0).sum().sum()),
        "tick_bps_median": _r(float(np.nanmedian(bundle["tick_bps"].to_numpy())), 3),
        "carry_median_ann": _r(float(np.nanmedian(bundle["carry_s"].to_numpy())), 4),
        "carry_xs_iqr_median": _r(
            float(
                (
                    bundle["carry_s"].quantile(0.75, axis=1)
                    - bundle["carry_s"].quantile(0.25, axis=1)
                ).median()
            ),
            4,
        ),
    }
    return bundle, diag


def _rebuild_share(long: pd.DataFrame) -> dict[str, float]:
    pre = long.loc[long["date"] < pd.Timestamp("2016-01-01", tz="UTC")]
    if pre.empty:
        return {}
    bad = sane_band_halfwidth(pre).isna()
    return {str(k): round(float(v), 4) for k, v in bad.groupby(pre["exch"]).mean().items()}


# ------------------------------------------------------------------------------------ signal ---
def make_signal() -> Any:
    def sig(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        # information through d-1 only: carry and liquidity shifted one session
        score = b["carry_s"].shift(1)
        score = score.where((b["liquid"].shift(1) > 0) & b["close"].shift(1).notna())
        target = hold_every(cs_thirds_ls(score, min_names=MIN_NAMES), HOLDING)
        w, _ = apply_limit_locks(target, b["lock_up"] > 0, b["lock_dn"] > 0)
        return w

    return sig


def _full_path(
    sig: Any, bundle: dict[str, pd.DataFrame], cost: CarryBookCost | None
) -> tuple[pd.Series, pd.DataFrame]:
    """Report-only full-sample path of the SAME fixed rule (no parameter is fitted)."""
    w = sig(bundle).shift(1).fillna(0.0)
    rets = bundle["close"].pct_change(fill_method=None)
    dw = w.diff()
    dw.iloc[0] = w.iloc[0]
    dw = dw.abs().fillna(0.0)
    c = cost.cost(dw, bundle) if cost is not None else pd.Series(0.0, index=w.index)
    return (w * rets).sum(axis=1) - c, w


# -------------------------------------------------------------------------------------- run ----
def evaluate(bundle: dict[str, pd.DataFrame], label: str) -> dict[str, Any]:
    sig = make_signal()
    cost1 = CarryBookCost(sig, commission_bps=COMMISSION_BPS, ticks=TICKS)
    cost2 = CarryBookCost(sig, commission_bps=2 * COMMISSION_BPS, ticks=2 * TICKS)
    cols = list(bundle["close"].columns)
    carry_conv = CarryConvention(
        legs=dict.fromkeys(cols, "excess_return"),
        sources={
            "rate": "none: futures P&L is an excess return; idle collateral interest NOT credited",
            "legs": "within-contract settle-to-settle returns, OI-rolled, ratio back-adjusted",
        },
    )
    t0 = time.time()
    res = run_experiment(
        sig,
        bundle,
        family=FAMILY,
        stack="alpha",
        lookback=LOOKBACK,
        holding=HOLDING,
        n_trials=N_TRIALS,
        n_folds=N_FOLDS,
        periods_per_year=PPY,
        cost_model=cost1,
        cost_scenario="central",
        market=None,  # no commodity-futures market yaml: cn.stock physics would be wrong
        construct=None,  # limit-lock rule is applied inside the signal (README)
        carry=carry_conv,
        ledger_root=LEDGER,
        use_ledger_trials=False,  # the honest inherited count is passed explicitly
        exp_id=f"podU_{ARM}_{label}",
    )
    print(f"run_experiment: {res.verdict} sharpe={res.sharpe:.3f} ({time.time() - t0:.0f}s)")
    oos: pd.Series = res.detail["oos_returns"]
    embargo = max(LOOKBACK, HOLDING)
    index = pd.DatetimeIndex(bundle["close"].index)
    folds = []
    for _tr, test in purged_embargo_split(index, n_folds=N_FOLDS, embargo=embargo):
        r = oos.reindex(test)
        folds.append({"start": str(test.min().date()), "end": str(test.max().date()), **_ann(r)})
    fold_sr = [f["sharpe"] for f in folds]

    eng = VectorEngine()
    r2, _, _ = eng.oos_returns(sig, bundle, n_folds=N_FOLDS, embargo=embargo, cost_model=cost2)
    r0, w_oos, _ = eng.oos_returns(sig, bundle, n_folds=N_FOLDS, embargo=embargo, fee=0.0)

    full, w_full = _full_path(sig, bundle, cost1)
    full_gross, _ = _full_path(sig, bundle, None)
    split = pd.Timestamp(REGIME_SPLIT, tz="UTC")
    pre, post = full.loc[full.index < split], full.loc[full.index >= split]
    since2015 = full.loc[full.index >= pd.Timestamp("2015-01-01", tz="UTC")]
    per_year = {str(y): _r(_sharpe(v), 3) for y, v in full.groupby(full.index.year)}

    rets = bundle["close"].pct_change(fill_method=None)
    liq = (bundle["liquid"].shift(1) > 0) & bundle["close"].shift(1).notna()
    ew_w = liq.astype(float).div(liq.sum(axis=1).replace(0, np.nan), axis=0).shift(1)
    ew = (ew_w * rets).sum(axis=1)
    common = oos.dropna().index.intersection(ew.index)
    corr_ew = float(oos.reindex(common).corr(ew.reindex(common)))

    _, blocked = apply_limit_locks(
        hold_every(
            cs_thirds_ls(
                bundle["carry_s"]
                .shift(1)
                .where((bundle["liquid"].shift(1) > 0) & bundle["close"].shift(1).notna()),
                min_names=MIN_NAMES,
            ),
            HOLDING,
        ),
        bundle["lock_up"] > 0,
        bundle["lock_dn"] > 0,
    )
    long_leg = w_full.gt(0)
    short_leg = w_full.lt(0)
    cs = bundle["carry_s"].shift(2)  # the carry the held book was formed on
    carry_spread = (cs.where(long_leg).mean(axis=1) - cs.where(short_leg).mean(axis=1)).dropna()

    dsr = next((g for g in res.gates if g.name == "deflated_sharpe"), None)
    dsr_p = float(dsr.detail.get("prob", float("nan"))) if dsr is not None else float("nan")
    n_oos = int(oos.dropna().shape[0])
    sharpe = float(res.sharpe)
    worst = float(np.nanmin(fold_sr)) if np.isfinite(fold_sr).any() else float("nan")
    s2 = _sharpe(r2)
    crit = {
        "P1_harness_verdict_PASS": res.verdict == "PASS",
        "P2_oos_sharpe_ge_0.753": bool(sharpe >= ADMIT_BREAKEVEN),
        "P3_worst_fold_ge_0": bool(np.isfinite(worst) and worst >= 0),
        "P4_2x_cost_ge_0.603": bool(np.isfinite(s2) and s2 >= ADMIT_FLOOR),
        "P5_regimes_both_positive": bool(_sharpe(pre) > 0 and _sharpe(post) > 0),
        "P6_full_path_2015plus_ge_0.46": bool(_sharpe(since2015) >= TICKET_2015_FLOOR),
        "P7_abs_corr_ew_lt_0.4": bool(np.isfinite(corr_ew) and abs(corr_ew) < MAX_ABS_CORR_EW),
    }
    failed = [k for k, v in crit.items() if not v]
    verdict = "PASS" if not failed else "REJECT"
    gates = [
        {"name": g.name, "severity": g.severity.value, "message": g.message} for g in res.gates
    ]
    death = _death_cause(failed, res, sharpe, n_oos, dsr_p, worst, s2, pre, post, since2015)
    return {
        "arm": ARM,
        "verdict": verdict,
        "verdict_label": (
            "research PASS — NOT confirmed (execution gate blocked: no commodity-futures market "
            "yaml / instrument_spec)"
            if verdict == "PASS"
            else "REJECT"
        ),
        "death_cause": death,
        "criteria": crit,
        "failed_criteria": failed,
        "harness_verdict": res.verdict,
        "gates": gates,
        "sharpe_5f_oos_net": _r(sharpe),
        "dsr_prob_k15": _r(dsr_p),
        "oos_span": [str(oos.dropna().index.min().date()), str(oos.dropna().index.max().date())],
        "oos_n_bars": n_oos,
        "breakeven_sharpe_k15_oos_window": _r(
            breakeven_sharpe(N_TRIALS, n_oos, periods_per_year=PPY), 3
        ),
        "breakeven_sharpe_k15_admission_20p6y": ADMIT_BREAKEVEN,
        "folds": [{k: (_r(v) if isinstance(v, float) else v) for k, v in f.items()} for f in folds],
        "per_fold_oos_sharpe": [_r(x) for x in fold_sr],
        "worst_fold": _r(worst),
        "sharpe_2x_cost": _r(s2),
        "sharpe_gross_no_cost_oos": _r(_sharpe(r0)),
        "max_dd_oos": _r(float(res.detail.get("max_dd", float("nan")))),
        "oos_ann": {k: _r(v) for k, v in _ann(oos).items()},
        "full_path_net": {k: _r(v) for k, v in _ann(full).items()},
        "full_path_gross": {k: _r(v) for k, v in _ann(full_gross).items()},
        "regime_2006_2015_net": {k: _r(v) for k, v in _ann(pre).items()},
        "regime_2016_end_net": {k: _r(v) for k, v in _ann(post).items()},
        "full_path_2015_end_net": {k: _r(v) for k, v in _ann(since2015).items()},
        "per_year_full_path_net_sharpe": per_year,
        "corr_vs_ew_long_commodities": _r(corr_ew),
        "turnover_per_bar_oos": _r(float(w_oos.diff().abs().sum(axis=1).mean())),
        "limit_lock_blocked_orders": int(blocked),
        "carry_spread_long_minus_short_ann_median": _r(float(carry_spread.median())),
        "cost": {
            "commission_bps_per_leg": COMMISSION_BPS,
            "ticks_per_leg": TICKS,
            "roll_legs": 2,
            "x2": {"commission_bps_per_leg": 2 * COMMISSION_BPS, "ticks_per_leg": 2 * TICKS},
        },
    }


def _death_cause(
    failed: list[str],
    res: Any,
    sharpe: float,
    n_oos: int,
    dsr_p: float,
    worst: float,
    s2: float,
    pre: pd.Series,
    post: pd.Series,
    since2015: pd.Series,
) -> str | None:
    if not failed:
        return None
    parts: list[str] = []
    if "P1_harness_verdict_PASS" in failed:
        bad = [g.name for g in res.gates if g.severity is Severity.FAIL]
        be = breakeven_sharpe(N_TRIALS, n_oos, periods_per_year=PPY)
        parts.append(
            f"harness {res.verdict} on {bad}: OOS net Sharpe {sharpe:.2f} vs DSR breakeven "
            f"{be:.2f} at k={N_TRIALS} over {n_oos / PPY:.1f}y OOS (dsr p={dsr_p:.2f})"
        )
    if "P2_oos_sharpe_ge_0.753" in failed:
        parts.append(f"OOS net Sharpe {sharpe:.2f} < admission breakeven {ADMIT_BREAKEVEN}")
    if "P3_worst_fold_ge_0" in failed:
        parts.append(f"worst fold {worst:.2f} < 0")
    if "P4_2x_cost_ge_0.603" in failed:
        parts.append(f"2x cost Sharpe {s2:.2f} < floor {ADMIT_FLOOR}")
    if "P5_regimes_both_positive" in failed:
        parts.append(f"regime split 2006-15 {_sharpe(pre):.2f} / 2016+ {_sharpe(post):.2f}")
    if "P6_full_path_2015plus_ge_0.46" in failed:
        parts.append(f"2015+ full-path Sharpe {_sharpe(since2015):.2f} < {TICKET_2015_FLOOR}")
    if "P7_abs_corr_ew_lt_0.4" in failed:
        parts.append("disguised commodity beta (|corr EW| >= 0.4)")
    return "; ".join(parts)


def _audit(bundle: dict[str, pd.DataFrame]) -> dict[str, Any]:
    close = bundle["close"]
    frames = {}
    for c in close.columns:
        s = close[c].dropna()
        if len(s) < 60:
            continue
        frames[f"cn.futures.{c}"] = pd.DataFrame(
            {
                "ts": s.index,
                "open": s.to_numpy(),
                "high": s.to_numpy(),
                "low": s.to_numpy(),
                "close": s.to_numpy(),
                "volume": bundle["volume"][c].reindex(s.index).fillna(1.0).to_numpy(),
            }
        )
    reports, basket = audit_universe(frames)
    return {
        "n_symbols": len(reports),
        "n_fail": int(sum(1 for r in reports if r.worst is Severity.FAIL)),
        "n_warn": int(sum(1 for r in reports if r.worst is Severity.WARN)),
        "fail_detail": [
            {
                "symbol": r.symbol,
                "checks": [c.message for c in r.checks if c.severity is Severity.FAIL],
            }
            for r in reports
            if r.worst is Severity.FAIL
        ],
        "basket": [
            {"name": c.name, "severity": c.severity.value, "message": c.message} for c in basket
        ],
    }


# -------------------------------------------------------------------------------- synthetic ----
def synthetic_contracts(*, premium: bool, seed: int = 11) -> pd.DataFrame:
    """A synthetic commodity complex in the ``cn_futures_contracts()`` schema.

    ``premium=True``  (positive control): spot is a driftless walk, futures sit at
    ``S·exp(-slope·ttm)`` -> a backwardated contract earns its slope as it converges (the carry
    premium). ``premium=False`` (negative control): spot drifts at ``-slope`` so every futures
    price is a martingale (expectations hypothesis) -> the curve carries no premium.
    Exercises: odd-month ladders, zero-volume deferred months, a ME->MA re-code, a lineage
    dying mid-sample, ZCE-style placeholder limit bands, and limit-locked sessions.
    """
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2005-01-03", "2019-12-31", tz="UTC")
    n = len(dates)
    lineages = [f"S{i:02d}" for i in range(16)]
    rows: list[pd.DataFrame] = []
    for li, lin in enumerate(lineages):
        mu = rng.normal(0.0, 0.12)
        sl = np.zeros(n)
        sl[0] = mu
        for t in range(1, n):
            sl[t] = mu + 0.995 * (sl[t - 1] - mu) + rng.normal(0.0, 0.01)
        drift = np.zeros(n) if premium else -sl
        logs = np.cumsum(drift / 252 + rng.normal(0.0, 0.012, n))
        spot = 3000.0 * (1 + 0.2 * li) * np.exp(logs)
        exch = "XZCE" if li % 3 == 0 else ("XDCE" if li % 3 == 1 else "XSGE")
        tick = 1.0
        months = pd.date_range("2005-01-01", "2021-01-01", freq="2MS")
        for m in months:
            expiry = pd.Timestamp(m.year, m.month, 15, tz="UTC")
            ttm = (expiry - dates).days.to_numpy(dtype=float)
            live = (ttm > 0) & (ttm < 360)
            if lin == "S15":
                live &= dates < pd.Timestamp("2010-06-30", tz="UTC")
            if live.sum() < 30:
                continue
            var = lin
            if lin == "S00":  # re-code: old code before 2009, new after; same lineage
                var = "ME" if expiry < pd.Timestamp("2009-07-01", tz="UTC") else "MA"
            settle = np.round(spot * np.exp(-sl * ttm / 365.0) / tick) * tick
            settle = np.where(live, settle, np.nan)
            oi = np.where(live, 4e5 * np.exp(-(((ttm - 80.0) / 60.0) ** 2)) + 50.0, np.nan)
            vol = np.where(live, oi * 0.3, np.nan)
            vol = np.where(live & (ttm > 300), 0.0, vol)  # thin deferred months: zero volume
            pre_close = np.concatenate([[np.nan], settle[:-1]])
            close = np.round(settle * (1 + rng.normal(0, 0.0005, n)) / tick) * tick
            hw = 0.05
            hi_l = pre_close * (1 + hw)
            lo_l = pre_close * (1 - hw)
            lockday = live & (rng.random(n) < 0.004)
            close = np.where(lockday, np.floor(hi_l / tick) * tick, close)
            if exch == "XZCE":  # placeholder bands on a slice of rows (rebuild path)
                ph = rng.random(n) < 0.05
                hi_l = np.where(ph, 1.073741824e9, hi_l)
                lo_l = np.where(ph, 1.0, lo_l)
            code = f"{var}{expiry.year % 100:02d}{expiry.month:02d}.{exch}"
            df = pd.DataFrame(
                {
                    "date": dates,
                    "code": code,
                    "variety": var,
                    "lineage": "MA" if lin == "S00" else lin,
                    "exch": exch,
                    "expiry": pd.Timestamp(expiry.date()),
                    "open": close,
                    "high": np.maximum(close, settle),
                    "low": np.minimum(close, settle),
                    "close": close,
                    "volume": vol,
                    "money": np.where(live, vol * settle * 10.0, np.nan),
                    "open_interest": oi,
                    "high_limit": hi_l,
                    "low_limit": lo_l,
                    "pre_close": pre_close,
                    "settle": settle,
                }
            )
            rows.append(df.loc[live])
    out = pd.concat(rows, ignore_index=True)
    return out


def _selfcheck_roll_gap() -> dict[str, Any]:
    """A roll between two contracts 20% apart must NOT be booked as a return."""
    dates = pd.bdate_range("2010-01-04", periods=60, tz="UTC")
    rows = []
    for code, lvl, exp, oi_peak in (
        ("XX1003.XSGE", 100.0, "2010-03-15", 10),
        ("XX1005.XSGE", 120.0, "2010-05-15", 40),
    ):
        n = len(dates)
        oi = np.linspace(100, 10, n) if oi_peak == 10 else np.linspace(10, 300, n)
        settle = lvl * np.ones(n)
        rows.append(
            pd.DataFrame(
                {
                    "date": dates,
                    "code": code,
                    "variety": "XX",
                    "lineage": "XX",
                    "exch": "XSGE",
                    "expiry": pd.Timestamp(exp),
                    "open": settle,
                    "high": settle,
                    "low": settle,
                    "close": settle,
                    "volume": 100.0,
                    "money": 1e9,
                    "open_interest": oi,
                    "high_limit": settle * 1.05,
                    "low_limit": settle * 0.95,
                    "pre_close": settle,
                    "settle": settle,
                }
            )
        )
    c = build_lineage(pd.concat(rows, ignore_index=True))
    max_abs = float(c.ret.abs().max())
    assert c.n_rolls >= 1, "the toy must roll"
    assert max_abs < 1e-12, f"roll gap leaked into returns: {max_abs}"
    carry_sign = float(np.sign(np.nanmedian(c.carry.to_numpy())))
    assert carry_sign < 0, "near 100 vs far 120 is contango -> negative carry"
    return {"n_rolls": c.n_rolls, "max_abs_booked_return": max_abs, "carry_sign": carry_sign}


# ------------------------------------------------------------------------------------- main ----
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true", help="offline controls, no fornax")
    args = ap.parse_args()

    result: dict[str, Any] = {
        "pod": "podU_cn_fut_carry06",
        "ticket": "qs-2ytu.2",
        "family": FAMILY,
        "arm": ARM,
        "stack": "alpha",
        "market": "cn.futures commodities (no market yaml; costs + limit-lock passed explicitly)",
        "n_trials": N_TRIALS,
        "n_trials_inherited": N_INHERITED,
        "n_trials_charged_this_pod": 1,
        "pre_registration": "research/pods/podU_cn_fut_carry06/README.md",
    }
    if args.synthetic:
        result["selfcheck_roll_gap"] = _selfcheck_roll_gap()
        controls = {}
        for name, premium in (("positive_control", True), ("negative_control", False)):
            long = synthetic_contracts(premium=premium)
            bundle, diag = build_bundle(long)
            r = evaluate(bundle, f"synthetic_{name}")
            r["diagnostics"] = diag
            controls[name] = r
            print(
                f"== {name}: sharpe={r['sharpe_5f_oos_net']} 2x={r['sharpe_2x_cost']} "
                f"worst={r['worst_fold']} dsr={r['dsr_prob_k15']} -> {r['verdict']}",
                flush=True,
            )
        pos, neg = controls["positive_control"], controls["negative_control"]
        result["controls"] = controls
        result["controls_ok"] = bool(
            (pos["sharpe_5f_oos_net"] or 0) > 0.5
            and abs(neg["sharpe_5f_oos_net"] or 0) < abs(pos["sharpe_5f_oos_net"] or 0) / 2
            and neg["verdict"] == "REJECT"
        )
        result["verdict"] = "SYNTHETIC (controls only — not evidence)"
        out = HERE / "results_synthetic.json"
    else:
        try:
            t0 = time.time()
            long = cn_futures_contracts()
        except FileNotFoundError as exc:
            print(f"{exc} -- run on fornax; use --synthetic locally.")
            return
        for k in ("code", "variety", "lineage", "exch"):
            long[k] = long[k].astype("category")
        print(
            f"contracts loaded: {long['code'].nunique()} ({len(long):,} rows, {time.time() - t0:.0f}s)",
            flush=True,
        )
        long = long.astype({k: "object" for k in ("code", "variety", "lineage", "exch")})
        bundle, diag = build_bundle(long)
        del long
        print(
            f"panel: {diag['n_lineages']} lineages x {diag['n_sessions']} sessions {diag['span']}",
            flush=True,
        )
        r = evaluate(bundle, "cn_futures")
        result.update(r)
        result["diagnostics"] = diag
        result["audit_universe"] = _audit(bundle)
        out = HERE / "results_cn_futures.json"
        print(
            f"== {ARM}: sharpe={r['sharpe_5f_oos_net']} folds={r['per_fold_oos_sharpe']} "
            f"2x={r['sharpe_2x_cost']} dsr={r['dsr_prob_k15']} pre={r['regime_2006_2015_net']} "
            f"post={r['regime_2016_end_net']} -> {r['verdict']} ({r['death_cause']})",
            flush=True,
        )
    out.write_text(json.dumps(result, indent=2, default=str))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
