"""Pod Z — US pension/balanced-fund month-end rebalancing, drift-signed (qs-2ytu.5).

Pre-registration: ``README.md`` in this directory (committed before any real-data run).

Mechanism (Harvey-Mazzoleni-Melone 2025, NBER w33554): fixed-weight equity/bond holders
(pensions, balanced funds, target-date funds) rebalance on a calendar in the **last week of the
month**. When equities have out-run bonds month-to-date, the fund is overweight equities and
must sell equities / buy bonds into month end; when bonds have out-run, the reverse. The flow is
predictable from the **sign of the month-to-date equity-minus-bond drift** — not from the
calendar alone — so the book is short the equity-minus-bond spread after an equity-led month and
long it after a bond-led one, for the last five sessions of the month, flat otherwise.

ONE arm, family ``pension_rebal`` (new), ``n_trials = 2`` (the admission's k: this arm + the
pre-registered FX 4pm-fix variant, which this pod does NOT run — see README).

Data (fornax raw SOT, read through the data layer only):
* equity leg — ``INDX/SP500TR`` (S&P 500 total return, daily, 1988-01-04 ->) via
  :func:`quant.data.raw.raw_bars`;
* bond leg — a constant-maturity 10-year Treasury total return rebuilt from FRED ``DGS10``
  (H.15 CMT yield, archived in ``raw/fred``) by :func:`quant.data.raw_carry.cmt_total_return`.

Both legs are total returns and the book is equal-notional long/short, so it is self-financing:
the futures implementation (ES vs TY/ZN) earns the same spread (each leg's excess return; the
financing cancels). Cost = the full ``us.stock`` ``central`` profile (2.8 bp one-way) on every
leg's turnover — conservative against ES/ZN's real ~0.5-1 bp.

Run on fornax::

    FORNAX_DIR=workspace/zc/pods-run-podZ_pension_rebal scripts/pod_fleet.sh run podZ_pension_rebal

Offline smoke (positive + calendar-only negative control, every gate on the real code path)::

    uv run python research/pods/podZ_pension_rebal/eval.py --synthetic
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from functools import lru_cache
from pathlib import Path
from typing import Any

import exchange_calendars as xcals
import numpy as np
import pandas as pd

from quant.backtest.engine import VectorEngine
from quant.backtest.metrics import compute_metrics
from quant.core.cost_model import cost_bps
from quant.data.quality import Severity, audit_bars
from quant.experiment.harness import run_experiment
from quant.experiment.stats import breakeven_sharpe

FAMILY = "pension_rebal"
STACK = "alpha"
ARM = "eqbond_me5_sign"
HERE = Path(__file__).resolve().parent
LEDGER = HERE / "ledger"  # pod-local scratch ledger; the PM promotes rows
MARKET = "us.stock"
COST_SCENARIO = "central"
PPY = 252
N_FOLDS = 5

# --- pre-registered configuration (README) — nothing below is swept ------------------------
START = "1988-01-04"  # first SP500TR print; nothing spliced before it
EQ, BOND = "SPX_TR", "UST10_CMT"
SIGNAL_K = 6  # month-to-date drift read at the close of the 7th-to-last session (k = 6)
HOLD_K = (5, 1)  # weight rows k = 5..1 -> after the engine's 1-bar lag: returns of k = 4..0
LOOKBACK = 30  # sessions of history one signal needs (> one month); embargo = max(30, 5)
HOLDING = 5
REGIME_SPLIT = "2008-01-01"

# --- trial accounting + bars ----------------------------------------------------------------
N_TRIALS = 2  # admission k: this arm + the pre-registered (not run) FX 4pm-fix variant
ADMIT_BREAKEVEN = 0.559  # breakeven_sharpe(2, 15y) — the admission bar
ADMIT_FLOOR = 0.409  # admission floor at 15y
WORST_FOLD_FLOOR = -0.5  # ~1 SE below zero for a 3.9y fold of 46 monthly events (README)
MIN_COV_SHARE = 0.5  # >= half the mean P&L must come from the SIGN, not the calendar


# ======================================================================== calendar + signal ==
@lru_cache(maxsize=1)
def _xnys_sessions() -> pd.DatetimeIndex:
    cal = xcals.get_calendar("XNYS", start="1985-01-01")
    return pd.DatetimeIndex(cal.sessions).tz_localize(None).normalize()


def sessions_from_month_end(index: pd.DatetimeIndex) -> pd.Series:
    """For each date, how many XNYS sessions of its month are still to come (0 = month end).

    Read off the exchange calendar — scheduled in advance — not off the data index, so the
    position of a date inside its month does not depend on future bars (truncation-invariant).
    A date that is not an XNYS session maps to ``NaN`` (never traded).
    """
    sess = _xnys_sessions()
    month = sess.to_period("M")
    k = pd.Series(1, index=sess).groupby(month).cumcount(ascending=False)
    naive = index.tz_convert(None) if index.tz is not None else index
    vals = k.reindex(naive.normalize()).to_numpy(dtype=float)
    return pd.Series(vals, index=index, dtype=float)


def month_to_date_drift(close: pd.DataFrame) -> pd.Series:
    """Per month: log(EQ/BOND) drift from the prior month's last close to the k=6 close.

    Uses only closes of the prior month and of sessions with ``k >= SIGNAL_K`` of this month,
    i.e. nothing at or after the entry close (k = 5). Indexed by ``Period[M]``.
    """
    idx = pd.DatetimeIndex(close.index)
    k = sessions_from_month_end(idx)
    rel = np.log(close[EQ]) - np.log(close[BOND])
    month = (idx.tz_convert(None) if idx.tz is not None else idx).to_period("M")
    rel_m = pd.Series(rel.to_numpy(), index=month)
    month_end = rel_m.groupby(level=0).last()  # the month's last close (start of next month)
    sig_px = rel_m[(k >= SIGNAL_K).to_numpy()].groupby(level=0).last()
    # the prior CALENDAR month's last close (a gap month leaves NaN — never a stale start)
    full = pd.period_range(month_end.index.min(), month_end.index.max(), freq="M")
    start_px = month_end.reindex(full).shift(1).reindex(sig_px.index)
    return (sig_px - start_px).rename("drift")


def rebal_signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Short the equity-minus-bond spread after an equity-led month (and vice versa), k=5..1.

    ``w[EQ] = -sign(drift)``, ``w[BOND] = +sign(drift)`` on weight rows k = 5..1 of the month,
    0 elsewhere. The engine lags weights one bar, so the book is entered at the close of k = 5
    and exited at the close of k = 0 (month end): it earns the last five sessions' returns.
    """
    close = bundle["close"]
    idx = pd.DatetimeIndex(close.index)
    k = sessions_from_month_end(idx)
    drift = month_to_date_drift(close)
    month = (idx.tz_convert(None) if idx.tz is not None else idx).to_period("M")
    d = pd.Series(drift.reindex(month).to_numpy(), index=idx)
    active = (k >= HOLD_K[1]) & (k <= HOLD_K[0])
    s = -np.sign(d).where(active, 0.0).fillna(0.0)
    return pd.DataFrame({EQ: s, BOND: -s}, index=idx)


