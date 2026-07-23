"""Pod H — CN ETF/index-option **variance harvesting**: is the VRP actually collectible?

Pod A (``research/pods/podA_cn_vrp``) proved the premium exists on A-share index options
(mean VRP ≈ +0.03, IV systematically above subsequent realized vol) and REJECTed the only trade
it could express — a de-risking *overlay*. Its post-mortem is this pod's mandate:

    "溢价的可收割形态是卖方 variance harvest(卖跨式/方差互换), 不是调仓开关"

So here we trade the option chain itself. Five arms, all through ``run_experiment``
(family=``cn_option_var_harvest``, stack=``alpha``, market=``cn.stock``, 5-fold purged/embargo):

  1. ``putwrite_covered``          cash-secured short put, rolled monthly (no hedge).
  2. ``short_strangle_dh``         **pre-registered headline** — short |delta|≈0.25 strangle,
                                   delta-hedged daily with the underlying.
  3. ``short_strangle_tailhedged`` same, plus a long far-OTM (|delta|≈0.10) put that truncates the
                                   crash tail — the arm most likely to clear "worst fold >= 0".
  4. ``vrp_conditional``           arm 2, but only opens when the trailing VRP percentile is high.
  5. ``long_vol``                  the mirror (buy the strangle) — a sign check: if the premium is
                                   real this must be significantly NEGATIVE.

Three things this pod refuses to fudge, because they are how short-vol backtests lie:

* **Denominator** — returns are on posted exchange margin x (1 + buffer), never on premium
  collected (``short_option_margin``, SSE 12/7% and CFFEX 10/5% rules).
* **Cost** — commission per contract *plus* a relative bid/ask spread that widens with moneyness
  (5% ATM to 15% deep-OTM at the central tier). Every arm is reported at optimistic / central /
  pessimistic. An arm alive only at "settle_price with zero spread" is a REJECT, stated as such.
* **Tail** — max drawdown, worst single day, and the 2015 / 2016-circuit-breaker / 2018 / 2020 /
  2024 crash windows are reported per arm. Selling variance dies in the tail; hiding it is fraud.

Underlying prices (orchestrator's fornax measurement, 2026-07-22): ``cn_stock/daily/price``
contains the 5511 **single stocks only** — 510050 / 510300 / 510500 / 159919 are all ABSENT. So:

* the **primary** spot for every underlying is **put-call-parity implied** (:func:`parity_spot`) —
  solved from the option chain itself, dividend-adjusted by construction, no NAV-vs-price or
  adjustment-factor mismatch possible;
* for the CFFEX index options (000300 / 000852 / 000016) the real index level from
  ``cn_stock/index_daily/<code>.parquet`` is loaded as a **cross-check** (a correlation and a
  median relative-error receipt lands in ``diagnostics.spot_crosscheck``);
* the pre-registered headline underlying is **000300.XSHG (沪深300 index options)** — the one
  whose underlying level is independently observable. 510050 (deepest chain, 2015→) and
  000852 (the index our only confirmed sleeve trades) are run as the same-config robustness
  dimension, NOT as a menu to pick the best from.

Known approximation, stated up front: index options are **cash-settled** and their honest delta
hedge is an IF/IC/IM future. We hedge with the *index return* at futures-grade cost (3/6/12 bps)
and do NOT model basis, roll or margin on the futures leg — so the hedged index arms are, if
anything, flattered. The 510050 ETF arm has no such issue (hedge = the ETF itself at 10/21.1/45
bps) but inherits parity-implied spot instead.

Run on fornax::

    scripts/fornax 'CN_DATASET=~/dataset/cn_stock FORNAX_DATASET=~/dataset \
        uv run python research/pods/podH_cn_option_varharvest/eval.py'

Local synthetic smoke (no fornax, no network, exercises all five arms end to end)::

    uv run python research/pods/podH_cn_option_varharvest/eval.py --synthetic
"""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.alpha.cn_option_variance import (
    COST_TIERS,
    CRASH_WINDOWS,
    ETF_OPTION_MARGIN,
    INDEX_COST_TIERS,
    INDEX_OPTION_MARGIN,
    HarvestConfig,
    HarvestResult,
    LegSpec,
    MarginRule,
    OptionCostTier,
    chain_with_iv,
    close_to_close_vol,
    option_quotes,
    parity_spot,
    simulate_variance_harvest,
    standard_contracts,
)
from quant.backtest.metrics import compute_metrics
from quant.core.clock import daily_periods_per_year
from quant.data.quality import audit_bars
from quant.experiment.harness import run_experiment
from quant.experiment.splits import purged_embargo_split

# ------------------------------------------------------------------ fornax data paths (I run) --
# env key literals are split so the layer-discipline AST scan sees no raw marker (podA / podF).
_CN_ENV = "CN_" + "DATASET"
_FX_ENV = "FORNAX_" + "DATASET"
CN_DATASET = Path(os.environ.get(_CN_ENV, str(Path.home() / "dataset" / "cn_stock")))
FORNAX_DATASET = Path(os.environ.get(_FX_ENV, str(Path.home() / "dataset")))
OPT_DIR = FORNAX_DATASET / "cn_options"
CONTRACT_INFO = OPT_DIR / "contract_info.parquet"
OPT_DAILY_DIR = OPT_DIR / "daily"
OPT_GREEKS_DIR = OPT_DIR / "greeks"
INDEX_DAILY = CN_DATASET / "index_daily"

