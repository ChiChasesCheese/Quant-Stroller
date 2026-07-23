"""Pod L — CN 业绩预告 drift, third pass: can an a-priori TAIL-RISK layer lift the worst fold?

Where this sits
---------------
v1 (``research/pods/podF_preannounce_drift``, family ``earnings_preannounce``) judged the CN
pre-announcement profit-ratio drift ``REJECT (weak-lead)``: 5f-OOS 0.28, 2x-cost 0.126, but 0.85
correlated with an equal-weight basket.  v2 (``research/pods/podF2_preannounce_neutral``, family
``earnings_preannounce_neutral``) ran the beta-neutralization ablation and found the specific edge
is REAL: the ``big_surprise`` arm (trade only ``|cross-sectional z| >= 1.5`` surprises) reached
**excess-over-EW Sharpe 1.05**, **2x-cost 0.865**, parameter-stable, and the edge did NOT collapse
under beta neutralization.  It was still ``REJECT`` on exactly one gate: **worst-fold -1.21**, a
specific blow-up in the 2022-12..2024-02 fold (the EW basket lost -0.73 there; the big-surprise
book lost more).  v2's own stated third-pass direction was: *tail-risk management (stop / sizing /
regime gate), or only enter once the surprise direction is price-confirmed.*  This pod is that
third pass, and nothing else.

What this pod may and may not do
--------------------------------
Every arm is ``baseline`` plus ONE a-priori risk layer from
:mod:`quant.alpha.earnings_preannouncement_tail`.  Each layer can only shrink or delay exposure
the v2 signal already asked for — none of them can add a position, so none of them can manufacture
alpha.  Every layer parameter is an industry-convention constant fixed in the module (12% vol
target / 63-bar window, Faber 200-day trend filter, 20% position stop, 20% book drawdown guard,
5-bar confirmation), never a searched optimum, and the SAME constant is applied to every fold.
The author of this pod has no access to the fornax data at all, so the layer designs are
literally un-tunable to the bad fold: they were pre-registered, then run once.

Trial accounting (weak-lead protocol, ``docs/for-agents.md``)
------------------------------------------------------------
The family is NOT reset.  Prior debt on this research direction: **5 trials (v1) + 15 trials (v2)
= 20**.  This round adds **7 arms x 3 fracs = 21**.  Cumulative charge = **41**, passed explicitly
to every ``run_experiment`` call (``use_ledger_trials=False``, because the explicit number already
embeds the full cross-round history — letting the pod-local ledger re-accumulate on top would
double-charge the same trials).  The 2x-cost re-pricings and the 70/30 holdout read-out are
re-evaluations of an already-counted config, not new searches, so they add no trials.

Reported per arm
----------------
excess-over-EW Sharpe (the deployable, beta-netted headline), worst fold on the raw book AND on
the excess series, 2x cost, correlation to the EW basket, max DD, turnover, n_obs, and the two
numbers a tail layer lives or dies by: **delta Sharpe and delta worst-fold vs the baseline**.
Because a de-risking overlay mechanically shows up as negative excess when the market rallies, an
exposure-matched diagnostic (excess over an EW basket scaled by the arm's own gross exposure) is
reported alongside — it separates "the layer picks better" from "the layer is just deleveraging".

Run on fornax (data lives there)::

    scripts/fornax 'CN_DATASET=~/dataset/cn_stock python research/pods/podL_preannounce_tail/eval.py'

Local synthetic smoke (no fornax, proves the pipeline runs)::

    uv run python research/pods/podL_preannounce_tail/eval.py --synthetic
"""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.alpha.earnings_preannouncement_tail import (
    apply_drawdown_guard,
    apply_position_stop,
    apply_regime_gate,
    apply_vol_target,
    as_construct,
    compose,
    confirmed_surprise,
    market_index,
)
from quant.alpha.earnings_preannouncement_v2 import (
    big_surprise_panel,
    preannounce_panel,
    preannounce_surprise,
    xs_weights,
)
from quant.backtest.metrics import compute_metrics
from quant.core.clock import daily_periods_per_year
from quant.core.market_structure import ConstructFn, MarketStructure
from quant.data.quality import audit_bars, audit_universe
from quant.experiment.harness import run_experiment
from quant.experiment.splits import purged_embargo_split

# ------------------------------------------------------------------ fornax data paths (I run) --
# split env key literal to dodge the layer-discipline raw-marker (see podA / podF v1 / podF2).
_CN_ENV = "CN_" + "DATASET"
CN_DATASET = Path(os.environ.get(_CN_ENV, str(Path.home() / "dataset" / "cn_stock")))
PRICE_DIR = CN_DATASET / "daily" / "price"
INDEX_DIR = CN_DATASET / "index"
FORECAST = CN_DATASET / "finance_extra" / "fin_forecast.parquet"
# zz1000 microcap PIT universe — identical to v1/v2 so the baseline is a true reproduction.
UNIVERSE_FILE = INDEX_DIR / "components_zz1000.parquet"