# =========================================================================== data loaders ==
def load_real() -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    from quant.data.raw import raw_bars
    from quant.data.raw_carry import cmt_total_return, fred_daily

    eq = raw_bars("INDX", "SP500TR", basis="adjusted", start=START)
    if eq.empty:
        raise FileNotFoundError("INDX/SP500TR not in the raw zone — run on fornax")
    y = fred_daily("DGS10")
    if y.empty:
        raise FileNotFoundError("raw/fred/DGS10.csv missing — scripts/carry_raw_archive.py")
    eq_close = eq.set_index("ts")["close"].astype(float)
    bond_ret = cmt_total_return(y, maturity_years=10.0)
    bond_lvl = (1.0 + bond_ret.fillna(0.0)).cumprod()
    end = min(eq_close.index.max(), bond_lvl.index.max())
    eq_close = eq_close.loc[:end]
    # bond prints on bond-market days; carry the level onto equity sessions (a bond-holiday
    # equity session books 0 for the bond leg; its accrual lands on the next bond print)
    bond_on_eq = bond_lvl.reindex(bond_lvl.index.union(eq_close.index)).ffill()
    close = pd.DataFrame({EQ: eq_close, BOND: bond_on_eq.reindex(eq_close.index)}).dropna()
    k = sessions_from_month_end(pd.DatetimeIndex(close.index))
    diag = {
        "span": [str(close.index.min().date()), str(close.index.max().date())],
        "n_sessions": len(close),
        "years": round(len(close) / PPY, 2),
        "non_xnys_dates_dropped_from_trading": int(k.isna().sum()),
        "equity_sessions_without_a_bond_print": int((~close.index.isin(bond_lvl.index)).sum()),
        "dgs10_span": [str(y.index.min().date()), str(y.index.max().date())],
        "cmt_ann_return_full": round(
            float((1 + bond_ret.loc[close.index.min() :]).prod()) ** (PPY / max(len(close), 1)) - 1,
            4,
        ),
    }
    return {"close": close}, diag


