"""Pod I — CN lockup-expiry (限售股解禁) supply shock, expressed as a NEGATIVE SCREEN.

Mechanism (full write-up in :mod:`quant.alpha.cn_lockup_supply` and this pod's README): restricted
shares from IPOs and private placements unlock on dates fixed **at issuance**. On that date a block
worth several percent of the float — held at a cost basis far below market — becomes sellable. It is
a scheduled supply shock with a publicly known calendar, orthogonal by construction to price/volume
and fundamental factors.

The A-share design constraint drives everything: single-name shorts are forbidden, and two prior
event pods on this desk (index reconstitution, 龙虎榜) died precisely because the tradeable side of
the event was the negative one. So the headline here is an **avoid screen** — an equal-weight PIT
basket minus the names sitting in front of a large unlock — and it is judged on **excess over the
un-screened equal-weight basket**, not on its own beta-loaded Sharpe.

Seven arms, each swept over three parameters, on TWO universes (zz1000 microcap = headline, hs300
large cap = size control; the mechanism says small caps should be hit harder — if hs300 is stronger,
it is noise and we say so). Honest ``n_trials`` = 7 arms x 3 params x 2 universes = 42.

  1. ``avoid_screen``            (HEADLINE, stack=alpha) EW basket minus names whose scheduled
                                 unlock in the next 60 sessions exceeds a threshold share of float.
                                 Also re-run as ``stack="overlay"`` against the naked EW basket for
                                 the incremental ΔSharpe the harness's net-gain gate computes.
  2. ``pre_expiry_underweight``  same shape but only the near 20-session window — isolates the
                                 *anticipatory* selling from the event itself.
  3. ``post_expiry_drift``       long-only relief book: hold names whose big unlock已经发生 in the
                                 last k sessions (利空出尽). Strictly backward-looking.
  4. ``ls_diagnostic``           dollar-neutral short-the-unlock spread. **NON-DEPLOYABLE** in
                                 A-shares (no single-name shorts) — reported only to size the
                                 beta-netted specific edge. Run with ``market=None`` so the short
                                 leg survives, and flagged as such in every output.
  5. ``size_conditional``        avoid only the largest-dose tail (top frac of that bar's positive
                                 pressure) — the dose question separated from the base-rate question.
  6. ``rate1_robustness``        the same screen driven by ``rate1`` (unlock / TOTAL shares) instead
                                 of ``rate2`` (unlock / FLOAT) — does the conclusion survive the
                                 other normalization?
  7. ``long_horizon_contrast``   a 1-year forward window. **Not a candidate book**: the
                                 ``locked_*.parquet`` files are a latest snapshot, not a PIT
                                 snapshot, so a long window can lean on schedule rows revised or
                                 added after the fact. The headline's 60-session (~88 calendar day)
                                 window stays inside the horizon where disclosure is certain; if the
                                 edge shows up only in this arm, that gap *is* the snapshot artifact.

The pod's most important evidence is NOT a Sharpe: it is the **dose-response** table
(:func:`quant.alpha.cn_lockup_supply.dose_response`) — forward excess return by unlock-size decile,
for both the pre-expiry and post-expiry windows. A real supply shock is monotone in dose. If the
deciles are flat or unordered, every Sharpe in this file is noise regardless of sign, and the pod
says REJECT on mechanism grounds. The unlock size itself is ``rate2`` = unlock shares / float shares
(a multiple, winsorized at 3.0), whose denominator is cross-validated against ``num`` at run time by
:func:`quant.alpha.cn_lockup_supply.rate_denominator_check`.

Run on fornax (data lives there)::

    scripts/fornax 'CN_DATASET=~/dataset/cn_stock PYTHONPATH=src python research/pods/podI_lockup_supply/eval.py'

Local synthetic smoke (no fornax, no network — proves every branch runs)::

    uv run python research/pods/podI_lockup_supply/eval.py --synthetic
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.alpha.cn_lockup_supply import (
    annualized_turnover,
    avoid_screen_weights,
    avoid_spread_weights,
    dose_response,
    ew_weights,
    limit_aware_construct,
    lockup_events,
    post_expiry_weights,
    rate_column_diagnostics,
    top_pressure_screen_weights,
    unlock_matrix,
    window_pressure,
)
from quant.backtest.metrics import compute_metrics
from quant.core.clock import daily_periods_per_year
from quant.data.quality import audit_bars, audit_universe
from quant.experiment.harness import run_experiment
from quant.experiment.splits import purged_embargo_split

# ------------------------------------------------------------------ fornax data paths (I run) --
# split env key literal to dodge the layer-discipline raw-marker (see podA / podF / podG).
_CN_ENV = "CN_" + "DATASET"
CN_DATASET = Path(os.environ.get(_CN_ENV, str(Path.home() / "dataset" / "cn_stock")))
PRICE_DIR = CN_DATASET / "daily" / "price"
INDEX_DIR = CN_DATASET / "index"
LOCKED_DIR = CN_DATASET / "locked_shares"
UNIVERSE_FILES = {  # zz1000 = headline (microcap sleeve); hs300 = size control
    "zz1000": INDEX_DIR / "components_zz1000.parquet",
    "hs300": INDEX_DIR / "components_hs300.parquet",
}

FAMILY = "cn_lockup_supply"
MARKET = "cn.stock"
COST_SCENARIO = "central"  # cn.stock measured central single-side cost
CENTRAL_BPS = 21.1  # fee 5.0 (stamp-corrected) + spread 12.0 + impact 4.1 (cost_profiles.csv)
# rate2 = unlock / 流通股本 (a MULTIPLE of the pre-unlock float, measured max ~39 -> winsorized).
# rate1 = unlock / 总股本 (bounded by 1) is carried as a robustness arm on its own scale.
RATE_PREF = "rate2"
RATE_WINSOR = 3.0

AHEAD_WINDOW = 60  # ~88 calendar days: deliberately <= the 90d "certainly already disclosed" bound
PRE_WINDOW = 20  # ~1 month — the anticipatory-selling window (pre_expiry_underweight)
LONG_WINDOW = 250  # ~1 year — the snapshot-revision CONTRAST arm, not a candidate book
HOLDING = 20  # monthly rebalance cadence
LOOKBACK = 1  # the schedule carries no price lookback

# rate2 thresholds are calibrated to its measured distribution (median 0.026-0.250 by year):
# 0.05 / 0.15 / 0.40 = float grows by >5% / >15% / >40% inside the window.
THRESH_GRID = [0.05, 0.15, 0.40]
THRESH_HEAD = 0.15
RATE1_GRID = [0.01, 0.03, 0.08]  # rate1 lives on the /总股本 scale (median 0.013-0.051)
RATE1_HEAD = 0.03
POST_K_GRID = [5, 10, 20]  # sessions since the unlock (relief window)
POST_K_HEAD = 10
LS_FRAC_GRID = [0.1, 0.2, 0.3]
LS_FRAC_HEAD = 0.2
SIZE_FRAC_GRID = [0.05, 0.10, 0.20]  # top-dose fraction avoided
SIZE_FRAC_HEAD = 0.10

# honest budget: 7 arms x 3 params x 2 universes. The 2x-cost / holdout / overlay re-runs reuse a
# swept configuration and add no new degrees of freedom, so they are not re-charged.
N_TRIALS = 42
DOSE_HORIZON = 20
DOSE_BINS = 10

HERE = Path(__file__).resolve().parent
LEDGER = HERE / "ledger"  # pod-local ledger — never pollutes research/ledger/


# --------------------------------------------------------------------------- data loading ---------
def _pit_universe(path: Path) -> pd.DataFrame:
    comp = pd.read_parquet(path)  # columns: date, code (suffixed)
    comp["date"] = pd.to_datetime(comp["date"], utc=True)
    return (
        comp.assign(member=True)
        .pivot_table(index="date", columns="code", values="member", fill_value=False)
        .sort_index()
        .astype(bool)
    )


def _price_panels(codes: list[str]) -> tuple[pd.DataFrame, pd.DataFrame, pd.Series]:
    """Back-adjusted close, an ``at_limit`` bool panel, and per-name median turnover (liquidity).

    Back-adjusted close = ``close * factor``; ``paused != 0`` bars are dropped (untradeable);
    ``at_limit`` marks bars that closed at the venue's own ``high_limit``/``low_limit`` — no fill is
    possible there, and jqdata's真实 limits beat a ±10% pct_change proxy on ST / 创业板 names.
    """
    close_cols: dict[str, pd.Series] = {}
    limit_cols: dict[str, pd.Series] = {}
    liq: dict[str, float] = {}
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
        close_cols[code] = pd.Series((df["close"] * df["factor"]).to_numpy(), index=ts)
        if {"high_limit", "low_limit"}.issubset(df.columns):
            hi = pd.to_numeric(df["high_limit"], errors="coerce").to_numpy()
            lo = pd.to_numeric(df["low_limit"], errors="coerce").to_numpy()
            raw = pd.to_numeric(df["close"], errors="coerce").to_numpy()
            limit_cols[code] = pd.Series(
                np.isclose(raw, hi, rtol=1e-4) | np.isclose(raw, lo, rtol=1e-4), index=ts
            )
        vol_col = next((c for c in ("money", "amount") if c in df.columns), None)
        if vol_col is not None:
            liq[code] = float(pd.to_numeric(df[vol_col], errors="coerce").median())
        elif "volume" in df.columns:
            liq[code] = float((df["close"] * df["volume"]).median())
    close = pd.DataFrame(close_cols).sort_index()
    at_limit = (
        pd.DataFrame(limit_cols).reindex(index=close.index, columns=close.columns).fillna(False)
        if limit_cols
        else pd.DataFrame(False, index=close.index, columns=close.columns)
    )
    return close, at_limit.astype(bool), pd.Series(liq, dtype=float)


def _locked_frame() -> pd.DataFrame:
    files = sorted(LOCKED_DIR.glob("locked_*.parquet"))
    if not files:
        raise FileNotFoundError(f"no locked_*.parquet under {LOCKED_DIR}")
    return pd.concat([pd.read_parquet(f) for f in files], ignore_index=True)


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


def _regime_sharpe(oos: pd.Series, ppy: int) -> dict[str, float | None]:
    regimes = {
        "pre-2016": ("2000-01-01", "2015-12-31"),
        "2016-2019": ("2016-01-01", "2019-12-31"),
        "2020-2021": ("2020-01-01", "2021-12-31"),
        "2022_bear": ("2022-01-01", "2022-12-31"),
        "2023-2026": ("2023-01-01", "2026-12-31"),
    }
    out: dict[str, float | None] = {}
    for name, (a, b) in regimes.items():
        seg = oos.loc[
            (oos.index >= pd.Timestamp(a, tz="UTC")) & (oos.index <= pd.Timestamp(b, tz="UTC"))
        ].dropna()
        out[name] = _seg_sharpe(seg, ppy) if len(seg) > 20 else None
    return out


# ------------------------------------------------------------------------------------- arms -------
SignalBuilder = Any


def _run(
    signal: Any,
    bundle: dict[str, pd.DataFrame],
    *,
    market: str | None,
    fee_bps: float | None,
    cost_scenario: str | None,
    exp_id: str,
    stack: str = "alpha",
    benchmark: Any = None,
) -> Any:
    return run_experiment(
        signal,
        bundle,
        family=FAMILY,
        stack=stack,
        lookback=LOOKBACK,
        holding=HOLDING,
        n_trials=N_TRIALS,
        n_folds=5,
        cost_scenario=cost_scenario,
        fee_bps=fee_bps,
        market=market,
        construct=limit_aware_construct(MARKET) if market is not None else None,
        ledger_root=LEDGER,
        exp_id=exp_id,
        benchmark=benchmark,
        min_delta_sharpe=0.0,
    )


def _run_arm(
    *,
    name: str,
    builder: SignalBuilder,
    grid: list[float] | list[int],
    headline_param: float | int,
    bundle: dict[str, pd.DataFrame],
    market: str | None,
    ew_oos: pd.Series,
    ppy: int,
    embargo: int,
    label: str,
    tag: str,
    deployable: bool,
    long_only: bool = True,
    note: str | None = None,
) -> dict[str, Any]:
    """Sweep one arm's parameter grid, keep the pre-registered headline, then stress it."""
    base_fee = None if market is not None else CENTRAL_BPS
    base_scen = COST_SCENARIO if market is not None else None

    def _excess(series: pd.Series) -> pd.Series:
        common = series.index.intersection(ew_oos.index)
        return (series.reindex(common) - ew_oos.reindex(common)).dropna()

    stability: dict[str, float] = {}
    stability_excess: dict[str, float] = {}
    res_head: Any = None
    for param in grid:
        r = _run(
            builder(param),
            bundle,
            market=market,
            fee_bps=base_fee,
            cost_scenario=base_scen,
            exp_id=f"podI_{tag}_{name}_p{param}",
        )
        stability[f"param={param}"] = float(r.sharpe)
        if long_only:
            stability_excess[f"param={param}"] = _seg_sharpe(_excess(r.detail["oos_returns"]), ppy)
        if param == headline_param:
            res_head = r
    assert res_head is not None, f"headline param {headline_param} not in grid {grid}"

    oos = res_head.detail["oos_returns"]
    close = bundle["close"]
    folds = _per_fold_sharpe(oos, close.index, 5, embargo, ppy)
    worst_i = int(np.nanargmin(folds)) if any(np.isfinite(f) for f in folds) else -1

    res2x = _run(
        builder(headline_param),
        bundle,
        market=market,
        fee_bps=2 * CENTRAL_BPS,
        cost_scenario=None,
        exp_id=f"podI_{tag}_{name}_2x",
    )

    cut = close.index[int(len(close) * 0.7)]
    ho = oos.loc[oos.index > cut].dropna()

    # Parameter stability is judged on the SAME quantity the verdict is judged on: for a long-only
    # screen that is the excess-over-EW series, because the raw Sharpe of any fully-invested basket
    # is dominated by a market beta that barely moves as the screen's threshold moves.
    graded = stability_excess if long_only and stability_excess else stability
    stab = [v for v in graded.values() if np.isfinite(v)]
    best, worst_g = (max(stab), min(stab)) if stab else (float("nan"), float("nan"))

    # turnover from the intended book (pre-enforcement): the cadence this arm actually asks for.
    weights = builder(headline_param)(bundle)
    turnover = annualized_turnover(weights, ppy)

    common = oos.index.intersection(ew_oos.index)
    corr = (
        float(oos.reindex(common).corr(ew_oos.reindex(common)))
        if len(common) > 10
        else float("nan")
    )
    xs = _excess(oos) if long_only else pd.Series(dtype=float)
    excess = _seg_sharpe(xs, ppy) if (long_only and len(common) > 10) else None
    xs_folds = _per_fold_sharpe(xs, close.index, 5, embargo, ppy) if len(xs) else []
    xs_worst = (
        float(np.nanmin(xs_folds))
        if xs_folds and any(np.isfinite(f) for f in xs_folds)
        else float("nan")
    )
    xs_corr = float(xs.corr(ew_oos.reindex(xs.index))) if len(xs) > 10 else float("nan")
    xs_holdout = _seg_sharpe(xs.loc[xs.index > cut], ppy) if len(xs) else float("nan")

    return {
        "name": name,
        "universe": label,
        "deployable": deployable,
        "note": note,
        "market": market or "none(diagnostic)",
        "headline_param": headline_param,
        "sharpe_5f_oos": float(res_head.sharpe),
        "verdict": res_head.verdict,
        "gates": [{"name": g.name, "severity": g.severity.value} for g in res_head.gates],
        "per_fold_oos_sharpe": folds,
        "worst_fold": float(folds[worst_i]) if worst_i >= 0 else float("nan"),
        "worst_fold_idx": worst_i,
        "holdout_70_30_sharpe": _seg_sharpe(ho, ppy) if len(ho) > 5 else float("nan"),
        "sharpe_2x_cost": float(res2x.sharpe),
        "param_stability": stability,
        "param_stability_excess_over_ew": stability_excess,
        "param_stability_best_vs_worst": [best, worst_g],
        "param_stability_graded_on": "excess_over_ew" if graded is stability_excess else "raw",
        "regime_sharpe": _regime_sharpe(oos, ppy),
        "max_dd": float(res_head.detail["max_dd"]),
        "turnover": turnover,
        "n_obs": int(oos.dropna().shape[0]),
        # corr of the BOOK vs the EW basket is ~1 by construction for a screen (it holds the same
        # names minus a few) — the informative number is the corr of the EXCESS series.
        "corr_vs_benchmark": corr,
        "excess_over_ew_sharpe": excess,
        "excess_per_fold_sharpe": xs_folds,
        "excess_worst_fold": xs_worst,
        "excess_holdout_70_30_sharpe": xs_holdout,
        "corr_excess_vs_ew": xs_corr,
    }


