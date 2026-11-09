"""podAS -- Harvey-Mazzoleni-Melone Threshold rebalancing signal, zero-trial prior (qs-2ytu.31).

ZERO-TRIAL prior measurement, holdout-separated: **1988-01-04 -> 2007-12-31 only**. No
``run_experiment``, no ledger rows, 0 trials charged, no verdict: the JSON reports whether the
pre-registered rule was met and nothing more. ``README.md`` is the pre-registration (committed
before any real-data run); every constant below is quoted from it.

Signal (paper eq. 2, B.1): pooled drift of a 60/40 portfolio rebalanced on bands delta in
{0.0%, 0.1%, ..., 2.5%}. ``S_t`` uses data through the close of t; the position ``-S_t / 1.5%`` in
equity-minus-bond notional earns t+1 onward. The question: does it carry information beyond the
month-end calendar arm (podZ ``eqbond_me5_sign``) and the equity-MTD reversal (podAC's control)?

Data, the cost path and both control arms are reused from podZ / podAC. podZ's ``load_real`` is
NOT: its diagnostics compute a full-sample bond return over post-2007 data, so the same legs are
rebuilt here with the 2007-12-31 cut applied first.

Run on fornax (data host; zc env python, no uv)::

    FORNAX_DATASET=~/dataset PYTHONPATH=src ~/miniconda3/envs/zc/bin/python \
        research/pods/podAS_threshold_rebal/prior.py

Offline smoke (CI-safe; planted positive control, null control, spanned negative control)::

    uv run python research/pods/podAS_threshold_rebal/prior.py --synthetic
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.core.cost_model import cost_bps

HERE = Path(__file__).resolve().parent


def _load_mod(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


# podAC's eval.py does ``from breadth import ...``: register the module under that name first.
_PODS = HERE.parent
podz = _load_mod("podz_eval", _PODS / "podZ_pension_rebal" / "eval.py")
breadth = _load_mod("breadth", _PODS / "podAC_pension_breadth" / "breadth.py")
podac = _load_mod("podac_eval", _PODS / "podAC_pension_breadth" / "eval.py")
# breadth's calendar starts 1994 (podAC's panel began 1996). This pod starts in 1988, so widen it
# to podZ's XNYS start before the first (lru-cached) call; the control's definition is unchanged.
breadth.CAL_START = "1985-01-01"

# ------------------------------------------------------------------ pre-registered (README) -----
FAMILY = "pension_rebal"  # family a future gate pod would charge; THIS pod charges 0
TRIALS_CHARGED = 0
SAMPLE_START = "1988-01-04"
SAMPLE_END_STR = "2007-12-31"
SAMPLE_END = pd.Timestamp(SAMPLE_END_STR, tz="UTC")  # holdout boundary: nothing later is loaded
PAPER_SAMPLE_START = pd.Timestamp("1997-09-10", tz="UTC")  # overlap with the paper starts here
EQ, BOND = podz.EQ, podz.BOND
TARGET = 0.60
DELTAS = tuple(round(i / 1000, 3) for i in range(26))  # paper eq. (2): 0.0% .. 2.5%, step 0.1%
SCALE = 0.015  # paper section 4: modified Threshold signal = -S / 1.5%
MARKET = "us.stock"
COST_SCENARIO = "central"
RULE_INTERCEPT_T = 2.0
PPY = 252
_r = podz._r
_sharpe = podz._sharpe
_ann = podz._ann


# ------------------------------------------------------------------------------- the signal ---
def drifted(w: np.ndarray, re: float, rb: float) -> np.ndarray:
    """Paper section 1.2: the 60/40 weight after one day of equity and bond returns."""
    up = w * (1.0 + re)
    return up / (up + (1.0 - w) * (1.0 + rb))


def step(state: np.ndarray, re: float, rb: float, d: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """One day of Appendix B: returns (signal S^delta_t, next state W^delta_t).

    ``S_t = f(W_{t-1}, R_t) - 60%`` (B.1, the drifted weight); the state resets to 60% when
    ``|W_{t-1} - 60%| >= delta`` (a breach at t-1 rebalances on t), otherwise it drifts.
    """
    f = drifted(state, re, rb)
    return f - TARGET, np.where(np.abs(state - TARGET) >= d, TARGET, f)


def threshold_signals(close: pd.DataFrame) -> tuple[pd.DataFrame, pd.Series]:
    """Per-delta signals S^delta_t and the rebalances per year of each delta.

    State starts at 60% on the first sample date; the first row has no return, so its signal is 0.
    Each ``S_t`` is built from returns up to and including t only.
    """
    rets = close[[EQ, BOND]].pct_change(fill_method=None).fillna(0.0).to_numpy()
    d = np.asarray(DELTAS, dtype=float)
    state = np.full(len(d), TARGET)
    out = np.zeros((len(rets), len(d)))
    rebal = np.zeros(len(d))
    for t in range(1, len(rets)):
        rebal += np.abs(state - TARGET) >= d
        out[t], state = step(state, float(rets[t, 0]), float(rets[t, 1]), d)
    labels = [f"{x * 100:.1f}%" for x in d]
    years = max(len(rets) - 1, 1) / PPY
    return pd.DataFrame(out, index=close.index, columns=labels), pd.Series(rebal / years, labels)


def threshold_signal(close: pd.DataFrame) -> pd.Series:
    """Paper eq. (2): equal-weight mean over the 26 bands."""
    return threshold_signals(close)[0].mean(axis=1).rename("threshold_signal")


def threshold_weights(close: pd.DataFrame) -> pd.DataFrame:
    """Paper section 4: ``-S_t / 1.5%`` long equity / short bond, re-set daily (any day)."""
    pos = -threshold_signal(close) / SCALE
    return pd.DataFrame({EQ: pos, BOND: -pos}, index=close.index)


def calendar_weights(close: pd.DataFrame) -> pd.DataFrame:
    """podZ's ``eqbond_me5_sign`` arm, unchanged."""
    return podz.rebal_signal({"close": close})[[EQ, BOND]]


