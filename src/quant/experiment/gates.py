"""Robustness gates. Each returns a GateResult (OK/WARN/FAIL); the harness blocks on FAIL."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
import pandas as pd

from quant.core.audit import GateResult as GateResult
from quant.core.audit import Severity as Severity
from quant.core.market_structure import (
    MarketStructure,
    TradeMode,
    short_gross_fraction,
    weights_mode,
)
from quant.experiment.ledger import load_ledger
from quant.experiment.stats import expected_max_sharpe, probabilistic_sharpe_ratio

# GateResult(+Severity) live in ``quant.core.audit`` (qs-5aq); ``as`` forms are
# explicit mypy re-exports for ``from quant.experiment.gates import GateResult``.


def truncation_invariance_gate(
    signal_fn: Callable[[dict[str, pd.DataFrame]], pd.DataFrame],
    bundle: dict[str, pd.DataFrame],
    *,
    truncate: int = 20,
    tol: float = 1e-9,
) -> GateResult:
    """Recompute the signal on a future-truncated bundle (every panel cut to the same
    earlier dates); if values on shared dates change, the signal peeks ahead → FAIL."""
    trunc_bundle = {k: v.iloc[:-truncate] for k, v in bundle.items()}
    trunc = signal_fn(trunc_bundle)
    full = signal_fn(bundle).loc[trunc.index]
    # A 1-bar lookahead only shows up at the truncation boundary, where the leaky
    # value is finite in `full` but NaN in `trunc` (the future bar it needed was
    # removed). So a flip in NaN-pattern on shared dates is itself a lookahead tell;
    # deeper leaks also drift the values where both are finite.
    finite_mismatch = int((full.notna().to_numpy() != trunc.notna().to_numpy()).sum())
    both = full.notna() & trunc.notna()
    vdiff = (full - trunc).abs().where(both)
    max_diff = float(np.nanmax(vdiff.to_numpy())) if bool(both.to_numpy().any()) else 0.0
    if finite_mismatch > 0 or max_diff > tol:
        return GateResult(
            "truncation_invariance",
            Severity.FAIL,
            f"signal changes when future bars removed (NaN-flips={finite_mismatch}, "
            f"max value diff={max_diff:.2e}) — lookahead",
            {"finite_mismatch": finite_mismatch, "max_diff": max_diff},
        )
    return GateResult("truncation_invariance", Severity.OK, "no lookahead", {"max_diff": max_diff})


def data_quality_gate(close: pd.DataFrame, *, max_abs_return: float = 1.0) -> GateResult:
    """Post-clean safety net for *impossible* data. A real stock can move 50-90% in a crisis
    day (kept), but a single-day return > 100% (price more than doubles) is essentially always
    a garbage tick — that's the line the cleaner should have removed."""
    rets = close.pct_change(fill_method=None)
    bad = int((rets.abs() > max_abs_return).to_numpy().sum())
    if bad:
        return GateResult(
            "data_quality",
            Severity.FAIL,
            f"{bad} bars with |return|>{max_abs_return:.0%} — uncleaned corrupt ticks",
            {"n_bad": bad},
        )
    return GateResult("data_quality", Severity.OK, "no impossible returns", {"n_bad": 0})


def deflated_sharpe_gate(
    returns: pd.Series,
    n_trials: int,
    *,
    min_prob: float = 0.95,
    periods_per_year: int = 252,
    trials_sr_std: float | None = None,
) -> GateResult:
    """Block if the best-of-n_trials Sharpe doesn't beat the expected max under the null.

    The null benchmark is the expected maximum annualized Sharpe over ``n_trials`` draws.
    ``trials_sr_std`` is the dispersion of those draws: pass the REALIZED std of the
    direction's recorded Sharpes (the DSR paper's estimate; see ``ledger.family_history``)
    when history is deep enough, or ``None`` for the analytic null SD of an annualized
    Sharpe over this many observations (sqrt(periods_per_year / n_obs))."""
    r = returns.dropna()
    if r.std() == 0 or len(r) < 30:
        return GateResult("deflated_sharpe", Severity.FAIL, "degenerate / too few returns", {})
    sr = float(r.mean() / r.std() * np.sqrt(periods_per_year))
    skew = float(r.skew())
    kurt = float(r.kurt() + 3.0)
    null_std = float(np.sqrt(periods_per_year / len(r)))
    if trials_sr_std is None:
        sr_std = null_std
        sr_std_source = "analytic-null"
    else:
        # Never-loosen guard: a family of near-identical parameter variants has a
        # tiny REALIZED Sharpe spread, which would push the expected-max benchmark
        # below the null and make the gate LOOSER than before the cumulative-DSR
        # feature existed. The realized spread may only raise the bar.
        sr_std = max(null_std, float(trials_sr_std))
        sr_std_source = "realized" if sr_std > null_std else "analytic-null-floor"
    benchmark = expected_max_sharpe(n_trials, sr_std)
    prob = probabilistic_sharpe_ratio(sr, len(r), benchmark, skew, kurt)
    sev = Severity.OK if prob >= min_prob else Severity.FAIL
    return GateResult(
        "deflated_sharpe",
        sev,
        f"Sharpe {sr:.2f}, P(real|{n_trials} trials)={prob:.2f} (need {min_prob})",
        {
            "sharpe": sr,
            "prob": prob,
            "n_trials": n_trials,
            "benchmark_sr": benchmark,
            "trials_sr_std": sr_std,
            "trials_sr_std_source": sr_std_source,
        },
    )