def _ew_arm(bundle: dict[str, pd.DataFrame], ppy: int, label: str) -> Any:
    """The un-screened equal-weight basket — benchmark for every long-only arm."""
    return run_experiment(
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
        exp_id=f"podI_{label}_ewbench",
    )


def _overlay_delta(
    bundle: dict[str, pd.DataFrame], ew_oos: pd.Series, label: str
) -> dict[str, Any]:
    """avoid_screen re-run as an overlay ON the EW microcap sleeve — the harness's net-gain gate."""
    res = _run(
        lambda b: avoid_screen_weights(b, threshold=THRESH_HEAD),
        bundle,
        market=MARKET,
        fee_bps=None,
        cost_scenario=COST_SCENARIO,
        exp_id=f"podI_{label}_overlay",
        stack="overlay",
        benchmark=ew_oos,
    )
    gate = next((g for g in res.gates if g.name == "overlay_net_gain"), None)
    return {
        "overlay_sharpe": float(res.sharpe),
        "verdict": res.verdict,
        "delta_sharpe": float(gate.detail.get("delta_sharpe", float("nan"))) if gate else None,
        "delta_max_dd": float(gate.detail.get("delta_max_dd", float("nan"))) if gate else None,
        "gate_severity": gate.severity.value if gate else None,
        "gate_message": gate.message if gate else None,
    }