def eq_mtd_weights(close: pd.DataFrame) -> pd.DataFrame:
    """podAC's equity-only MTD reversal control, unchanged (its columns are renamed in and out)."""
    idx = pd.DatetimeIndex(close.index)
    assert breadth.sessions_from_month_end(idx, "XNYS").notna().all(), "calendar gap"
    ren = close.rename(columns={EQ: breadth.eq_col("US"), BOND: breadth.bond_col("US")})
    w = breadth.market_weights(ren, "US", control=True)
    return w.rename(columns={breadth.eq_col("US"): EQ, breadth.bond_col("US"): BOND})[[EQ, BOND]]


# --------------------------------------------------------------------------------- causality ---
def causal_truncation_check(close: pd.DataFrame, tol: float = 1e-12) -> dict[str, Any]:
    """Signals and weights through a cut date must be identical with later data removed."""
    n = len(close)
    cuts = [int(n * f) for f in (0.2, 0.4, 0.6, 0.8, 0.95)]
    sigs = {
        "threshold_pooled_signal": lambda c: threshold_signal(c).to_frame(),
        "threshold_weights": threshold_weights,
        "calendar_weights": calendar_weights,
        "eq_mtd_weights": eq_mtd_weights,
    }
    full = {name: fn(close) for name, fn in sigs.items()}
    worst: dict[str, float] = dict.fromkeys(sigs, 0.0)
    for cut in cuts:
        sub = close.iloc[: cut + 1]
        for name, fn in sigs.items():
            a = fn(sub).to_numpy(dtype=float)
            b = full[name].iloc[: cut + 1].to_numpy(dtype=float)
            assert a.shape == b.shape
            worst[name] = max(worst[name], float(np.max(np.abs(a - b))) if a.size else 0.0)
    ok = all(v <= tol for v in worst.values())
    return {
        "cut_rows": cuts,
        "cut_dates": [str(close.index[c].date()) for c in cuts],
        "worst_abs_diff_per_signal": {k: float(f"{v:.3e}") for k, v in worst.items()},
        "tolerance": tol,
        "ok": bool(ok),
    }


# -------------------------------------------------------------------------------- statistics ---
def nw_lags(n: int) -> int:
    """Newey-West default bandwidth: floor(4 (T/100)^(2/9))."""
    return int(np.floor(4.0 * (n / 100.0) ** (2.0 / 9.0)))


