"""Pod AC — pension/balanced-fund month-end rebalancing BREADTH, pooled across US/UK/CA/DE.

Pre-registration: ``README.md`` in this directory (committed before any real-data run). The
admission step (``correlation_study.py`` -> ``results_correlation_study.json``) ran first and
computed correlations only; no international Sharpe was seen before this run.

Mechanism (Harvey-Mazzoleni-Melone 2025, NBER w33554; podZ #743): fixed-weight equity/bond
holders rebalance on a calendar in the last week of the month, so the sign of the
month-to-date equity-minus-bond drift predicts the direction of their flow. podZ found it on the
US alone (OOS net 0.55, REJECT on a 0.0095 miss of its bar). Every developed market has the same
holders (UK DB/DC schemes, Canadian pensions, German Spezialfonds/insurers), so this pod pools
the SAME rule over four markets, each on its own exchange calendar, equal notional.

ONE arm (``pooled_eqbond_me5_sign_dm4``), family ``pension_rebal``, ``n_trials = 3`` (podZ's
trial + the pre-registered FX-fix slot + this pool; ``use_ledger_trials=False``). The equity-only
month-to-date reversal book is a pre-registered CONTROL, never a candidate: it is evaluated on the
engine with no ledger row, and if it beats the drift book the verdict is REJECT ("reversal, not
rebalancing").

Data, legs, calendars and the signal live in ``breadth.py`` (shared with the study).

Run on fornax::

    FORNAX_DIR=workspace/zc/pods-run-podAC scripts/pod_fleet.sh run podAC_pension_breadth

Offline smoke (positive, reversal-only, calendar-only and noise controls on the real gate path)::

    uv run python research/pods/podAC_pension_breadth/eval.py --synthetic
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from breadth import MARKETS as MARKET_SPECS
from breadth import (
    PRIMARY,
    bond_col,
    build_panel,
    calendar_sessions,
    eq_col,
    pooled_weights,
    sessions_from_month_end,
    union_panel,
    window_events,
)
from breadth import SIGNAL_K as SIG_K

from quant.backtest.engine import VectorEngine
from quant.backtest.metrics import compute_metrics
from quant.core.clock import realized_periods_per_year
from quant.core.cost_model import cost_bps
from quant.data.quality import Severity, audit_bars
from quant.experiment.harness import run_experiment
from quant.experiment.stats import breakeven_sharpe

FAMILY = "pension_rebal"
STACK = "alpha"
ARM = "pooled_eqbond_me5_sign_dm4"
HERE = Path(__file__).resolve().parent
LEDGER = HERE / "ledger"  # pod-local scratch ledger; the PM promotes rows
MARKET = "us.stock"  # cost profile + structure; see README "Instrument and cost"
COST_SCENARIO = "central"
N_FOLDS = 5

# --- pre-registered configuration (README) — nothing below is swept ------------------------
START = "1996-03-01"  # EWU (UK equity leg) starts 1996-03-18 and binds; nothing spliced earlier
LOOKBACK = 30  # sessions one signal needs (> one month); embargo = max(30, 5)
HOLDING = 5
REGIME_SPLIT = "2008-01-01"
EX_US = ("UK", "CA", "DE")

# --- trial accounting + bars ----------------------------------------------------------------
N_TRIALS = 3  # podZ trial 1 + pre-registered FX-fix slot (not run) + this pooled book
ADMIT_BREAKEVEN = 0.454  # breakeven_sharpe(3, 30.3y) — PM tick-5 admission note
ADMIT_FLOOR = 0.304  # admission floor at 30.3y
WORST_FOLD_FLOOR = -0.5
MIN_COV_SHARE = 0.5


# ================================================================================ signals ==
def rebal_signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """The pooled drift-signed book: per market, short EQ / long BOND after an equity-led month
    (and the reverse), weight rows k = 5..1 of that market's calendar, each market 1/4."""
    return pooled_weights(bundle["close"], PRIMARY)