def synthetic_bundle(
    *, effect: bool, calendar_only: bool = False, seed: int = 5
) -> dict[str, pd.DataFrame]:
    """XNYS sessions 1988->2026; two weakly correlated legs.

    ``effect=True`` plants the mechanism: in the last five sessions the spread moves AGAINST the
    month-to-date drift (20 bp/day x sign(drift), 80% equity / 20% bond). ``calendar_only=True``
    instead plants a pure calendar dummy the sign book can harvest WITHOUT any sign information:
    equities drift up 25 bp/day all month (so ~4/5 of months are equity-led and the book is net
    short the spread) and fall an unconditional 30 bp/day in the window. The pre-registered P5 check must
    attribute that P&L to the calendar term and fail it.
    """
    rng = np.random.default_rng(seed)
    sess = _xnys_sessions()
    sess = sess[(sess >= pd.Timestamp(START)) & (sess <= pd.Timestamp("2026-06-30"))]
    idx = pd.DatetimeIndex(sess).tz_localize("UTC")
    n = len(idx)
    k = sessions_from_month_end(idx).to_numpy()
    month = sess.to_period("M")
    window = k <= HOLD_K[0] - 1  # returns of sessions k = 4..0
    re = rng.normal(0.0025 if calendar_only else 0.0003, 0.011, n)
    rb = rng.normal(0.0002, 0.0045, n) - 0.04 * re
    if effect:
        rel = pd.Series(np.log1p(re) - np.log1p(rb), index=month)
        drift_by_m = pd.Series(np.where(k >= SIGNAL_K, rel.to_numpy(), 0.0), index=month)
        sgn = np.sign(drift_by_m.groupby(level=0).sum().reindex(month).to_numpy())
        re = re - np.where(window, 0.0020 * sgn, 0.0) * 0.8
        rb = rb + np.where(window, 0.0020 * sgn, 0.0) * 0.2
    if calendar_only:
        re = np.where(window, re - 0.0025 - 0.0030, re)
    close = pd.DataFrame({EQ: 100 * np.cumprod(1 + re), BOND: 100 * np.cumprod(1 + rb)}, index=idx)
    return {"close": close}


# ============================================================================== evaluation ==
def _sharpe(r: pd.Series) -> float:
    r = r.dropna()
    if len(r) < 20 or float(r.std()) == 0.0:
        return float("nan")
    return float(compute_metrics((1 + r).cumprod(), periods_per_year=PPY).sharpe)


def _ann(r: pd.Series) -> dict[str, float]:
    r = r.dropna()
    return {
        "sharpe": _sharpe(r),
        "ann_return": float(r.mean() * PPY) if len(r) else float("nan"),
        "ann_vol": float(r.std() * np.sqrt(PPY)) if len(r) > 1 else float("nan"),
        "years": len(r) / PPY,
    }