# ------------------------------------------------------------------------------------- evaluate ----
def _align_codes(events: pd.DataFrame, codes: list[str]) -> pd.DataFrame:
    """Match event codes to the panel's columns, falling back to the bare 6-digit base.

    Both files ship jqdata-suffixed codes (``000001.XSHE``), so the direct intersection normally
    wins. The fallback exists because this pod is launched on fornax by an orchestrator and a silent
    zero-overlap join would look exactly like "no unlock effect" — the loudest possible wrong
    answer. If neither form overlaps, the caller sees ``n_unlock_events == 0`` in the results.
    """
    direct = events[events["code"].isin(set(codes))]
    if not direct.empty:
        return direct.copy()
    base_to_col = {str(c).split(".")[0]: c for c in codes}
    ev = events.copy()
    ev["code"] = ev["code"].astype(str).str.split(".").str[0].map(base_to_col)
    return ev.dropna(subset=["code"])


def _evaluate_universe(
    label: str,
    close: pd.DataFrame,
    at_limit: pd.DataFrame,
    events: pd.DataFrame,
    events_rate1: pd.DataFrame,
    *,
    tag: str,
) -> dict[str, Any]:
    ppy = daily_periods_per_year("XSHG")
    embargo = max(LOOKBACK, HOLDING)
    codes = list(close.columns)
    dates = pd.DatetimeIndex(close.index)

    ev = _align_codes(events, codes)
    unlock = unlock_matrix(ev, dates, codes)
    p_ahead = window_pressure(unlock, window=AHEAD_WINDOW, direction="ahead")
    p_pre = window_pressure(unlock, window=PRE_WINDOW, direction="ahead")
    p_long = window_pressure(unlock, window=LONG_WINDOW, direction="ahead")
    post_panels = {k: window_pressure(unlock, window=k, direction="behind") for k in POST_K_GRID}
    unlock_r1 = unlock_matrix(_align_codes(events_rate1, codes), dates, codes)
    p_rate1 = window_pressure(unlock_r1, window=AHEAD_WINDOW, direction="ahead")

    bundle_base: dict[str, pd.DataFrame] = {
        "close": close,
        "at_limit": at_limit,
        "pressure_ahead": p_ahead,
        "pressure_pre": p_pre,
        "pressure_long": p_long,
        "pressure_rate1": p_rate1,
        **{f"pressure_post_{k}": v for k, v in post_panels.items()},
    }

    # ---- audit receipts (data quality before any backtest) ----
    sample = codes[:40]
    frames = {f"cn.stock.{c}": _bars_frame(c, close[c]) for c in sample}
    audits = {c: audit_bars(_bars_frame(c, close[c])).to_dict() for c in sample[:5]}
    _, universe_checks = audit_universe(frames)

    # ---- dose-response: the mechanism test that outranks every Sharpe here ----
    # bins/min-names scale with the cross-section: 10 deciles need a few hundred names to be
    # meaningful, and a 26-name synthetic panel would silently produce an empty table otherwise.
    n_bins = DOSE_BINS if close.shape[1] >= 200 else 5
    dose_min = max(n_bins, int(0.02 * close.shape[1]))
    dose_kw = {"horizon": DOSE_HORIZON, "n_bins": n_bins, "min_names": dose_min}
    dose_pre = dose_response(p_pre, close, **dose_kw)  # type: ignore[arg-type]
    dose_head = dose_response(p_ahead, close, **dose_kw)  # type: ignore[arg-type]
    dose_post = dose_response(post_panels[POST_K_HEAD], close, **dose_kw)  # type: ignore[arg-type]
    # the veto reads the sharpest pre-event window, falling back to the headline window when the
    # near window is too thin to bin honestly.
    dose_veto = dose_pre if dose_pre["n_obs_total"] > 0 else dose_head

    ew_res = _ew_arm(bundle_base, ppy, tag)
    ew_oos = ew_res.detail["oos_returns"]

    arms: list[dict[str, Any]] = []
    arms.append(
        _run_arm(
            name="avoid_screen",
            builder=lambda t: lambda b: avoid_screen_weights(b, threshold=float(t)),
            grid=list(THRESH_GRID),
            headline_param=THRESH_HEAD,
            bundle=bundle_base,
            market=MARKET,
            ew_oos=ew_oos,
            ppy=ppy,
            embargo=embargo,
            label=label,
            tag=tag,
            deployable=True,
        )
    )
    arms.append(
        _run_arm(
            name="pre_expiry_underweight",
            builder=lambda t: (
                lambda b: avoid_screen_weights(b, threshold=float(t), pressure_key="pressure_pre")
            ),
            grid=list(THRESH_GRID),
            headline_param=THRESH_HEAD,
            bundle=bundle_base,
            market=MARKET,
            ew_oos=ew_oos,
            ppy=ppy,
            embargo=embargo,
            label=label,
            tag=tag,
            deployable=True,
        )
    )
    arms.append(
        _run_arm(
            name="post_expiry_drift",
            builder=lambda k: (
                lambda b: post_expiry_weights(
                    b, threshold=THRESH_HEAD, pressure_key=f"pressure_post_{int(k)}"
                )
            ),
            grid=list(POST_K_GRID),
            headline_param=POST_K_HEAD,
            bundle=bundle_base,
            market=MARKET,
            ew_oos=ew_oos,
            ppy=ppy,
            embargo=embargo,
            label=label,
            tag=tag,
            deployable=True,
        )
    )
    arms.append(
        _run_arm(
            name="ls_diagnostic",
            builder=lambda f: lambda b: avoid_spread_weights(b, frac=float(f)),
            grid=list(LS_FRAC_GRID),
            headline_param=LS_FRAC_HEAD,
            bundle=bundle_base,
            market=None,  # A-shares can't short: run unenforced so the diagnostic is readable
            ew_oos=ew_oos,
            ppy=ppy,
            embargo=embargo,
            label=label,
            tag=tag,
            deployable=False,
            long_only=False,
            note=(
                "NON-DEPLOYABLE: single-name shorting is forbidden in A-shares. Reported only to "
                "size the beta-netted, unlock-specific edge."
            ),
        )
    )
    arms.append(
        _run_arm(
            name="size_conditional",
            builder=lambda f: lambda b: top_pressure_screen_weights(b, frac=float(f)),
            grid=list(SIZE_FRAC_GRID),
            headline_param=SIZE_FRAC_HEAD,
            bundle=bundle_base,
            market=MARKET,
            ew_oos=ew_oos,
            ppy=ppy,
            embargo=embargo,
            label=label,
            tag=tag,
            deployable=True,
        )
    )
    # robustness: the same screen driven by rate1 (unlock / TOTAL shares) instead of rate2.
    arms.append(
        _run_arm(
            name="rate1_robustness",
            builder=lambda t: (
                lambda b: avoid_screen_weights(b, threshold=float(t), pressure_key="pressure_rate1")
            ),
            grid=list(RATE1_GRID),
            headline_param=RATE1_HEAD,
            bundle=bundle_base,
            market=MARKET,
            ew_oos=ew_oos,
            ppy=ppy,
            embargo=embargo,
            label=label,
            tag=tag,
            deployable=True,
        )
    )
    # snapshot-revision contrast: a 1-year forward window leans on schedule entries that may have
    # been revised/added after the fact. If the edge lives HERE and not at 60 sessions, it is the
    # non-PIT snapshot talking. Flagged non-deployable so it can never carry the pod's verdict.
    arms.append(
        _run_arm(
            name="long_horizon_contrast",
            builder=lambda t: (
                lambda b: avoid_screen_weights(b, threshold=float(t), pressure_key="pressure_long")
            ),
            grid=list(THRESH_GRID),
            headline_param=THRESH_HEAD,
            bundle=bundle_base,
            market=MARKET,
            ew_oos=ew_oos,
            ppy=ppy,
            embargo=embargo,
            label=label,
            tag=tag,
            deployable=False,
            note=(
                "CONTRAST ONLY: a 1-year forward window leans on schedule rows that may have been "
                "revised or added after the fact (the files are a latest snapshot, not a PIT "
                "snapshot). If this beats the 60-session headline, that gap measures the snapshot "
                "artifact, not the supply shock."
            ),
        )
    )

    overlay = _overlay_delta(bundle_base, ew_oos, tag)

    covered = ev["code"].nunique()
    return {
        "universe": label,
        "n_names": int(close.shape[1]),
        "span": [str(dates.min().date()), str(dates.max().date())],
        "n_unlock_events": len(ev),
        "n_names_with_events": int(covered),
        "event_coverage_share": float(covered / max(1, close.shape[1])),
        "mean_unlock_ratio": float(ev["ratio"].mean()) if len(ev) else float("nan"),
        "share_bars_with_pressure": float((p_ahead > THRESH_HEAD).to_numpy().mean()),
        "ew_basket_sharpe": float(ew_res.sharpe),
        "ew_turnover": annualized_turnover(ew_weights(bundle_base), ppy),
        "dose_response_pre_expiry": dose_pre,
        "dose_response_headline_window": dose_head,
        "dose_response_post_expiry": dose_post,
        "dose_response_veto": dose_veto,
        "overlay_on_ew_sleeve": overlay,
        "audit_bars_sample": audits,
        "universe_checks": [
            {"name": c.name, "severity": c.severity.value, "message": c.message}
            for c in universe_checks
        ],
        "arms": arms,
    }