def trade_mode_gate(
    weights: pd.DataFrame,
    market: MarketStructure,
    *,
    declared: TradeMode | None = None,
    hedge_cols: Sequence[str] = (),
    tol: float = 1e-9,
) -> GateResult:
    """Sense up front whether a signal's directionality is achievable in this market.

    Single-name shorting is impossible in some markets (A-shares); a strategy that shorts there
    silently collapses to long-only, so its backtested L/S headline is a fiction you only catch
    after building it. This gate checks the (post-construct) weights against the market's
    capability and FAILs if they short where the market can't — the harness flags it instead.
    ``hedge_cols`` (e.g. an index-futures hedge leg traded in a *different*, shortable market)
    are excluded from the single-name short check. If ``declared`` is given, a mismatch between
    the declared and actually-traded direction is a WARN."""
    w = weights.drop(columns=[c for c in hedge_cols if c in weights.columns], errors="ignore")
    used = weights_mode(w, tol=tol)
    if not market.supports(used):
        frac = short_gross_fraction(w, tol=tol)
        return GateResult(
            "trade_mode",
            Severity.FAIL,
            f"signal is {used.value} but this market is {market.max_mode.value} only: "
            f"{frac:.0%} of gross is short and not tradeable — L/S headline unachievable",
            {"used": used.value, "market_max": market.max_mode.value, "short_gross_frac": frac},
        )
    if declared is not None and used != declared:
        return GateResult(
            "trade_mode",
            Severity.WARN,
            f"signal trades {used.value} but declared {declared.value}",
            {"used": used.value, "declared": declared.value},
        )
    return GateResult("trade_mode", Severity.OK, f"{used.value}, supported", {"used": used.value})


def crowding_warn(family_tag: str, *, root: Path, threshold: int = 5) -> GateResult:
    """Advisory: many prior attempts in the same family dilute a 'winner' (program-level)."""
    df = load_ledger(root)
    n = int((df["family"] == family_tag).sum()) if not df.empty and "family" in df else 0
    if n >= threshold:
        return GateResult(
            "crowding",
            Severity.WARN,
            f"{n} prior '{family_tag}' experiments — apply multiple-testing haircut",
            {"family_count": n},
        )
    return GateResult("crowding", Severity.OK, f"{n} prior '{family_tag}'", {"family_count": n})


def overlay_net_gain_gate(
    returns: pd.Series,
    benchmark_returns: pd.Series,
    *,
    min_delta_sharpe: float = 0.0,
    periods_per_year: int = 252,
) -> GateResult:
    """Overlay verdict vs a naked benchmark — ΔSharpe (and recorded tail delta), not DSR-vs-zero.

    Overlay claims reshaped risk, not standalone edge. A positive Sharpe that merely matches
    (or underperforms) the un-overlaid book is a FAIL even when ``deflated_sharpe_gate`` would
    pass. Matches the 52wh-vs-MA200 guard in ``research/high52w_timing_e2e.py``.
    """
    aligned = pd.concat(
        {"strat": returns, "bench": benchmark_returns}, axis=1, join="inner"
    ).dropna()
    if len(aligned) < 30:
        return GateResult(
            "overlay_net_gain",
            Severity.FAIL,
            "degenerate / too few overlapping returns vs benchmark",
            {"n_obs": len(aligned)},
        )
    strat = aligned["strat"]
    bench = aligned["bench"]

    def _sharpe(r: pd.Series) -> float:
        sd = float(r.std())
        if sd == 0.0:
            return 0.0
        return float(r.mean() / sd * np.sqrt(periods_per_year))

    def _max_dd(r: pd.Series) -> float:
        eq = (1.0 + r).cumprod()
        return float((eq / eq.cummax() - 1.0).min())

    sr = _sharpe(strat)
    sr_b = _sharpe(bench)
    delta = sr - sr_b
    dd = _max_dd(strat)
    dd_b = _max_dd(bench)
    # max_dd is ≤0; positive delta_dd means less severe drawdown (tail improvement)
    delta_dd = dd - dd_b
    sev = Severity.OK if delta >= min_delta_sharpe else Severity.FAIL
    return GateResult(
        "overlay_net_gain",
        sev,
        f"ΔSharpe {delta:+.2f} (strat {sr:+.2f} vs bench {sr_b:+.2f}); "
        f"ΔMaxDD {delta_dd:+.1%} (need ΔSharpe≥{min_delta_sharpe:g})",
        {
            "sharpe": sr,
            "benchmark_sharpe": sr_b,
            "delta_sharpe": delta,
            "max_dd": dd,
            "benchmark_max_dd": dd_b,
            "delta_max_dd": delta_dd,
            "min_delta_sharpe": min_delta_sharpe,
            "n_obs": len(aligned),
        },
    )