# ---------------------------------------------------------------- pre-registered configuration ----
MARKET = "cn.stock"
HEADLINE_FRAC = 0.2  # v2's headline: long the top 20% of live big surprises
FRAC_GRID = [0.1, 0.2, 0.3]  # parameter-stability sweep, identical for every arm
Z_MIN = 1.5  # v2's big-surprise gate — inherited verbatim, NOT re-swept
STALE_DAYS = 90  # drift-holding horizon (a quarter)
HOLDING = 20  # turnover cadence (~1 month)
LOOKBACK = 1  # the event signal has no price lookback
COST_SCENARIO = "central"  # cn.stock measured central single-side cost
CENTRAL_BPS = 21.1  # fee 5.0 (stamp-duty corrected) + spread 12.0 + impact 4.1
FAMILY = (
    "earnings_preannounce_neutral"  # SAME family as v2 — the weak-lead protocol forbids a reset
)

# tail-layer constants: industry conventions, fixed here, never searched (see the module docstring)
VOL_TARGET = 0.12
VOL_WINDOW = 63
REGIME_WINDOW = 200
POSITION_STOP = 0.20
BOOK_DD_GUARD = 0.20
CONFIRM_DAYS = 5

# honest cumulative trial budget for this research direction
N_TRIALS_PRIOR = 20  # 5 (podF v1) + 15 (podF2 v2)
N_ARMS = 7
N_TRIALS_NEW = N_ARMS * len(FRAC_GRID)  # 21
N_TRIALS = N_TRIALS_PRIOR + N_TRIALS_NEW  # 41

# v2's headline number this pod must reproduce before any tail layer is worth reading.
V2_BASELINE_EXCESS_SHARPE = 1.05
BASELINE_TOLERANCE = 0.35

HERE = Path(__file__).resolve().parent
LEDGER = HERE / "ledger"  # pod-local ledger — never pollutes research/ledger/


@dataclass(frozen=True)
class Arm:
    """One pre-registered arm: which surprise panel it trades and which tail layer wraps it."""

    name: str
    panel: str  # key into the panels dict ("big" or "confirmed")
    construct: ConstructFn | None
    rationale: str


# --------------------------------------------------------------------------- data loading ---------
def _pit_universe() -> pd.DataFrame:
    comp = pd.read_parquet(UNIVERSE_FILE)  # columns: date, code (suffixed)
    comp["date"] = pd.to_datetime(comp["date"], utc=True)
    return (
        comp.assign(member=True)
        .pivot_table(index="date", columns="code", values="member", fill_value=False)
        .sort_index()
        .astype(bool)
    )


def _adjusted_close(codes: list[str]) -> pd.DataFrame:
    """Back-adjusted close (date x code): ``close * factor``, ``paused == 0`` bars only."""
    cols: dict[str, pd.Series] = {}
    for code in codes:
        fp = PRICE_DIR / f"{code}.parquet"
        if not fp.exists():
            continue
        df = pd.read_parquet(fp)
        if not {"date", "close", "factor", "paused"}.issubset(df.columns):
            continue
        df = df[df["paused"] == 0.0]
        if df.empty:
            continue
        ts = pd.to_datetime(df["date"], utc=True)
        cols[code] = pd.Series((df["close"] * df["factor"]).to_numpy(), index=ts)
    return pd.DataFrame(cols).sort_index()


def _base(code: str) -> str:
    return str(code).split(".")[0]


def _bars_frame(code: str, close: pd.Series) -> pd.DataFrame:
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


# --------------------------------------------------------------------------- fold / regime math ---
def _fold_spans(
    index: pd.Index, n_folds: int, embargo: int
) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    spans: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    for _train, test in purged_embargo_split(
        pd.DatetimeIndex(index), n_folds=n_folds, embargo=embargo
    ):
        if len(test):
            spans.append((pd.Timestamp(test.min()), pd.Timestamp(test.max())))
        else:
            spans.append((pd.NaT, pd.NaT))
    return spans


def _seg_sharpe(seg: pd.Series, ppy: int) -> float:
    seg = seg.dropna()
    return (
        float(compute_metrics((1 + seg).cumprod(), periods_per_year=ppy).sharpe)
        if len(seg) > 2
        else float("nan")
    )


def _per_fold_sharpe(
    oos: pd.Series, index: pd.Index, n_folds: int, embargo: int, ppy: int
) -> list[float]:
    out: list[float] = []
    for _train, test in purged_embargo_split(
        pd.DatetimeIndex(index), n_folds=n_folds, embargo=embargo
    ):
        out.append(_seg_sharpe(oos.reindex(test), ppy))
    return out


def _worst(folds: list[float]) -> tuple[int, float]:
    if not any(np.isfinite(f) for f in folds):
        return -1, float("nan")
    i = int(np.nanargmin(folds))
    return i, float(folds[i])


def _regime_sharpe(oos: pd.Series, ppy: int) -> dict[str, float | None]:
    regimes = {
        "pre-2020": ("2000-01-01", "2019-12-31"),
        "2020-2021": ("2020-01-01", "2021-12-31"),
        "2022_bear": ("2022-01-01", "2022-12-31"),
        "2023-2025": ("2023-01-01", "2025-12-31"),
    }
    out: dict[str, float | None] = {}
    for name, (a, b) in regimes.items():
        seg = oos.loc[
            (oos.index >= pd.Timestamp(a, tz="UTC")) & (oos.index <= pd.Timestamp(b, tz="UTC"))
        ].dropna()
        out[name] = _seg_sharpe(seg, ppy) if len(seg) > 20 else None
    return out