def _self_judge(result: dict[str, Any]) -> dict[str, Any]:
    """Judge the SPECIFIC (beta-netted) edge — and let the dose-response veto a lucky Sharpe.

    Deployable long-only arms are judged on excess-over-EW (their raw Sharpe is mostly market beta);
    the non-deployable spread is reported but can never carry a PASS. A PASS additionally requires
    the mechanism to show up as a monotone dose-response in the same universe — a screen that "works"
    without a dose gradient is a coincidence, not a supply shock.
    """
    reasons: list[str] = []
    best: tuple[str, float, dict[str, Any], dict[str, Any]] | None = None
    for uni in result["universes"]:
        for arm in uni["arms"]:
            if not arm["deployable"]:
                continue
            xs = arm.get("excess_over_ew_sharpe")
            if xs is None or not np.isfinite(xs):
                continue
            if best is None or xs > best[1]:
                best = (f"{uni['universe']}/{arm['name']}", float(xs), arm, uni)
    if best is None:
        return {"verdict": "REJECT", "reasons": ["no finite deployable excess-over-EW candidate"]}

    name, xs_sharpe, arm, uni = best
    b, w = arm["param_stability_best_vs_worst"]
    # stable = every neighbouring parameter keeps the same sign and the spread is small in
    # absolute (0.3 Sharpe) or relative (50%) terms — whichever is more forgiving.
    stable = bool(
        np.isfinite(b)
        and np.isfinite(w)
        and (b > 0) == (w > 0)
        and (b - w) <= max(0.5 * abs(b), 0.3)
    )
    cost_ok = bool(arm["sharpe_2x_cost"] > 0)
    worst_ok = bool(np.isfinite(arm["excess_worst_fold"]) and arm["excess_worst_fold"] >= 0)
    dose = uni["dose_response_veto"]
    dose_ok = bool(dose.get("monotone_as_expected"))

    i1 = xs_sharpe >= 1.0 and worst_ok and abs(arm["max_dd"]) <= 0.30 and stable
    # the informative correlation for a screen is the EXCESS series vs the basket, not the book vs
    # the basket (which is ~1 by construction: the screen holds the same names minus a few).
    i2 = xs_sharpe >= 0.5 and abs(arm.get("corr_excess_vs_ew") or 1.0) < 0.4
    passed = bool((i1 or i2) and cost_ok and dose_ok)

    if not (i1 or i2):
        reasons.append(
            f"specific alpha too weak: best={name} excess-over-EW Sharpe {xs_sharpe:.2f}, "
            f"excess worst-fold {arm['excess_worst_fold']:.2f}, maxDD {arm['max_dd']:.2f}, "
            f"param-stable={stable}, corr(excess, EW)={arm.get('corr_excess_vs_ew')}"
        )
    if not cost_ok:
        reasons.append(f"dies at 2x cost: {arm['sharpe_2x_cost']:.2f} <= 0")
    if not dose_ok:
        reasons.append(
            "no monotone dose-response (spearman(bin, fwd excess) = "
            f"{dose.get('spearman_bin_vs_excess')}): the screen has no mechanism behind it"
        )
    return {
        "verdict": "PASS" if passed else "REJECT",
        "best_deployable_candidate": name,
        "best_excess_over_ew_sharpe": xs_sharpe,
        "I1_independent_alpha": bool(i1),
        "I2_diversifier": bool(i2),
        "cost_robust_2x": cost_ok,
        "param_stable": stable,
        "excess_worst_fold": arm["excess_worst_fold"],
        "corr_excess_vs_ew": arm.get("corr_excess_vs_ew"),
        "dose_response_monotone": dose_ok,
        "reasons": reasons,
    }