def ols_hac(y: np.ndarray, x: np.ndarray, lags: int) -> dict[str, Any]:
    """OLS of y on a constant and x, with Newey-West (Bartlett) standard errors."""
    n = len(y)
    x_mat = np.column_stack([np.ones(n), x])
    xtx_inv = np.linalg.pinv(x_mat.T @ x_mat)
    beta = xtx_inv @ x_mat.T @ y
    u = y - x_mat @ beta
    h = x_mat * u[:, None]
    s = h.T @ h
    for lag in range(1, lags + 1):
        gamma = h[lag:].T @ h[:-lag]
        s += (1.0 - lag / (lags + 1.0)) * (gamma + gamma.T)
    cov = xtx_inv @ s @ xtx_inv
    se = np.sqrt(np.clip(np.diag(cov), 0.0, None))
    t = beta / np.where(se > 0, se, np.nan)
    tss = float(((y - y.mean()) ** 2).sum())
    return {
        "beta": beta,
        "t": t,
        "se": se,
        "lags": lags,
        "n": n,
        "r2": 1.0 - float((u**2).sum()) / tss,
    }


def arm_stats(r: pd.Series) -> dict[str, Any]:
    r = r.dropna()
    return {
        "sharpe": _r(_sharpe(r)),
        "ann_return": _r(float(r.mean() * PPY)),
        "ann_vol": _r(float(r.std() * np.sqrt(PPY))),
        "years": _r(len(r) / PPY, 2),
    }


def _months(r: pd.Series) -> pd.PeriodIndex:
    idx = pd.DatetimeIndex(r.index)
    return (idx.tz_convert(None) if idx.tz is not None else idx).to_period("M")


def sr_ex_best_month(r: pd.Series) -> dict[str, Any]:
    r = r.dropna()
    months = _months(r)
    by_m = r.groupby(months).sum()
    best = by_m.idxmax()
    rest = r[np.asarray(months != best)]
    return {
        "best_month": str(best),
        "best_month_sum_return": _r(float(by_m.max()), 5),
        "share_of_total_return": _r(float(by_m.max() / by_m.sum()), 3) if by_m.sum() != 0 else None,
        "sharpe_ex_best_month": _r(_sharpe(rest)),
    }


def rule_regression(y: pd.Series, x1: pd.Series, x2: pd.Series) -> dict[str, Any]:
    """Pre-registered spanning regression, on the rows common to all three series."""
    frame = pd.concat([y.rename("y"), x1.rename("x1"), x2.rename("x2")], axis=1).dropna()
    fit = ols_hac(frame["y"].to_numpy(), frame[["x1", "x2"]].to_numpy(), nw_lags(len(frame)))
    return {
        "n": int(fit["n"]),
        "nw_lags": int(fit["lags"]),
        "intercept_daily": _r(float(fit["beta"][0]), 8),
        "intercept_ann": _r(float(fit["beta"][0]) * PPY, 5),
        "intercept_t": _r(float(fit["t"][0]), 3),
        "beta_calendar": _r(float(fit["beta"][1]), 4),
        "t_calendar": _r(float(fit["t"][1]), 3),
        "beta_eq_mtd": _r(float(fit["beta"][2]), 4),
        "t_eq_mtd": _r(float(fit["t"][2]), 3),
        "r2": _r(float(fit["r2"]), 4),
    }


