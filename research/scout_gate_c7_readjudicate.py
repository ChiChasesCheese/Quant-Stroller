"""qs-a0ek — first weak-lead re-adjudication: C7 FP-BAB (protocol in docs/for-agents.md).

qs-5cu (PR #401) tested 19 beta-neutral CONSTRUCTIONS for C8/C7/C3 and recorded C7's best
(`fp_bab` — Frazzini-Pedersen: each leg scaled by 1/its own beta, net beta == 0 by
construction) as **REJECT(weak-lead)**: OOS purged-CV Sharpe +0.338, DSR p=0.083 @ effective
N=62, gross +4.88%/yr, net +4.80%/yr — but self-disclosed three unresolved caveats: (1) it was
the argmax of 19 construction variants at ONE fixed (lookback=252, frac=0.1) parameter point
(never re-swept), (2) realized beta on that book was +0.11, not 0 — ~1.6%/yr of the +4.88%/yr
gross (0.11 x the ~14%/yr EW-market tailwind) is uncompensated residual market exposure, (3)
the parameters were never re-swept.

This script closes all three per the weak-lead re-adjudication protocol
(docs/for-agents.md "Weak-lead 复核协议"):

  (a) FIX THE BIAS FIRST: ``DimsonRiskContext`` replaces the plain rolling-OLS hedge beta
      (``RiskContext.beta_raw`` in ``scout_gate_beta_neutral.py``) with a causal, backward-only
      Dimson (1979) / Scholes-Williams (1977) estimator: beta = (beta_lag0 + beta_lag1) /
      (1 + rho_1), i.e. it ALSO regresses on yesterday's market return within the same trailing
      window and corrects for the market's own autocorrelation. This is the textbook fix for
      the downward bias naive trailing OLS beta has on names whose price partially reacts to
      market moves with a one-day lag (thin/nonsynchronous trading) — exactly the mechanism
      that would leave the "low-beta" leg actually higher-beta than measured, over-levering it
      1/beta and reintroducing net long-market exposure. The lead (mkt at t+1) term of the full
      two-sided Dimson/Scholes-Williams estimator is DROPPED — including it would need a
      market return not yet known at signal time, i.e. lookahead. Dropping it is conservative
      (understates the correction, does not manufacture one).
  (b) RE-SWEEP the parameters qs-5cu left fixed: ``lookback`` (the BAB ranking window, {126,
      252} — the same axis qs-jms/qs-5cu already used) x ``frac`` (leg size, {0.1, 0.2, 0.3} —
      the qs-jms axis {0.1, 0.2} plus one wider cut, since broader legs average more names'
      idiosyncratic beta-estimation noise, itself part of "fix the measurement" not "hunt for a
      better Sharpe"). 2 x 3 = 6 NEW configs, run via this module's ``run_grid`` — the exact
      accounting ``quant.experiment.search._run_grid`` uses (grid_size + family history charged
      to every row), reimplemented only to avoid an ``exp_id`` collision with qs-jms's own
      ``{family}_{i}`` ledger filenames already on disk in this SAME family — so n_trials is
      charged mechanically, not by hand.
  (c) CONTINUE n_trials: same ``family="qsjms_c7_bab"`` lineage qs-jms/qs-5cu wrote to. Every
      one of the 6 new grid rows is charged ``grid_size(6) + family_history(...)`` where
      ``family_history`` already returns 62 (qs-5cu's canonical row, ``n_trials_effective_scope
      == "family-union"``) — i.e. every new row here is charged >= 68, never resetting the
      count. The final verdict re-run additionally declares this round's own new-trial count
      (6) with ``use_ledger_trials=True`` on top of that lineage history — same "declare the
      round's own campaign size on top of family history" convention qs-jms's own verdict step
      used (deliberately conservative / never lenient, see ``ledger._cumulative_trials``).
  (d) WRITE BACK regardless of sign: the verdict prints to stdout and is recorded in the ledger
      (``research/ledger/qsjms_c7_bab*.parquet``, committed) whether PASS or REJECT.

Also runs BOTH overfitting cross-checks on the 6-config OOS return matrix — CSCV
(``probability_of_backtest_overfitting``) and CPCV (``cpcv_pbo``) — and lets
``run_experiment``'s automatic ``realized_beta_gate`` (PR #478 / qs-d847, causal rolling,
WARN-only) report the fixed book's realized net beta alongside the truncation gate (now
rebalance-cadence-scaled to ``holding``, PR #473 / qs-owbg).

Usage (fornax, repo cwd; script lives outside fornax's git-tracked tree):
    cd ~/workspace/zc/quant && PYTHONPATH=src ~/miniconda3/envs/zc/bin/python \
        ~/workspace/zc/qs_a0ek/scout_gate_c7_readjudicate.py \
        --ledger-root research/ledger \
        --out ~/workspace/zc/qs_a0ek/c7_readjudicate_results.json
"""