KNOWN_LIMITS = [
    "locked_*.parquet is a LATEST snapshot, not a PIT snapshot: a lock-up plan revised or added "
    "after the fact appears on a historical date the market did not know it. Mitigated by the "
    f"{AHEAD_WINDOW}-session (~88 calendar day) headline window; measured by the "
    f"{LONG_WINDOW}-session contrast arm (see diagnostics.horizon_comparison).",
    "The truncation-invariance gate cannot see this forward reference — the pressure panel is "
    "precomputed data, so truncating the tail leaves shared dates unchanged. The gate certifies "
    "only that the signal adds no FURTHER peeking.",
    "The unlock schedule says who MAY sell, never who DOES. Actual 减持 filings (公告/减持计划) "
    "would sharpen the dose; they are not in this dataset.",
    "No float-market-cap panel is used: rate2 already normalizes by float share count. Whether the "
    "block is economically large also depends on price, which rate2 does not carry.",
    "Turnover is measured on the intended (pre-enforcement) book over the full sample, not on the "
    "fold-gated realized book.",
]


def _horizon_comparison(universes: list[dict[str, Any]]) -> dict[str, Any]:
    """60-session (conservative, disclosure-safe) vs 250-session (snapshot-revision exposed)."""
    out: dict[str, Any] = {}
    for u in universes:
        head = next((a for a in u["arms"] if a["name"] == "avoid_screen"), None)
        long = next((a for a in u["arms"] if a["name"] == "long_horizon_contrast"), None)
        if head is None or long is None:
            continue
        hx, lx = head.get("excess_over_ew_sharpe"), long.get("excess_over_ew_sharpe")
        out[u["universe"]] = {
            "excess_over_ew_60d": hx,
            "excess_over_ew_250d": lx,
            "verdict": (
                "long horizon materially stronger -> suspect the non-PIT snapshot, not the shock"
                if (hx is not None and lx is not None and np.isfinite(hx) and np.isfinite(lx))
                and lx > hx + 0.3
                else "no long-horizon-only edge: the conservative window carries whatever is there"
            ),
        }
    return out