def _r(x: float | None, nd: int = 4) -> float | None:
    if x is None or not np.isfinite(x):
        return None
    return round(float(x), nd)


def _full_path(bundle: dict[str, pd.DataFrame], fee_frac: float) -> tuple[pd.Series, pd.DataFrame]:
    """The fixed rule on the whole sample (no parameter is fitted, so this is a legitimate view;
    it never enters the DSR). Same one-bar lag and turnover cost as the engine."""
    close = bundle["close"]
    w = rebal_signal(bundle).shift(1).fillna(0.0)
    rets = close.pct_change(fill_method=None).fillna(0.0)
    dw = w.diff().abs()
    dw.iloc[0] = w.iloc[0].abs()
    return (w * rets).sum(axis=1) - dw.sum(axis=1) * fee_frac, w


def calendar_decomposition(
    bundle: dict[str, pd.DataFrame], since: str | None = None
) -> dict[str, Any]:
    """Per-month events: x = window (k=4..0) equity-minus-bond spread return, s = -sign(drift).

    ``mean(s·x) = mean(s)·mean(x) + cov(s, x)``: the first term is what a calendar dummy with
    the book's average net tilt would earn; the second is what the SIGN contributes. Gross.
    """
    close = bundle["close"]
    idx = pd.DatetimeIndex(close.index)
    k = sessions_from_month_end(idx)
    rets = close.pct_change(fill_method=None)
    month = (idx.tz_convert(None) if idx.tz is not None else idx).to_period("M")
    in_win = ((k >= 0) & (k <= HOLD_K[0] - 1)).to_numpy()
    spread = pd.Series((rets[EQ] - rets[BOND]).to_numpy(), index=month)[in_win]
    eq_only = pd.Series(rets[EQ].to_numpy(), index=month)[in_win]
    bd_only = pd.Series(rets[BOND].to_numpy(), index=month)[in_win]
    x = spread.groupby(level=0).sum()
    xe = eq_only.groupby(level=0).sum()
    xb = bd_only.groupby(level=0).sum()
    drift = month_to_date_drift(close)
    s = -np.sign(drift).reindex(x.index)
    ok = s.notna() & x.notna() & (s != 0)
    if since is not None:
        ok &= x.index >= pd.Period(since[:7], freq="M")
    s, x, xe, xb, d = s[ok], x[ok], xe[ok], xb[ok], drift.reindex(x.index)[ok]
    n = len(x)
    if n < 12:
        return {"n_months": n}
    sx = s * x
    cov = float((sx).mean() - s.mean() * x.mean())
    mean_sx = float(sx.mean())
    t_uncond = float(x.mean() / (x.std(ddof=1) / np.sqrt(n)))
    q = pd.qcut(d, 5, labels=False, duplicates="drop")
    return {
        "n_months": n,
        "unconditional_window_spread_mean_bp": _r(float(x.mean()) * 1e4, 2),
        "unconditional_window_spread_t": _r(t_uncond, 2),
        "unconditional_window_equity_mean_bp": _r(float(xe.mean()) * 1e4, 2),
        "unconditional_window_bond_mean_bp": _r(float(xb.mean()) * 1e4, 2),
        "share_months_equity_led": _r(float((s < 0).mean()), 3),
        "mean_position_s": _r(float(s.mean()), 3),
        "strategy_mean_bp_per_month_gross": _r(mean_sx * 1e4, 2),
        "strategy_t_gross": _r(float(sx.mean() / (sx.std(ddof=1) / np.sqrt(n))), 2),
        "calendar_term_bp": _r(float(s.mean() * x.mean()) * 1e4, 2),
        "sign_cov_term_bp": _r(cov * 1e4, 2),
        "cov_share": _r(cov / mean_sx, 3) if mean_sx != 0 else None,
        "equity_leg_bp_per_month": _r(float((s * xe).mean()) * 1e4, 2),
        "bond_leg_bp_per_month": _r(float((-s * xb).mean()) * 1e4, 2),
        "window_spread_bp_by_drift_quintile": {
            str(int(g)): _r(float(v) * 1e4, 2) for g, v in x.groupby(q).mean().items()
        },
    }