def analyse(close: pd.DataFrame) -> dict[str, Any]:
    assert pd.DatetimeIndex(close.index).max() <= SAMPLE_END, "holdout breach"
    fee_bps = float(cost_bps(MARKET, COST_SCENARIO))
    fee = fee_bps / 1e4
    w = {
        "threshold": threshold_weights(close),
        "calendar": calendar_weights(close),
        "eq_mtd": eq_mtd_weights(close),
    }
    path = podac._full_path
    net = {k: path(close, v, fee).iloc[1:] for k, v in w.items()}
    gross = {k: path(close, v, 0.0).iloc[1:] for k, v in w.items()}
    net2x = {k: path(close, v, 2.0 * fee).iloc[1:] for k, v in w.items()}

    # headline regression: net threshold on net controls (rule a)
    reg = rule_regression(net["threshold"], net["calendar"], net["eq_mtd"])
    reg_gross_ctrl = rule_regression(net["threshold"], gross["calendar"], gross["eq_mtd"])
    thr = net["threshold"]

    # trades (the position is continuous, so both a day count and turnover are reported)
    wl = w["threshold"].shift(1).fillna(0.0)
    dw = wl.diff().abs().sum(axis=1).iloc[1:]
    years = len(thr) / PPY
    _, rebal_per_year = threshold_signals(close)
    yrs = pd.DatetimeIndex(thr.index).year
    per_year = {
        str(y): {
            "net_sharpe": _r(_sharpe(thr[yrs == y]), 3),
            "gross_sharpe": _r(_sharpe(gross["threshold"][yrs == y]), 3),
        }
        for y in sorted(set(yrs))
    }

    # declared diagnostics: before the paper's sample vs the overlap
    def _sub(mask: Any) -> dict[str, Any]:
        reg_sub = rule_regression(thr[mask], net["calendar"][mask], net["eq_mtd"][mask])
        return {
            "n_days": int(mask.sum()),
            "net_sharpe": _r(_sharpe(thr[mask])),
            "net_sharpe_2x": _r(_sharpe(net2x["threshold"][mask])),
            "gross_sharpe": _r(_sharpe(gross["threshold"][mask])),
            "intercept_t": reg_sub["intercept_t"],
        }

    idx = pd.DatetimeIndex(thr.index)
    sr_2x = _sharpe(net2x["threshold"])
    t_a = reg["intercept_t"]
    return {
        "rule_inputs": {
            "intercept_t": t_a,
            "net_sharpe_2x_cost": _r(sr_2x),
        },
        "prereg_rule": {
            "a_intercept_hac_t_ge_2": bool(t_a is not None and t_a >= RULE_INTERCEPT_T),
            "b_net_sharpe_2x_cost_gt_0": bool(np.isfinite(sr_2x) and sr_2x > 0),
            "both_met": bool(
                t_a is not None and t_a >= RULE_INTERCEPT_T and np.isfinite(sr_2x) and sr_2x > 0
            ),
            "note": "reports whether the pre-registered rule was met; the PM decides admission",
        },
        "regression_net_on_net_controls": reg,
        "diagnostic_regression_net_on_gross_controls": reg_gross_ctrl,
        "threshold_arm": {
            "net_central": arm_stats(thr),
            "gross": arm_stats(gross["threshold"]),
            "net_2x_cost": arm_stats(net2x["threshold"]),
            "daily_skew_net": _r(float(thr.skew()), 3),
            "excluding_best_month": sr_ex_best_month(thr),
            "corr_net_with_calendar_net": _r(float(thr.corr(net["calendar"]))),
            "corr_net_with_eq_mtd_net": _r(float(thr.corr(net["eq_mtd"]))),
            "corr_net_with_calendar_gross": _r(float(thr.corr(gross["calendar"]))),
            "corr_net_with_eq_mtd_gross": _r(float(thr.corr(gross["eq_mtd"]))),
            "position_change_days_per_year": _r(float((dw > 0).sum() / years), 1),
            "gross_turnover_per_year_both_legs": _r(float(dw.sum() / years), 1),
            "mean_abs_position_per_leg": _r(float(wl[EQ].abs().mean()), 4),
        },
        "controls": {
            "calendar_net": arm_stats(net["calendar"]),
            "calendar_gross": arm_stats(gross["calendar"]),
            "eq_mtd_net": arm_stats(net["eq_mtd"]),
            "eq_mtd_gross": arm_stats(gross["eq_mtd"]),
            "corr_calendar_vs_eq_mtd_net": _r(float(net["calendar"].corr(net["eq_mtd"]))),
        },
        "per_year_threshold": per_year,
        "subperiods": {
            "before_paper_sample_1988_to_1997_09_09": _sub(idx < PAPER_SAMPLE_START),
            "overlap_with_paper_1997_09_10_to_2007": _sub(idx >= PAPER_SAMPLE_START),
        },
        "rebalances_per_year_by_delta": {k: _r(float(v), 1) for k, v in rebal_per_year.items()},
        "cost": {
            "market": MARKET,
            "scenario": COST_SCENARIO,
            "one_way_bps_per_leg": _r(fee_bps, 3),
            "x2_one_way_bps_per_leg": _r(2 * fee_bps, 3),
        },
        "causal_truncation_check": causal_truncation_check(close),
    }


# --------------------------------------------------------------------------------- data ---
def _cut(s: pd.Series) -> pd.Series:
    """Holdout cut on a date-indexed series: tz-aware or naive."""
    idx = pd.DatetimeIndex(s.index)
    end = SAMPLE_END if idx.tz is not None else SAMPLE_END.tz_localize(None)
    return s[np.asarray(idx <= end)]