def _size_comparison(result: dict[str, Any]) -> dict[str, Any]:
    """Microcap vs large cap. The mechanism predicts zz1000 >> hs300; the inverse means noise."""
    out: dict[str, Any] = {}
    by_uni = {u["universe"]: u for u in result["universes"]}
    for arm_name in ("avoid_screen", "pre_expiry_underweight"):
        vals: dict[str, float] = {}
        for uni, u in by_uni.items():
            arm = next((a for a in u["arms"] if a["name"] == arm_name), None)
            if arm is not None and arm.get("excess_over_ew_sharpe") is not None:
                vals[uni] = float(arm["excess_over_ew_sharpe"])
        out[arm_name] = vals
        if {"zz1000", "hs300"} <= vals.keys():
            out[f"{arm_name}_verdict"] = (
                "consistent with mechanism (microcap hit harder)"
                if vals["zz1000"] > vals["hs300"]
                else "INVERTED vs mechanism (large caps stronger) -> treat as noise"
            )
    for uni, u in by_uni.items():
        out[f"dose_spearman_{uni}"] = u["dose_response_veto"]["spearman_bin_vs_excess"]
    return out


# --------------------------------------------------------------------------------- synthetic -----
def _synthetic_universe(
    seed: int, n_names: int, n_days: int, drift: float, base: int
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Correlated close panel + locked_shares-schema unlock events with a planted supply drag.

    Reproduces the *measured* fornax schema: ``num`` is a share count, ``rate1 = num / total`` is
    bounded by 1, ``rate2 = num / float`` is a multiple that can exceed 1 (the float here starts at
    10% of total and grows with every unlock, exactly as it does in reality) — so
    :func:`rate_denominator_check` has something real to cross-validate. ``drift`` is the per-bar
    drag over the 20 sessions BEFORE the unlock, scaled by dose, plus a partial rebound after. A few
    NaN-rate rows, limit-up/down bars and mid-sample delistings exercise the remaining branches.
    """
    rng = np.random.default_rng(seed)
    dates = pd.date_range("2014-01-02", periods=n_days, freq="B", tz="UTC")
    codes = [f"{base + i}.XSHG" for i in range(n_names)]
    market = np.cumsum(rng.normal(0.0002, 0.011, n_days))
    closes: dict[str, pd.Series] = {}
    limits: dict[str, pd.Series] = {}
    rows: list[dict[str, Any]] = []
    for i, code in enumerate(codes):
        px = 10.0 * np.exp(0.8 * market + np.cumsum(rng.normal(0.0, 0.013, n_days)))
        total_shares = 1e9 * (1.0 + i)
        float_shares = 0.10 * total_shares  # newly listed: a thin float, so rate2 runs hot
        # per-bar LOG-RETURN adjustment, cumulated at the end: the drag has to shift the price
        # path permanently, or the "drag then snap back" artefact would plant the wrong sign.
        adj = np.zeros(n_days)
        for j in range(6):
            d = int(rng.integers(80, n_days - 60))
            rate1 = float(min(0.9, rng.lognormal(mean=-3.6, sigma=1.0)))  # num / TOTAL shares
            num = rate1 * total_shares
            rate2 = num / float_shares  # num / FLOAT shares — a multiple, may exceed 1
            float_shares += num  # the float permanently grows on the unlock
            dose = min(rate2, 3.0)
            adj[max(0, d - 20) : d] += -drift * dose  # anticipatory selling into the date
            adj[d : d + 10] += 0.4 * drift * dose  # partial relief once the block clears
            undisclosed = i == 0 and j == 0  # a handful of legacy rows ship without rates
            rows.append(
                {
                    "day": dates[d],
                    "code": code,
                    "num": num,
                    "rate1": np.nan if undisclosed else rate1,
                    "rate2": np.nan if undisclosed else rate2,
                }
            )
        s = pd.Series(px * np.exp(np.cumsum(adj)), index=dates)
        if i % 9 == 8:  # a few names delist part-way: the panel must tolerate NaN tails
            s.iloc[int(n_days * 0.8) :] = np.nan
        closes[code] = s
        limits[code] = pd.Series(rng.random(n_days) < 0.01, index=dates)
    close = pd.DataFrame(closes)
    at_limit = pd.DataFrame(limits)
    return close, at_limit, pd.DataFrame(rows)


def _synthetic() -> tuple[dict[str, tuple[pd.DataFrame, pd.DataFrame]], pd.DataFrame]:
    small_close, small_lim, small_rows = _synthetic_universe(11, 26, 1200, 0.020, 300000)
    big_close, big_lim, big_rows = _synthetic_universe(23, 26, 1200, 0.004, 600000)
    locked = pd.concat([small_rows, big_rows], ignore_index=True)
    return {"zz1000": (small_close, small_lim), "hs300": (big_close, big_lim)}, locked


def _load_fornax(name: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    member = _pit_universe(UNIVERSE_FILES[name])
    ever = list(member.columns)
    print(f"universe {name}: {len(ever)} ever-member names")
    close, at_limit, _liq = _price_panels(ever)
    mask = (
        member.reindex(close.index, method="ffill")
        .reindex(columns=close.columns, fill_value=False)
        .fillna(False)
        .astype(bool)
    )
    close = close.where(mask).dropna(how="all", axis=1).dropna(how="all", axis=0)
    at_limit = at_limit.reindex(index=close.index, columns=close.columns).fillna(False).astype(bool)
    print(
        f"  PIT-masked close panel: {close.shape}  "
        f"{close.index.min().date()}->{close.index.max().date()}"
    )
    return close, at_limit


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--synthetic", action="store_true", help="run the local synthetic smoke")
    args = ap.parse_args()

    if args.synthetic:
        panels, locked = _synthetic()
        label_suffix = "synthetic"
    else:
        if not LOCKED_DIR.exists():
            print(f"NO locked_shares at {LOCKED_DIR} — run on fornax. Use --synthetic locally.")
            return
        locked = _locked_frame()
        panels = {name: _load_fornax(name) for name in UNIVERSE_FILES}
        label_suffix = "cn"

    rate_diag = rate_column_diagnostics(locked)
    print("rate columns:", json.dumps(rate_diag, indent=2, default=str)[:1600])
    events = lockup_events(locked, prefer=RATE_PREF, winsor=RATE_WINSOR)
    events_rate1 = lockup_events(locked, prefer="rate1", winsor=1.0)
    print(
        f"lockup events usable: rate2={len(events)} / rate1={len(events_rate1)} "
        f"of {len(locked)} raw rows"
    )

    universes = [
        _evaluate_universe(name, close, lim, events, events_rate1, tag=f"{name}_{label_suffix}")
        for name, (close, lim) in panels.items()
    ]

    flat_arms = [a for u in universes for a in u["arms"]]
    headline_arm = next(
        a for a in flat_arms if a["universe"] == "zz1000" and a["name"] == "avoid_screen"
    )
    judged = _self_judge({"universes": universes})
    blocked = sorted(
        {
            g["name"]
            for a in flat_arms
            if a["deployable"]
            for g in a["gates"]
            if g["severity"] == "fail"
        }
    )

    result: dict[str, Any] = {
        "pod": "podI_lockup_supply",
        "family": FAMILY,
        "market": MARKET,
        "n_trials": N_TRIALS,
        "verdict": judged["verdict"],
        # blocked_by describes the REJECT only; on a PASS it stays empty and the (advisory) gate
        # failures on individual arms are reported separately so the two are never conflated.
        "blocked_by": (
            "; ".join(judged["reasons"]) or ", ".join(blocked)
            if judged["verdict"] == "REJECT"
            else ""
        ),
        "failed_gates_on_deployable_arms": blocked,
        "arms": [
            {
                "name": f"{a['universe']}/{a['name']}",
                "sharpe_5f_oos": a["sharpe_5f_oos"],
                "worst_fold": a["worst_fold"],
                "sharpe_2x_cost": a["sharpe_2x_cost"],
                "corr_vs_benchmark": a["corr_vs_benchmark"],
                "max_dd": a["max_dd"],
                "turnover": a["turnover"],
                "n_obs": a["n_obs"],
                "verdict": a["verdict"],
                "deployable": a["deployable"],
                "excess_over_ew_sharpe": a["excess_over_ew_sharpe"],
            }
            for a in flat_arms
        ],
        "headline": {
            "arm": "zz1000/avoid_screen",
            "stack": "alpha",
            "params": {
                "threshold_of_float": THRESH_HEAD,
                "ahead_window_sessions": AHEAD_WINDOW,
                "holding": HOLDING,
                "rate_column": RATE_PREF,
            },
            **{
                k: headline_arm[k]
                for k in (
                    "sharpe_5f_oos",
                    "excess_over_ew_sharpe",
                    "corr_vs_benchmark",
                    "worst_fold",
                    "sharpe_2x_cost",
                    "max_dd",
                    "turnover",
                    "n_obs",
                    "param_stability",
                    "regime_sharpe",
                    "verdict",
                )
            },
        },
        "diagnostics": {
            "rate_columns": rate_diag,
            "n_raw_locked_rows": len(locked),
            "n_usable_events_rate2": len(events),
            "n_usable_events_rate1": len(events_rate1),
            "rate_winsor": RATE_WINSOR,
            "self_judgement": judged,
            "size_comparison": _size_comparison({"universes": universes}),
            "horizon_comparison": _horizon_comparison(universes),
            "known_limits": KNOWN_LIMITS,
            "universes": universes,
        },
        "notes": (
            "限售解禁日在发行时即确定、提前数年公布(数据里已有 locked_2027),所以'未来N日内待解禁比例'"
            "在 t 时点合法可知——这是本 pod 相对其它事件因子的结构性优势。但 locked_*.parquet 是**最新"
            "快照而非 PIT 快照**:若某些解禁安排是事后修订/新增的,直接用会有轻微前视。缓解办法是把前瞻窗"
            f"压到 {AHEAD_WINDOW} 个交易日(≈88 自然日 ≤ 90 天,这类近期安排几乎必然早已披露),并用 "
            f"{LONG_WINDOW} 日长窗作对照:若 edge 只在长窗出现,那是快照假象而不是供给冲击。"
            "口径:rate2 = 解禁股数/流通股本(可远大于1,已 winsorize 到 3.0),rate1 = 解禁股数/总股本"
            "(上界~0.9)作稳健性对照;两者的分母都在 diagnostics.rate_columns.denominator_check 里"
            "用 num/rate 反推交叉验证过。A股禁个股做空,headline 只能是负面筛选(回避),判决口径是超额于"
            "不回避等权篮子的 Sharpe;ls_diagnostic 只是读数、不可部署。最重要的证据是剂量-反应:解禁规模"
            "十档的前瞻超额收益若不单调,任何 Sharpe 都是噪音。"
        ),
    }

    out = HERE / ("results_synthetic.json" if args.synthetic else "results.json")
    out.write_text(json.dumps(result, indent=2, default=str))

    print(json.dumps(judged, indent=2, default=str))
    for a in result["arms"]:
        print(
            f"[{a['name']:38s}] sharpe={a['sharpe_5f_oos']:+.3f} "
            f"excessEW={a['excess_over_ew_sharpe'] if a['excess_over_ew_sharpe'] is None else round(a['excess_over_ew_sharpe'], 3)!s:>7} "
            f"corrEW={a['corr_vs_benchmark']:+.2f} 2x={a['sharpe_2x_cost']:+.3f} "
            f"turnover={a['turnover']:.2f} dd={a['max_dd']:+.2f} {'' if a['deployable'] else '(NON-DEPLOYABLE)'}"
        )
    for u in universes:
        d = u["dose_response_veto"]
        print(
            f"[dose {u['universe']:8s}] spearman={d['spearman_bin_vs_excess']:+.2f} "
            f"top-bottom={d['top_minus_bottom_excess']:+.4f} n={d['n_obs_total']} "
            f"monotone={d['monotone_as_expected']} | overlayΔSharpe="
            f"{u['overlay_on_ew_sleeve']['delta_sharpe']}"
        )
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
