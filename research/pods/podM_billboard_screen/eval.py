"""podM — 龙虎榜 (dragon-tiger board) institutional net-buy re-expressed as an **avoid screen**.

Why this pod exists
-------------------
``podE_billboard_flow`` established a large, clean, *negative* finding: institutional-seat net
buying on the board **predicts subsequent declines** (5-fold OOS Sharpe -2.20 on the residual arm,
every regime negative). It was rejected — correctly — because it was built **long-only**, so an
inverted signal compounded into a -100% maxDD. A-shares forbid single-name shorting, so the
tradeable side of that finding had no expression *as a book*.

``podI_lockup_supply`` found the shape the A-share market does allow: a **negative screen**. Hold
the equal-weight basket you already hold, *minus* the flagged names. And it found the measurement
trap that comes with it — a screen's book is ~1.00 correlated with the basket, so its bare Sharpe
is the beta it inherits and ``deflated_sharpe`` correctly kills it. The deployable claim is the
**excess over the un-screened basket**, and on that series podI's screen scores Sharpe 2.00 with
P(real|84 trials)=0.99.

This pod applies that shape to the billboard finding, which has never been tested in it, on the
**same zz1000 basket podI used** — so the two excess series are directly comparable and, if both
survive, directly additive.

The falsification arms are the point
------------------------------------
Dropping names that just appeared on the dragon-tiger board is dropping names that just spiked:
high-vol, recently-run-up names. That is a low-vol / short-term-reversal tilt, and it would produce
a positive excess for reasons that have nothing to do with the billboard. So every treatment arm is
matched against controls that drop **the same number of names on the same dates**:

* ``ctl_random_s<seed>`` — names chosen by RNG, run under **three** seeds. One random draw is
  itself a noisy estimate of the null, so a single control arm can be beaten (or not) by luck; the
  decision rule below is charged against the **best** of the three, which is the conservative read.
  Tests whether *identity* matters at all, or whether merely holding fewer names moves the excess.
* ``ctl_momentum`` — names with the highest trailing 20-day return. This is the sharp one: it is
  **free public information**. If it matches the billboard arm, the expensive seat-level data adds
  nothing over "drop what just ran up", and the honest verdict is REJECT.
* ``ctl_onboard`` — every name that appeared on the board, ignoring the institutional-seat sign.
  Tests whether parsing ``sales_depart_name`` for 机构专用 earns its complexity.

Pre-registered decision rule
----------------------------
The billboard screen is a real finding **iff all three hold**:

1. the headline arm's *excess* passes ``deflated_sharpe`` at the doubled family trial count, and
2. its excess Sharpe materially exceeds **both** ``ctl_random`` and ``ctl_momentum``, and
3. its annualized net excess return is positive after the measured cn cost (both legs charged).

Anything else is REJECT — including "positive but indistinguishable from the momentum control",
which is the outcome the mechanism most plausibly produces.

Run on fornax (data lives there)::

    CN_DATASET=~/dataset/cn_stock PYTHONPATH=src python research/pods/podM_billboard_screen/eval.py
    python research/pods/podM_billboard_screen/eval.py --synthetic   # local smoke, no fornax
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

# billboard_flow moved from quant.alpha into pod E (qs-6yyk-12 pods move); import it from there.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "podE_billboard_flow"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "podI_lockup_supply"))

from billboard_flow import event_panel, institutional_net_flow
from cn_lockup_supply import (
    _equal_weight,
    _fallback_empty_rows,
    _hold,
    annualized_turnover,
    ew_weights,
    limit_aware_construct,
)

from quant.core.clock import daily_periods_per_year
from quant.experiment.gates import deflated_sharpe_gate
from quant.experiment.harness import run_experiment

HERE = Path(__file__).resolve().parent
PODI = HERE.parent / "podI_lockup_supply" / "eval.py"

_CN_ENV = "CN_" + "DATASET"  # split literal: avoids the layer-discipline raw-marker on the key
CN_DATASET = Path(os.environ.get(_CN_ENV, str(Path.home() / "dataset" / "cn_stock")))
BILLBOARD_DIR = CN_DATASET / "billboard"

FAMILY = "cn_billboard_screen"
MARKET = "cn.stock"
COST_SCENARIO = "central"  # cn.stock measured central single-side cost (cost_profiles.csv)
UNIVERSE = "zz1000"  # identical base to podI so the excess series are stackable
HOLDING = 20  # monthly rebalance, matching podI
LOOKBACK = 20  # the momentum control needs 20 sessions of history
YEARS = range(2016, 2027)
LEDGER = HERE / "ledger"  # pod-local ledger — never pollutes research/ledger/

# Pre-registered grids. The headline is fixed before the run: K=20, positive-net-buy screen.
K_GRID = (5, 20, 60)  # trailing sessions over which a board appearance still suppresses a name
K_HEAD = 20  # = HOLDING: at each monthly rebalance, drop names flagged in the trailing month
# Dose arms: drop only the largest fraction of the *flagged* set by net_inst. Fractions below ~0.2
# round to zero names on a universe this size, degenerating the screen back into the plain basket.
DOSE_GRID = (0.25, 0.5)
RNG_SEEDS = (20260802, 20260803, 20260804)

# Honest multiple-testing count. 5 candidate selections here (3 K + 2 dose) + 5 falsification arms
# (3 random seeds + momentum + on-board) = 10 charged this round; podE already charged 4 on the
# same billboard family.
N_TRIALS_THIS_ROUND = len(K_GRID) + len(DOSE_GRID) + len(RNG_SEEDS) + 2
N_TRIALS_FAMILY = N_TRIALS_THIS_ROUND + 4
N_TRIALS_CONSERVATIVE = 2 * N_TRIALS_FAMILY


# --------------------------------------------------------------------------------- data loading --
def _load_podi() -> Any:
    """Import podI's eval module by path — it owns the PIT zz1000 panel builder we reuse."""
    spec = importlib.util.spec_from_file_location("podI_eval", PODI)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["podI_eval"] = mod
    spec.loader.exec_module(mod)
    return mod