from __future__ import annotations

import argparse
import itertools
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path.cwd() / "research"))  # scout_gate_{beta_neutral,stack_e2e} live here
# when this script is deployed outside the repo tree (fornax: repo cwd, script in scratch dir)

from scout_gate_beta_neutral import RiskContext, _renorm, book_diagnostics
from scout_gate_stack_e2e import CANDIDATES, HOLDING, US_MIN_MEMBERS, build_data, c7_factor, zscore

from quant.alpha.cross_section import _month_start
from quant.core.market_structure import TradeMode
from quant.data.quality import Severity
from quant.experiment.harness import run_experiment
from quant.experiment.ledger import family_history
from quant.experiment.overfitting import cpcv_pbo, probability_of_backtest_overfitting

BETA_WINDOW = 252  # matches scout_gate_beta_neutral's hedge-beta window (C7's own lookback)
GRID: dict[str, list[Any]] = {"lookback": [126, 252], "frac": [0.1, 0.2, 0.3]}
FAMILY = "qsjms_c7_bab"  # SAME lineage qs-jms/qs-5cu wrote to — continues the ledger history
EW_MKT_ANN_PCT = 14.05  # research-log's EW-market annualized return, for the residual-beta math


class DimsonRiskContext(RiskContext):
    """``RiskContext`` with the hedge/leg-scaling beta replaced by a causal, backward-only
    Dimson (1979) / Scholes-Williams (1977) estimator. See module docstring (a)."""

    def __init__(self, close: pd.DataFrame, volume: pd.DataFrame) -> None:
        super().__init__(close, volume)
        mkt = self.mkt
        mkt_lag = mkt.shift(1)
        w, mp = BETA_WINDOW, BETA_WINDOW // 2
        cov0 = self.rets.rolling(w, min_periods=mp).cov(mkt)
        var0 = mkt.rolling(w, min_periods=mp).var()
        beta0 = cov0.div(var0.where(var0 > 0), axis=0)
        cov1 = self.rets.rolling(w, min_periods=mp).cov(mkt_lag)
        var1 = mkt_lag.rolling(w, min_periods=mp).var()
        beta1 = cov1.div(var1.where(var1 > 0), axis=0)
        rho1 = mkt.rolling(w, min_periods=mp).corr(mkt_lag)
        denom = (1.0 + rho1).where((1.0 + rho1).abs() > 1e-6)
        beta_dimson = beta0.add(beta1, axis=0).div(denom, axis=0)
        # Same causal convention as the parent: the value dated t is knowable at close of t-1.
        self.beta_raw = beta_dimson.shift(1)
        self.expos["beta"] = zscore(self.beta_raw)


_CTX_CACHE: dict[tuple[Any, ...], DimsonRiskContext] = {}


def dimson_risk_context(bundle: dict[str, pd.DataFrame]) -> DimsonRiskContext:
    close = bundle["close"]
    key = (close.index[0], close.index[-1], close.shape, tuple(close.columns[:3]))
    ctx = _CTX_CACHE.get(key)
    if ctx is None:
        if len(_CTX_CACHE) >= 4:
            _CTX_CACHE.pop(next(iter(_CTX_CACHE)))
        ctx = _CTX_CACHE[key] = DimsonRiskContext(close, bundle["volume"])
    return ctx