def evaluate(bundle: dict[str, pd.DataFrame], label: str, ledger: Path) -> dict[str, Any]:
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
        periods_per_year=PPY,
        cost_scenario=COST_SCENARIO,
        market=MARKET,
        # US: no price limits / lot 1 / shortable — the harness appends us.stock's own
        # MarketStructure enforcement after any caller construct; there is no venue limit
        # panel to add, so the CN ``limit_aware_construct`` has nothing to do here.
        construct=None,
        ledger_root=ledger,
        use_ledger_trials=False,  # new family: the honest count is passed explicitly
        exp_id=f"podZ_{ARM}_{label}",
    )
    print(f"run_experiment: {res.verdict} sharpe={res.sharpe:.3f} ({time.time() - t0:.0f}s)")
    oos: pd.Series = res.detail["oos_returns"]
    folds_obj = res.detail.get("folds")
    folds: list[dict[str, Any]] = []
    if folds_obj is not None:
        for (a, b), _sh in zip(folds_obj.spans, folds_obj.sharpes, strict=True):
            r = oos.loc[a:b]
            folds.append({"start": str(a.date()), "end": str(b.date()), **_ann(r)})
    fold_sr = [f["sharpe"] for f in folds]
    worst = float(np.nanmin(fold_sr)) if fold_sr and np.isfinite(fold_sr).any() else float("nan")

    eng = VectorEngine()
    embargo = max(LOOKBACK, HOLDING)
    r2, _, _ = eng.oos_returns(
        rebal_signal, bundle, n_folds=N_FOLDS, embargo=embargo, fee=2 * fee_bps / 1e4
    )
    r1, w_oos, _ = eng.oos_returns(
        rebal_signal, bundle, n_folds=N_FOLDS, embargo=embargo, fee=fee_bps / 1e4
    )
    r0, _, _ = eng.oos_returns(rebal_signal, bundle, n_folds=N_FOLDS, embargo=embargo, fee=0.0)
    s2 = _sharpe(r2)

    full, w_full = _full_path(bundle, fee_bps / 1e4)
    full_gross, _ = _full_path(bundle, 0.0)
    split = pd.Timestamp(REGIME_SPLIT, tz="UTC")
    pre, post = full.loc[full.index < split], full.loc[full.index >= split]
    per_year = {str(y): _r(_sharpe(v), 3) for y, v in full.groupby(full.index.year)}
    cal_full = calendar_decomposition(bundle)
    cal_oos = calendar_decomposition(bundle, since=str(oos.dropna().index.min().date()))
    cal_regimes = {
        "pre_2008": _regime_cal(bundle, None, REGIME_SPLIT),
        "post_2008": _regime_cal(bundle, REGIME_SPLIT, None),
    }

    eq_ret = bundle["close"][EQ].pct_change(fill_method=None)
    common = oos.dropna().index
    corr_eq = float(oos.reindex(common).corr(eq_ret.reindex(common)))

    dsr = next((g for g in res.gates if g.name == "deflated_sharpe"), None)
    dsr_p = float(dsr.detail.get("prob", float("nan"))) if dsr is not None else float("nan")
    n_oos = int(oos.dropna().shape[0])
    sharpe = float(res.sharpe)
    cov_share = cal_full.get("cov_share")
    cov_term = cal_full.get("sign_cov_term_bp")
    crit = {
        "P1_harness_verdict_PASS": res.verdict == "PASS",
        "P2_oos_sharpe_ge_0.559": bool(sharpe >= ADMIT_BREAKEVEN),
        "P3_worst_fold_ge_-0.5": bool(np.isfinite(worst) and worst >= WORST_FOLD_FLOOR),
        "P4_2x_cost_ge_0.409": bool(np.isfinite(s2) and s2 >= ADMIT_FLOOR),
        "P5_sign_not_calendar": bool(
            cov_term is not None
            and cov_term > 0
            and cov_share is not None
            and cov_share >= MIN_COV_SHARE
        ),
        "P6_regimes_both_positive": bool(_sharpe(pre) > 0 and _sharpe(post) > 0),
    }
    failed = [k for k, v in crit.items() if not v]
    verdict = "PASS" if not failed else "REJECT"
    return {
        "arm": ARM,
        "verdict": verdict,
        "verdict_label": (
            "research PASS — NOT confirmed (execution gate not run: needs book_e2e on ES/ZN)"
            if verdict == "PASS"
            else "REJECT"
        ),
        "death_cause": _death_cause(
            failed, res, sharpe, n_oos, dsr_p, worst, s2, pre, post, cal_full
        ),
        "criteria": crit,
        "failed_criteria": failed,
        "harness_verdict": res.verdict,
        "gates": [
            {"name": g.name, "severity": g.severity.value, "message": g.message} for g in res.gates
        ],
        "sharpe_5f_oos_net": _r(sharpe),
        "dsr_prob_k2": _r(dsr_p),
        "oos_span": [str(oos.dropna().index.min().date()), str(oos.dropna().index.max().date())],
        "oos_n_bars": n_oos,
        "oos_years": _r(n_oos / PPY, 2),
        "breakeven_sharpe_k2_oos_window": _r(
            breakeven_sharpe(N_TRIALS, n_oos, periods_per_year=PPY), 3
        ),
        "breakeven_sharpe_k2_admission_15y": ADMIT_BREAKEVEN,
        "folds": [{k: (_r(v) if isinstance(v, float) else v) for k, v in f.items()} for f in folds],
        "per_fold_oos_sharpe": [_r(x) for x in fold_sr],
        "worst_fold": _r(worst),
        "sharpe_oos_engine_1x_recheck": _r(_sharpe(r1)),
        "sharpe_2x_cost": _r(s2),
        "sharpe_gross_no_cost_oos": _r(_sharpe(r0)),
        "max_dd_oos": _r(float(res.detail.get("max_dd", float("nan")))),
        "oos_ann": {k: _r(v) for k, v in _ann(oos).items()},
        "corr_oos_vs_spx_tr": _r(corr_eq),
        "turnover_sides_per_year_oos": _r(float(w_oos.diff().abs().sum(axis=1).mean()) * PPY, 1),
        "full_path_net": {k: _r(v) for k, v in _ann(full).items()},
        "full_path_gross": {k: _r(v) for k, v in _ann(full_gross).items()},
        "regime_pre_2008_net": {k: _r(v) for k, v in _ann(pre).items()},
        "regime_2008_end_net": {k: _r(v) for k, v in _ann(post).items()},
        "per_year_full_path_net_sharpe": per_year,
        "calendar_check_full_path": cal_full,
        "calendar_check_oos": cal_oos,
        "calendar_check_regimes": cal_regimes,
        "exposure_share_of_sessions_full_path": _r(float((w_full.abs().sum(axis=1) > 0).mean()), 3),
        "cost": {
            "market": MARKET,
            "scenario": COST_SCENARIO,
            "one_way_bps_per_leg": fee_bps,
            "x2_one_way_bps_per_leg": 2 * fee_bps,
        },
    }