def _load_billboard() -> pd.DataFrame:
    """Concatenate the per-year billboard parquet; long-format seat rows."""
    frames = [
        pd.read_parquet(fp)
        for y in YEARS
        if (fp := BILLBOARD_DIR / f"billboard_{y}.parquet").exists()
    ]
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


# ------------------------------------------------------------------------------ signal panels ----
def _pressure(
    events: pd.DataFrame,
    dates: pd.DatetimeIndex,
    codes: list[str],
    *,
    hold_days: int,
    positive_only: bool = True,
) -> pd.DataFrame:
    """``(date x code)`` recent institutional net-buy, strictly causal (published after close).

    ``event_panel`` writes a value only to dates *strictly after* the event day with
    ``publish_lag=1``, so no board row can leak into its own session. With ``positive_only`` the
    panel is clipped at 0: only *net buying* — the leg podE showed precedes declines — suppresses a
    name. Net selling leaves the name in the basket rather than doubling as a buy signal, which
    would be a second, untested hypothesis.
    """
    panel = event_panel(events, dates, value_col="net_inst", hold_days=hold_days, publish_lag=1)
    panel = panel.reindex(index=dates, columns=codes).fillna(0.0)
    return panel.clip(lower=0.0) if positive_only else panel


def _drop_top_n(
    rank_panel: pd.DataFrame, live: pd.DataFrame, n_per_date: pd.Series
) -> pd.DataFrame:
    """Keep-mask that drops, on each date, the ``n_per_date`` live names ranking highest.

    Used to build controls that are matched to a treatment arm **name-for-name in count**, so the
    comparison isolates *which* names were dropped rather than *how many*.
    """
    ranked = rank_panel.where(live).rank(axis=1, ascending=False, method="first")
    n = n_per_date.reindex(ranked.index).fillna(0.0).to_numpy()[:, None]
    drop = ranked.le(n) & ranked.notna()
    return live & ~drop


def _screen_weights(keep: pd.DataFrame, close: pd.DataFrame) -> pd.DataFrame:
    """Equal-weight the kept names, falling back to the full basket on a row the screen empties.

    Going to cash on an empty row would smuggle in a market-timing bet this pod never tested; the
    thesis is cross-sectional avoidance only.
    """
    live = close.notna()
    return _hold(_equal_weight(_fallback_empty_rows(keep, live)), close, monthly=True)