def build_fp_bab_book(
    bundle: dict[str, pd.DataFrame], ctx: DimsonRiskContext, *, lookback: int, frac: float
) -> pd.DataFrame:
    """Frazzini-Pedersen BAB book (each leg scaled 1/its own beta), Dimson-corrected beta,
    parametrized ``lookback`` (ranking window) x ``frac`` (leg size) — mirrors
    ``scout_gate_beta_neutral.build_book``'s ``fp_bab`` branch, minus the fixed-``BEST`` lookup,
    so both left-fixed params can be swept. Recomputed from the bundle on every call (never a
    precomputed panel closed over) so the harness's truncation gate exercises construction."""
    close = ctx.close
    idx = close.index
    assert isinstance(idx, pd.DatetimeIndex)
    factor = c7_factor(ctx.close_liq, lookback).reindex(index=idx, columns=close.columns)
    factor = factor.where(close.notna())
    w = pd.DataFrame(np.nan, index=idx, columns=close.columns)
    for i in np.flatnonzero(_month_start(idx)):
        t = idx[i]
        s = factor.iloc[i].dropna()
        row = pd.Series(0.0, index=close.columns)
        if len(s) >= 50:
            beta_t = ctx.beta_raw.loc[t].reindex(s.index)
            s2 = s[beta_t.notna()]
            if len(s2) >= 50:
                b2 = beta_t.loc[s2.index]
                k = max(1, int(len(s2) * frac))
                lo, hi = s2.nlargest(k).index, s2.nsmallest(k).index
                bl, bh = float(b2.loc[lo].mean()), float(b2.loc[hi].mean())
                if bl > 0.05 and bh > 0.05:  # non-positive leg beta would invert the leg
                    leg = pd.Series(0.0, index=close.columns)
                    leg.loc[lo] = 1.0 / bl / k
                    leg.loc[hi] = -1.0 / bh / k
                    row = _renorm(leg)
        w.iloc[i] = row
    return w.ffill().fillna(0.0)


def signal_for(lookback: int, frac: float) -> Any:
    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        ctx = dimson_risk_context(bundle)
        return build_fp_bab_book(bundle, ctx, lookback=lookback, frac=frac)

    return signal


def explicit_hedge_book(
    book: pd.DataFrame, ctx: DimsonRiskContext, *, window: int = 126
) -> pd.DataFrame:
    """Belt-and-suspenders SECOND fix (the ticket's "OR" alternative, applied ON TOP of the
    Dimson estimator, not instead of it): measure the book's OWN causal rolling beta — the
    identical estimator ``realized_beta_gate`` (PR #478) uses — and explicitly subtract that
    much EW-market exposure every day, so whatever residual the Dimson correction did not
    fully absorb is netted out directly rather than left to the estimator alone. Fully causal:
    ``rolling_beta`` is itself lagged one day (the beta used to hedge date t comes only from
    ``gross``/``mkt`` observations through t-1)."""
    from quant.portfolio.factor_risk import rolling_beta

    held = book.shift(1)
    gross = (held * ctx.rets.reindex(columns=book.columns)).sum(axis=1)
    book_beta = rolling_beta(gross, ctx.mkt, window=window).reindex(book.index).fillna(0.0)
    live = ctx.close.notna()
    n_live = live.sum(axis=1).replace(0, np.nan)
    hedge_weight = live.div(n_live, axis=0).mul(-book_beta, axis=0).fillna(0.0)
    return book.add(hedge_weight.reindex(columns=book.columns).fillna(0.0), fill_value=0.0)


def signal_for_hedged(lookback: int, frac: float) -> Any:
    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        ctx = dimson_risk_context(bundle)
        book = build_fp_bab_book(bundle, ctx, lookback=lookback, frac=frac)
        return explicit_hedge_book(book, ctx)

    return signal