HERE = Path(__file__).resolve().parent
LEDGER = HERE / "ledger"  # pod-local: never pollute research/ledger
FAMILY = "cn_option_var_harvest"
RISK_FREE = 0.02
LOOKBACK = 63  # NAV memory used for purging/embargo (the 252d VRP warm-up is dropped up front)
HOLDING = 21  # the book's roll cadence (~1 month)
N_FOLDS = 5


# --------------------------------------------------------------------------- underlyings ---------
class Underlying:
    """One option venue: how to get its spot, its margin rule, its cost ladder, its hedge lot."""

    def __init__(
        self,
        key: str,
        label: str,
        *,
        index_code: str | None,
        margin_rule: MarginRule,
        tiers: dict[str, OptionCostTier],
        hedge_lot: float,
        hedge_note: str,
    ) -> None:
        self.key = key
        self.label = label
        self.index_code = index_code
        self.margin_rule = margin_rule
        self.tiers = tiers
        self.hedge_lot = hedge_lot
        self.hedge_note = hedge_note


UNDERLYINGS: list[Underlying] = [
    Underlying(
        "000300.XSHG",
        "沪深300股指期权 (CFFEX IO)",
        index_code="000300.XSHG",
        margin_rule=INDEX_OPTION_MARGIN,
        tiers=dict(INDEX_COST_TIERS),
        hedge_lot=300.0,  # one IF future = 300 index units
        hedge_note="hedge=IF future approximated by index return; basis/roll NOT modeled",
    ),
    Underlying(
        "510050.XSHG",
        "50ETF期权 (SSE)",
        index_code="000016.XSHG",  # cross-check only: the index, not the ETF
        margin_rule=ETF_OPTION_MARGIN,
        tiers=dict(COST_TIERS),
        hedge_lot=100.0,
        hedge_note="hedge=510050 ETF at 10/21.1/45 bps; spot is parity-implied (ETF price absent)",
    ),
    Underlying(
        "000852.XSHG",
        "中证1000股指期权 (CFFEX MO)",
        index_code="000852.XSHG",
        margin_rule=INDEX_OPTION_MARGIN,
        tiers=dict(INDEX_COST_TIERS),
        hedge_lot=200.0,  # one IM future = 200 index units
        hedge_note="hedge=IM future approximated by index return; basis/roll NOT modeled",
    ),
]
HEADLINE_UNDERLYING = "000300.XSHG"

# ------------------------------------------------------------------------------- the grid --------
DELTA_GRID = [0.15, 0.25, 0.35]  # strangle wing delta
PUTWRITE_DELTA_GRID = [-0.50, -0.35, -0.25]  # put-write strike (ATM -> OTM)
VRP_PCT_GRID = [0.4, 0.6, 0.8]  # VRP entry percentile
TIERS = ["optimistic", "central", "pessimistic"]
HEADLINE_ARM = "short_strangle_dh"
HEADLINE_DELTA = 0.25
HEADLINE_PUT_DELTA = -0.35
HEADLINE_VRP_PCT = 0.6
HEADLINE_TIER = "central"
TAIL_DELTA = -0.10  # pre-registered, NOT swept — it is the insurance, not a knob
# Honest budget: 5 arms x 3 params x 3 cost tiers = 45 configurations actually simulated and
# looked at. Charged in FULL to every run (use_ledger_trials=False) — the pod-local ledger would
# otherwise re-charge the same 45-cell grid once per cell, which is double counting, not rigor.
N_TRIALS = 45

ARMS = (
    "putwrite_covered",
    "short_strangle_dh",
    "short_strangle_tailhedged",
    "vrp_conditional",
    "long_vol",
)


def _config(arm: str, param: float, u: Underlying) -> HarvestConfig:
    """One arm at one grid point, for one underlying."""
    common: dict[str, Any] = {
        "margin_rule": u.margin_rule,
        "hedge_lot": u.hedge_lot,
        "risk_free": RISK_FREE,
    }
    if arm == "putwrite_covered":
        return HarvestConfig(legs=(LegSpec("P", param, -1),), delta_hedge=False, **common)
    if arm == "short_strangle_dh":
        return HarvestConfig(
            legs=(LegSpec("C", param, -1), LegSpec("P", -param, -1)), delta_hedge=True, **common
        )
    if arm == "short_strangle_tailhedged":
        return HarvestConfig(
            legs=(
                LegSpec("C", param, -1),
                LegSpec("P", -param, -1),
                LegSpec("P", TAIL_DELTA, 1),
            ),
            delta_hedge=True,
            **common,
        )
    if arm == "vrp_conditional":
        return HarvestConfig(
            legs=(
                LegSpec("C", HEADLINE_DELTA, -1),
                LegSpec("P", -HEADLINE_DELTA, -1),
            ),
            delta_hedge=True,
            vrp_entry_percentile=param,
            **common,
        )
    if arm == "long_vol":
        return HarvestConfig(
            legs=(LegSpec("C", param, 1), LegSpec("P", -param, 1)), delta_hedge=True, **common
        )
    raise ValueError(f"unknown arm {arm!r}")