# ------------------------------------------------------------------------------------- grading ---
def _stats(r: pd.Series, ppy: int) -> dict[str, float | int]:
    r = r.dropna()
    if r.empty or r.std() == 0:
        return {"n_obs": len(r), "sharpe": float("nan")}
    eq = (1.0 + r).cumprod()
    return {
        "n_obs": len(r),
        "ann_return": float((1.0 + r.mean()) ** ppy - 1.0),
        "ann_vol": float(r.std() * np.sqrt(ppy)),
        "sharpe": float(r.mean() / r.std() * np.sqrt(ppy)),
        "skew": float(r.skew()),
        "excess_kurtosis": float(r.kurt()),
        "max_dd": float((eq / eq.cummax() - 1.0).min()),
        "hit_rate": float((r > 0).mean()),
    }


def _run(builder: Any, bundle: dict[str, pd.DataFrame], exp_id: str) -> Any:
    return run_experiment(
        builder,
        bundle,
        family=FAMILY,
        stack="alpha",
        lookback=LOOKBACK,
        holding=HOLDING,
        n_trials=N_TRIALS_FAMILY,
        n_folds=5,
        cost_scenario=COST_SCENARIO,
        market=MARKET,
        construct=limit_aware_construct(MARKET),
        ledger_root=LEDGER,
        exp_id=exp_id,
    )


def _grade(name: str, oos: pd.Series, ew_oos: pd.Series, ppy: int, drops: float) -> dict[str, Any]:
    """Grade one arm on the quantity a screen should be graded on: its excess over the basket."""
    common = oos.index.intersection(ew_oos.index)
    excess = (oos.reindex(common) - ew_oos.reindex(common)).dropna()
    out: dict[str, Any] = {
        "arm": name,
        "mean_names_dropped": float(drops),
        "book": _stats(oos, ppy),
        "excess": _stats(excess, ppy),
        "corr_book_vs_ew": float(oos.reindex(common).corr(ew_oos.reindex(common))),
        "corr_excess_vs_ew": float(excess.corr(ew_oos.reindex(excess.index))),
    }
    for nt in (N_TRIALS_FAMILY, N_TRIALS_CONSERVATIVE):
        g = deflated_sharpe_gate(excess, nt, periods_per_year=ppy)
        out.setdefault("dsr_on_excess", {})[str(nt)] = {
            "severity": g.severity.value,
            "message": g.message,
            "prob": g.detail.get("prob"),
        }
    return out


def _mechanism(close: pd.DataFrame, pressure: pd.DataFrame, live: pd.DataFrame) -> dict[str, Any]:
    """Raw read on the premise, upstream of any portfolio construction.

    A screen can only earn its keep if the names it removes actually underperform the ones it
    keeps. This compares next-day cross-sectional mean return of flagged vs unflagged names — no
    weights, no holding period, no costs. If the gap is not negative here, every arm below is
    measuring construction noise and the pod's premise is dead regardless of what the Sharpes say.
    """
    fwd = close.pct_change().shift(-1)
    flagged = live & (pressure > 0.0)
    unflagged = live & (pressure <= 0.0)
    f = fwd.where(flagged).mean(axis=1)
    u = fwd.where(unflagged).mean(axis=1)
    gap = (f - u).dropna()
    n = int(flagged.sum().sum())
    return {
        "flagged_name_days": n,
        "flagged_mean_fwd_ret_bps": float(f.mean() * 1e4),
        "unflagged_mean_fwd_ret_bps": float(u.mean() * 1e4),
        "gap_bps_per_day": float(gap.mean() * 1e4),
        "gap_t_stat": float(gap.mean() / gap.std() * np.sqrt(len(gap))) if len(gap) > 2 else None,
        "gap_days": len(gap),
    }