def run_grid(
    bundle: dict[str, pd.DataFrame],
    *,
    grid: dict[str, list[Any]],
    family: str,
    lookback: int,
    holding: int,
    ledger_root: Path,
    exp_prefix: str,
    extra_trials: int = 0,
    **run_kwargs: Any,
) -> tuple[pd.DataFrame, dict[str, pd.Series]]:
    """``quant.experiment.search._run_grid``'s exact honest-accounting loop (grid_size +
    family history charged to every row), reimplemented ONLY so ``exp_id`` doesn't collide
    with qs-jms's own ``{family}_{i}`` filenames already sitting in the SAME ``family``
    lineage (``research/ledger/qsjms_c7_bab_0..3.parquet``) — overwriting those would destroy
    the original per-config evidence ``_run_grid``'s hardcoded ``f"{family}_{i}"`` naming
    would silently clobber. ``family=`` (the ledger column driving cumulative-DSR lookup) is
    unchanged from ``_run_grid``'s convention; only the on-disk filename prefix differs.
    ``extra_trials`` inflates the per-row charge for out-of-band trials this SAME round also
    spends (e.g. the belt-and-suspenders explicit-hedge check below) that aren't part of this
    particular grid, so every row this round still reflects the round's true total."""
    keys = list(grid)
    combos = [
        dict(zip(keys, values, strict=True))
        for values in itertools.product(*(grid[k] for k in keys))
    ]
    grid_size = len(combos)
    prior_trials, _ = family_history(ledger_root, family)
    charged = grid_size + extra_trials + prior_trials
    rows: list[dict[str, Any]] = []
    returns: dict[str, pd.Series] = {}
    for i, params in enumerate(combos):
        exp_id = f"{exp_prefix}_{i}"
        result = run_experiment(
            signal_for(**params),
            bundle,
            family=family,
            lookback=lookback,
            holding=holding,
            n_trials=charged,
            ledger_root=ledger_root,
            exp_id=exp_id,
            use_ledger_trials=False,
            **run_kwargs,
        )
        failing = [g.name for g in result.gates if g.severity is Severity.FAIL]
        returns[exp_id] = result.detail["oos_returns"]
        rows.append(
            {
                **params,
                "exp_id": exp_id,
                "verdict": result.verdict,
                "sharpe": result.sharpe,
                "n_trials": grid_size,
                "prior_trials": prior_trials,
                "charged_n_trials": charged,
                "failing_gate": ",".join(failing),
            }
        )
    frame = pd.DataFrame(rows).sort_values("sharpe", ascending=False).reset_index(drop=True)
    return frame, returns