def load_real() -> tuple[pd.DataFrame, dict[str, Any]]:
    """podZ's two legs, with every frame cut at SAMPLE_END before any return is computed."""
    from quant.data.raw import raw_bars
    from quant.data.raw_carry import cmt_total_return, fred_daily

    eq = raw_bars("INDX", "SP500TR", basis="adjusted", start=SAMPLE_START, end=SAMPLE_END_STR)
    if eq.empty:
        raise FileNotFoundError("INDX/SP500TR not in the raw zone -- run on fornax")
    y = fred_daily("DGS10")
    if y.empty:
        raise FileNotFoundError("raw/fred/DGS10.csv missing -- run on fornax")
    y = _cut(y)  # BEFORE cmt_total_return: no post-2007 bond return may be computed
    eq_close = _cut(eq.set_index("ts")["close"].astype(float))
    assert pd.DatetimeIndex(y.index).max() <= SAMPLE_END, "holdout breach (DGS10)"
    assert pd.DatetimeIndex(eq_close.index).max() <= SAMPLE_END, "holdout breach (SP500TR)"
    bond_ret = cmt_total_return(y, maturity_years=10.0)
    bond_lvl = (1.0 + bond_ret.fillna(0.0)).cumprod()
    end = min(eq_close.index.max(), bond_lvl.index.max())
    eq_close = eq_close.loc[:end]
    # bond prints on bond-market days; carry the level onto equity sessions (podZ convention)
    bond_on_eq = bond_lvl.reindex(bond_lvl.index.union(eq_close.index)).ffill()
    close = pd.DataFrame({EQ: eq_close, BOND: bond_on_eq.reindex(eq_close.index)}).dropna()
    close = close.loc[close.index <= SAMPLE_END]
    assert pd.DatetimeIndex(close.index).max() <= SAMPLE_END, "holdout breach (panel)"
    k = podz.sessions_from_month_end(pd.DatetimeIndex(close.index))
    return close, {
        "span": [str(close.index.min().date()), str(close.index.max().date())],
        "n_sessions": len(close),
        "years": round(len(close) / PPY, 2),
        "non_xnys_dates": int(k.isna().sum()),
        "equity_sessions_without_a_bond_print": int((~close.index.isin(bond_lvl.index)).sum()),
    }


def synthetic_close(kind: str, seed: int = 11) -> pd.DataFrame:
    """Fake legs on real XNYS sessions. ``kind``: positive | null | spanned.

    * ``positive`` -- the mechanism: the next day's equity-minus-bond spread moves against the
      pooled signal (paper-sized coefficient), built sequentially through the real ``step``.
    * ``null`` -- no effect.
    * ``spanned`` -- the month-end equity-MTD reversal only (podAC's competing story), so rule (a)
      has something to remove.
    """
    rng = np.random.default_rng(seed)
    sess = podz._xnys_sessions()
    sess = sess[(sess >= pd.Timestamp(SAMPLE_START)) & (sess <= pd.Timestamp(SAMPLE_END_STR))]
    idx = pd.DatetimeIndex(sess).tz_localize("UTC")
    n = len(idx)
    re = rng.normal(0.0003, 0.011, n)
    rb = rng.normal(0.0002, 0.0045, n) - 0.04 * re
    if kind == "positive":
        kappa = 0.40
        d = np.asarray(DELTAS, dtype=float)
        state, prev = np.full(len(d), TARGET), 0.0
        for t in range(1, n):
            re[t] -= kappa * prev * 0.8
            rb[t] += kappa * prev * 0.2
            sig, state = step(state, float(re[t]), float(rb[t]), d)
            prev = float(sig.mean())
    elif kind == "spanned":
        k = podz.sessions_from_month_end(idx).to_numpy()
        month = sess.to_period("M")
        by_m = (
            pd.Series(np.where(k >= breadth.SIGNAL_K, re, 0.0), index=month).groupby(level=0).sum()
        )
        sgn = np.sign(by_m.reindex(month).to_numpy())
        window = k <= 4
        re = re - np.where(window, 0.0020 * sgn, 0.0) * 0.8
        rb = rb + np.where(window, 0.0020 * sgn, 0.0) * 0.2
    return pd.DataFrame({EQ: 100 * np.cumprod(1 + re), BOND: 100 * np.cumprod(1 + rb)}, index=idx)


