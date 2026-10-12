"""Pod I2 — CN lockup-expiry avoid screen, v2: a 500-name lot-feasible zz1000 basket + execution.

Where this sits
---------------
podI (``research/pods/podI_lockup_supply``, family ``cn_lockup_supply``) passed the research gate
on the **excess** series of a 1000-name zz1000 equal-weight basket: drop names whose scheduled
unlock in the next 60 sessions is >= 15% of float, excess-over-basket Sharpe 2.00, dose-response
spearman -0.84. Two things were never run (``docs/ideas/cn-lockup-expiry.md`` ~L101):

1. the **deployable** basket. 1000 names equal-weighted on $0.5M is CNY 3,600 a name and one lot of
   17% of the names already exceeds that; podI's own lot arithmetic put the feasible size at
   **500 names** (CNY 7,200 a name). Whether the screen's excess survives at 500 was never measured;
2. the **execution gate** (``quant.experiment.book_e2e``). ``confirmed`` = research AND execution.

This pod answers exactly that and nothing else. The signal parameters are podI's pre-registered
headline, inherited verbatim and NOT re-swept (threshold 0.15 of float, 60-session forward window,
rate2 winsorized at 3.0, monthly rebalance). The full pre-registration — arms, cost basis, the
ordered pass criteria, the trial charge — is in this pod's README and was committed before any run.

Arms (2 new trials; family debt k=84 inherited -> ``n_trials=86``, ``use_ledger_trials=False``)
-------------------------------------------------------------------------------------------
* ``cheap500`` (HEADLINE): on each monthly rebalance, the 500 PIT zz1000 members with the lowest
  UNADJUSTED close — the lot-rounding-minimizing basket podI's ``lot_feasibility.py`` measured.
* ``hash500``: members whose one lot costs <= 50% of the per-name budget, then 500 by a fixed hash
  of the code — rules out "the effect is a low-price-stock interaction".

In each arm the SAME basket is run twice through ``run_experiment`` — un-screened (the benchmark,
family ``cn_ew_bench``, 1 trial, the podI/podL convention) and screened — and the verdict is graded
on the difference. 2x-cost reruns and the execution gate re-evaluate a charged configuration and
add no trials.

Run on fornax (data lives there)::

    FORNAX_DIR=workspace/zc/pods-run-podI2_lockup_v2 scripts/pod_fleet.sh run podI2_lockup_v2

Local synthetic smoke (podI's synthetic panel with a planted dose-monotone drag = positive
control, never a claim about real data)::

    uv run python research/pods/podI2_lockup_v2/eval.py --synthetic
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "podI_lockup_supply"))

from cn_lockup_supply import (  # podI's tested panel/weight helpers — reused, not copied
    _equal_weight,
    _fallback_empty_rows,
    _hold,
    annualized_turnover,
    dose_response,
    limit_aware_construct,
    lockup_events,
    rate_column_diagnostics,
    unlock_matrix,
    window_pressure,
)

from quant.backtest.metrics import compute_metrics
from quant.core.clock import daily_periods_per_year
from quant.core.cost_model import cost_profile, resolve_fee_bps
from quant.data.cn_ashare import (
    cn_axis,
    cn_axis_available,
    cn_iter_price_frames,
    cn_pit_universe,
)
from quant.data.quality import audit_bars, audit_universe
from quant.experiment.gates import deflated_sharpe_gate
from quant.experiment.harness import run_experiment
from quant.experiment.splits import purged_embargo_split
from quant.experiment.stats import breakeven_sharpe

HERE = Path(__file__).resolve().parent
PODI = HERE.parent / "podI_lockup_supply"

# ------------------------------------------------------------------ pre-registered configuration ---
FAMILY = "cn_lockup_supply"  # SAME family as podI — a continuation, never a reset
BENCH_FAMILY = "cn_ew_bench"  # the un-screened basket: a benchmark, not a hypothesis trial
MARKET = "cn.stock"
COST_SCENARIO = "central"
UNIVERSE = "zz1000"

N_BASKET = 500
LOT = 100  # A-share board lot (config/markets/cn_stock.yaml trading.lot_size)
CAPITAL_USD = 500_000.0  # propshop ceiling (CLAUDE.md 资金规模)
USDCNY = 7.2  # same conversion podI's lot_feasibility.py used
HASH_LOT_SHARE = 0.5  # hash500 eligibility: one lot <= 50% of the per-name budget

# podI headline, inherited verbatim (NOT re-swept)
THRESHOLD = 0.15
AHEAD_WINDOW = 60
PRE_WINDOW = 20
RATE_PREF = "rate2"
RATE_WINSOR = 3.0
HOLDING = 20
LOOKBACK = 1

# trial accounting (README "试验计费")
N_TRIALS_PRIOR = 84  # podI: 7 arms x 3 params x 2 universes, ledger family-union effective count
ARMS = ("cheap500", "hash500")
N_TRIALS = N_TRIALS_PRIOR + len(ARMS)  # 86

# pass criteria (README "判据"), in the order a death cause is named
DSR_MIN_PROB = 0.95  # R1
R2_MIN_EXCESS_SHARPE_2X = 1.0  # R2
R3_MIN_POSITIVE_FOLDS = 4  # R3 (of 5)
E1_WARN_GAP_BPS = 200.0  # E1 = book_e2e_check's own default tolerance

DOSE_HORIZON = 20
LEDGER = HERE / "ledger"  # pod-local scratch ledger — the PM promotes it, never this script

Selector = Callable[[dict[str, pd.DataFrame]], pd.DataFrame]


# ------------------------------------------------------------------------------- basket rules ---
def _code_hash(code: str) -> float:
    """A fixed, data-independent [0, 1) key per code (sha256), so hash500 never peeks at prices."""
    return int(hashlib.sha256(str(code).encode()).hexdigest()[:12], 16) / float(16**12)


def cheap_basket(raw_close: pd.DataFrame, live: pd.DataFrame, n: int) -> pd.DataFrame:
    """Per bar: the ``n`` live names with the lowest UNADJUSTED close (lot cost = 100 x raw)."""
    rank = raw_close.where(live).rank(axis=1, method="first")
    return (rank <= n) & live


def hash_basket(
    raw_close: pd.DataFrame, live: pd.DataFrame, n: int, price_cap: float
) -> pd.DataFrame:
    """Per bar: live names with ``raw <= price_cap``, then the ``n`` lowest fixed code hashes."""
    eligible = live & (raw_close <= price_cap)
    keys = np.array([_code_hash(c) for c in raw_close.columns])
    h = pd.DataFrame(
        np.broadcast_to(keys, raw_close.shape), index=raw_close.index, columns=raw_close.columns
    )
    rank = h.where(eligible).rank(axis=1, method="first")
    return (rank <= n) & eligible


def make_selector(arm: str, n: int, ticket_cny: float) -> Selector:
    price_cap = HASH_LOT_SHARE * ticket_cny / LOT

    def _sel(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        live = bundle["close"].notna()
        raw = bundle["raw_close"].reindex_like(bundle["close"])
        if arm == "cheap500":
            return cheap_basket(raw, live, n)
        if arm == "hash500":
            return hash_basket(raw, live, n, price_cap)
        raise ValueError(arm)

    return _sel


def basket_weights(bundle: dict[str, pd.DataFrame], *, selector: Selector) -> pd.DataFrame:
    """The un-screened lot-feasible basket, equal-weighted, monthly (podI's ``_hold``)."""
    return _hold(_equal_weight(selector(bundle)), bundle["close"], monthly=True)


def screen_weights(
    bundle: dict[str, pd.DataFrame], *, selector: Selector, threshold: float = THRESHOLD
) -> pd.DataFrame:
    """Same basket minus names facing a big unlock; an emptied row falls back to the basket."""
    basket = selector(bundle)
    close = bundle["close"]
    pressure = (
        bundle["pressure_ahead"].reindex(index=close.index, columns=close.columns).fillna(0.0)
    )
    keep = _fallback_empty_rows(basket & (pressure < float(threshold)), basket)
    return _hold(_equal_weight(keep), close, monthly=True)


# ------------------------------------------------------------------------------- series stats ---
def _seg_sharpe(seg: pd.Series, ppy: int) -> float:
    seg = seg.dropna()
    if len(seg) <= 2:
        return float("nan")
    return float(compute_metrics((1 + seg).cumprod(), periods_per_year=ppy).sharpe)


def _stats(r: pd.Series, ppy: int) -> dict[str, float | int]:
    r = r.dropna()
    eq = (1.0 + r).cumprod()
    sd = float(r.std())
    return {
        "n_obs": len(r),
        "ann_return": float((1.0 + r.mean()) ** ppy - 1.0),
        "ann_vol": sd * float(np.sqrt(ppy)),
        "sharpe": _seg_sharpe(r, ppy),
        "mean_over_sd_sharpe": float(r.mean() / sd * np.sqrt(ppy)) if sd > 0 else float("nan"),
        "skew": float(r.skew()),
        "excess_kurtosis": float(r.kurt()),
        "max_dd": float((eq / eq.cummax() - 1.0).min()) if len(eq) else float("nan"),
        "hit_rate": float((r > 0).mean()) if len(r) else float("nan"),
    }


def _per_fold(series: pd.Series, index: pd.Index, embargo: int, ppy: int) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for _train, test in purged_embargo_split(pd.DatetimeIndex(index), n_folds=5, embargo=embargo):
        seg = series.reindex(test).dropna()
        out.append(
            {
                "start": str(test.min().date()),
                "end": str(test.max().date()),
                "n_obs": len(seg),
                "sharpe": _seg_sharpe(seg, ppy),
                "ann_return": float((1.0 + seg.mean()) ** ppy - 1.0) if len(seg) else float("nan"),
            }
        )
    return out


def _regimes(series: pd.Series, ppy: int) -> dict[str, float | None]:
    spans = {
        "2020-2021": ("2020-01-01", "2021-12-31"),
        "2022_bear": ("2022-01-01", "2022-12-31"),
        "2023-2024": ("2023-01-01", "2024-12-31"),
        "2025-2026": ("2025-01-01", "2026-12-31"),
    }
    out: dict[str, float | None] = {}
    for name, (a, b) in spans.items():
        lo, hi = pd.Timestamp(a, tz="UTC"), pd.Timestamp(b, tz="UTC")
        seg = series.loc[(series.index >= lo) & (series.index <= hi)].dropna()
        out[name] = _seg_sharpe(seg, ppy) if len(seg) > 20 else None
    return out


def _diff(a: pd.Series, b: pd.Series) -> pd.Series:
    common = a.index.intersection(b.index)
    return (a.reindex(common) - b.reindex(common)).dropna()


# ------------------------------------------------------------------------------- research gate ---
def _run(
    signal: Callable[[dict[str, pd.DataFrame]], pd.DataFrame],
    bundle: dict[str, pd.DataFrame],
    *,
    family: str,
    n_trials: int,
    fee_bps: float,
    cost_scenario: str | None,
    exp_id: str,
) -> Any:
    return run_experiment(
        signal,
        bundle,
        family=family,
        stack="alpha",
        lookback=LOOKBACK,
        holding=HOLDING,
        n_trials=n_trials,
        n_folds=5,
        fee_bps=fee_bps,
        cost_scenario=cost_scenario,
        market=MARKET,
        construct=limit_aware_construct(MARKET),
        ledger_root=LEDGER,
        exp_id=exp_id,
        # the explicit n_trials already embeds podI's 84 + this round's 2; letting the pod-local
        # ledger re-accumulate on top would charge the same trials again on every call (podL).
        use_ledger_trials=False,
    )


def evaluate_arm(
    arm: str,
    bundle: dict[str, pd.DataFrame],
    *,
    n_basket: int,
    ticket_cny: float,
    fee_bps: float,
    tag: str,
    ppy: int,
) -> dict[str, Any]:
    selector = make_selector(arm, n_basket, ticket_cny)
    close = bundle["close"]
    embargo = max(LOOKBACK, HOLDING)

    def bsk(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return basket_weights(b, selector=selector)

    def scr(b: dict[str, pd.DataFrame]) -> pd.DataFrame:
        return screen_weights(b, selector=selector)

    runs: dict[str, Any] = {}
    for cost_tag, fee, scen in (("1x", fee_bps, COST_SCENARIO), ("2x", 2.0 * fee_bps, None)):
        t0 = time.perf_counter()
        runs[f"basket_{cost_tag}"] = _run(
            bsk,
            bundle,
            family=BENCH_FAMILY,
            n_trials=1,
            fee_bps=fee,
            cost_scenario=scen,
            exp_id=f"podI2_{tag}_{arm}_basket_{cost_tag}",
        )
        runs[f"screen_{cost_tag}"] = _run(
            scr,
            bundle,
            family=FAMILY,
            n_trials=N_TRIALS,
            fee_bps=fee,
            cost_scenario=scen,
            exp_id=f"podI2_{tag}_{arm}_screen_{cost_tag}",
        )
        print(f"  [{arm}] {cost_tag} cost runs done in {time.perf_counter() - t0:.0f}s", flush=True)

    oos = {k: r.detail["oos_returns"] for k, r in runs.items()}
    xs = _diff(oos["screen_1x"], oos["basket_1x"])
    xs2 = _diff(oos["screen_2x"], oos["basket_2x"])
    folds = _per_fold(xs, close.index, embargo, ppy)
    fold_sharpes = [f["sharpe"] for f in folds]
    finite = [s for s in fold_sharpes if np.isfinite(s)]
    dsr = deflated_sharpe_gate(xs, N_TRIALS, min_prob=DSR_MIN_PROB, periods_per_year=ppy)
    cut = close.index[int(len(close) * 0.7)]

    w_b, w_s = bsk(bundle), scr(bundle)
    basket_mask = selector(bundle)
    held_b = (w_b > 0).sum(axis=1)
    held_s = (w_s > 0).sum(axis=1)
    live_rows = held_b > 0
    raw = bundle["raw_close"].reindex_like(close)
    lot_cost = (LOT * raw).where(basket_mask)

    return {
        "arm": arm,
        "n_basket": n_basket,
        "ticket_cny": ticket_cny,
        "fee_bps_1x": fee_bps,
        "fee_bps_2x": 2.0 * fee_bps,
        "excess": _stats(xs, ppy),
        "excess_sharpe": _seg_sharpe(xs, ppy),
        "excess_per_fold": folds,
        "excess_per_fold_sharpe": fold_sharpes,
        "excess_worst_fold": float(min(finite)) if finite else float("nan"),
        "excess_positive_folds": int(sum(s > 0 for s in finite)),
        "excess_last_fold_sharpe": fold_sharpes[-1] if fold_sharpes else float("nan"),
        "excess_regime_sharpe": _regimes(xs, ppy),
        "excess_holdout_70_30_sharpe": _seg_sharpe(xs.loc[xs.index > cut], ppy),
        "excess_2x": _stats(xs2, ppy),
        "excess_sharpe_2x_cost": _seg_sharpe(xs2, ppy),
        "excess_2x_per_fold_sharpe": [
            f["sharpe"] for f in _per_fold(xs2, close.index, embargo, ppy)
        ],
        "dsr_on_excess": {
            "n_trials": N_TRIALS,
            "severity": dsr.severity.value,
            "message": dsr.message,
            "detail": dsr.detail,
        },
        "corr_excess_vs_basket": float(xs.corr(oos["basket_1x"].reindex(xs.index)))
        if len(xs) > 10
        else float("nan"),
        "book": {
            "screen_1x": _stats(oos["screen_1x"], ppy),
            "basket_1x": _stats(oos["basket_1x"], ppy),
            "screen_2x": _stats(oos["screen_2x"], ppy),
            "basket_2x": _stats(oos["basket_2x"], ppy),
        },
        "harness_verdicts": {
            k: {
                "verdict": r.verdict,
                "sharpe": float(r.sharpe),
                "failed_gates": [g.name for g in r.gates if g.severity.value == "fail"],
            }
            for k, r in runs.items()
        },
        "turnover": {
            "screen": annualized_turnover(w_s, ppy),
            "basket": annualized_turnover(w_b, ppy),
        },
        "names_held": {
            "basket_mean": float(held_b[live_rows].mean()) if live_rows.any() else float("nan"),
            "screen_mean": float(held_s[live_rows].mean()) if live_rows.any() else float("nan"),
            "screened_out_share": float(
                1.0 - held_s[live_rows].sum() / max(1, int(held_b[live_rows].sum()))
            ),
        },
        "lot_cost_cny_in_basket": {
            "median": float(np.nanmedian(lot_cost.to_numpy())),
            "p95": float(np.nanpercentile(lot_cost.to_numpy(), 95)),
            "max": float(np.nanmax(lot_cost.to_numpy())),
            "share_over_ticket": float(
                (lot_cost > ticket_cny).sum().sum() / max(1, int(basket_mask.sum().sum()))
            ),
        },
    }


def basket_dose(
    bundle: dict[str, pd.DataFrame], selector: Selector, n_basket: int
) -> dict[str, Any]:
    """podI's dose-response restricted to names inside the basket at ``t`` (R4).

    Forward returns are read off the full PIT close, never the basket-masked one — masking would
    censor exactly the names that left the cheap basket because their price rose.
    """
    close = bundle["close"]
    mask = selector(bundle)
    n_bins = 10 if n_basket >= 200 else 5
    kw = {"horizon": DOSE_HORIZON, "n_bins": n_bins, "min_names": max(n_bins, int(0.02 * n_basket))}
    pre = dose_response(bundle["pressure_pre"].where(mask, 0.0), close, **kw)  # type: ignore[arg-type]
    head = dose_response(bundle["pressure_ahead"].where(mask, 0.0), close, **kw)  # type: ignore[arg-type]
    veto = pre if pre["n_obs_total"] > 0 else head
    return {
        "pre_expiry_20": pre,
        "headline_60": head,
        "veto": veto,
        "veto_window": "pre_expiry_20" if veto is pre else "headline_60",
    }


# ------------------------------------------------------------------------------ execution gate ---
def _e2e_bars(
    ohlcv: dict[str, pd.DataFrame], codes: list[str], start: pd.Timestamp
) -> dict[str, pd.DataFrame]:
    """Event-engine bars for ``codes`` from ``start``: back-adjusted OHLC RE-BASED to the first bar.

    The book engine sizes lots off the bar price, so a listing-based back-adjusted price (which can
    be several x the traded price) would overstate every lot. Re-basing to factor=1 at the window
    start makes the first bar the real traded price; later corporate actions still drift it up,
    which only ever over-states lot cost — the conservative direction.
    """
    out: dict[str, pd.DataFrame] = {}
    for c in codes:
        df = ohlcv.get(c)
        if df is None:
            continue
        df = df.loc[df.index >= start]
        if df.empty:
            continue
        base = float(df["factor"].iloc[0]) or 1.0
        scale = df["factor"] / base
        out[c] = pd.DataFrame(
            {
                "ts": df.index,
                "open": (df["open"] * scale).to_numpy(),
                "high": (df["high"] * scale).to_numpy(),
                "low": (df["low"] * scale).to_numpy(),
                "close": (df["close"] * scale).to_numpy(),
                "volume": df["volume"].to_numpy(),
            }
        )
    return out


def _min_fee_residual(
    fills: pd.DataFrame, equity: pd.Series, *, floored_bps: float
) -> dict[str, float]:
    """Cost the 5-CNY per-order commission floor ON THE REAL FILLS, net of what the floored flat
    rate already charged. A month-end drift trade of a few hundred CNY pays 5 CNY = 50-250 bps;
    a flat bps rate cannot see that, so it is measured here and reported (not gated)."""
    scen = cost_profile(MARKET).scenario(COST_SCENARIO)
    if fills.empty or equity.empty:
        return {"n_fills": 0, "residual_cny": 0.0, "residual_bps_per_year_of_nav": 0.0}
    notional = (fills["qty"].abs() * fills["px"]).to_numpy()
    actual_fee = np.maximum(scen.min_fee, scen.fee_bps / 1e4 * notional)
    charged_fee = (scen.fee_bps + (floored_bps - scen.total_bps)) / 1e4 * notional
    residual = float(np.sum(actual_fee - charged_fee))
    years = max(1e-9, (equity.index[-1] - equity.index[0]).days / 365.25)
    return {
        "n_fills": len(fills),
        "median_fill_cny": float(np.median(notional)),
        "share_fills_below_floor": float(np.mean(scen.fee_bps / 1e4 * notional < scen.min_fee)),
        "residual_cny": residual,
        "residual_bps_per_year_of_nav": float(residual / float(equity.mean()) / years * 1e4),
    }


def execution_gate(
    bundle: dict[str, pd.DataFrame],
    ohlcv: dict[str, pd.DataFrame],
    *,
    arm: str,
    n_basket: int,
    ticket_cny: float,
    capital_cny: float,
    fee_bps: float,
    ppy: int,
) -> dict[str, Any]:
    """book_e2e on the screened AND the un-screened book over the OOS half (E1 + paired E2)."""
    from quant.experiment.book_e2e import book_e2e_check

    selector = make_selector(arm, n_basket, ticket_cny)
    close = bundle["close"]
    start = close.index[len(close) // 2]  # purged_embargo_split tiles the back half: same window
    books = {
        "screen": screen_weights(bundle, selector=selector).loc[start:],
        "basket": basket_weights(bundle, selector=selector).loc[start:],
    }
    active = sorted(
        {c for w in books.values() for c in w.columns[(w.abs() > 0).any(axis=0).to_numpy()]}
    )
    bars = _e2e_bars(ohlcv, active, start)
    out: dict[str, Any] = {
        "window": [str(start.date()), str(close.index[-1].date())],
        "starting_balance_cny": capital_cny,
        "fee_bps": fee_bps,
        "n_instruments": len(bars),
    }
    eq: dict[str, pd.Series] = {}
    for name, w in books.items():
        t0 = time.perf_counter()
        res = book_e2e_check(
            w[[c for c in active if c in bars]],
            bars,
            market=MARKET,
            fee_bps=fee_bps,
            warn_gap_bps=E1_WARN_GAP_BPS,
            starting_balance=capital_cny,
            periods_per_year=ppy,
        )
        skipped = res.book.skipped
        eq[name] = res.book.equity
        out[name] = {
            "vector_cagr": res.vector_cagr,
            "e2e_cagr": res.e2e_cagr,
            "gap_bps": res.gap_bps,
            "verdict": res.verdict,
            "e2e_sharpe": float(res.book.metrics.sharpe),
            "e2e_max_dd": float(res.book.metrics.max_drawdown),
            "fills": len(res.book.fills),
            "skipped_by_reason": {
                str(k): int(v) for k, v in skipped["reason"].value_counts().items()
            }
            if len(skipped)
            else {},
            "constraints": {k: float(v) for k, v in res.book.constraints.items()},
            "min_fee_residual": _min_fee_residual(
                res.book.fills, res.book.equity, floored_bps=fee_bps
            ),
            "seconds": round(time.perf_counter() - t0, 1),
        }
        print(
            f"  [e2e {arm}/{name}] vector={res.vector_cagr:+.4%} e2e={res.e2e_cagr:+.4%} "
            f"gap={res.gap_bps:+.1f}bps verdict={res.verdict} ({out[name]['seconds']}s)",
            flush=True,
        )
    s, b = out["screen"], out["basket"]
    out["paired"] = {
        "vector_excess_cagr": s["vector_cagr"] - b["vector_cagr"],
        "e2e_excess_cagr": s["e2e_cagr"] - b["e2e_cagr"],
        "retention": (s["e2e_cagr"] - b["e2e_cagr"]) / (s["vector_cagr"] - b["vector_cagr"])
        if abs(s["vector_cagr"] - b["vector_cagr"]) > 1e-12
        else float("nan"),
        "min_fee_residual_delta_bps_per_year": s["min_fee_residual"]["residual_bps_per_year_of_nav"]
        - b["min_fee_residual"]["residual_bps_per_year_of_nav"],
    }
    er = {k: v.pct_change(fill_method=None).dropna() for k, v in eq.items()}
    xs = _diff(er["screen"], er["basket"])
    xs.index = pd.DatetimeIndex(xs.index)
    out["paired"]["e2e_excess_sharpe"] = _seg_sharpe(xs, ppy)
    out["paired"]["e2e_excess_ann_vol"] = (
        float(xs.std() * np.sqrt(ppy)) if len(xs) else float("nan")
    )
    return out


# ------------------------------------------------------------------------------------- verdict ---
def judge(
    head: dict[str, Any], robust: dict[str, Any], dose: dict[str, Any], e2e: dict[str, Any]
) -> dict[str, Any]:
    """The README's ordered criteria. First failure names the death cause."""
    v = dose["veto"]
    research = [
        (
            "R1_dsr_excess",
            head["dsr_on_excess"]["severity"] == "ok",
            f"DSR on excess: {head['dsr_on_excess']['message']} (breakeven Sharpe ~1.706 @86)",
        ),
        (
            "R2_excess_2x_cost",
            bool(head["excess_sharpe_2x_cost"] >= R2_MIN_EXCESS_SHARPE_2X),
            f"excess Sharpe at 2x cost {head['excess_sharpe_2x_cost']:.3f} (need >= {R2_MIN_EXCESS_SHARPE_2X})",
        ),
        (
            "R3_positive_folds",
            head["excess_positive_folds"] >= R3_MIN_POSITIVE_FOLDS,
            f"{head['excess_positive_folds']}/5 folds positive (need >= {R3_MIN_POSITIVE_FOLDS}); "
            f"per-fold {[round(x, 2) for x in head['excess_per_fold_sharpe']]}",
        ),
        (
            "R4_dose_response",
            bool(v.get("monotone_as_expected")),
            f"basket dose-response spearman {v.get('spearman_bin_vs_excess')} ({dose['veto_window']}, need <= -0.6)",
        ),
        (
            "R5_hash500_sign",
            bool(np.isfinite(robust["excess_sharpe"]) and robust["excess_sharpe"] > 0),
            f"hash500 excess Sharpe {robust['excess_sharpe']:.3f} (need > 0)",
        ),
    ]
    execution = [
        (
            "E1_book_e2e_gap",
            e2e["screen"]["verdict"] == "ok",
            f"screen book gap {e2e['screen']['gap_bps']:+.1f} bps/yr (|gap| <= {E1_WARN_GAP_BPS:.0f})",
        ),
        (
            "E2_paired_e2e_excess",
            bool(e2e["paired"]["e2e_excess_cagr"] > 0),
            f"e2e excess CAGR {e2e['paired']['e2e_excess_cagr']:+.4%} "
            f"(vector {e2e['paired']['vector_excess_cagr']:+.4%})",
        ),
    ]
    r_ok = all(ok for _, ok, _ in research)
    e_ok = all(ok for _, ok, _ in execution)
    if r_ok and e_ok:
        verdict, death = "CONFIRMED", None
    elif r_ok:
        verdict = "REJECT"
        death = next(f"{n}: {msg}" for n, ok, msg in execution if not ok)
    else:
        verdict = "REJECT"
        death = next(f"{n}: {msg}" for n, ok, msg in research if not ok)
    return {
        "verdict": verdict,
        "research_gate": "PASS" if r_ok else "FAIL",
        "execution_gate": "PASS" if e_ok else "FAIL",
        "death_cause": death,
        "criteria": {n: {"pass": bool(ok), "detail": msg} for n, ok, msg in research + execution},
    }


# ---------------------------------------------------------------------------------------- data ---
def _load_fornax() -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame], pd.DataFrame]:
    """PIT-masked back-adjusted close, raw close, at_limit, plus per-code OHLCV for the e2e."""
    member = cn_pit_universe(UNIVERSE)
    ever = list(member.columns)
    print(f"universe {UNIVERSE}: {len(ever)} ever-member names", flush=True)
    adj: dict[str, pd.Series] = {}
    raw: dict[str, pd.Series] = {}
    lim: dict[str, pd.Series] = {}
    ohlcv: dict[str, pd.DataFrame] = {}
    need = {"date", "open", "high", "low", "close", "volume", "factor", "paused"}
    for code, df in cn_iter_price_frames(ever):
        if not need.issubset(df.columns):
            continue
        df = df[df["paused"] == 0.0].dropna(subset=["close", "factor"])
        if df.empty:
            continue
        ts = pd.DatetimeIndex(pd.to_datetime(df["date"], utc=True))
        c = pd.to_numeric(df["close"], errors="coerce").to_numpy()
        f = pd.to_numeric(df["factor"], errors="coerce").to_numpy()
        adj[code] = pd.Series(c * f, index=ts)
        raw[code] = pd.Series(c, index=ts)
        if {"high_limit", "low_limit"}.issubset(df.columns):
            hi = pd.to_numeric(df["high_limit"], errors="coerce").to_numpy()
            lo = pd.to_numeric(df["low_limit"], errors="coerce").to_numpy()
            lim[code] = pd.Series(
                np.isclose(c, hi, rtol=1e-4) | np.isclose(c, lo, rtol=1e-4), index=ts
            )
        ohlcv[code] = pd.DataFrame(
            {
                k: pd.to_numeric(df[k], errors="coerce").to_numpy()
                for k in ("open", "high", "low", "close", "volume", "factor")
            },
            index=ts,
        )
    close = pd.DataFrame(adj).sort_index()
    mask = (
        member.reindex(close.index, method="ffill")
        .reindex(columns=close.columns, fill_value=False)
        .fillna(False)
        .astype(bool)
    )
    close = close.where(mask).dropna(how="all", axis=1).dropna(how="all", axis=0)
    raw_close = (
        pd.DataFrame(raw).reindex(index=close.index, columns=close.columns).where(close.notna())
    )
    at_limit = (
        pd.DataFrame(lim)
        .reindex(index=close.index, columns=close.columns)
        .fillna(False)
        .astype(bool)
    )
    print(
        f"  PIT-masked panel {close.shape} {close.index.min().date()}->{close.index.max().date()}",
        flush=True,
    )
    locked = cn_axis("locked_shares")
    return {"close": close, "raw_close": raw_close, "at_limit": at_limit}, ohlcv, locked


def _load_synthetic() -> tuple[dict[str, pd.DataFrame], dict[str, pd.DataFrame], pd.DataFrame]:
    """podI's synthetic generator (planted dose-monotone pre-unlock drag) — a positive control."""
    spec = importlib.util.spec_from_file_location("podI_eval", PODI / "eval.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["podI_eval"] = mod
    spec.loader.exec_module(mod)
    close, at_limit, rows = mod._synthetic_universe(11, 60, 1000, 0.020, 300000)
    raw_close = close.copy()
    ohlcv = {
        c: pd.DataFrame(
            {"open": s, "high": s, "low": s, "close": s, "volume": 1e7, "factor": 1.0}
        ).dropna(subset=["close"])
        for c, s in close.items()
    }
    return {"close": close, "raw_close": raw_close, "at_limit": at_limit}, ohlcv, rows


def _align_codes(events: pd.DataFrame, codes: list[str]) -> pd.DataFrame:
    direct = events[events["code"].isin(set(codes))]
    if not direct.empty:
        return direct.copy()
    base_to_col = {str(c).split(".")[0]: c for c in codes}
    ev = events.copy()
    ev["code"] = ev["code"].astype(str).str.split(".").str[0].map(base_to_col)
    return ev.dropna(subset=["code"])


def _bars_frame(close: pd.Series) -> pd.DataFrame:
    c = close.dropna()
    v = c.to_numpy()
    return pd.DataFrame(
        {"ts": c.index, "open": v, "high": v, "low": v, "close": v, "volume": np.ones(len(c))}
    )


# ---------------------------------------------------------------------------------------- main ---
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true", help="run the local synthetic smoke")
    args = ap.parse_args()

    if args.synthetic:
        panels, ohlcv, locked = _load_synthetic()
        n_basket, label = 40, "synthetic"
    else:
        if not cn_axis_available("locked_shares"):
            print("NO locked_shares on this host — run on fornax. Use --synthetic locally.")
            return
        panels, ohlcv, locked = _load_fornax()
        n_basket, label = N_BASKET, "zz1000"

    capital_cny = CAPITAL_USD * USDCNY
    ticket_cny = capital_cny / N_BASKET  # 7,200: the per-name budget the lot rules are sized to
    capital_book = ticket_cny * n_basket  # synthetic keeps the per-name ticket, shrinks the book
    fee = float(resolve_fee_bps(None, market=MARKET, scenario=COST_SCENARIO, notional=ticket_cny))
    ppy = daily_periods_per_year("XSHG")
    close = panels["close"]
    codes = list(close.columns)
    dates = pd.DatetimeIndex(close.index)

    rate_diag = rate_column_diagnostics(locked)
    events = _align_codes(lockup_events(locked, prefer=RATE_PREF, winsor=RATE_WINSOR), codes)
    unlock = unlock_matrix(events, dates, codes)
    bundle: dict[str, pd.DataFrame] = {
        **panels,
        "pressure_ahead": window_pressure(unlock, window=AHEAD_WINDOW, direction="ahead"),
        "pressure_pre": window_pressure(unlock, window=PRE_WINDOW, direction="ahead"),
    }
    print(
        f"events aligned: {len(events)} on {events['code'].nunique()} names; fee {fee:.3f} bps",
        flush=True,
    )

    sample = codes[:40]
    frames = {f"cn.stock.{c}": _bars_frame(close[c]) for c in sample}
    audits = {c: audit_bars(_bars_frame(close[c])).to_dict() for c in sample[:5]}
    _, universe_checks = audit_universe(frames)

    arms = {
        arm: evaluate_arm(
            arm, bundle, n_basket=n_basket, ticket_cny=ticket_cny, fee_bps=fee, tag=label, ppy=ppy
        )
        for arm in ARMS
    }
    head, robust = arms["cheap500"], arms["hash500"]
    dose = basket_dose(bundle, make_selector("cheap500", n_basket, ticket_cny), n_basket)
    e2e = execution_gate(
        bundle,
        ohlcv,
        arm="cheap500",
        n_basket=n_basket,
        ticket_cny=ticket_cny,
        capital_cny=capital_book,
        fee_bps=fee,
        ppy=ppy,
    )
    judged = judge(head, robust, dose, e2e)
    n_oos = int(head["excess"]["n_obs"])

    result: dict[str, Any] = {
        "pod": "podI2_lockup_v2",
        "ticket": "qs-2ytu.1",
        "family": FAMILY,
        "market": MARKET,
        "label": label,
        "verdict": judged["verdict"],
        "research_gate": judged["research_gate"],
        "execution_gate": judged["execution_gate"],
        "death_cause": judged["death_cause"],
        "n_trials": N_TRIALS,
        "n_trials_prior": N_TRIALS_PRIOR,
        "n_trials_new": len(ARMS),
        "trial_accounting": (
            f"family {FAMILY}: inherited k={N_TRIALS_PRIOR} (podI) + {len(ARMS)} pre-registered arms "
            f"({', '.join(ARMS)}) = {N_TRIALS}, passed with use_ledger_trials=False; 2x-cost reruns, "
            "the execution gate and the un-screened benchmark (family cn_ew_bench, 1 trial) add none"
        ),
        "breakeven_sharpe_at_n_trials": breakeven_sharpe(
            N_TRIALS, max(n_oos, 2), periods_per_year=ppy
        ),
        "headline": {
            "arm": "zz1000/cheap500/avoid_screen" if label != "synthetic" else "synthetic/cheap500",
            "params": {
                "n_basket": n_basket,
                "threshold_of_float": THRESHOLD,
                "ahead_window_sessions": AHEAD_WINDOW,
                "rate_column": RATE_PREF,
                "holding": HOLDING,
                "fee_bps_floored_central": fee,
            },
            "excess_sharpe": head["excess_sharpe"],
            "excess_ann_return": head["excess"]["ann_return"],
            "excess_ann_vol": head["excess"]["ann_vol"],
            "per_fold_sharpe": head["excess_per_fold_sharpe"],
            "worst_fold": head["excess_worst_fold"],
            "positive_folds": head["excess_positive_folds"],
            "sharpe_2x_cost": head["excess_sharpe_2x_cost"],
            "excess_ann_return_2x_cost": head["excess_2x"]["ann_return"],
            "dsr_prob": head["dsr_on_excess"]["detail"].get("prob"),
            "regime_sharpe": head["excess_regime_sharpe"],
            "holdout_70_30_sharpe": head["excess_holdout_70_30_sharpe"],
            "book_e2e_gap_bps": e2e["screen"]["gap_bps"],
            "book_e2e_paired_excess_cagr": e2e["paired"]["e2e_excess_cagr"],
        },
        "criteria": judged["criteria"],
        "arms": arms,
        "dose_response_cheap500": dose,
        "execution": e2e,
        "diagnostics": {
            "rate_columns": rate_diag,
            "n_events_aligned": len(events),
            "panel_shape": list(close.shape),
            "span": [str(dates.min().date()), str(dates.max().date())],
            "audit_bars_sample": audits,
            "universe_checks": [
                {"name": c.name, "severity": c.severity.value, "message": c.message}
                for c in universe_checks
            ],
            "known_limits": [
                "locked_*.parquet is a latest snapshot, not PIT; the 60-session window is podI's "
                "mitigation (and podI's 250-session contrast showed no long-window-only edge).",
                "The harness's book-level DSR gate FAILs by construction (the screened book is "
                "~1.00 correlated with its basket); the verdict is graded on the excess series.",
                "e2e bars are back-adjusted and re-based at the window start: later corporate "
                "actions over-state lot cost (conservative); cash is unremunerated in the e2e.",
                "The 5-CNY min commission is charged as a flat floor at the 7,200 CNY ticket in "
                "the research gate; its residual on the real (smaller) e2e fills is reported, not gated.",
            ],
        },
    }
    out = HERE / ("results_synthetic.json" if args.synthetic else "results.json")
    out.write_text(json.dumps(result, indent=2, default=str))
    print(
        json.dumps(
            {k: result[k] for k in ("verdict", "research_gate", "execution_gate", "death_cause")},
            indent=2,
        )
    )
    print(json.dumps(result["headline"], indent=2, default=str))
    for n, c in judged["criteria"].items():
        print(f"  {n:24s} {'PASS' if c['pass'] else 'FAIL'}  {c['detail']}")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