def control_signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Pre-registered CONTROL: the same book signed by the equity-only month-to-date return."""
    return pooled_weights(bundle["close"], PRIMARY, control=True)


def ex_us_signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """P8: the pool without the (already-seen) US sleeve, UK/CA/DE at 1/3 each."""
    return pooled_weights(bundle["close"], EX_US)


def _single(m: str) -> Any:
    def fn(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return pooled_weights(bundle["close"], (m,))

    return fn


# ============================================================================== synthetic ==
def synthetic_bundle(*, effect: str, seed: int = 14) -> dict[str, pd.DataFrame]:
    """Four markets on their real calendars 1996-03-18 -> 2026-06-30, one common equity factor.

    ``effect``:
    * ``"rebal"`` — the mechanism: in each market's last five sessions the spread moves AGAINST
      the month-to-date equity-minus-BOND drift (20 bp/day x sign, 80% equity / 20% bond);
    * ``"reversal"`` — the competing story: the same move keyed on the equity-only MTD sign.
      The drift book still earns (the signs agree ~88% of months); P7 must reject it;
    * ``"calendar"`` — no sign information: equities drift up all month and fall
      unconditionally in the window. P5 must reject it;
    * ``"none"`` — noise.
    """
    rng = np.random.default_rng(seed)
    lo, hi = pd.Timestamp("1996-03-18"), pd.Timestamp("2026-06-30")
    cal_sess = {m: calendar_sessions(MARKET_SPECS[m].calendar) for m in PRIMARY}
    cal_sess = {m: s[(s >= lo) & (s <= hi)] for m, s in cal_sess.items()}
    all_dates = pd.DatetimeIndex(sorted(set().union(*[set(s) for s in cal_sess.values()])))
    g = pd.Series(rng.normal(0.0, 1.0, len(all_dates)), index=all_dates)
    frames: dict[str, pd.DataFrame] = {}
    for m in PRIMARY:
        sess = cal_sess[m]
        n = len(sess)
        k = sessions_from_month_end(sess, MARKET_SPECS[m].calendar).to_numpy()
        month = sess.to_period("M")
        window = k <= 4
        mu = 0.0025 if effect == "calendar" else 0.0003
        re = mu + 0.011 * (0.75 * g.reindex(sess).to_numpy() + 0.66 * rng.normal(0.0, 1.0, n))
        rb = rng.normal(0.0002, 0.0045, n) - 0.04 * re
        if effect in ("rebal", "reversal"):
            rel = np.log1p(re) - (np.log1p(rb) if effect == "rebal" else 0.0)
            by_m = pd.Series(np.where(k >= SIG_K, rel, 0.0), index=month).groupby(level=0).sum()
            sgn = np.sign(by_m.reindex(month).to_numpy())
            re = re - np.where(window, 0.0020 * sgn, 0.0) * 0.8
            rb = rb + np.where(window, 0.0020 * sgn, 0.0) * 0.2
        if effect == "calendar":
            re = np.where(window, re - 0.0025 - 0.0030, re)
        frames[m] = pd.DataFrame(
            {eq_col(m): 100 * np.cumprod(1 + re), bond_col(m): 100 * np.cumprod(1 + rb)},
            index=sess,
        )
    return {"close": union_panel(frames)}


# ============================================================================== evaluation ==
def _sharpe(r: pd.Series, ppy: int) -> float:
    r = r.dropna()
    if len(r) < 20 or float(r.std()) == 0.0:
        return float("nan")
    return float(compute_metrics((1 + r).cumprod(), periods_per_year=ppy).sharpe)


def _ann(r: pd.Series, ppy: int) -> dict[str, float]:
    r = r.dropna()
    return {
        "sharpe": _sharpe(r, ppy),
        "ann_return": float(r.mean() * ppy) if len(r) else float("nan"),
        "ann_vol": float(r.std() * np.sqrt(ppy)) if len(r) > 1 else float("nan"),
        "years": len(r) / ppy,
    }


def _r(x: float | None, nd: int = 4) -> float | None:
    if x is None or not np.isfinite(x):
        return None
    return round(float(x), nd)


def _full_path(close: pd.DataFrame, w: pd.DataFrame, fee_frac: float) -> pd.Series:
    """The fixed rule on the whole sample (report-only; never enters the DSR). Same one-bar lag
    and turnover cost as the engine."""
    wl = w.shift(1).fillna(0.0)
    rets = close.pct_change(fill_method=None).fillna(0.0)
    dw = wl.diff().abs()
    dw.iloc[0] = wl.iloc[0].abs()
    return (wl * rets).sum(axis=1) - dw.sum(axis=1) * fee_frac


def stacked_events(close: pd.DataFrame, since: str | None = None) -> pd.DataFrame:
    """Per (market, month) gross events, stacked across the four markets."""
    parts = []
    for m in PRIMARY:
        e = window_events(close, m)
        e["market"] = m
        if since is not None:
            e = e[e.index >= pd.Period(since[:7], freq="M")]
        parts.append(e)
    return pd.concat(parts)


def calendar_decomposition(ev: pd.DataFrame) -> dict[str, Any]:
    """``mean(s*x) = mean(s)*mean(x) + cov(s, x)`` over stacked market-month events (gross).

    Plus the P7a reversal-vs-rebalancing test: the drift book's mean P&L on the months where
    the drift sign and the equity-only MTD sign DISAGREE (there the two books are opposite)."""
    ev = ev[(ev["s"] != 0) & ev["x"].notna()]
    n = len(ev)
    if n < 24:
        return {"n_events": n}
    s, x = ev["s"], ev["x"]
    sx = s * x
    mean_sx = float(sx.mean())
    cov = float(mean_sx - s.mean() * x.mean())
    dis = ev[ev["s"] != ev["s_ctrl"]]
    dsx = dis["s"] * dis["x"]
    q = pd.qcut(ev["drift"], 5, labels=False, duplicates="drop")
    return {
        "n_events": n,
        "unconditional_window_spread_mean_bp": _r(float(x.mean()) * 1e4, 2),
        "unconditional_window_spread_t": _r(float(x.mean() / (x.std(ddof=1) / np.sqrt(n))), 2),
        "share_events_equity_led": _r(float((s < 0).mean()), 3),
        "strategy_mean_bp_per_event_gross": _r(mean_sx * 1e4, 2),
        "strategy_t_gross": _r(float(mean_sx / (sx.std(ddof=1) / np.sqrt(n))), 2),
        "calendar_term_bp": _r(float(s.mean() * x.mean()) * 1e4, 2),
        "sign_cov_term_bp": _r(cov * 1e4, 2),
        "cov_share": _r(cov / mean_sx, 3) if mean_sx != 0 else None,
        "equity_leg_bp": _r(float((s * ev["x_eq"]).mean()) * 1e4, 2),
        "bond_leg_bp": _r(float((-s * ev["x_bond"]).mean()) * 1e4, 2),
        "disagreement_events": len(dis),
        "disagreement_drift_book_mean_bp": _r(float(dsx.mean()) * 1e4, 2) if len(dis) else None,
        "disagreement_drift_book_t": (
            _r(float(dsx.mean() / (dsx.std(ddof=1) / np.sqrt(len(dis)))), 2)
            if len(dis) > 2
            else None
        ),
        "control_book_mean_bp_per_event_gross": _r(float((ev["s_ctrl"] * x).mean()) * 1e4, 2),
        "window_spread_bp_by_drift_quintile": {
            str(int(g)): _r(float(v) * 1e4, 2) for g, v in x.groupby(q).mean().items()
        },
        "by_market_strategy_mean_bp": {
            str(mk): _r(float((g["s"] * g["x"]).mean()) * 1e4, 2) for mk, g in ev.groupby("market")
        },
    }


def evaluate(bundle: dict[str, pd.DataFrame], label: str, ledger: Path) -> dict[str, Any]:
    close = bundle["close"]
    ppy = realized_periods_per_year(pd.DatetimeIndex(close.index))
    fee_bps = cost_bps(MARKET, COST_SCENARIO)
    t0 = time.time()
    res = run_experiment(
        rebal_signal,
        bundle,
        family=FAMILY,
        stack=STACK,
        arm="strategy",
        lookback=LOOKBACK,
        holding=HOLDING,
        n_trials=N_TRIALS,
        n_folds=N_FOLDS,
        periods_per_year=ppy,
        cost_scenario=COST_SCENARIO,
        market=MARKET,
        # no price limits / lot 1 / shortable on the index-futures implementation; the harness
        # appends us.stock's own MarketStructure enforcement after any caller construct and
        # there is no venue limit panel, so the CN ``limit_aware_construct`` has nothing to do.
        construct=None,
        ledger_root=ledger,
        use_ledger_trials=False,  # inherited count passed explicitly (k = 3)
        exp_id=f"podAC_{ARM}_{label}",
    )
    print(f"run_experiment: {res.verdict} sharpe={res.sharpe:.3f} ({time.time() - t0:.0f}s)")
    oos: pd.Series = res.detail["oos_returns"]
    oos_start = str(oos.dropna().index.min().date())
    folds_obj = res.detail.get("folds")
    folds: list[dict[str, Any]] = []
    if folds_obj is not None:
        for (a, b), _sh in zip(folds_obj.spans, folds_obj.sharpes, strict=True):
            folds.append({"start": str(a.date()), "end": str(b.date()), **_ann(oos.loc[a:b], ppy)})
    fold_sr = [f["sharpe"] for f in folds]
    worst = float(np.nanmin(fold_sr)) if fold_sr and np.isfinite(fold_sr).any() else float("nan")

    eng = VectorEngine()
    embargo = max(LOOKBACK, HOLDING)

    def _oos(fn: Any, fee: float) -> tuple[pd.Series, pd.DataFrame]:
        r, w, _ = eng.oos_returns(fn, bundle, n_folds=N_FOLDS, embargo=embargo, fee=fee)
        return r, w

    r2, _ = _oos(rebal_signal, 2 * fee_bps / 1e4)
    r1, w_oos = _oos(rebal_signal, fee_bps / 1e4)
    r0, _ = _oos(rebal_signal, 0.0)
    rc, _ = _oos(control_signal, fee_bps / 1e4)
    rx, _ = _oos(ex_us_signal, fee_bps / 1e4)
    s2, s_ctrl, s_exus = _sharpe(r2, ppy), _sharpe(rc, ppy), _sharpe(rx, ppy)

    w_full = rebal_signal(bundle)
    full = _full_path(close, w_full, fee_bps / 1e4)
    full_gross = _full_path(close, w_full, 0.0)
    full_ctrl = _full_path(close, control_signal(bundle), fee_bps / 1e4)
    split = pd.Timestamp(REGIME_SPLIT, tz="UTC")
    pre, post = full.loc[full.index < split], full.loc[full.index >= split]
    per_year = {str(y): _r(_sharpe(v, ppy), 3) for y, v in full.groupby(full.index.year)}
    cal_full = calendar_decomposition(stacked_events(close))
    cal_oos = calendar_decomposition(stacked_events(close, since=oos_start))
    per_market: dict[str, Any] = {}
    for m in PRIMARY:
        rm, _ = _oos(_single(m), fee_bps / 1e4)
        fm = _full_path(close, pooled_weights(close, (m,)), fee_bps / 1e4)
        per_market[m] = {
            "oos_net_sharpe": _r(_sharpe(rm, ppy)),
            "full_path_net_sharpe": _r(_sharpe(fm, ppy)),
            "pre_2008_net_sharpe": _r(_sharpe(fm.loc[fm.index < split], ppy)),
            "post_2008_net_sharpe": _r(_sharpe(fm.loc[fm.index >= split], ppy)),
        }
    eq_rets = close[[eq_col(m) for m in PRIMARY]].pct_change(fill_method=None).mean(axis=1)
    common = oos.dropna().index
    corr_eq = float(oos.reindex(common).corr(eq_rets.reindex(common)))

    dsr = next((g for g in res.gates if g.name == "deflated_sharpe"), None)
    dsr_p = float(dsr.detail.get("prob", float("nan"))) if dsr is not None else float("nan")
    n_oos = int(oos.dropna().shape[0])
    sharpe = float(res.sharpe)
    cov_share = cal_full.get("cov_share")
    cov_term = cal_full.get("sign_cov_term_bp")
    dis_mean = cal_full.get("disagreement_drift_book_mean_bp")
    crit = {
        "P1_harness_verdict_PASS": res.verdict == "PASS",
        "P2_oos_sharpe_ge_0.454": bool(sharpe >= ADMIT_BREAKEVEN),
        "P3_worst_fold_ge_-0.5": bool(np.isfinite(worst) and worst >= WORST_FOLD_FLOOR),
        "P4_2x_cost_ge_0.304": bool(np.isfinite(s2) and s2 >= ADMIT_FLOOR),
        "P5_sign_not_calendar": bool(
            cov_term is not None
            and cov_term > 0
            and cov_share is not None
            and cov_share >= MIN_COV_SHARE
        ),
        "P6_regimes_both_positive": bool(_sharpe(pre, ppy) > 0 and _sharpe(post, ppy) > 0),
        "P7a_disagreement_months_drift_book_positive": bool(dis_mean is not None and dis_mean > 0),
        "P7b_oos_drift_book_beats_equity_only_control": bool(
            np.isfinite(sharpe) and np.isfinite(s_ctrl) and sharpe > s_ctrl
        ),
        "P8_ex_us_pool_oos_positive": bool(np.isfinite(s_exus) and s_exus > 0),
    }
    failed = [k for k, v in crit.items() if not v]
    verdict = "PASS" if not failed else "REJECT"
    be_oos = breakeven_sharpe(N_TRIALS, n_oos, periods_per_year=ppy)
    return {
        "arm": ARM,
        "verdict": verdict,
        "verdict_label": (
            "research PASS — NOT confirmed (execution gate not run: needs book_e2e on index "
            "and govt-bond futures)"
            if verdict == "PASS"
            else "REJECT"
        ),
        "death_cause": _death_cause(
            failed, res, sharpe, n_oos, ppy, dsr_p, worst, s2, s_ctrl, s_exus, pre, post, cal_full
        ),
        "criteria": crit,
        "failed_criteria": failed,
        "harness_verdict": res.verdict,
        "gates": [
            {"name": g.name, "severity": g.severity.value, "message": g.message} for g in res.gates
        ],
        "periods_per_year_realised": ppy,
        "sharpe_5f_oos_net": _r(sharpe),
        "dsr_prob_k3": _r(dsr_p),
        "oos_span": [oos_start, str(oos.dropna().index.max().date())],
        "oos_n_bars": n_oos,
        "oos_years": _r(n_oos / ppy, 2),
        "breakeven_sharpe_k3_oos_window": _r(be_oos, 3),
        "breakeven_sharpe_k3_admission_30y": ADMIT_BREAKEVEN,
        "folds": [{k: (_r(v) if isinstance(v, float) else v) for k, v in f.items()} for f in folds],
        "per_fold_oos_sharpe": [_r(x) for x in fold_sr],
        "worst_fold": _r(worst),
        "sharpe_oos_engine_1x_recheck": _r(_sharpe(r1, ppy)),
        "sharpe_2x_cost": _r(s2),
        "sharpe_gross_no_cost_oos": _r(_sharpe(r0, ppy)),
        "control_equity_only_oos_net_sharpe": _r(s_ctrl),
        "control_equity_only_full_path_net": {k: _r(v) for k, v in _ann(full_ctrl, ppy).items()},
        "ex_us_pool_oos_net_sharpe": _r(s_exus),
        "per_market": per_market,
        "max_dd_oos": _r(float(res.detail.get("max_dd", float("nan")))),
        "oos_ann": {k: _r(v) for k, v in _ann(oos, ppy).items()},
        "corr_oos_vs_ew_equities": _r(corr_eq),
        "turnover_sides_per_year_oos": _r(float(w_oos.diff().abs().sum(axis=1).mean()) * ppy, 1),
        "full_path_net": {k: _r(v) for k, v in _ann(full, ppy).items()},
        "full_path_gross": {k: _r(v) for k, v in _ann(full_gross, ppy).items()},
        "regime_pre_2008_net": {k: _r(v) for k, v in _ann(pre, ppy).items()},
        "regime_2008_end_net": {k: _r(v) for k, v in _ann(post, ppy).items()},
        "per_year_full_path_net_sharpe": per_year,
        "calendar_check_full_path": cal_full,
        "calendar_check_oos": cal_oos,
        "exposure_share_of_rows_full_path": _r(float((w_full.abs().sum(axis=1) > 0).mean()), 3),
        "cost": {
            "market": MARKET,
            "scenario": COST_SCENARIO,
            "one_way_bps_per_leg": fee_bps,
            "x2_one_way_bps_per_leg": 2 * fee_bps,
        },
    }


def _death_cause(
    failed: list[str],
    res: Any,
    sharpe: float,
    n_oos: int,
    ppy: int,
    dsr_p: float,
    worst: float,
    s2: float,
    s_ctrl: float,
    s_exus: float,
    pre: pd.Series,
    post: pd.Series,
    cal: dict[str, Any],
) -> str | None:
    if not failed:
        return None
    parts: list[str] = []
    if "P1_harness_verdict_PASS" in failed:
        bad = [g.name for g in res.gates if g.severity is Severity.FAIL]
        be = breakeven_sharpe(N_TRIALS, n_oos, periods_per_year=ppy)
        parts.append(
            f"harness {res.verdict} on {bad}: OOS net Sharpe {sharpe:.2f} vs DSR breakeven "
            f"{be:.2f} at k={N_TRIALS} over {n_oos / ppy:.1f}y OOS (dsr p={dsr_p:.2f})"
        )
    if "P2_oos_sharpe_ge_0.454" in failed:
        parts.append(f"OOS net Sharpe {sharpe:.2f} < admission breakeven {ADMIT_BREAKEVEN}")
    if "P3_worst_fold_ge_-0.5" in failed:
        parts.append(f"worst fold {worst:.2f} < {WORST_FOLD_FLOOR}")
    if "P4_2x_cost_ge_0.304" in failed:
        parts.append(f"2x cost Sharpe {s2:.2f} < floor {ADMIT_FLOOR}")
    if "P5_sign_not_calendar" in failed:
        parts.append(
            f"sign-vs-calendar: cov term {cal.get('sign_cov_term_bp')} bp, share "
            f"{cal.get('cov_share')} (need > 0 and >= {MIN_COV_SHARE})"
        )
    if "P6_regimes_both_positive" in failed:
        parts.append(
            f"regime split pre-2008 {_sharpe(pre, ppy):.2f} / 2008+ {_sharpe(post, ppy):.2f}"
        )
    if "P7a_disagreement_months_drift_book_positive" in failed:
        parts.append(
            f"reversal, not rebalancing: drift book {cal.get('disagreement_drift_book_mean_bp')} "
            f"bp/event on the {cal.get('disagreement_events')} drift-vs-equity disagreement events"
        )
    if "P7b_oos_drift_book_beats_equity_only_control" in failed:
        parts.append(
            f"reversal, not rebalancing: equity-only control OOS {s_ctrl:.2f} >= drift book "
            f"{sharpe:.2f}"
        )
    if "P8_ex_us_pool_oos_positive" in failed:
        parts.append(f"no breadth: ex-US pool OOS net Sharpe {s_exus:.2f} <= 0")
    return "; ".join(parts)


def _audit(bundle: dict[str, pd.DataFrame]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for col in bundle["close"].columns:
        s = bundle["close"][col].dropna()
        df = pd.DataFrame(
            {
                "ts": s.index,
                "open": s.to_numpy(),
                "high": s.to_numpy(),
                "low": s.to_numpy(),
                "close": s.to_numpy(),
                "volume": 1.0,
            }
        )
        rep = audit_bars(df)
        out[col] = {
            "worst": rep.worst.value,
            "checks": [
                {"name": c.name, "severity": c.severity.value, "message": c.message}
                for c in rep.checks
                if c.severity is not Severity.OK
            ],
        }
    return out


# =================================================================================== main ==
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--synthetic", action="store_true", help="offline controls, no fornax")
    args = ap.parse_args(argv)
    result: dict[str, Any] = {
        "pod": "podAC_pension_breadth",
        "ticket": "qs-2ytu.14",
        "family": FAMILY,
        "arm": ARM,
        "stack": STACK,
        "market": MARKET,
        "markets_pooled": list(PRIMARY),
        "n_trials": N_TRIALS,
        "n_trials_new_this_pod": 1,
        "n_trials_run_this_pod": 1,
        "control": "equity-only MTD reversal — pre-registered falsification check, no ledger row",
        "pre_registration": "research/pods/podAC_pension_breadth/README.md",
        "admission_study": "research/pods/podAC_pension_breadth/results_correlation_study.json",
    }
    if args.synthetic:
        tmp = Path(tempfile.mkdtemp(prefix="podAC_synth_"))
        controls: dict[str, Any] = {}
        for name, eff in (
            ("positive_control", "rebal"),
            ("negative_control_reversal_only", "reversal"),
            ("negative_control_calendar_only", "calendar"),
            ("negative_control_noise", "none"),
        ):
            r = evaluate(synthetic_bundle(effect=eff), f"synthetic_{name}", tmp / "ledger")
            controls[name] = r
            print(
                f"== {name}: sharpe={r['sharpe_5f_oos_net']} ctrl="
                f"{r['control_equity_only_oos_net_sharpe']} exUS={r['ex_us_pool_oos_net_sharpe']} "
                f"2x={r['sharpe_2x_cost']} dsr={r['dsr_prob_k3']} failed={r['failed_criteria']} "
                f"-> {r['verdict']}",
                flush=True,
            )
        pos = controls["positive_control"]
        rev = controls["negative_control_reversal_only"]
        cal = controls["negative_control_calendar_only"]
        noise = controls["negative_control_noise"]
        result["controls"] = controls
        result["controls_ok"] = bool(
            pos["verdict"] == "PASS"
            # the reversal-only world makes the drift book money; only P7 can catch it
            and rev["verdict"] == "REJECT"
            and (rev["sharpe_5f_oos_net"] or 0) > 0
            and not rev["criteria"]["P7a_disagreement_months_drift_book_positive"]
            and not rev["criteria"]["P7b_oos_drift_book_beats_equity_only_control"]
            and cal["verdict"] == "REJECT"
            and not cal["criteria"]["P5_sign_not_calendar"]
            and (cal["calendar_check_full_path"]["strategy_mean_bp_per_event_gross"] or 0) > 0
            and noise["verdict"] == "REJECT"
        )
        result["verdict"] = "SYNTHETIC (controls only — not evidence)"
        out = HERE / "results_synthetic.json"
    else:
        try:
            close, diag = build_panel(PRIMARY, START)
        except FileNotFoundError as exc:
            print(f"{exc} -- run on fornax; use --synthetic locally.")
            return 1
        bundle = {"close": close}
        print(f"panel: {diag['panel']}", flush=True)
        result["diagnostics"] = diag
        result["audit_bars"] = _audit(bundle)
        r = evaluate(bundle, "dm4_pooled", LEDGER)
        result.update(r)
        out = HERE / "results_dm4_pooled.json"
        print(
            f"== {ARM}: sharpe={r['sharpe_5f_oos_net']} folds={r['per_fold_oos_sharpe']} "
            f"2x={r['sharpe_2x_cost']} dsr={r['dsr_prob_k3']} ctrl="
            f"{r['control_equity_only_oos_net_sharpe']} exUS={r['ex_us_pool_oos_net_sharpe']} "
            f"per_market={r['per_market']} -> {r['verdict']} ({r['death_cause']})",
            flush=True,
        )
    out.write_text(json.dumps(result, indent=2, default=str))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