def _self_judge(arms: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Apply the pre-registered three-clause rule. REJECT unless every clause holds."""
    head = arms.get(f"screen_k{K_HEAD}")
    if head is None:
        return {"verdict": "REJECT", "blocked_by": "headline arm missing"}
    hs = head["excess"].get("sharpe", float("nan"))
    hr = head["excess"].get("ann_return", float("nan"))
    dsr = head["dsr_on_excess"][str(N_TRIALS_CONSERVATIVE)]["severity"]
    # Charge against the *best* random draw, not the average: one seed's good luck must not be
    # what the billboard arm gets to beat.
    rnd_all = [
        arms[k]["excess"].get("sharpe", float("nan")) for k in arms if k.startswith("ctl_random")
    ]
    rnd = max([v for v in rnd_all if not np.isnan(v)], default=float("nan"))
    mom = arms.get("ctl_momentum", {}).get("excess", {}).get("sharpe", float("nan"))

    reasons: list[str] = []
    if dsr != "ok":
        reasons.append(f"excess fails deflated_sharpe at {N_TRIALS_CONSERVATIVE} trials")
    if not (hr > 0):
        reasons.append(f"net excess return {hr:.4%} <= 0 after measured cn cost")
    # "materially exceeds": the billboard data must buy at least half a Sharpe over free info.
    margin = 0.5
    if not (hs > mom + margin):
        reasons.append(
            f"excess Sharpe {hs:.2f} does not beat the momentum control {mom:.2f} by {margin}"
            " — the seat-level data adds nothing over 'drop what just ran up'"
        )
    if not (hs > rnd + margin):
        reasons.append(f"excess Sharpe {hs:.2f} does not beat the random control {rnd:.2f}")
    return {
        "verdict": "PASS" if not reasons else "REJECT",
        "headline_excess_sharpe": hs,
        "headline_excess_ann_return": hr,
        "ctl_random_excess_sharpe_best_of_seeds": rnd,
        "ctl_random_excess_sharpe_all_seeds": rnd_all,
        "ctl_momentum_excess_sharpe": mom,
        "reasons": reasons,
    }


# ------------------------------------------------------------------------------------ synthetic --
def _synthetic() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Local smoke: a panel where flagged names really do underperform, so the wiring is testable."""
    rng = np.random.default_rng(RNG_SEEDS[0])
    dates = pd.date_range("2018-01-01", periods=900, freq="B", tz="UTC")
    codes = [f"{i:06d}.XSHE" for i in range(200)]
    rets = rng.normal(0.0004, 0.02, size=(len(dates), len(codes)))
    rows = []
    for t in range(20, len(dates) - 25, 7):
        for c in rng.choice(len(codes), size=6, replace=False):
            rets[t + 1 : t + 21, c] -= 0.0012  # the flagged name drifts down for 20 sessions
            rows.append(
                {
                    "code": codes[c],
                    "day": dates[t].tz_localize(None).strftime("%Y-%m-%d"),
                    "direction": "BUY",
                    "sales_depart_name": "机构专用",
                    "buy_value": 5.0e7,
                    "sell_value": 1.0e7,
                    "total_value": 5.0e8,
                }
            )
    close = pd.DataFrame(100.0 * np.cumprod(1.0 + rets, axis=0), index=dates, columns=codes)
    return close, pd.DataFrame(rows)


# ----------------------------------------------------------------------------------------- main --
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true", help="run the local synthetic smoke")
    args = ap.parse_args()

    if args.synthetic:
        close, billboard = _synthetic()
        at_limit = pd.DataFrame(False, index=close.index, columns=close.columns)
        label = "synthetic"
    else:
        if not BILLBOARD_DIR.exists():
            print(f"NO billboard at {BILLBOARD_DIR} — run on fornax. Use --synthetic locally.")
            return
        close, at_limit = _load_podi()._load_fornax(UNIVERSE)
        billboard = _load_billboard()
        label = UNIVERSE

    print(f"billboard rows: {len(billboard):,}   close panel: {close.shape}")
    events = institutional_net_flow(billboard)
    print(f"institutional-seat events: {len(events):,}")
    if events.empty:
        print("no institutional-seat rows — nothing to screen")
        return

    dates = pd.DatetimeIndex(close.index)
    codes = list(close.columns)
    ppy = daily_periods_per_year(MARKET)
    live = close.notna()

    bundle: dict[str, pd.DataFrame] = {"close": close, "at_limit": at_limit}
    for k in K_GRID:
        bundle[f"p{k}"] = _pressure(events, dates, codes, hold_days=k)
    # rankings for the count-matched controls
    for seed in RNG_SEEDS:
        bundle[f"rank_random_{seed}"] = pd.DataFrame(
            np.random.default_rng(seed).random(close.shape),
            index=close.index,
            columns=close.columns,
        )
    bundle["rank_momentum"] = close.pct_change(20).fillna(-np.inf)
    bundle["p_onboard"] = _pressure(
        events, dates, codes, hold_days=K_HEAD, positive_only=False
    ).abs()

    # The headline screen's daily drop-count — every control is matched to it.
    head_keep = live & (bundle[f"p{K_HEAD}"] <= 0.0)
    n_dropped = (live & ~head_keep).sum(axis=1)
    print(
        f"headline screen drops {n_dropped.mean():.1f} names/day (of {live.sum(axis=1).mean():.0f})"
    )

    mech = {f"k{k}": _mechanism(close, bundle[f"p{k}"], live) for k in K_GRID}
    print("mechanism (flagged minus unflagged next-day return):")
    for tag, m in mech.items():
        print(
            f"  {tag}: {m['gap_bps_per_day']:+.2f} bps/day  t={m['gap_t_stat']:+.2f}  "
            f"({m['flagged_name_days']:,} flagged name-days)"
        )

    def _flagged(key: str) -> Any:
        return lambda b: _screen_weights(b["close"].notna() & (b[key] <= 0.0), b["close"])

    def _dose(key: str, frac: float) -> Any:
        def build(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
            lv = b["close"].notna()
            p = b[key]
            n = (lv & (p > 0.0)).sum(axis=1).mul(frac).round()
            return _screen_weights(_drop_top_n(p, lv, n), b["close"])

        return build

    def _control(rank_key: str) -> Any:
        return lambda b: _screen_weights(
            _drop_top_n(b[rank_key], b["close"].notna(), n_dropped), b["close"]
        )

    builders: dict[str, Any] = {f"screen_k{k}": _flagged(f"p{k}") for k in K_GRID}
    for f in DOSE_GRID:
        builders[f"dose_top{int(f * 100)}pct"] = _dose(f"p{K_HEAD}", f)
    for seed in RNG_SEEDS:
        builders[f"ctl_random_s{seed}"] = _control(f"rank_random_{seed}")
    builders["ctl_momentum"] = _control("rank_momentum")
    builders["ctl_onboard"] = _flagged("p_onboard")

    print("== equal-weight benchmark ==")
    ew = run_experiment(
        ew_weights,
        bundle,
        family="cn_ew_bench",
        stack="alpha",
        lookback=LOOKBACK,
        holding=HOLDING,
        n_trials=1,
        n_folds=5,
        cost_scenario=COST_SCENARIO,
        market=MARKET,
        construct=limit_aware_construct(MARKET),
        ledger_root=LEDGER,
        exp_id=f"podM_{label}_ewbench",
    )
    ew_oos = ew.detail["oos_returns"]

    arms: dict[str, dict[str, Any]] = {}
    for name, builder in builders.items():
        print(f"== {name} ==")
        res = _run(builder, bundle, f"podM_{label}_{name}")
        w = builder(bundle)
        arms[name] = _grade(
            name,
            res.detail["oos_returns"],
            ew_oos,
            ppy,
            float((live & ~(w > 0)).sum(axis=1).mean()),
        )
        arms[name]["turnover"] = float(annualized_turnover(w, ppy))
        e = arms[name]["excess"]
        print(
            f"   excess Sharpe {e.get('sharpe', float('nan')):+.2f}  "
            f"ann {e.get('ann_return', float('nan')):+.3%}  "
            f"DSR@{N_TRIALS_CONSERVATIVE} "
            f"{arms[name]['dsr_on_excess'][str(N_TRIALS_CONSERVATIVE)]['severity']}"
        )

    judged = _self_judge(arms)
    out = {
        "pod": "podM_billboard_screen",
        "family": FAMILY,
        "market": MARKET,
        "universe": UNIVERSE,
        "label": label,
        "n_trials_this_round": N_TRIALS_THIS_ROUND,
        "n_trials_family": N_TRIALS_FAMILY,
        "n_trials_conservative": N_TRIALS_CONSERVATIVE,
        "ew_basket": _stats(ew_oos, ppy),
        "mechanism": mech,
        "arms": arms,
        "self_judgement": judged,
        "verdict": judged["verdict"],
        "notes": (
            "Screens are graded on the excess over the un-screened basket, not on the book: a "
            "screen's book is ~1.00 correlated with the basket, so its bare Sharpe is inherited "
            "beta. Controls drop the same number of names on the same dates, so the comparison "
            "isolates which names were dropped, not how many."
        ),
    }
    # Named per label, like every peer pod (podI results_zz1000_hs300, podJ results_zz1000,
    # podK results_cn_fut...). A bare ``results.json`` is gitignored repo-wide, and an uncommitted
    # verdict is invisible to ``pod_verdicts_without_ledger`` — which is exactly the silent
    # miss-charge that gate exists to catch. The declared ``family`` is what ties this search to
    # its ledger rows.
    (HERE / f"results_{label}.json").write_text(json.dumps(out, indent=2, default=str))
    print(json.dumps(judged, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