def _gate_summary(res: Any) -> dict[str, Any]:
    dsr = next((g for g in res.gates if g.name == "deflated_sharpe"), None)
    beta_gate = next((g for g in res.gates if g.name == "realized_beta"), None)
    return {
        "verdict": res.verdict,
        "sharpe": float(res.sharpe),
        "failing_gates": [g.name for g in res.gates if g.severity is Severity.FAIL],
        "warn_gates": [g.name for g in res.gates if g.severity is Severity.WARN],
        "dsr_prob": float(dsr.detail.get("prob", float("nan"))) if dsr else float("nan"),
        "n_trials": int(dsr.detail.get("n_trials", -1)) if dsr else -1,
        "n_trials_effective": int(dsr.detail.get("n_trials", -1)) if dsr else -1,
        "realized_beta_causal": (
            float(beta_gate.detail.get("realized_beta", float("nan")))
            if beta_gate
            else float("nan")
        ),
        "realized_beta_gate_severity": beta_gate.severity.value if beta_gate else "n/a",
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--start", default="2010-01-01")
    ap.add_argument("--end", default=None)
    ap.add_argument("--ledger-root", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    np.random.seed(0)
    data, audit_note = build_data(args.start, args.end)
    bundle = {"close": data["close"], "volume": data["volume"]}
    close = data["close"]
    if close.shape[1] < US_MIN_MEMBERS:
        raise SystemExit(f"US panel too narrow ({close.shape}) — diagnose, don't fall back")
    print(
        f"[data] us.stock PIT panel {close.shape[0]}d x {close.shape[1]} names "
        f"({close.index[0].date()} -> {close.index[-1].date()}); "
        f"dropped artifacts {audit_note['excluded_artifact_names']}",
        flush=True,
    )

    spec = CANDIDATES["c7_bab"]
    embargo_lookback = int(spec["lookback"])  # 252, fixed embargo basis (matches qs-jms/qs-5cu)
    prior_cumulative_n_trials, _ = family_history(args.ledger_root, FAMILY)
    n_trials_this_round = (
        len(list(itertools.product(*GRID.values()))) + 1
    )  # 6 sweep configs + 1 explicit-hedge belt-and-suspenders check

    # --- (b)+(c): re-sweep lookback x frac on the Dimson-corrected book, family history
    # continues from qs-5cu's recorded 62 (family-union) automatically inside run_grid;
    # extra_trials=1 folds in the explicit-hedge check below so every row this round is
    # charged the round's TRUE total, not just this grid's own size.
    frame, returns = run_grid(
        bundle,
        grid=GRID,
        family=FAMILY,
        lookback=embargo_lookback,
        holding=HOLDING,
        ledger_root=args.ledger_root,
        exp_prefix="qsa0ek_c7_fp_bab_dimson",
        extra_trials=1,
        market="us.stock",
        declared_mode=TradeMode.LONG_SHORT,
    )
    print("[sweep] lookback x frac (Dimson-corrected beta):", flush=True)
    print(
        frame[["lookback", "frac", "sharpe", "verdict", "n_trials", "failing_gate"]].to_string(),
        flush=True,
    )

    matrix = pd.DataFrame(returns).dropna(how="any")
    cscv = probability_of_backtest_overfitting(matrix, n_splits=12)
    cpcv = cpcv_pbo(matrix, n_groups=6, n_test_groups=2, embargo=HOLDING)
    print(f"[overfitting] CSCV PBO={cscv['pbo']} (n_splits={cscv.get('n_splits')})", flush=True)
    print(
        f"[overfitting] CPCV PBO={cpcv['pbo']} "
        f"(n_splits={cpcv.get('n_splits')}, n_paths={cpcv.get('n_paths')})",
        flush=True,
    )

    # --- argmax of the sweep (disclosed, not hidden): the parameter point the estimator fix
    # is stress-tested at.
    top = frame.iloc[0]
    best_params = {"lookback": int(top["lookback"]), "frac": float(top["frac"])}
    charged_this_round = int(top["charged_n_trials"])

    # --- (a, part 2): the belt-and-suspenders explicit-hedge check on TOP of the Dimson
    # construction at best_params (the ticket's "OR explicitly subtract" alternative, applied
    # in addition to, not instead of, the estimator fix) — charged the SAME round total.
    hedged_result = run_experiment(
        signal_for_hedged(**best_params),
        bundle,
        family=FAMILY,
        lookback=embargo_lookback,
        holding=HOLDING,
        n_trials=charged_this_round,
        ledger_root=args.ledger_root,
        market="us.stock",
        declared_mode=TradeMode.LONG_SHORT,
        exp_id="qsa0ek_c7_fp_bab_dimson_hedged",
        use_ledger_trials=False,
    )
    hedged_verdict = _gate_summary(hedged_result)
    print(f"[hedged-check] best_params={best_params} -> {hedged_verdict}", flush=True)

    # --- final canonical verdict: whichever construction the realized-beta evidence below
    # actually supports gets the ``use_ledger_trials=True`` write that extends the family
    # lineage (declares this round's own new-trial count on top of family history — same
    # convention qs-jms's own verdict step used).
    ctx = dimson_risk_context(bundle)
    dimson_book = build_fp_bab_book(bundle, ctx, **best_params)
    dimson_construction = book_diagnostics(dimson_book, ctx)
    hedged_book = explicit_hedge_book(dimson_book, ctx)
    hedged_construction = book_diagnostics(hedged_book, ctx)
    print(f"[construction] dimson-only: {dimson_construction}", flush=True)
    print(f"[construction] dimson+explicit-hedge: {hedged_construction}", flush=True)

    # Selection rule (pre-registered, not Sharpe-cherry-picked): prefer whichever construction
    # actually achieves the stated objective — realized |beta| closer to zero. Both constructions
    # were charged for above; this only decides which one's row extends the ledger lineage.
    use_hedged = abs(hedged_construction["realized_beta_vs_ew_mkt"]) < abs(
        dimson_construction["realized_beta_vs_ew_mkt"]
    )
    final_signal = signal_for_hedged(**best_params) if use_hedged else signal_for(**best_params)
    final_construction = hedged_construction if use_hedged else dimson_construction
    final_exp_id = (
        "qsa0ek_c7_fp_bab_final_hedged" if use_hedged else "qsa0ek_c7_fp_bab_final_dimson_only"
    )
    result = run_experiment(
        final_signal,
        bundle,
        family=FAMILY,
        lookback=embargo_lookback,
        holding=HOLDING,
        n_trials=n_trials_this_round,
        ledger_root=args.ledger_root,
        market="us.stock",
        declared_mode=TradeMode.LONG_SHORT,
        exp_id=final_exp_id,
        use_ledger_trials=True,
    )
    verdict = _gate_summary(result)
    print(
        f"[FINAL verdict] construction={'dimson+hedge' if use_hedged else 'dimson-only'} "
        f"best_params={best_params} -> {verdict}",
        flush=True,
    )
    residual_beta_ann_pct = final_construction["realized_beta_vs_ew_mkt"] * EW_MKT_ANN_PCT
    print(
        f"[construction] FINAL residual beta x EW-market tailwind ~= "
        f"{residual_beta_ann_pct:.2f}%/yr of the "
        f"{final_construction['gross_ann_return_pct']:.2f}%/yr gross",
        flush=True,
    )

    results: dict[str, Any] = {
        "campaign": "qs-a0ek — weak-lead re-adjudication of C7 FP-BAB (qs-5cu REJECT(weak-lead))",
        "family": FAMILY,
        "fix_applied": (
            "(1) Dimson(1979)/Scholes-Williams(1977) backward-only causal beta (drops the "
            "lookahead-requiring lead term); replaces plain rolling-OLS hedge beta used for "
            "FP-BAB leg scaling. (2) belt-and-suspenders: explicit causal rolling-beta hedge "
            "overlaid on top, netting out whatever residual the estimator fix left."
        ),
        "grid": GRID,
        "prior_cumulative_n_trials": int(prior_cumulative_n_trials),
        "this_round_new_trials": n_trials_this_round,
        "cumulative_n_trials_after_this_round": int(prior_cumulative_n_trials)
        + n_trials_this_round,
        "sweep": frame.to_dict(orient="records"),
        "cscv_pbo": cscv,
        "cpcv_pbo": {
            k: v
            for k, v in cpcv.items()
            if k
            not in (
                "lambdas",
                "is_best",
                "is_sharpe",
                "oos_sharpe",
                "path_sharpe",
                "path_splits",
                "splits",
            )
        },
        "best_params": best_params,
        "dimson_only_construction": dimson_construction,
        "dimson_hedged_construction": hedged_construction,
        "hedged_check_verdict": hedged_verdict,
        "final_construction_used": "dimson+hedge" if use_hedged else "dimson-only",
        "verdict": verdict,
        "residual_beta_ann_pct_of_gross": residual_beta_ann_pct,
        "manual_audit": audit_note,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2, default=str))
    print(f"\n[done] wrote {args.out}", flush=True)


if __name__ == "__main__":
    main()