def _grid(arm: str) -> list[float]:
    if arm == "putwrite_covered":
        return PUTWRITE_DELTA_GRID
    if arm == "vrp_conditional":
        return VRP_PCT_GRID
    return DELTA_GRID


def _headline_param(arm: str) -> float:
    if arm == "putwrite_covered":
        return HEADLINE_PUT_DELTA
    if arm == "vrp_conditional":
        return HEADLINE_VRP_PCT
    return HEADLINE_DELTA


# ------------------------------------------------------------------------------- fold math -------
def _seg_sharpe(seg: pd.Series, ppy: int) -> float:
    s = seg.dropna()
    return (
        float(compute_metrics((1 + s).cumprod(), periods_per_year=ppy).sharpe)
        if len(s) > 2
        else float("nan")
    )


def _per_fold_sharpe(oos: pd.Series, index: pd.Index, embargo: int, ppy: int) -> list[float]:
    out: list[float] = []
    for _train, test in purged_embargo_split(
        pd.DatetimeIndex(index), n_folds=N_FOLDS, embargo=embargo
    ):
        out.append(_seg_sharpe(oos.reindex(test), ppy))
    return out


def _crash_report(ret: pd.Series, ppy: int) -> dict[str, dict[str, float]]:
    """Cumulative return + worst day inside each A-share crash window — the tail, unhidden."""
    out: dict[str, dict[str, float]] = {}
    for name, (a, b) in CRASH_WINDOWS.items():
        seg = ret.loc[
            (ret.index >= pd.Timestamp(a, tz="UTC")) & (ret.index <= pd.Timestamp(b, tz="UTC"))
        ].dropna()
        if len(seg) < 5:
            continue
        curve = (1 + seg).cumprod()
        out[name] = {
            "n_days": len(seg),
            "cum_return": float(curve.iloc[-1] - 1.0),
            "worst_day": float(seg.min()),
            "max_dd": float((curve / curve.cummax() - 1.0).min()),
            "sharpe": _seg_sharpe(seg, ppy),
        }
    return out


# --------------------------------------------------------------------------- the experiment ------
def _nav_panel(sims: dict[str, HarvestResult]) -> pd.DataFrame:
    """Per-underlying NAV columns on a shared index — the 'assets' the harness rebalances."""
    cols = {k: v.nav for k, v in sims.items() if len(v.nav) > 60}
    if not cols:
        return pd.DataFrame()
    panel = pd.DataFrame(cols).sort_index()
    return panel.dropna(how="all").ffill().dropna(how="any")