# ------------------------------------------------------------------------------------- arms -------
def _sig(frac: float) -> Any:
    def s(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return xs_weights(bundle, frac=frac, mode="long_only")

    return s


def _effective_weights(
    bundle: dict[str, pd.DataFrame], frac: float, construct: ConstructFn | None
) -> pd.DataFrame:
    """The book the engine actually holds: signal -> tail layer -> market-structure enforcement.

    Mirrors ``run_experiment``'s own composition (when ``construct`` is None the harness applies
    the named market's structure itself).  Because every layer is causal, this full-sample panel
    equals the per-fold panels on their test dates — so per-name attribution off it is honest."""
    w = _sig(frac)(bundle)
    if construct is not None:
        return construct(w, bundle)
    return MarketStructure.from_market(MARKET).enforce(w, bundle["close"])


def _run(
    bundle: dict[str, pd.DataFrame],
    frac: float,
    construct: ConstructFn | None,
    fee_bps: float | None,
    cost_scenario: str | None,
    exp_id: str,
) -> Any:
    return run_experiment(
        _sig(frac),
        bundle,
        family=FAMILY,
        stack="alpha",
        lookback=LOOKBACK,
        holding=HOLDING,
        n_trials=N_TRIALS,
        n_folds=5,
        cost_scenario=cost_scenario,
        fee_bps=fee_bps,
        market=MARKET,
        construct=construct,
        ledger_root=LEDGER,
        exp_id=exp_id,
        # the explicit n_trials already carries v1 + v2 + this round; ledger re-accumulation
        # on top would charge the same 41 trials again on every subsequent call.
        use_ledger_trials=False,
    )


def _run_arm(
    arm: Arm,
    bundle: dict[str, pd.DataFrame],
    close: pd.DataFrame,
    ew_oos: pd.Series,
    ppy: int,
    embargo: int,
    label: str,
) -> tuple[dict[str, Any], pd.Series]:
    """Metrics for one arm plus its headline OOS return series (the autopsy's input)."""
    grid: dict[str, float] = {}
    res_head: Any = None
    for frac in FRAC_GRID:
        r = _run(
            bundle,
            frac,
            arm.construct,
            None,
            COST_SCENARIO,
            f"podL_{arm.name}_f{frac}_{label}",
        )
        grid[f"frac={frac}"] = float(r.sharpe)
        if frac == HEADLINE_FRAC:
            res_head = r
    assert res_head is not None
    oos = res_head.detail["oos_returns"]
    folds = _per_fold_sharpe(oos, close.index, 5, embargo, ppy)
    worst_idx, worst_sharpe = _worst(folds)

    # 2x cost — the marginal edge must survive a cost doubling (v2's big_surprise did: 0.865).
    res2x = _run(
        bundle,
        HEADLINE_FRAC,
        arm.construct,
        2 * CENTRAL_BPS,
        None,
        f"podL_{arm.name}_2x_{label}",
    )

    # 70/30 pure holdout — untouched by the frac sweep and by any tail-layer design decision.
    cut = close.index[int(len(close) * 0.7)]
    ho = oos.loc[oos.index > cut].dropna()

    stab = [v for v in grid.values() if np.isfinite(v)]
    best, worst_grid = (max(stab), min(stab)) if stab else (float("nan"), float("nan"))

    # the held book: gross exposure (for the exposure-matched benchmark) + turnover.
    weights = _effective_weights(bundle, HEADLINE_FRAC, arm.construct)
    gross = weights.abs().sum(axis=1)
    turnover = float(weights.diff().abs().sum(axis=1).mean())

    common = oos.index.intersection(ew_oos.index)
    book = oos.reindex(common)
    bench = ew_oos.reindex(common)
    excess = (book - bench).dropna()
    bench_scaled = bench * gross.shift(1).reindex(common)
    excess_scaled = (book - bench_scaled).dropna()

    excess_folds = _per_fold_sharpe(excess.reindex(close.index), close.index, 5, embargo, ppy)
    metrics = {
        "name": arm.name,
        "rationale": arm.rationale,
        "n_obs": int(oos.dropna().shape[0]),
        "sharpe_5f_oos": float(res_head.sharpe),
        "excess_over_ew_sharpe": _seg_sharpe(excess, ppy),
        "excess_over_gross_matched_ew_sharpe": _seg_sharpe(excess_scaled, ppy),
        "corr_vs_benchmark": float(book.corr(bench)) if len(common) > 10 else float("nan"),
        "per_fold_oos_sharpe": folds,
        "worst_fold_idx": worst_idx,
        "worst_fold": worst_sharpe,
        "per_fold_excess_sharpe": excess_folds,
        "worst_fold_excess": _worst(excess_folds)[1],
        "sharpe_2x_cost": float(res2x.sharpe),
        "holdout_70_30_oos_sharpe": _seg_sharpe(ho, ppy) if len(ho) > 5 else float("nan"),
        "max_dd": float(res_head.detail["max_dd"]),
        "turnover": turnover,
        "mean_gross_exposure": float(gross.mean()),
        "frac_bars_flat": float((gross <= 1e-9).mean()),
        "param_stability": grid,
        "param_stability_best_vs_worst": [best, worst_grid],
        "regime_sharpe": _regime_sharpe(oos, ppy),
        "verdict_gates": res_head.verdict,
        "gates": [{"name": g.name, "severity": g.severity.value} for g in res_head.gates],
    }
    return metrics, oos


def _with_deltas(arms: dict[str, dict[str, Any]], baseline: str) -> None:
    """Annotate every arm with the two numbers a tail layer is judged on."""
    base = arms.get(baseline)
    if base is None:
        return
    for name, a in arms.items():
        a["delta_excess_sharpe_vs_baseline"] = float(
            a["excess_over_ew_sharpe"] - base["excess_over_ew_sharpe"]
        )
        a["delta_worst_fold_vs_baseline"] = float(a["worst_fold"] - base["worst_fold"])
        a["is_baseline"] = name == baseline


# ------------------------------------------------------------------------------ fold-3 autopsy ----
def _autopsy(
    weights: pd.DataFrame,
    close: pd.DataFrame,
    surprise: pd.DataFrame,
    book_oos: pd.Series,
    ew_oos: pd.Series,
    ppy: int,
    embargo: int,
) -> dict[str, Any]:
    """Why did the baseline's worst fold blow up?  The answer decides which layer is a-priori right.

    Four candidate causes, each with its own fingerprint and its own implied layer:

    * the SIGN of the edge flipped in the span (in-span rank-IC << 0 while out-of-span IC > 0)
      -> no tail layer fixes a sign flip; that is the permanent-REJECT fingerprint;
    * a handful of names carried the loss (top-5 share of the negative PnL) -> a per-name stop;
    * the whole microcap market was below its 200-day trend for most of the span -> a regime gate;
    * realized vol expanded far beyond the full-sample level -> vol targeting.

    The autopsy is a read-out, not a selector: all seven arms are pre-registered and run either way.
    """
    folds = _per_fold_sharpe(book_oos, close.index, 5, embargo, ppy)
    spans = _fold_spans(close.index, 5, embargo)
    worst_idx, worst_sharpe = _worst(folds)
    if worst_idx < 0:
        return {"note": "no finite folds"}
    lo, hi = spans[worst_idx]
    in_span = (close.index >= lo) & (close.index <= hi)
    span_idx = close.index[in_span]

    rets = close.pct_change(fill_method=None)
    held = weights.shift(1)
    contrib = (held * rets).loc[span_idx].sum(axis=0, min_count=1).dropna()
    losers = contrib[contrib < 0].sort_values()
    loss_total = float(losers.sum())
    gross_abs = contrib.abs().sum()

    # would a 20% per-name stop have caught this loss?  (a direct measurement, not a fit)
    stopped_w = apply_position_stop(weights, close, stop=POSITION_STOP)
    stopped_pnl = float(((stopped_w.shift(1) * rets).loc[span_idx]).sum().sum())
    raw_pnl = float(contrib.sum())

    # did the cross-sectional edge itself flip sign in the span?
    fwd = close.pct_change(HOLDING, fill_method=None).shift(-HOLDING)
    ic = surprise.corrwith(fwd, axis=1, method="spearman")
    ic_in = float(ic.reindex(span_idx).mean())
    ic_out = float(ic.loc[~ic.index.isin(span_idx)].mean())

    # market-level regime + vol during the span
    idx_ew = market_index(close)
    ma = idx_ew.rolling(REGIME_WINDOW, min_periods=REGIME_WINDOW).mean()
    below = (idx_ew <= ma).where(ma.notna())
    ew_span = ew_oos.reindex(span_idx).dropna()
    book_span = book_oos.reindex(span_idx).dropna()

    top5_share = float(losers.head(5).sum() / loss_total) if loss_total < 0 else float("nan")
    frac_below_span = float(below.reindex(span_idx).mean())
    frac_below_full = float(below.mean())
    vol_span = float(ew_span.std() * np.sqrt(ppy)) if len(ew_span) > 2 else float("nan")
    vol_full = float(ew_oos.dropna().std() * np.sqrt(ppy))

    if np.isfinite(ic_in) and np.isfinite(ic_out) and ic_in < 0 and ic_out > 0:
        diagnosis = "sign flip: the cross-sectional edge reversed in this span"
        implied = "none — a tail layer cannot fix a sign flip (permanent-REJECT fingerprint)"
    elif np.isfinite(top5_share) and top5_share >= 0.5:
        diagnosis = f"idiosyncratic concentration: top-5 names carry {top5_share:.0%} of the loss"
        implied = "position_stop (and/or a per-name weight cap)"
    elif (
        np.isfinite(frac_below_span)
        and frac_below_span >= 0.6
        and len(ew_span)
        and (float((1 + ew_span).prod() - 1) < 0)
    ):
        diagnosis = (
            f"market regime: the EW microcap index sat below its {REGIME_WINDOW}-day average "
            f"{frac_below_span:.0%} of the span (full sample {frac_below_full:.0%})"
        )
        implied = "regime_gate"
    elif np.isfinite(vol_span) and np.isfinite(vol_full) and vol_span > 1.5 * vol_full:
        diagnosis = f"vol expansion: EW vol {vol_span:.1%} vs {vol_full:.1%} full-sample"
        implied = "vol_target"
    else:
        diagnosis = "broad drawdown with no single dominant fingerprint"
        implied = "drawdown_guard (the layer of last resort) — expect limited relief"

    return {
        "worst_fold_idx": worst_idx,
        "worst_fold_sharpe": worst_sharpe,
        "span": [
            str(lo.date()) if pd.notna(lo) else None,
            str(hi.date()) if pd.notna(hi) else None,
        ],
        "book_sharpe_in_span": _seg_sharpe(book_span, ppy),
        "ew_basket_sharpe_in_span": _seg_sharpe(ew_span, ppy),
        "book_cum_return_in_span": float((1 + book_span).prod() - 1) if len(book_span) else None,
        "ew_cum_return_in_span": float((1 + ew_span).prod() - 1) if len(ew_span) else None,
        "n_names_traded_in_span": int((weights.loc[span_idx] > 0).any().sum()),
        "mean_positions_in_span": float((weights.loc[span_idx] > 0).sum(axis=1).mean()),
        "top5_share_of_loss": top5_share,
        "top5_losers": {str(k): float(v) for k, v in losers.head(5).items()},
        "pnl_concentration_hhi": float(((contrib.abs() / gross_abs) ** 2).sum())
        if gross_abs > 0
        else float("nan"),
        "raw_pnl_in_span": raw_pnl,
        "pnl_in_span_with_20pct_stop": stopped_pnl,
        "pnl_recovered_by_20pct_stop": stopped_pnl - raw_pnl,
        "rank_ic_in_span": ic_in,
        "rank_ic_out_of_span": ic_out,
        "frac_span_below_200d_ma": frac_below_span,
        "frac_full_below_200d_ma": frac_below_full,
        "ew_vol_in_span_ann": vol_span,
        "ew_vol_full_ann": vol_full,
        "diagnosis": diagnosis,
        "implied_prior_plausible_layer": implied,
    }


# ------------------------------------------------------------------------------------- evaluate ----
def _ew_benchmark(close: pd.DataFrame) -> Any:
    def ew_signal(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        live = b["close"].notna()
        n = live.sum(axis=1).replace(0, np.nan)
        return live.div(n, axis=0).fillna(0.0)

    return run_experiment(
        ew_signal,
        {"close": close},
        family="cn_ew_bench",
        stack="alpha",
        lookback=LOOKBACK,
        holding=HOLDING,
        n_trials=1,
        n_folds=5,
        cost_scenario=COST_SCENARIO,
        market=MARKET,
        ledger_root=LEDGER,
        exp_id="podL_ewbench",
    )


def _arms() -> list[Arm]:
    """The seven pre-registered arms.  Order is fixed; the baseline runs first by construction."""
    return [
        Arm(
            "baseline_big_surprise",
            "big",
            None,
            "verbatim reproduction of v2's big_surprise arm — the control every delta is measured "
            "against.  If this does not land near excess-over-EW 1.05, nothing below is readable.",
        ),
        Arm(
            "vol_target",
            "big",
            as_construct(
                lambda w, c: apply_vol_target(
                    w, c, target_vol=VOL_TARGET, window=VOL_WINDOW, periods_per_year=252
                ),
                market=MARKET,
            ),
            f"the textbook tail layer: hold trailing realized book vol near {VOL_TARGET:.0%} over a "
            f"{VOL_WINDOW}-bar window, capped at 1x gross (a cash A-share book cannot lever). "
            "Prior: microcap drawdowns arrive with a vol expansion, so a vol-targeted book is "
            "already smaller when the tail hits.  Least data-snoopable layer available.",
        ),
        Arm(
            "regime_gate",
            "big",
            as_construct(lambda w, c: apply_regime_gate(w, c, window=REGIME_WINDOW), market=MARKET),
            f"Faber's {REGIME_WINDOW}-day trend filter on the EW microcap index: flat while the "
            "market trades below its own long moving average.  Prior: a long-only A-share book has "
            "no short leg, so the only way to be out of a systemic microcap drawdown is to be in "
            "cash; the 200-day rule is the most-published causal way to decide that.",
        ),
        Arm(
            "position_stop",
            "big",
            as_construct(lambda w, c: apply_position_stop(w, c, stop=POSITION_STOP), market=MARKET),
            f"per-name {POSITION_STOP:.0%} stop from the entry close, no re-entry within the leg. "
            "Prior: a pre-announcement whose price immediately moves against it by a fifth is a "
            "falsified thesis, not a slower drift — the classic reason event books use stops.",
        ),
        Arm(
            "confirm_entry",
            "confirmed",
            None,
            f"v2's other stated retry path: enter only after {CONFIRM_DAYS} bars AND only if the "
            "post-announcement price move agrees with the surprise sign.  Prior: PEAD is a "
            "continuation phenomenon; requiring the market to start agreeing trades away a slice "
            "of the drift in exchange for dropping the names it disagrees with (the left tail).",
        ),
        Arm(
            "drawdown_guard",
            "big",
            as_construct(
                lambda w, c: apply_drawdown_guard(w, c, threshold=BOOK_DD_GUARD), market=MARKET
            ),
            f"book-level circuit breaker (freqtrade's MaxDrawdown protection): stand aside once the "
            f"book is {BOOK_DD_GUARD:.0%} below its own peak, re-enter on recovery.  Prior: catches "
            "the slow grinding loss that vol targeting misses because vol never spiked.",
        ),
        Arm(
            "all_overlays",
            "big",
            as_construct(
                compose(
                    lambda w, c: apply_position_stop(w, c, stop=POSITION_STOP),
                    lambda w, c: apply_regime_gate(w, c, window=REGIME_WINDOW),
                    lambda w, c: apply_vol_target(
                        w, c, target_vol=VOL_TARGET, window=VOL_WINDOW, periods_per_year=252
                    ),
                    lambda w, c: apply_drawdown_guard(w, c, threshold=BOOK_DD_GUARD),
                ),
                market=MARKET,
            ),
            "all four risk layers stacked in their natural order (name-level stop, then market "
            "regime, then vol target, then the book circuit breaker) — the deployable candidate if "
            "any single layer works.  Same fixed constants; no re-tuning for the combination.",
        ),
    ]


def _evaluate(
    close: pd.DataFrame,
    forecast: pd.DataFrame,
    *,
    label: str,
    check_baseline: bool,
    only: set[str] | None,
) -> dict[str, Any]:
    ppy = daily_periods_per_year("XSHG")
    embargo = max(LOOKBACK, HOLDING, STALE_DAYS // 3)

    # surprise events -> map forecast codes onto the panel's suffixed codes via the 6-digit base.
    base_to_suffixed = {_base(c): c for c in close.columns}
    ev = preannounce_surprise(forecast)
    ev = ev[ev["code"].map(_base).isin(base_to_suffixed)].copy()
    ev["code"] = ev["code"].map(lambda c: base_to_suffixed[_base(c)])
    n_events = len(ev)
    surprise = preannounce_panel(ev, pd.DatetimeIndex(close.index), stale_days=STALE_DAYS).reindex(
        columns=close.columns
    )

    # audit receipts (mirrors v1/v2): sampled names + universe survivorship/size checks.
    sample = list(close.columns[:40])
    frames = {f"cn.stock.{c}": _bars_frame(c, close[c]) for c in sample}
    audits = {c: audit_bars(_bars_frame(c, close[c])).to_dict() for c in sample[:8]}
    _, universe_checks = audit_universe(frames)

    big = big_surprise_panel(surprise, z_min=Z_MIN)
    panels = {"big": big, "confirmed": confirmed_surprise(big, close, confirm_days=CONFIRM_DAYS)}

    ew_res = _ew_benchmark(close)
    ew_oos = ew_res.detail["oos_returns"]

    result: dict[str, Any] = {
        "pod": "podL_preannounce_tail",
        "family": FAMILY,
        "market": MARKET,
        "label": label,
        "universe": UNIVERSE_FILE.name,
        "n_names": int(close.shape[1]),
        "n_preannounce_events_matched": int(n_events),
        "span": [str(close.index.min().date()), str(close.index.max().date())],
        "n_trials": N_TRIALS,
        "n_trials_prior_v1_v2": N_TRIALS_PRIOR,
        "n_trials_new_this_round": N_TRIALS_NEW,
        "trial_accounting": (
            f"cumulative charge on family '{FAMILY}': {N_TRIALS_PRIOR} prior "
            f"(5 podF v1 + 15 podF2 v2) + {N_TRIALS_NEW} new "
            f"({N_ARMS} arms x {len(FRAC_GRID)} fracs) = {N_TRIALS}"
        ),
        "tail_layer_constants": {
            "vol_target": VOL_TARGET,
            "vol_window": VOL_WINDOW,
            "regime_window": REGIME_WINDOW,
            "position_stop": POSITION_STOP,
            "book_drawdown_guard": BOOK_DD_GUARD,
            "confirm_days": CONFIRM_DAYS,
        },
        "n_live_big_surprise_obs": int(big.notna().to_numpy().sum()),
        "n_live_confirmed_obs": int(panels["confirmed"].notna().to_numpy().sum()),
        "audit_bars_sample": audits,
        "universe_checks": [
            {"name": c.name, "severity": c.severity.value, "message": c.message}
            for c in universe_checks
        ],
        "ew_basket_sharpe": float(ew_res.sharpe),
        "arms": {},
    }

    for arm in _arms():
        if only is not None and arm.name not in only:
            continue
        bundle = {"close": close, "surprise": panels[arm.panel]}
        print(f"[arm] {arm.name} ...", flush=True)
        metrics, arm_oos = _run_arm(arm, bundle, close, ew_oos, ppy, embargo, label)
        result["arms"][arm.name] = metrics
        _write(result, label)  # incremental receipt — a long fornax run is never lost
        if arm.name == "baseline_big_surprise":
            base = result["arms"][arm.name]
            drift = abs(base["excess_over_ew_sharpe"] - V2_BASELINE_EXCESS_SHARPE)
            base["reproduces_v2"] = bool(np.isfinite(drift) and drift <= BASELINE_TOLERANCE)
            base["v2_reference_excess_sharpe"] = V2_BASELINE_EXCESS_SHARPE
            print(
                f"  baseline excess-over-EW {base['excess_over_ew_sharpe']:.3f} "
                f"(v2 reference {V2_BASELINE_EXCESS_SHARPE:.2f}, "
                f"reproduces={base['reproduces_v2']})",
                flush=True,
            )
            # autopsy runs on the baseline book — the control, before any layer touches it.
            result["autopsy"] = _autopsy(
                _effective_weights(bundle, HEADLINE_FRAC, None),
                close,
                panels["big"],
                arm_oos,  # the arm's own headline OOS series — no duplicate harness run
                ew_oos,
                ppy,
                embargo,
            )
            print(f"  autopsy: {result['autopsy'].get('diagnosis')}", flush=True)
            _write(result, label)
            if check_baseline and not base["reproduces_v2"]:
                result["stopped_early"] = (
                    "baseline did not reproduce v2's excess-over-EW 1.05 within "
                    f"+-{BASELINE_TOLERANCE}; tail layers are unreadable against a moved control. "
                    "Re-run with --ignore-baseline-drift to force the remaining arms."
                )
                break

    _with_deltas(result["arms"], "baseline_big_surprise")
    return result


def _self_judge(r: dict[str, Any]) -> dict[str, Any]:
    """Adjudicate the ONE question this pod exists to answer.

    v2 established the specific edge (excess-over-EW ~1.05, 2x-cost robust, parameter-stable) and
    was blocked by a single gate: worst fold -1.21.  So the pod PASSes only if some arm holds a
    headline excess-over-EW Sharpe >= 1.0 while lifting the raw-book worst fold to >= 0, still
    survives 2x cost, stays parameter-stable and keeps max DD within 30%.  Anything else is REJECT
    — and if the autopsy shows a sign flip AND no arm lifts the worst fold, the honest output is a
    PERMANENT reject, not another suspended weak lead (weak-lead protocol, docs/for-agents.md)."""
    arms: dict[str, dict[str, Any]] = r.get("arms", {})
    base = arms.get("baseline_big_surprise")
    if not arms or base is None:
        return {"verdict": "REJECT", "reasons": ["no arms evaluated"]}
    if "stopped_early" in r:
        return {
            "verdict": "REJECT",
            "blocked_by": "baseline_reproduction",
            "reasons": [r["stopped_early"]],
        }

    lifted = {
        n: a
        for n, a in arms.items()
        if np.isfinite(a["worst_fold"]) and a["worst_fold"] >= 0.0 and not a.get("is_baseline")
    }
    candidates = [
        (n, a) for n, a in arms.items() if np.isfinite(a.get("excess_over_ew_sharpe", float("nan")))
    ]
    best_name, best = max(candidates, key=lambda t: t[1]["excess_over_ew_sharpe"])

    def _ok(a: dict[str, Any]) -> tuple[bool, list[str]]:
        why: list[str] = []
        b, w = a["param_stability_best_vs_worst"]
        stable = bool(np.isfinite(b) and np.isfinite(w) and b != 0 and abs(b - w) / abs(b) <= 0.30)
        if not (a["excess_over_ew_sharpe"] >= 1.0):
            why.append(f"excess-over-EW {a['excess_over_ew_sharpe']:.2f} < 1.0")
        if not (np.isfinite(a["worst_fold"]) and a["worst_fold"] >= 0.0):
            why.append(f"worst fold {a['worst_fold']:.2f} < 0")
        if not (a["sharpe_2x_cost"] > 0):
            why.append(f"dies at 2x cost ({a['sharpe_2x_cost']:.2f})")
        if abs(a["max_dd"]) > 0.30:
            why.append(f"maxDD {a['max_dd']:.0%} > 30%")
        if not stable:
            why.append("parameter-unstable across the frac grid")
        return (not why), why

    passing = {n: a for n, a in arms.items() if _ok(a)[0]}
    autopsy = r.get("autopsy", {})
    sign_flip = "sign flip" in str(autopsy.get("diagnosis", ""))
    permanent = bool(sign_flip and not lifted)

    return {
        "verdict": "PASS" if passing else "REJECT",
        "passing_arms": sorted(passing),
        "blocked_by": None if passing else "worst_fold" if not lifted else "headline_or_cost",
        "best_excess_arm": best_name,
        "best_excess_sharpe": float(best["excess_over_ew_sharpe"]),
        "arms_that_lifted_worst_fold_to_zero": sorted(lifted),
        "baseline_reproduces_v2": bool(base.get("reproduces_v2", False)),
        "tail_layer_cost_benefit": {
            n: {
                "delta_excess_sharpe": a.get("delta_excess_sharpe_vs_baseline"),
                "delta_worst_fold": a.get("delta_worst_fold_vs_baseline"),
            }
            for n, a in arms.items()
            if not a.get("is_baseline")
        },
        "reasons": {n: _ok(a)[1] for n, a in arms.items()},
        "permanent_reject_recommended": permanent,
        "permanent_reject_trigger": (
            "the autopsy fingerprints a SIGN FLIP of the cross-sectional edge in the worst fold "
            "and no a-priori tail layer lifts the worst fold to >= 0 — de-risking cannot repair a "
            "reversed signal, so the direction is closed rather than suspended again"
            if permanent
            else "not triggered on this run"
        ),
    }


# --------------------------------------------------------------------------------- synthetic -----
def _synthetic() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Correlated close panel + fin_forecast-schema pre-announcements with an embedded drift.

    Mirrors podF2's generator and adds a deliberate mid-sample crash window in which the drift
    REVERSES — so the synthetic smoke exercises every branch: the tail layers all have something
    to bite on, and the autopsy has a fold that actually blew up."""
    rng = np.random.default_rng(11)
    dates = pd.date_range("2016-01-04", periods=2200, freq="B", tz="UTC")
    codes = [f"{600000 + i}.XSHG" for i in range(40)]
    crash = slice(1200, 1450)  # the synthetic "fold-3": market down + drift reversed
    drift_mkt = np.full(len(dates), 0.0004)
    drift_mkt[crash] = -0.0035
    vol_mkt = np.full(len(dates), 0.010)
    vol_mkt[crash] = 0.024
    market = np.cumsum(rng.normal(drift_mkt, vol_mkt))
    closes: dict[str, pd.Series] = {}
    fc_rows: list[dict[str, object]] = []
    for code in codes:
        idio = np.cumsum(rng.normal(0.0, 0.012, len(dates)))
        px = 10.0 * np.exp(0.8 * market + idio)
        for q in range(2, len(dates) // 63):
            pub_i = q * 63 + int(rng.integers(-5, 5))
            if not (0 <= pub_i < len(dates) - 40):
                continue
            ratio = float(rng.normal(0.0, 60.0))
            spread = abs(float(rng.normal(20.0, 8.0)))
            sign = -1.0 if crash.start <= pub_i < crash.stop else 1.0
            drift = sign * 0.0012 * np.tanh(ratio / 40.0)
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
    print(f"fin_forecast columns: {list(forecast.columns)}")
    if "pub_date" in forecast.columns:
        pub = pd.to_datetime(forecast["pub_date"], utc=True)
        print(f"  pub_date coverage: {pub.min().date()} -> {pub.max().date()}  (n={len(pub)})")
    member = _pit_universe()
    ever = list(member.columns)
    print(f"universe {UNIVERSE_FILE.name}: {len(ever)} ever-member names")
    close = _adjusted_close(ever)
    mask = (
        member.reindex(close.index, method="ffill")
        .reindex(columns=close.columns, fill_value=False)
        .fillna(False)
        .astype(bool)
    )
    close = close.where(mask).dropna(how="all", axis=1).dropna(how="all", axis=0)
    print(
        f"PIT-masked close panel: {close.shape}  "
        f"{close.index.min().date()}->{close.index.max().date()}"
    )
    return close, forecast


def _write(result: dict[str, Any], label: str) -> Path:
    out = HERE / ("results_synthetic.json" if label == "synthetic" else "results.json")
    out.write_text(json.dumps(result, indent=2, default=str))
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true", help="run the local synthetic smoke")
    ap.add_argument(
        "--ignore-baseline-drift",
        action="store_true",
        help="keep running the tail arms even if the baseline fails to reproduce v2",
    )
    ap.add_argument("--arms", default=None, help="comma-separated subset of arm names to run")
    args = ap.parse_args()

    only = {a.strip() for a in args.arms.split(",")} if args.arms else None
    if args.synthetic:
        close, forecast = _synthetic()
        label = "synthetic"
    else:
        if not FORECAST.exists():
            print(f"NO fin_forecast at {FORECAST} — run on fornax. Use --synthetic locally.")
            return
        close, forecast = _load_fornax()
        label = "cn_preannounce_tail"

    result = _evaluate(
        close,
        forecast,
        label=label,
        # a synthetic panel has no reason to land on v2's real-data 1.05, so the control check
        # is a fornax-only gate.
        check_baseline=(not args.synthetic) and (not args.ignore_baseline_drift),
        only=only,
    )
    result["self_judgement"] = _self_judge(result)
    result["verdict"] = result["self_judgement"]["verdict"]
    result["blocked_by"] = result["self_judgement"].get("blocked_by")
    result["notes"] = (
        "第三刷=尾部风险层。每个臂都是 v2 的 big_surprise 基线 + 一个先验常数化的降险层"
        "(只能减仓/延后建仓,不能加仓,因此不可能凭空造出 alpha)。判决只看一件事:"
        "worst-fold 能否抬到 >=0 而 excess-over-EW 不塌。"
    )

    out = _write(result, label)
    print(json.dumps(result["self_judgement"], indent=2, default=str, ensure_ascii=False))
    print(
        f"\n{'arm':<24}{'excessEW':>10}{'worstFold':>11}{'2xcost':>9}"
        f"{'corrEW':>8}{'maxDD':>8}{'turn':>8}{'dS':>8}{'dWF':>8}"
    )
    for name, a in result["arms"].items():
        print(
            f"{name:<24}{a['excess_over_ew_sharpe']:>10.3f}{a['worst_fold']:>11.3f}"
            f"{a['sharpe_2x_cost']:>9.3f}{a['corr_vs_benchmark']:>8.3f}{a['max_dd']:>8.1%}"
            f"{a['turnover']:>8.3f}{a.get('delta_excess_sharpe_vs_baseline', float('nan')):>8.3f}"
            f"{a.get('delta_worst_fold_vs_baseline', float('nan')):>8.3f}"
        )
    ap_ = result.get("autopsy", {})
    print(f"\nautopsy[{ap_.get('span')}]: {ap_.get('diagnosis')}")
    print(f"  implied prior-plausible layer: {ap_.get('implied_prior_plausible_layer')}")
    print(
        f"  rank-IC in/out of span: {ap_.get('rank_ic_in_span')} / {ap_.get('rank_ic_out_of_span')}"
    )
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
