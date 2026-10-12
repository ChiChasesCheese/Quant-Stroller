"""Pod P — predicted-ST exclusion filter on the zz1000 microcap sleeve (qs-2ytu.3).

Pre-registration (mechanism, the single arm, trial charge, pass criteria P1-P5): ``README.md``
in this directory, committed before this script first touched fornax data.

What runs
---------
* ``sleeve_unfiltered`` — the frozen zz1000 sleeve (``cn_zoo_score_zz1000`` top-decile, monthly,
  100-share lots at $0.5M, limit-aware). Reproduction of family ``cn_zz1000_futures_hedge``'s
  ``long_only`` config: a re-evaluation, no new trial.
* ``predST_filter`` — the same book with names predicted to be ST removed 2/1-4/30. The ONE new
  trial this pod charges.
* ``predST_filter_overlay`` — the same filtered book rerun as ``stack="overlay"`` with the
  unfiltered OOS series as ``benchmark`` (harness ``overlay_net_gain`` gate, DSR on the excess
  stream at the same n_trials). Re-evaluation, no new trial.
* both books again at 2x central cost. Re-evaluations, no new trials.

Every call: ``family=cn_zz1000_futures_hedge``, ``n_trials=11`` (10 inherited + 1),
``use_ledger_trials=False``, 5 purged folds, ``market="cn.stock"``,
``construct=limit_aware_construct("cn.stock")``, central cost from the measured cost profile.

Run on fornax (data lives there)::

    FORNAX_DIR=workspace/zc/pods-run-podP_predicted_st scripts/pod_fleet.sh run podP_predicted_st

Local synthetic smoke (no fornax; an embedded ST crash = positive control)::

    uv run python research/pods/podP_predicted_st/eval.py --synthetic
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "podI_lockup_supply"))

from cn_lockup_supply import limit_aware_construct
from predicted_st import (
    PREDICTOR_COLUMNS,
    predict_st,
    sleeve_weights,
    st_labels,
    window_bounds,
    window_flags,
)

from quant.core.cost_model import cost_bps
from quant.data.cn_ashare import (
    cn_axis,
    cn_axis_available,
    cn_fin_forecast,
    cn_iter_price_frames,
    cn_pit_universe,
)
from quant.data.quality import audit_bars, audit_universe
from quant.experiment.harness import run_experiment
from quant.experiment.splits import purged_embargo_split

# ---------------------------------------------------------------- pre-registered configuration ----
FAMILY = "cn_zz1000_futures_hedge"  # the sleeve's own ledger family — the filter is its variant
MARKET = "cn.stock"
UNIVERSE = "zz1000"
COST_SCENARIO = "central"
HOLD, FRAC, GROSS = 21, 0.1, 0.95  # the frozen sleeve (zz1000_futures_hedge_e2e.stock_leg)
PPY = 243  # A-share sessions/yr, as the sleeve's own scripts use
LOT = 100
CAPITAL_CNY = 500_000 * 7.2  # propshop ceiling $0.5M
N_FOLDS = 5
N_TRIALS_INHERITED = 10  # cn_zz1000_futures_hedge max n_trials_effective (ledger snapshot)
N_TRIALS_NEW = 1  # predST_filter
N_TRIALS = N_TRIALS_INHERITED + N_TRIALS_NEW  # 11
BOOT_BLOCK, BOOT_N, BOOT_SEED = 63, 5000, 20261012
PRECISION_MIN = 0.5  # P5
FOLDS_NONNEG_MIN = 4  # P3
NEW_RULE_FIRST_WINDOW = 2021  # FY2020 reports, the 2020 rule

SCORE_FILE = "cn_zoo_score_zz1000.parquet"
HERE = Path(__file__).resolve().parent
LEDGER = HERE / "ledger"  # pod-local scratch ledger; the PM promotes rows


# --------------------------------------------------------------------------- data loading ---------
def _score_path() -> Path:
    env = os.environ.get("QS_ZOO_SCORE")
    if env:
        return Path(env)
    return HERE.parents[1] / "data_cache" / SCORE_FILE


def _naive(idx: pd.Index) -> pd.DatetimeIndex:
    d = pd.DatetimeIndex(idx)
    return d.tz_localize(None) if d.tz is not None else d


def _price_panels(
    codes: list[str],
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """(back-adjusted close, raw close, at_limit) for ``codes`` — paused bars dropped."""
    adj: dict[str, pd.Series] = {}
    raw: dict[str, pd.Series] = {}
    lim: dict[str, pd.Series] = {}
    cols = ["date", "close", "factor", "paused", "high_limit", "low_limit"]
    for code, df in cn_iter_price_frames(codes, columns=cols):
        df = df[df["paused"] == 0.0]
        if df.empty:
            continue
        ts = _naive(pd.to_datetime(df["date"]))
        c = pd.to_numeric(df["close"], errors="coerce").to_numpy()
        adj[code] = pd.Series(c * df["factor"].to_numpy(), index=ts)
        raw[code] = pd.Series(c, index=ts)
        hi = pd.to_numeric(df["high_limit"], errors="coerce").to_numpy()
        lo = pd.to_numeric(df["low_limit"], errors="coerce").to_numpy()
        lim[code] = pd.Series(np.isclose(c, hi, rtol=1e-4) | np.isclose(c, lo, rtol=1e-4), index=ts)
    close = pd.DataFrame(adj).sort_index()
    raw_close = pd.DataFrame(raw).reindex_like(close)
    at_limit = pd.DataFrame(lim).reindex_like(close).fillna(False).astype(bool)
    return close, raw_close, at_limit


def _load_fornax() -> dict[str, Any]:
    member = cn_pit_universe(UNIVERSE)
    member.index = _naive(member.index)
    ever = [str(c) for c in member.columns]
    print(f"universe {UNIVERSE}: {len(ever)} ever-member names", flush=True)
    close_all, raw_close, at_limit = _price_panels(ever)
    members = (
        member.reindex(close_all.index, method="ffill")
        .reindex(columns=close_all.columns, fill_value=False)
        .fillna(False)
        .astype(bool)
    )
    score = pd.read_parquet(_score_path())
    score.index = _naive(score.index)
    print(f"score {score.shape} {score.index.min().date()}->{score.index.max().date()}", flush=True)
    inc_cols = [
        "code",
        "statDate",
        "pubDate",
        "operating_revenue",
        "total_operating_revenue",
        "net_profit",
        "np_parent_company_owners",
    ]
    bal_cols = [
        "code",
        "statDate",
        "pubDate",
        "equities_parent_company_owners",
        "total_owner_equities",
    ]
    return {
        "close_all": close_all,
        "raw_close": raw_close,
        "at_limit": at_limit,
        "members": members,
        "score": score,
        "income": cn_axis("fin_income", columns=inc_cols),
        "balance": cn_axis("fin_balance", columns=bal_cols),
        "forecast": cn_fin_forecast(),
        "is_st": cn_axis("is_st"),
    }


def _synthetic() -> dict[str, Any]:
    """Synthetic panel with an embedded, predictable ST crash — the positive control.

    Each year ~10 names are "distressed": their Q3 revenue is tiny and their January forecast is a
    loss (so the predictor flags them), they score in the sleeve's top decile (so the sleeve holds
    them), and their price slides ~30% between February and the end of May; ~80% of them are then
    marked ST in early May. A working pipeline must show a positive, significant ΔSR."""
    rng = np.random.default_rng(7)
    dates = pd.bdate_range("2016-01-04", "2024-12-31")
    n = 300
    codes = [f"{600000 + i}.XSHG" for i in range(n)]
    mkt = rng.normal(0.0003, 0.011, len(dates))
    rets = 0.9 * mkt[:, None] + rng.normal(0.0, 0.016, (len(dates), n))
    score = pd.DataFrame(rng.normal(0.0, 1.0, (len(dates), n)), index=dates, columns=codes)
    inc_rows: list[dict[str, Any]] = []
    bal_rows: list[dict[str, Any]] = []
    fc_rows: list[dict[str, Any]] = []
    st_rows: list[dict[str, Any]] = []
    for year in range(2017, 2025):
        fy = year - 1
        bad = set(rng.choice(n, size=10, replace=False).tolist())
        for i, code in enumerate(codes):
            distressed = i in bad
            for q, md in enumerate(["03-31", "06-30", "09-30", "12-31"], start=1):
                pub = pd.Timestamp(f"{fy}-{md}") + pd.Timedelta(days=30 if q < 4 else 110)
                inc_rows.append(
                    {
                        "code": code,
                        "statDate": f"{fy}-{md}",
                        "pubDate": str(pub.date()),
                        "operating_revenue": 1e7 if distressed else 5e8,
                        "total_operating_revenue": 1e7 if distressed else 5e8,
                        "net_profit": -5e6 if distressed else 3e7,
                        "np_parent_company_owners": -5e6 if distressed else 3e7,
                    }
                )
            bal_rows.append(
                {
                    "code": code,
                    "statDate": f"{fy}-09-30",
                    "pubDate": f"{fy}-10-28",
                    "equities_parent_company_owners": 2e8,
                    "total_owner_equities": 2e8,
                }
            )
            if distressed:
                fc_rows.append(
                    {
                        "code": code,
                        "end_date": f"{fy}-12-31",
                        "report_type": "四季度预告",
                        "pub_date": f"{year}-01-25",
                        "type": "业绩预亏",
                        "profit_min": -2e7,
                        "profit_max": -1e7,
                    }
                )
                win = (dates >= pd.Timestamp(f"{year}-02-01")) & (
                    dates <= pd.Timestamp(f"{year}-05-31")
                )
                rets[win, i] -= 0.30 / max(int(win.sum()), 1)
                pre = (dates >= pd.Timestamp(f"{year}-01-01")) & (
                    dates <= pd.Timestamp(f"{year}-05-31")
                )
                score.iloc[pre, i] = 3.0 + rng.normal(0.0, 0.1, int(pre.sum()))
                if rng.random() < 0.8:
                    for d in dates[
                        (dates >= pd.Timestamp(f"{year}-05-06"))
                        & (dates <= pd.Timestamp(f"{year}-06-30"))
                    ]:
                        st_rows.append({"date": d, "code": code, "is_st": True})
    close_all = pd.DataFrame(10.0 * np.exp(np.cumsum(rets, axis=0)), index=dates, columns=codes)
    raw_close = close_all.copy()
    score.iloc[:250] = np.nan  # the frozen score starts after a training burn-in
    return {
        "close_all": close_all,
        "raw_close": raw_close,
        "at_limit": pd.DataFrame(False, index=dates, columns=codes),
        "members": pd.DataFrame(True, index=dates, columns=codes),
        "score": score,
        "income": pd.DataFrame(inc_rows),
        "balance": pd.DataFrame(bal_rows),
        "forecast": pd.DataFrame(fc_rows),
        "is_st": pd.DataFrame(st_rows, columns=["date", "code", "is_st"]),
    }


# ------------------------------------------------------------------------------- statistics -------
def _sharpe(r: pd.Series | np.ndarray) -> float:
    a = np.asarray(r, dtype=float)
    a = a[np.isfinite(a)]
    if len(a) < 3 or a.std(ddof=1) == 0:
        return float("nan")
    return float(a.mean() / a.std(ddof=1) * np.sqrt(PPY))


def paired_block_bootstrap(
    u: pd.Series, f: pd.Series, *, block: int, n: int, seed: int
) -> dict[str, float]:
    """Circular block bootstrap of ``SR(f) - SR(u)`` on the paired daily series."""
    pair = pd.concat({"u": u, "f": f}, axis=1).dropna()
    a = pair.to_numpy()
    t = len(a)
    if t < 2 * block:
        return {"delta": float("nan"), "ci_lo": float("nan"), "ci_hi": float("nan"), "p_le_0": 1.0}
    rng = np.random.default_rng(seed)
    n_blocks = int(np.ceil(t / block))
    deltas: list[np.ndarray] = []
    for start in range(0, n, 500):
        m = min(500, n - start)
        starts = rng.integers(0, t, size=(m, n_blocks))
        idx = ((starts[:, :, None] + np.arange(block)) % t).reshape(m, -1)[:, :t]
        s = a[idx]  # (m, t, 2)
        mu = s.mean(axis=1)
        sd = s.std(axis=1, ddof=1)
        sr = np.where(sd > 0, mu / np.where(sd > 0, sd, 1.0), 0.0) * np.sqrt(PPY)
        deltas.append(sr[:, 1] - sr[:, 0])
    d = np.concatenate(deltas)
    return {
        "delta": _sharpe(pair["f"]) - _sharpe(pair["u"]),
        "ci_lo": float(np.quantile(d, 0.025)),
        "ci_hi": float(np.quantile(d, 0.975)),
        "boot_se": float(d.std(ddof=1)),
        "p_le_0": float((d <= 0).mean()),
        "n_obs": float(t),
    }


def per_fold(u: pd.Series, f: pd.Series, index: pd.DatetimeIndex) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i, (_train, test) in enumerate(
        purged_embargo_split(pd.DatetimeIndex(index), n_folds=N_FOLDS, embargo=HOLD)
    ):
        tu, tf = u.reindex(test), f.reindex(test)
        su, sf = _sharpe(tu), _sharpe(tf)
        out.append(
            {
                "fold": i,
                "span": [str(pd.Timestamp(test.min()).date()), str(pd.Timestamp(test.max()).date())]
                if len(test)
                else None,
                "sharpe_unfiltered": su,
                "sharpe_filtered": sf,
                "delta_sharpe": sf - su,
            }
        )
    return out


def _cum(r: pd.Series) -> float:
    r = r.dropna()
    return float((1.0 + r).prod() - 1.0) if len(r) else float("nan")


def per_window(u: pd.Series, f: pd.Series, years: list[int]) -> list[dict[str, Any]]:
    """Δ cumulative return per designation season, 2/1-6/30 (covers the carry to the next rebalance)."""
    idx = _naive(u.index)
    u2, f2 = pd.Series(u.to_numpy(), idx), pd.Series(f.reindex(u.index).to_numpy(), idx)
    out: list[dict[str, Any]] = []
    for y in years:
        m = (idx >= pd.Timestamp(f"{y}-02-01")) & (idx <= pd.Timestamp(f"{y}-06-30"))
        if not m.any():
            continue
        cu, cf = _cum(u2[m]), _cum(f2[m])
        out.append({"year": y, "ret_unfiltered": cu, "ret_filtered": cf, "delta_ret": cf - cu})
    return out


def regime_split(u: pd.Series, f: pd.Series) -> dict[str, dict[str, float]]:
    idx = _naive(u.index)
    u2, f2 = pd.Series(u.to_numpy(), idx), pd.Series(f.reindex(u.index).to_numpy(), idx)
    cut = pd.Timestamp(f"{NEW_RULE_FIRST_WINDOW}-01-01")
    out: dict[str, dict[str, float]] = {}
    for name, m in (("old_rule_pre2021", idx < cut), ("new_rule_2021plus", idx >= cut)):
        su, sf = _sharpe(u2[m]), _sharpe(f2[m])
        out[name] = {"sharpe_unfiltered": su, "sharpe_filtered": sf, "delta_sharpe": sf - su}
    return out


# ------------------------------------------------------------------------- predictor scoring ------
def _rel_returns(
    px: pd.DataFrame, t0: pd.Timestamp, t1: pd.Timestamp, names: set[str], zz: set[str]
) -> list[float]:
    """Per-name return t0->t1 minus the zz1000 equal-weight mean over the same span."""
    r = px.loc[t1] / px.loc[t0] - 1.0
    zz_mean = float(r.reindex(sorted(zz)).mean())
    return [float(r[c] - zz_mean) for c in sorted(names) if np.isfinite(r.get(c, np.nan))]


def predictor_report(
    data: dict[str, Any],
    predicted_frames: dict[int, pd.DataFrame],
    close: pd.DataFrame,
    w_unf: pd.DataFrame,
) -> dict[str, Any]:
    """Precision/recall vs actual ST labels, event study of predicted zz1000 names, book exposure."""
    members = data["members"]
    close_all = data["close_all"]
    per_year: list[dict[str, Any]] = []
    tp_all = fp_all = fn_all = 0
    tp_z = fp_z = fn_z = 0
    ev_rel_apr: list[float] = []
    ev_rel_jun: list[float] = []
    px = close_all.ffill()  # a suspended / delisted name exits at its last traded close
    for year, pf in sorted(predicted_frames.items()):
        b = window_bounds(pd.DatetimeIndex(close.index), year)
        if b is None:
            continue
        new_st, already = st_labels(data["is_st"], year)
        pred = set(pf.index[pf["predicted"]])
        universe = set(pf.index)  # names with any filing before the cutoff
        pred_fresh = pred - already
        tp, fp = len(pred_fresh & new_st), len(pred_fresh - new_st)
        fn = len((new_st & universe) - pred)
        tp_all, fp_all, fn_all = tp_all + tp, fp_all + fp, fn_all + fn

        start, end = b
        mem0 = members.loc[start]
        zz = set(mem0.index[mem0.to_numpy(dtype=bool)])
        pz = pred_fresh & zz
        tpz, fpz = len(pz & new_st), len(pz - new_st)
        fnz = len((new_st & zz) - pred)
        tp_z, fp_z, fn_z = tp_z + tpz, fp_z + fpz, fn_z + fnz

        # event study: predicted zz1000 names vs the zz1000 EW, window start -> 4/30 and -> 6/30
        end_jun = close.index[close.index <= pd.Timestamp(f"{year}-06-30")][-1]
        rel_apr = _rel_returns(px, start, end, pred & zz, zz)
        rel_jun = _rel_returns(px, start, end_jun, pred & zz, zz)
        ev_rel_apr += rel_apr
        ev_rel_jun += rel_jun

        win = (w_unf.index >= start) & (w_unf.index <= end)
        held = w_unf.loc[win]
        held_names = set(held.columns[(held > 0).any(axis=0).to_numpy()])
        book_hits = sorted(held_names & pred)
        pre = w_unf.index[w_unf.index < start]
        held_at_open = (
            sorted(c for c in pred if c in w_unf.columns and w_unf.loc[pre[-1], c] > 0)
            if len(pre)
            else []
        )
        per_year.append(
            {
                "year": year,
                "window": [str(start.date()), str(end.date())],
                "n_predicted_all": len(pred),
                "n_predicted_already_st": len(pred & already),
                "n_new_st_all": len(new_st),
                "precision_all": tp / (tp + fp) if tp + fp else None,
                "recall_all": tp / (tp + fn) if tp + fn else None,
                "n_predicted_zz1000": len(pred & zz),
                "n_new_st_zz1000": len(new_st & zz),
                "precision_zz1000": tpz / (tpz + fpz) if tpz + fpz else None,
                "recall_zz1000": tpz / (tpz + fnz) if tpz + fnz else None,
                "rule_components_zz1000": {
                    c: int(pf.loc[sorted(set(pf.index) & zz), c].sum()) for c in PREDICTOR_COLUMNS
                },
                "unfiltered_book_held_predicted_in_window": book_hits,
                "unfiltered_book_held_predicted_at_window_open": held_at_open,
                "event_mean_rel_ret_to_apr30": float(np.mean(rel_apr)) if rel_apr else None,
                "event_mean_rel_ret_to_jun30": float(np.mean(rel_jun)) if rel_jun else None,
            }
        )
    return {
        "per_year": per_year,
        "precision_all": tp_all / (tp_all + fp_all) if tp_all + fp_all else None,
        "recall_all": tp_all / (tp_all + fn_all) if tp_all + fn_all else None,
        "precision_zz1000": tp_z / (tp_z + fp_z) if tp_z + fp_z else None,
        "recall_zz1000": tp_z / (tp_z + fn_z) if tp_z + fn_z else None,
        "n_predicted_zz1000_total": tp_z + fp_z,
        "event_n_zz1000": len(ev_rel_apr),
        "event_mean_rel_ret_to_apr30": float(np.mean(ev_rel_apr)) if ev_rel_apr else None,
        "event_t_rel_ret_to_apr30": float(
            np.mean(ev_rel_apr) / (np.std(ev_rel_apr, ddof=1) / np.sqrt(len(ev_rel_apr)))
        )
        if len(ev_rel_apr) > 2
        else None,
        "event_mean_rel_ret_to_jun30": float(np.mean(ev_rel_jun)) if ev_rel_jun else None,
        "n_book_names_removed_total": int(
            sum(len(y["unfiltered_book_held_predicted_in_window"]) for y in per_year)
        ),
    }


# ---------------------------------------------------------------------------------- harness -------
def _run(
    signal: Any,
    bundle: dict[str, pd.DataFrame],
    *,
    exp_id: str,
    fee_bps: float | None = None,
    stack: str = "alpha",
    benchmark: pd.Series | None = None,
) -> Any:
    return run_experiment(
        signal,
        bundle,
        family=FAMILY,
        stack=stack,
        lookback=HOLD,
        holding=HOLD,
        n_trials=N_TRIALS,
        n_folds=N_FOLDS,
        periods_per_year=PPY,
        cost_scenario=None if fee_bps is not None else COST_SCENARIO,
        fee_bps=fee_bps,
        market=MARKET,
        construct=limit_aware_construct(MARKET),
        ledger_root=LEDGER,
        exp_id=exp_id,
        use_ledger_trials=False,  # n_trials already carries the family's 10 + this pod's 1
        benchmark=benchmark,
        min_delta_sharpe=0.0,
    )


def _signal(filtered: bool) -> Any:
    def sig(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        flags = b["st_flag"].astype(bool) if filtered else None
        return sleeve_weights(
            b["score"],
            b["raw_close"],
            flags,
            frac=FRAC,
            gross=GROSS,
            hold=HOLD,
            capital=CAPITAL_CNY,
            lot=LOT,
        )

    return sig


def _gates(res: Any) -> dict[str, Any]:
    return {g.name: {"severity": g.severity.value, "message": g.message} for g in res.gates}


def _gate(res: Any, name: str) -> Any:
    return next((g for g in res.gates if g.name == name), None)


def _bars_frame(close: pd.Series) -> pd.DataFrame:
    c = close.dropna()
    v = c.to_numpy()
    return pd.DataFrame(
        {"ts": c.index, "open": v, "high": v, "low": v, "close": v, "volume": np.ones(len(c))}
    )


# --------------------------------------------------------------------------------- evaluate -------
def evaluate(data: dict[str, Any], label: str) -> dict[str, Any]:
    close_all: pd.DataFrame = data["close_all"]
    members: pd.DataFrame = data["members"].reindex_like(close_all).fillna(False).astype(bool)
    data["members"] = members
    close = close_all.where(members).dropna(how="all", axis=1)
    score = data["score"].reindex(index=close.index, columns=close.columns).where(close.notna())
    start = score.notna().any(axis=1).idxmax()
    close = close.loc[start:]
    score = score.loc[start:]
    raw_close = data["raw_close"].reindex_like(close)
    at_limit = data["at_limit"].reindex_like(close).fillna(False).astype(bool)
    idx = pd.DatetimeIndex(close.index)
    years = sorted({d.year for d in idx if window_bounds(idx, d.year) is not None})
    print(
        f"sleeve panel {close.shape} {idx[0].date()}->{idx[-1].date()} windows {years}", flush=True
    )

    predicted_frames = {
        y: predict_st(data["income"], data["balance"], data["forecast"], year=y) for y in years
    }
    predicted = {y: set(pf.index[pf["predicted"]]) for y, pf in predicted_frames.items()}
    flags = window_flags(idx, close.columns, predicted)

    bundle = {
        "close": close,
        "at_limit": at_limit,
        "score": score,
        "raw_close": raw_close,
        "st_flag": flags.astype(float),
    }

    # audit receipts (sampled names + universe survivorship / size checks)
    sample = [c for c in close.columns if close[c].notna().sum() > 30][:40]
    audits = {c: audit_bars(_bars_frame(close[c])).to_dict() for c in sample[:8]}
    _, uni_checks = audit_universe({f"cn.stock.{c}": _bars_frame(close[c]) for c in sample})

    print("[run] sleeve_unfiltered", flush=True)
    res_u = _run(_signal(False), bundle, exp_id=f"podP_sleeve_unfiltered_{label}")
    print("[run] predST_filter", flush=True)
    res_f = _run(_signal(True), bundle, exp_id=f"podP_predST_filter_{label}")
    u_oos: pd.Series = res_u.detail["oos_returns"]
    f_oos: pd.Series = res_f.detail["oos_returns"]
    print("[run] predST_filter_overlay (benchmark = unfiltered OOS)", flush=True)
    res_ov = _run(
        _signal(True),
        bundle,
        exp_id=f"podP_predST_filter_overlay_{label}",
        stack="overlay",
        benchmark=u_oos,
    )
    central = cost_bps(MARKET, COST_SCENARIO)
    print(f"[run] 2x cost ({2 * central:.1f} bps)", flush=True)
    res_u2 = _run(
        _signal(False), bundle, exp_id=f"podP_sleeve_unfiltered_2x_{label}", fee_bps=2 * central
    )
    res_f2 = _run(
        _signal(True), bundle, exp_id=f"podP_predST_filter_2x_{label}", fee_bps=2 * central
    )

    boot = paired_block_bootstrap(u_oos, f_oos, block=BOOT_BLOCK, n=BOOT_N, seed=BOOT_SEED)
    boot2 = paired_block_bootstrap(
        res_u2.detail["oos_returns"],
        res_f2.detail["oos_returns"],
        block=BOOT_BLOCK,
        n=BOOT_N,
        seed=BOOT_SEED,
    )
    folds = per_fold(u_oos, f_oos, idx)
    fold_deltas = [fd["delta_sharpe"] for fd in folds if np.isfinite(fd["delta_sharpe"])]
    worst = min(
        folds, key=lambda fd: fd["delta_sharpe"] if np.isfinite(fd["delta_sharpe"]) else 9e9
    )

    w_unf = _signal(False)(bundle)
    w_f = _signal(True)(bundle)
    pred_rep = predictor_report(data, predicted_frames, close, w_unf)
    diff = (f_oos - u_oos.reindex(f_oos.index)).dropna()
    ov_gate = _gate(res_ov, "overlay_net_gain")

    return {
        "pod": "podP_predicted_st",
        "ticket": "qs-2ytu.3",
        "family": FAMILY,
        "market": MARKET,
        "label": label,
        "universe": UNIVERSE,
        "span": [str(idx[0].date()), str(idx[-1].date())],
        "oos_span": [str(u_oos.index.min().date()), str(u_oos.index.max().date())],
        "oos_n_obs": int(u_oos.dropna().shape[0]),
        "n_names": int(close.shape[1]),
        "windows": years,
        "n_trials": N_TRIALS,
        "n_trials_inherited": N_TRIALS_INHERITED,
        "n_trials_new": N_TRIALS_NEW,
        "trial_accounting": (
            f"family '{FAMILY}' max n_trials_effective {N_TRIALS_INHERITED} (ledger snapshot) + "
            f"{N_TRIALS_NEW} new arm (predST_filter) = {N_TRIALS}; unfiltered reproduction, overlay "
            "rerun and 2x-cost reruns are re-evaluations of counted configs (no new trials)"
        ),
        "central_cost_bps": central,
        "capital_cny": CAPITAL_CNY,
        "lot": LOT,
        "audit_bars_sample": audits,
        "universe_checks": [
            {"name": c.name, "severity": c.severity.value, "message": c.message} for c in uni_checks
        ],
        "sleeve_unfiltered": {
            "sharpe_5f_oos": float(res_u.sharpe),
            "verdict_gates": res_u.verdict,
            "gates": _gates(res_u),
            "max_dd": float(res_u.detail.get("max_dd", float("nan"))),
            "sharpe_2x_cost": float(res_u2.sharpe),
            "mean_gross": float(w_unf.sum(axis=1).loc[w_unf.sum(axis=1) > 0].mean()),
        },
        "predST_filter": {
            "sharpe_5f_oos": float(res_f.sharpe),
            "verdict_gates": res_f.verdict,
            "gates": _gates(res_f),
            "max_dd": float(res_f.detail.get("max_dd", float("nan"))),
            "sharpe_2x_cost": float(res_f2.sharpe),
            "mean_gross": float(w_f.sum(axis=1).loc[w_f.sum(axis=1) > 0].mean()),
        },
        "overlay_net_gain": {
            "verdict_gates": res_ov.verdict,
            "severity": ov_gate.severity.value if ov_gate else None,
            "message": ov_gate.message if ov_gate else None,
            "detail": {k: v for k, v in (ov_gate.detail if ov_gate else {}).items()},
        },
        "delta": {
            "delta_sharpe": boot["delta"],
            "bootstrap_95ci": [boot["ci_lo"], boot["ci_hi"]],
            "bootstrap": boot,
            "delta_sharpe_2x_cost": boot2["delta"],
            "bootstrap_2x_cost_95ci": [boot2["ci_lo"], boot2["ci_hi"]],
            "per_fold": folds,
            "per_fold_delta_sharpe": [fd["delta_sharpe"] for fd in folds],
            "folds_delta_nonneg": int(sum(d >= 0 for d in fold_deltas)),
            "worst_fold": worst,
            "regime_split": regime_split(u_oos, f_oos),
            "per_window": per_window(u_oos, f_oos, years),
            "diff_series_ann_mean": float(diff.mean() * PPY),
            "diff_series_ann_te": float(diff.std() * np.sqrt(PPY)),
            "frac_days_nonzero_diff": float((diff.abs() > 1e-12).mean()),
        },
        "predictor": pred_rep,
        "predicted_counts": {str(y): len(v) for y, v in predicted.items()},
    }


def judge(r: dict[str, Any]) -> dict[str, Any]:
    d, p = r["delta"], r["predictor"]
    ds = d["delta_sharpe"]
    lo = d["bootstrap_95ci"][0]
    prec = p["precision_zz1000"]
    ev = p["event_mean_rel_ret_to_apr30"]
    checks = {
        "P1_beats_noise": bool(np.isfinite(ds) and ds > 0 and np.isfinite(lo) and lo > 0),
        "P2_overlay_gate_ok": r["overlay_net_gain"]["severity"] == "ok",
        "P3_folds_nonneg": d["folds_delta_nonneg"] >= FOLDS_NONNEG_MIN,
        "P4_2x_cost": bool(
            np.isfinite(d["delta_sharpe_2x_cost"]) and d["delta_sharpe_2x_cost"] > 0
        ),
        "P5_mechanism": bool(
            prec is not None and prec >= PRECISION_MIN and ev is not None and ev < 0
        ),
    }
    passed = all(checks.values())
    if passed:
        cause = None
    elif p["n_book_names_removed_total"] == 0 or d["frac_days_nonzero_diff"] < 0.01:
        cause = (
            "no exposure: the sleeve (almost) never holds predicted-ST names, ΔSR≈0 by construction"
        )
    elif not checks["P5_mechanism"]:
        cause = (
            "priced in / weak predictor: predicted names do not underperform after 2/1 "
            "or precision below the pre-registered floor"
        )
    elif not checks["P1_beats_noise"]:
        cause = "noise: ΔSR CI straddles 0 (or ΔSR<=0)"
    else:
        cause = "failed " + ", ".join(k for k, v in checks.items() if not v)
    return {"verdict": "PASS" if passed else "REJECT", "checks": checks, "death_cause": cause}


def _write(result: dict[str, Any], label: str) -> Path:
    out = HERE / ("results_synthetic.json" if label == "synthetic" else "results.json")
    out.write_text(json.dumps(result, indent=2, default=str, ensure_ascii=False))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true", help="local synthetic positive control")
    args = ap.parse_args()
    if args.synthetic:
        data, label = _synthetic(), "synthetic"
    else:
        if not cn_axis_available("is_st") or not _score_path().is_file():
            print(f"needs fornax data + {_score_path()} — use --synthetic locally")
            return
        data, label = _load_fornax(), "zz1000"
    result = evaluate(data, label)
    j = judge(result)
    result.update(self_judgement=j, verdict=j["verdict"], death_cause=j["death_cause"])
    out = _write(result, label)
    d = result["delta"]
    print(json.dumps(j, indent=2, ensure_ascii=False))
    print(
        f"sleeve SR {result['sleeve_unfiltered']['sharpe_5f_oos']:.3f}  "
        f"filtered SR {result['predST_filter']['sharpe_5f_oos']:.3f}  "
        f"ΔSR {d['delta_sharpe']:+.4f} CI [{d['bootstrap_95ci'][0]:+.4f}, {d['bootstrap_95ci'][1]:+.4f}]  "
        f"2x ΔSR {d['delta_sharpe_2x_cost']:+.4f}  folds≥0 {d['folds_delta_nonneg']}/5"
    )
    print(f"per-fold ΔSR {[round(x, 4) for x in d['per_fold_delta_sharpe']]}")
    p = result["predictor"]
    print(
        f"predictor precision(zz1000) {p['precision_zz1000']}  recall(zz1000) {p['recall_zz1000']}  "
        f"precision(all) {p['precision_all']}  event rel ret→4/30 {p['event_mean_rel_ret_to_apr30']}  "
        f"book names removed {p['n_book_names_removed_total']}"
    )
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