def _regime_cal(bundle: dict[str, pd.DataFrame], lo: str | None, hi: str | None) -> dict[str, Any]:
    close = bundle["close"]
    sub = close
    if hi is not None:
        # keep one month before ``lo`` so the first month's drift has its start close
        sub = sub.loc[sub.index < pd.Timestamp(hi, tz="UTC")]
    if lo is not None:
        sub = sub.loc[sub.index >= pd.Timestamp(lo, tz="UTC") - pd.Timedelta(days=40)]
    return calendar_decomposition({"close": sub}, since=lo)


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
    cal: dict[str, Any],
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
    if "P2_oos_sharpe_ge_0.559" in failed:
        parts.append(f"OOS net Sharpe {sharpe:.2f} < admission breakeven {ADMIT_BREAKEVEN}")
    if "P3_worst_fold_ge_-0.5" in failed:
        parts.append(f"worst fold {worst:.2f} < {WORST_FOLD_FLOOR}")
    if "P4_2x_cost_ge_0.409" in failed:
        parts.append(f"2x cost Sharpe {s2:.2f} < floor {ADMIT_FLOOR}")
    if "P5_sign_not_calendar" in failed:
        parts.append(
            f"sign-vs-calendar: cov term {cal.get('sign_cov_term_bp')} bp, share "
            f"{cal.get('cov_share')} (need > 0 and >= {MIN_COV_SHARE})"
        )
    if "P6_regimes_both_positive" in failed:
        parts.append(f"regime split pre-2008 {_sharpe(pre):.2f} / 2008+ {_sharpe(post):.2f}")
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
        "pod": "podZ_pension_rebal",
        "ticket": "qs-2ytu.5",
        "family": FAMILY,
        "arm": ARM,
        "stack": STACK,
        "market": MARKET,
        "n_trials": N_TRIALS,
        "n_trials_charged_this_pod": N_TRIALS,
        "n_trials_run_this_pod": 1,
        "trial_2_fx_fix": "pre-registered, NOT run (README: no honest data path built)",
        "pre_registration": "research/pods/podZ_pension_rebal/README.md",
    }
    if args.synthetic:
        tmp = Path(tempfile.mkdtemp(prefix="podZ_synth_"))
        controls: dict[str, Any] = {}
        for name, kw in (
            ("positive_control", {"effect": True}),
            ("negative_control_calendar_only", {"effect": False, "calendar_only": True}),
            ("negative_control_noise", {"effect": False}),
        ):
            bundle = synthetic_bundle(**kw)
            r = evaluate(bundle, f"synthetic_{name}", tmp / "ledger")
            controls[name] = r
            print(
                f"== {name}: sharpe={r['sharpe_5f_oos_net']} 2x={r['sharpe_2x_cost']} "
                f"worst={r['worst_fold']} dsr={r['dsr_prob_k2']} "
                f"cov_share={r['calendar_check_full_path'].get('cov_share')} -> {r['verdict']}",
                flush=True,
            )
        pos = controls["positive_control"]
        cal = controls["negative_control_calendar_only"]
        noise = controls["negative_control_noise"]
        result["controls"] = controls
        result["controls_ok"] = bool(
            pos["verdict"] == "PASS"
            and cal["verdict"] == "REJECT"
            and not cal["criteria"]["P5_sign_not_calendar"]
            # ...even though that calendar-only book makes money gross: P5 is what catches it
            and (cal["calendar_check_full_path"]["strategy_mean_bp_per_month_gross"] or 0) > 0
            and noise["verdict"] == "REJECT"
        )
        result["verdict"] = "SYNTHETIC (controls only — not evidence)"
        out = HERE / "results_synthetic.json"
    else:
        try:
            bundle, diag = load_real()
        except FileNotFoundError as exc:
            print(f"{exc} -- run on fornax; use --synthetic locally.")
            return 1
        print(f"panel: {diag}", flush=True)
        result["diagnostics"] = diag
        result["audit_bars"] = _audit(bundle)
        r = evaluate(bundle, "us_index", LEDGER)
        result.update(r)
        out = HERE / "results_us_index.json"
        print(
            f"== {ARM}: sharpe={r['sharpe_5f_oos_net']} folds={r['per_fold_oos_sharpe']} "
            f"2x={r['sharpe_2x_cost']} dsr={r['dsr_prob_k2']} cal={r['calendar_check_full_path']} "
            f"pre={r['regime_pre_2008_net']} post={r['regime_2008_end_net']} -> {r['verdict']} "
            f"({r['death_cause']})",
            flush=True,
        )
    out.write_text(json.dumps(result, indent=2, default=str))
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