# -------------------------------------------------------------------------------------- main ---
def header() -> dict[str, Any]:
    return {
        "pod": "podAS_threshold_rebal",
        "ticket": "qs-2ytu.31",
        "family_reserved_for_future_pod": FAMILY,
        "trials_charged": TRIALS_CHARGED,
        "run_experiment_calls": 0,
        "sample": f"{SAMPLE_START}..{SAMPLE_END_STR}",
        "holdout_reserved": "2008-01-01 onward (gate pod); not loaded, printed or inspected",
        "not_fully_blind": "1997-09-10..2007-12-31 overlaps the paper's own sample; "
        "the calendar control's 1988-2007 net Sharpe (0.16) was already published by podZ",
        "prereg": {
            "signal": "paper eq. 2: mean over 26 bands delta in 0.0%..2.5% step 0.1% of "
            "B.1 S^delta_t = f(W^delta_{t-1}, R_t) - 60%; W resets to 60% when "
            "|W_{t-1} - 60%| >= delta (next-day rebalance)",
            "position": "-S_t / 1.5% equity-minus-bond notional, re-set daily; one-day horizon",
            "timing": "S_t uses data through close t; the position earns t+1 onward",
            "initial_state": "W = 60% on 1988-01-04, no burn-in",
            "cost": "2.8 bp one-way per leg on sum(|dw|), 2x = 5.6 bp (podZ/podAC _full_path)",
            "rule": "(a) OLS threshold net on calendar net and eq-MTD net, intercept HAC t >= 2.0 "
            "(Newey-West, lags = floor(4 (T/100)^(2/9))) AND (b) net SR at 2x cost > 0, 1988-2007",
        },
    }


def _control_block(kind: str) -> dict[str, Any]:
    a = analyse(synthetic_close(kind))
    return {
        "intercept_t": a["regression_net_on_net_controls"]["intercept_t"],
        "net_sharpe_central": a["threshold_arm"]["net_central"]["sharpe"],
        "gross_sharpe": a["threshold_arm"]["gross"]["sharpe"],
        "net_sharpe_2x_cost": a["threshold_arm"]["net_2x_cost"]["sharpe"],
        "corr_net_with_calendar_net": a["threshold_arm"]["corr_net_with_calendar_net"],
        "corr_net_with_eq_mtd_net": a["threshold_arm"]["corr_net_with_eq_mtd_net"],
        "rule_both_met": a["prereg_rule"]["both_met"],
        "causal_truncation_ok": a["causal_truncation_check"]["ok"],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--synthetic", action="store_true", help="offline controls, no fornax")
    args = ap.parse_args()
    if args.synthetic:
        res: dict[str, Any] = {**header(), "mode": "synthetic"}
        for name, kind in (
            ("positive_control", "positive"),
            ("null_control", "null"),
            ("spanned_negative_control", "spanned"),
        ):
            res[name] = _control_block(kind)
            print(name, json.dumps(res[name], default=str), flush=True)
        pos, null, span = (
            res["positive_control"],
            res["null_control"],
            res["spanned_negative_control"],
        )
        res["controls_ok"] = bool(
            pos["rule_both_met"]
            and (pos["intercept_t"] or 0) >= RULE_INTERCEPT_T
            and (null["intercept_t"] or 0) < RULE_INTERCEPT_T
            and not null["rule_both_met"]
            and (span["intercept_t"] or 0) < RULE_INTERCEPT_T
            and all(c["causal_truncation_ok"] for c in (pos, null, span))
        )
        (HERE / "results_synthetic.json").write_text(json.dumps(res, indent=1, default=str) + "\n")
        print("controls_ok:", res["controls_ok"])
        return
    close, diag = load_real()
    print("panel:", json.dumps(diag, default=str), flush=True)
    res = {**header(), "mode": "real", "data": diag, "audit_bars": podz._audit({"close": close})}
    res.update(analyse(close))
    (HERE / "results_prior.json").write_text(json.dumps(res, indent=1, default=str) + "\n")
    print(json.dumps({k: res[k] for k in ("rule_inputs", "prereg_rule")}, indent=1))
    print(f"wrote {HERE / 'results_prior.json'}")


if __name__ == "__main__":
    main()