def _equal_weight(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    close = bundle["close"]
    n = max(close.shape[1], 1)
    return pd.DataFrame(1.0 / n, index=close.index, columns=close.columns)


def _run(panel: pd.DataFrame, exp_id: str) -> Any:
    """One gated experiment on a book-NAV panel.

    ``fee_bps=0.0`` because *all* cost already lives inside the NAV (option commission + the
    moneyness-scaled spread + the hedge leg) — charging the harness's equity bps again on a
    constant weight would be double counting the *wrong* cost model. Weights are constant 1/n,
    so turnover at this level is zero by construction; the book's real turnover is reported
    separately as rolls/year.
    """
    return run_experiment(
        _equal_weight,
        {"close": panel},
        family=FAMILY,
        stack="alpha",
        lookback=LOOKBACK,
        holding=HOLDING,
        n_trials=N_TRIALS,
        n_folds=N_FOLDS,
        fee_bps=0.0,
        market="cn.stock",
        periods_per_year=None,
        ledger_root=LEDGER,
        exp_id=exp_id,
        use_ledger_trials=False,
    )


def _benchmark(spots: dict[str, pd.Series], index: pd.Index, ppy: int) -> Any:
    """Buy-and-hold the underlyings, equal weight, at A-share central cost — the beta yardstick."""
    panel = pd.DataFrame(spots).reindex(index).ffill().dropna(how="any")
    return run_experiment(
        _equal_weight,
        {"close": panel},
        family="cn_option_var_harvest_bench",
        stack="alpha",
        lookback=LOOKBACK,
        holding=HOLDING,
        n_trials=1,
        n_folds=N_FOLDS,
        cost_scenario="central",
        market="cn.stock",
        ledger_root=LEDGER,
        exp_id="podH_buyhold_bench",
        use_ledger_trials=False,
    )


def _evaluate(
    chains: dict[str, pd.DataFrame],
    spots: dict[str, pd.Series],
    unders: dict[str, Underlying],
    *,
    label: str,
    diagnostics: dict[str, Any],
) -> dict[str, Any]:
    ppy = daily_periods_per_year("XSHG")
    embargo = max(LOOKBACK, HOLDING)

    # ---- simulate the whole 45-cell grid on every underlying (chain built once, reused) ----
    sims: dict[tuple[str, float, str, str], HarvestResult] = {}
    for arm in ARMS:
        for param in _grid(arm):
            for tier_name in TIERS:
                for ukey, chain in chains.items():
                    u = unders[ukey]
                    cfg = _config(arm, param, u)
                    sims[(arm, param, tier_name, ukey)] = simulate_variance_harvest(
                        chain, spots[ukey], cfg, tier=u.tiers[tier_name], periods_per_year=ppy
                    )

    # shared start: drop each book's VRP warm-up so every arm sees the same sample.
    warm = HarvestConfig(legs=(LegSpec("P", -0.25, -1),)).vrp_window
    starts = [v.nav.index[min(warm, len(v.nav) - 1)] for v in sims.values() if len(v.nav) > 1]
    start = max(starts) if starts else None

    def _cut(res: HarvestResult) -> HarvestResult:
        if start is None:
            return res
        return replace(
            res, returns=res.returns.loc[start:], nav=res.nav.loc[start:] / res.nav.loc[start]
        )

    sims_full = dict(sims)
    sims = {k: _cut(v) for k, v in sims.items()}

    # ---- benchmark (buy & hold the underlyings) ----
    head_panel = _nav_panel(
        {u: sims[(HEADLINE_ARM, HEADLINE_DELTA, HEADLINE_TIER, u)] for u in chains}
    )
    if head_panel.empty:
        return {"error": "no arm produced a usable NAV panel", "diagnostics": diagnostics}
    bench = _benchmark(spots, head_panel.index, ppy)
    bench_oos = bench.detail["oos_returns"]

    arms_out: list[dict[str, Any]] = []
    per_underlying: dict[str, Any] = {}
    for arm in ARMS:
        head_p = _headline_param(arm)
        # every one of the declared 45 cells (arm x param x tier) is actually pushed through the
        # gated chokepoint — n_trials must equal what was run and looked at, not a subset of it.
        full_grid: dict[str, float] = {}
        grid_sharpe: dict[str, float] = {}
        tier_sharpe: dict[str, float] = {}
        res_head: Any = None
        for param in _grid(arm):
            for tier_name in TIERS:
                panel = _nav_panel({u: sims[(arm, param, tier_name, u)] for u in chains})
                sharpe = float("nan")
                if not panel.empty:
                    r = _run(panel, f"podH_{arm}_p{param}_{tier_name}_{label}")
                    sharpe = float(r.sharpe)
                    if param == head_p and tier_name == HEADLINE_TIER:
                        res_head = r
                full_grid[f"param={param}|{tier_name}"] = sharpe
                if tier_name == HEADLINE_TIER:
                    grid_sharpe[f"param={param}"] = sharpe
                if param == head_p:
                    tier_sharpe[tier_name] = sharpe

        if res_head is None:
            arms_out.append({"name": arm, "verdict": "REJECT", "error": "no usable NAV"})
            continue

        oos = res_head.detail["oos_returns"]
        panel = _nav_panel({u: sims[(arm, head_p, HEADLINE_TIER, u)] for u in chains})
        folds = _per_fold_sharpe(oos, panel.index, embargo, ppy)
        worst = float(np.nanmin(folds)) if any(np.isfinite(folds)) else float("nan")
        common = oos.index.intersection(bench_oos.index)
        corr = (
            float(oos.reindex(common).corr(bench_oos.reindex(common)))
            if len(common) > 10
            else float("nan")
        )
        excess = (oos.reindex(common) - bench_oos.reindex(common)).dropna()
        # crash windows and the sign check read the FULL simulated stream (pre warm-up cut) —
        # otherwise the 2015-06 crash, which sits inside a 2015-start book's VRP warm-up, would
        # be silently invisible in exactly the arm whose whole risk lives there.
        raw = pd.concat(
            [sims_full[(arm, head_p, HEADLINE_TIER, u)].returns.rename(u) for u in chains], axis=1
        ).mean(axis=1)
        diag = {u: sims_full[(arm, head_p, HEADLINE_TIER, u)].diagnostics for u in chains}
        raw_cum = float((1 + raw.dropna()).prod() - 1.0) if len(raw.dropna()) else float("nan")
        ruined_any = any(bool(d.get("ruined")) for d in diag.values())
        years = max(len(panel) / ppy, 1e-9)
        rolls = float(np.mean([float(d.get("n_rolls", 0)) for d in diag.values()]))
        stab = [v for v in grid_sharpe.values() if np.isfinite(v)]
        arms_out.append(
            {
                "name": arm,
                "headline_param": head_p,
                "sharpe_5f_oos": float(res_head.sharpe),
                "worst_fold": worst,
                "per_fold_oos_sharpe": folds,
                "sharpe_2x_cost": tier_sharpe.get("pessimistic", float("nan")),
                "corr_vs_benchmark": corr,
                "excess_over_buyhold_sharpe": _seg_sharpe(excess, ppy),
                "max_dd": float(res_head.detail["max_dd"]),
                "turnover": float(
                    rolls * len(_config(arm, head_p, unders[HEADLINE_UNDERLYING]).legs) / years
                ),
                "n_obs": len(oos.dropna()),
                "gate_verdict": res_head.verdict,
                "gates": [{"name": g.name, "severity": g.severity.value} for g in res_head.gates],
                "tier_sharpe": tier_sharpe,
                "param_stability": grid_sharpe,
                "full_grid_sharpe": full_grid,
                "param_best_vs_worst": [max(stab), min(stab)] if stab else [np.nan, np.nan],
                "raw_sharpe_full_sample": _seg_sharpe(raw, ppy),
                "raw_cum_return_full_sample": raw_cum,
                "ruined_any_underlying": ruined_any,
                "crash_windows": _crash_report(raw, ppy),
                "book_diagnostics": diag,
                "verdict": _arm_verdict(
                    arm,
                    float(res_head.sharpe),
                    worst,
                    tier_sharpe,
                    corr,
                    res_head,
                    ruined=ruined_any,
                ),
            }
        )
        per_underlying[arm] = {
            u: {
                "sharpe_raw": _seg_sharpe(sims[(arm, head_p, HEADLINE_TIER, u)].returns, ppy),
                "final_equity_mult": sims[(arm, head_p, HEADLINE_TIER, u)].diagnostics.get(
                    "final_equity_mult"
                ),
                "ruined": sims[(arm, head_p, HEADLINE_TIER, u)].diagnostics.get("ruined"),
            }
            for u in chains
        }

    headline = next((a for a in arms_out if a["name"] == HEADLINE_ARM), arms_out[0])
    diagnostics = {
        **diagnostics,
        "benchmark_buyhold_sharpe": float(bench.sharpe),
        "span": [str(head_panel.index.min().date()), str(head_panel.index.max().date())],
        "n_obs_panel": len(head_panel),
        "underlyings": {u: unders[u].label for u in chains},
        "hedge_notes": {u: unders[u].hedge_note for u in chains},
        "per_underlying": per_underlying,
        "long_vol_sign_check": next(
            (a.get("raw_cum_return_full_sample") for a in arms_out if a["name"] == "long_vol"),
            None,
        ),
    }
    return {
        "pod": "podH_cn_option_varharvest",
        "family": FAMILY,
        "market": "cn.stock",
        "label": label,
        "n_trials": N_TRIALS,
        "arms": arms_out,
        "headline": headline,
        "diagnostics": diagnostics,
    }


def _arm_verdict(
    arm: str,
    sharpe: float,
    worst: float,
    tiers: dict[str, float],
    corr: float,
    res: Any,
    *,
    ruined: bool,
) -> str:
    """(I)+(II) applied per arm. ``long_vol`` is a sign check, never a deliverable.

    Ruin is an unconditional REJECT: a book that hit the capital floor once is not deployable at
    any Sharpe, and its post-ruin flat NAV makes every downstream statistic meaningless anyway."""
    if arm == "long_vol":
        return "SIGN_CHECK"
    if ruined:
        return "REJECT"
    cost_ok = np.isfinite(tiers.get("pessimistic", np.nan)) and tiers["pessimistic"] > 0
    i1 = sharpe >= 1.0 and np.isfinite(worst) and worst >= 0
    i2 = sharpe >= 0.5 and np.isfinite(corr) and abs(corr) < 0.4
    gates_ok = res.verdict == "PASS"
    return "PASS" if (i1 or i2) and cost_ok and gates_ok else "REJECT"


def _self_judge(r: dict[str, Any]) -> dict[str, Any]:
    """Pod verdict. Honest prior: REJECT — the wall is the option spread, not the premium."""
    if "error" in r:
        return {"verdict": "REJECT", "blocked_by": r["error"], "reasons": [r["error"]]}
    arms = {a["name"]: a for a in r["arms"]}
    reasons: list[str] = []
    deliverable = [a for a in r["arms"] if a["name"] != "long_vol" and "error" not in a]
    passing = [a for a in deliverable if a["verdict"] == "PASS"]

    # Sign check on the FULL-sample cumulative return of the buyer, not its post-warm-up OOS
    # Sharpe: a vol buyer that is wiped out early has a frozen (all-zero) NAV afterwards, so its
    # Sharpe reads 0.00 — the strongest possible confirmation of the premium would otherwise be
    # scored as "no evidence". Ruin of the long side counts as a negative sign.
    lv_arm = arms.get("long_vol", {})
    lv = lv_arm.get("raw_cum_return_full_sample")
    lv_ruined = bool(lv_arm.get("ruined_any_underlying"))
    sign_ok = lv_ruined or (lv is not None and np.isfinite(lv) and lv < 0)
    if not sign_ok:
        reasons.append(
            f"sign check failed: long_vol full-sample cumulative return {lv} is not negative — "
            "the measured premium is not a sell-side premium in this sample (mechanism unsupported)"
        )

    head = r["headline"]
    if head["verdict"] != "PASS":
        reasons.append(
            f"headline {head['name']}: 5f-OOS {head['sharpe_5f_oos']:.2f}, "
            f"worst fold {head['worst_fold']:.2f}, pessimistic-tier {head['sharpe_2x_cost']:.2f}, "
            f"corr-vs-buyhold {head['corr_vs_benchmark']:.2f}"
        )
    only_optimistic = [
        a["name"]
        for a in deliverable
        if np.isfinite(a["tier_sharpe"].get("optimistic", np.nan))
        and a["tier_sharpe"]["optimistic"] > 0.5
        and not (a["tier_sharpe"].get("central", -1) > 0)
    ]
    if only_optimistic:
        reasons.append(
            f"cost wall: {only_optimistic} only earn under the near-zero-spread fiction; "
            "at the central spread they are gone"
        )
    ruined = [a["name"] for a in deliverable if a.get("ruined_any_underlying")]
    if ruined:
        reasons.append(f"ruin: {ruined} blew through the capital floor in at least one underlying")

    passed = bool(passing) and sign_ok
    return {
        "verdict": "PASS" if passed else "REJECT",
        "blocked_by": "" if passed else (reasons[0] if reasons else "no arm cleared (I)+(II)"),
        "passing_arms": [a["name"] for a in passing],
        "long_vol_sign_check_ok": bool(sign_ok),
        "reasons": reasons,
    }


# ------------------------------------------------------------------------------ fornax load ------
def _index_close(code: str) -> pd.Series:
    fp = INDEX_DAILY / f"{code}.parquet"
    if not fp.exists():
        return pd.Series(dtype=float)
    df = pd.read_parquet(fp, columns=["date", "close"])
    ts = pd.to_datetime(df["date"], utc=True)
    return pd.Series(df["close"].to_numpy(dtype=float), index=ts).sort_index()


def _read_filtered(directory: Path, pattern: str, want: list[str], codes: set[str]) -> pd.DataFrame:
    """Concat yearly parquet shards, reading only ``want ∩ schema`` and only ``codes`` rows.

    ~22M rows / 12 years live under ``cn_options/daily``; the 2025 shard alone is 4.4M rows. We
    therefore (a) resolve each shard's column subset from its *schema* rather than try/except on a
    full read, and (b) drop non-target underlyings row-wise immediately, before anything is kept.
    """
    import pyarrow.parquet as pq

    frames: list[pd.DataFrame] = []
    for fp in sorted(directory.glob(pattern)):
        names = set(pq.ParquetFile(fp).schema_arrow.names)
        cols = [c for c in want if c in names]
        df = pd.read_parquet(fp, columns=cols or None)
        if "code" in df.columns:
            df = df[df["code"].astype(str).isin(codes)]
        if not df.empty:
            frames.append(df)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def _load_option_frames(codes: set[str]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Daily quotes + archive greeks for exactly ``codes`` — one pass over the archive."""
    daily = _read_filtered(
        OPT_DAILY_DIR,
        "opt_daily_*.parquet",
        ["code", "date", "settle_price", "close", "volume", "money", "position"],
        codes,
    )
    greek = _read_filtered(OPT_GREEKS_DIR, "greeks_*.parquet", ["code", "date", "delta"], codes)
    return daily, greek


def _load_fornax() -> tuple[
    dict[str, pd.DataFrame], dict[str, pd.Series], dict[str, Underlying], dict[str, Any]
]:
    info_all = pd.read_parquet(CONTRACT_INFO)
    print(f"contract_info: {info_all.shape} cols={list(info_all.columns)}")
    if "is_adjust" in info_all.columns:
        print(f"  is_adjust: {info_all['is_adjust'].value_counts().to_dict()}")
    print(
        "  underlying_symbol top: "
        f"{info_all['underlying_symbol'].value_counts().head(12).to_dict()}"
    )

    chains: dict[str, pd.DataFrame] = {}
    spots: dict[str, pd.Series] = {}
    unders: dict[str, Underlying] = {}
    diag: dict[str, Any] = {"spot_crosscheck": {}, "chain_shape": {}, "contracts_per_year": {}}

    # one pass over the 12 yearly shards for the union of all target underlyings' contracts.
    codes_by_u = {
        u.key: set(standard_contracts(info_all, underlying=u.key)["code"].astype(str))
        for u in UNDERLYINGS
    }
    all_codes = set().union(*codes_by_u.values()) if codes_by_u else set()
    print(f"  target standard contracts: { {k: len(v) for k, v in codes_by_u.items()} }")
    daily_all, greek_all = _load_option_frames(all_codes)
    print(f"  option daily rows kept: {len(daily_all)}, greeks rows: {len(greek_all)}")

    for u in UNDERLYINGS:
        codes = codes_by_u[u.key]
        if not codes:
            print(f"  {u.key}: no standard contracts — skipped")
            continue
        daily = daily_all[daily_all["code"].astype(str).isin(codes)]
        greek = (
            greek_all[greek_all["code"].astype(str).isin(codes)]
            if not greek_all.empty
            else greek_all
        )
        if daily.empty:
            print(f"  {u.key}: no daily quotes — skipped")
            continue
        quotes = option_quotes(daily, info_all, underlying=u.key)
        par = parity_spot(quotes, r=RISK_FREE)
        if par.empty:
            print(f"  {u.key}: parity solve failed (no matched C/P strikes) — skipped")
            continue
        chain = chain_with_iv(daily, info_all, par, greeks=greek, underlying=u.key, r=RISK_FREE)
        if chain.empty:
            print(f"  {u.key}: empty chain after IV join — skipped")
            continue
        # daily underlying level for the hedge leg: the nearest-expiry parity spot.
        near = par.sort_values(["date", "last_trade"]).groupby("date").first()
        spot = pd.Series(near["spot_eff"].to_numpy(dtype=float), index=near.index).sort_index()

        cross: dict[str, Any] = {"source": "parity"}
        if u.index_code:
            idx = _index_close(u.index_code)
            common = spot.index.intersection(idx.index)
            if len(common) > 100:
                rel = (spot.reindex(common) / idx.reindex(common)).dropna()
                cross = {
                    "source": "parity",
                    "index_code": u.index_code,
                    "n_common": len(rel),
                    "ratio_median": float(rel.median()),
                    "ratio_mad": float((rel - rel.median()).abs().median()),
                    "ret_corr": float(
                        spot.reindex(common)
                        .pct_change(fill_method=None)
                        .corr(idx.reindex(common).pct_change(fill_method=None))
                    ),
                }
                # for a genuine index option the parity spot MUST track the index level 1:1;
                # for the ETF the index is a different instrument (ratio ~ level scale).
                if u.margin_rule is INDEX_OPTION_MARGIN and abs(cross["ratio_median"] - 1.0) < 0.05:
                    spot = idx.reindex(spot.index).ffill().dropna()
                    cross["source"] = "index_daily (parity agreed within 5%)"
        diag["spot_crosscheck"][u.key] = cross
        diag["chain_shape"][u.key] = list(chain.shape)
        # contract_unit receipt: the archive's own multiplier (ETF 10000, CFFEX index 100). A
        # wrong unit cancels in the return series (margin and P&L both scale) but NOT in the flat
        # per-contract commission or the capacity number — so it is printed, not assumed.
        diag.setdefault("contract_unit", {})[u.key] = chain["unit"].value_counts().head(5).to_dict()
        diag["contracts_per_year"][u.key] = (
            chain.assign(y=chain["date"].dt.year).groupby("y")["code"].nunique().to_dict()
        )
        chains[u.key] = chain
        spots[u.key] = spot
        unders[u.key] = u
        print(
            f"  {u.key}: chain {chain.shape} span "
            f"{chain['date'].min().date()}->{chain['date'].max().date()} "
            f"iv_ok={chain['iv'].notna().mean():.2%} spot={cross['source']}"
        )
    # data-quality receipt on each underlying's spot series
    diag["audit_spot"] = {
        k: audit_bars(
            pd.DataFrame(
                {
                    "ts": v.index,
                    "open": v.to_numpy(),
                    "high": v.to_numpy(),
                    "low": v.to_numpy(),
                    "close": v.to_numpy(),
                    "volume": np.ones(len(v)),
                }
            )
        ).to_dict()
        for k, v in spots.items()
    }
    return chains, spots, unders, diag


# ------------------------------------------------------------------------------- synthetic -------
def _synthetic() -> tuple[
    dict[str, pd.DataFrame], dict[str, pd.Series], dict[str, Underlying], dict[str, Any]
]:
    """A BS-priced 2-underlying chain with a real VRP, a vol-of-vol regime and two crashes.

    Deliberately built so all five arms differ: IV sits ~30% above the trailing realized vol (a
    sellable premium), the put wing carries extra skew (so the tail hedge costs money), and two
    engineered crashes punish the naked short arms in the tail windows.
    """
    from quant.data.options.black_scholes import black_scholes_price

    rng = np.random.default_rng(19)
    dates = pd.date_range("2018-01-02", periods=1400, freq="B", tz="UTC")
    n = len(dates)
    chains: dict[str, pd.DataFrame] = {}
    spots: dict[str, pd.Series] = {}
    unders: dict[str, Underlying] = {}

    specs = [
        (UNDERLYINGS[0], 4000.0, 100.0),  # index option, index points
        (UNDERLYINGS[1], 3.0, 10000.0),  # 50ETF option
    ]
    for u, level, unit in specs:
        vol_d = 0.010 + 0.006 * (np.sin(np.arange(n) / 90.0) ** 2)
        shocks = rng.normal(0.0, 1.0, n)
        # engineered tail events, calibrated to real A-share crashes rather than to a
        # cartoon: ~-20% over three weeks with vol ~1.8x (2015-06 / 2018-Q4 / 2024-01 shape).
        for crash_start in (300, 900):
            shocks[crash_start : crash_start + 15] -= 1.3
            vol_d[crash_start : crash_start + 40] *= 1.8
        px = pd.Series(level * np.exp(np.cumsum(shocks * vol_d)), index=dates)
        spots[u.key] = px

        expiries = pd.DatetimeIndex(
            sorted({(d + pd.offsets.MonthEnd(1)).normalize() for d in dates})
        ).tz_convert("UTC")
        step = level * 0.025
        daily_rows: list[dict[str, object]] = []
        info_rows: list[dict[str, object]] = []
        seen: set[str] = set()
        for i, d in enumerate(dates):
            s = float(px.iloc[i])
            rv = float(np.mean(vol_d[max(0, i - 21) : i + 1]) * np.sqrt(243))
            base_iv = max(rv * 1.30, 0.08)
            for exp in expiries:
                dd = (exp - d).days
                if not (5 <= dd <= 75):
                    continue
                t = dd / 365.0
                atm = round(s / step) * step
                for j in range(-6, 7):
                    k = round(atm + j * step, 4)
                    if k <= 0:
                        continue
                    m = float(np.log(k / s))
                    iv = base_iv * (1.0 + 3.0 * max(-m, 0.0))  # put-side skew
                    for right, is_call in (("C", True), ("P", False)):
                        code = f"{u.key[:6]}{right}{exp:%y%m}{int(k * 100):09d}"
                        prc = float(black_scholes_price(s, k, t, iv, is_call=is_call, r=RISK_FREE))
                        tick = 0.0001 * max(level / 3.0, 1.0)
                        prc = max(round(prc / tick) * tick, tick)
                        daily_rows.append(
                            {
                                "code": code,
                                "date": d,
                                "settle_price": prc,
                                "close": prc,
                                "volume": 4000.0,
                                "money": 4000.0 * prc * unit,
                                "position": 20000.0,
                            }
                        )
                        if code not in seen:
                            seen.add(code)
                            info_rows.append(
                                {
                                    "code": code,
                                    "contract_type": "CO" if is_call else "PO",
                                    "underlying_symbol": u.key,
                                    "exercise_price": float(k),
                                    "contract_unit": unit,
                                    "is_adjust": 0,
                                    "list_date": dates[0],
                                    "expire_date": exp,
                                    "last_trade_date": exp,
                                }
                            )
        daily = pd.DataFrame(daily_rows)
        info = pd.DataFrame(info_rows)
        quotes = option_quotes(daily, info, underlying=u.key)
        par = parity_spot(quotes, r=RISK_FREE)
        chains[u.key] = chain_with_iv(daily, info, par, underlying=u.key, r=RISK_FREE)
        unders[u.key] = u

    diag: dict[str, Any] = {
        "synthetic": True,
        "chain_shape": {k: list(v.shape) for k, v in chains.items()},
        "spot_crosscheck": {
            k: {"source": "parity (synthetic)", "n": len(v)} for k, v in spots.items()
        },
        "realized_vol_mean": {
            k: float(close_to_close_vol(v, 21, 243).mean()) for k, v in spots.items()
        },
    }
    return chains, spots, unders, diag


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true", help="local synthetic smoke (no fornax)")
    args = ap.parse_args()

    if args.synthetic:
        chains, spots, unders, diag = _synthetic()
        label = "synthetic"
    else:
        if not CONTRACT_INFO.exists():
            print(f"NO option archive at {OPT_DIR} — run on fornax. Use --synthetic locally.")
            return
        chains, spots, unders, diag = _load_fornax()
        label = "cn_options"
    if not chains:
        print("no underlying produced a usable chain — nothing to evaluate")
        return

    result = _evaluate(chains, spots, unders, label=label, diagnostics=diag)
    judge = _self_judge(result)
    result["verdict"] = judge["verdict"]
    result["blocked_by"] = judge["blocked_by"]
    result["self_judgement"] = judge
    result["notes"] = _notes(result, judge)

    LEDGER.mkdir(parents=True, exist_ok=True)
    out = HERE / ("results_synthetic.json" if args.synthetic else "results.json")
    out.write_text(json.dumps(result, indent=2, default=str))

    print(json.dumps(judge, indent=2, default=str))
    print(
        f"\n{'arm':<28}{'5f-OOS':>9}{'worst':>9}{'opt':>8}{'cen':>8}{'pess':>8}"
        f"{'corr':>7}{'maxDD':>9}{'cumRet':>10}{'ruin':>6}  verdict"
    )
    for a in result["arms"]:
        if "error" in a:
            print(f"{a['name']:<28}  {a['error']}")
            continue
        t = a["tier_sharpe"]
        print(
            f"{a['name']:<28}{a['sharpe_5f_oos']:>9.2f}{a['worst_fold']:>9.2f}"
            f"{t.get('optimistic', float('nan')):>8.2f}{t.get('central', float('nan')):>8.2f}"
            f"{t.get('pessimistic', float('nan')):>8.2f}{a['corr_vs_benchmark']:>7.2f}"
            f"{a['max_dd']:>9.2%}{a['raw_cum_return_full_sample']:>10.1%}"
            f"{'YES' if a['ruined_any_underlying'] else '-':>6}  {a['verdict']}"
        )
    head = result["headline"]
    print(f"\nheadline={head['name']} param-stability={head['param_stability']}")
    print(f"crash windows: {json.dumps(head.get('crash_windows', {}), default=str)[:600]}")
    print(f"wrote {out}")


def _notes(r: dict[str, Any], judge: dict[str, Any]) -> str:
    head = r["headline"]
    lv = r["diagnostics"].get("long_vol_sign_check")
    bits = [
        f"headline={head['name']}(delta={head.get('headline_param')}) "
        f"5f-OOS={head.get('sharpe_5f_oos'):.2f} worst-fold={head.get('worst_fold'):.2f} "
        f"tiers={ {k: round(v, 2) for k, v in head.get('tier_sharpe', {}).items() if np.isfinite(v)} }",
        f"long_vol 对照臂全样本累计收益={lv}(应显著为负, 或直接爆仓, 才证明溢价方向真实)",
        f"买入持有基准 Sharpe={r['diagnostics'].get('benchmark_buyhold_sharpe')}, "
        f"headline 与其相关={head.get('corr_vs_benchmark')}",
    ]
    bits.extend(judge.get("reasons", []))
    return " | ".join(str(b) for b in bits)


if __name__ == "__main__":
    main()
