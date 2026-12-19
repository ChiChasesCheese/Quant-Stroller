"""Robustness gates. Each returns a GateResult (OK/WARN/FAIL); the harness blocks on FAIL."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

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
from quant.portfolio.factor_risk import rolling_beta

# GateResult(+Severity) live in ``quant.core.audit`` (qs-5aq); ``as`` forms are
# explicit mypy re-exports for ``from quant.experiment.gates import GateResult``.


def truncation_invariance_gate(
    signal_fn: Callable[[dict[str, pd.DataFrame]], pd.DataFrame],
    bundle: dict[str, pd.DataFrame],
    *,
    truncate: int = 20,
    tol: float = 1e-9,
    holding: int = 1,
) -> GateResult:
    """Recompute the signal on a future-truncated bundle (every panel cut to the same
    earlier dates); if values on shared dates change, the signal peeks ahead → FAIL.

    qs-owbg: a SINGLE fixed truncation boundary is (nearly) blind to a period-rebalanced,
    ffilled book. Between rebalances the output just repeats the last decision, so a
    lookahead is only visible in the comparison when the nearest rebalance date *before*
    the boundary sits within the leak's own horizon of it — for a monthly book that's
    true for only ~1 boundary offset in ``holding`` (audit repro: fixed truncate=20 caught
    a 5-bar lookahead in a monthly book only 5/21 of the time it was tried, ~76% blind).
    Bumping the truncate depth by a constant does NOT fix this — the alignment between
    "truncation boundary" and "nearest preceding rebalance" is a function of calendar
    phase, not of how many bars are removed (verified empirically: truncate=20 and
    truncate=22 caught the exact same 5/21 and 10/21 cases in the audit repro).
    The sound fix is to SWEEP the boundary across one full ``holding``-bar cycle
    (``truncate .. truncate+holding-1``) and FAIL if ANY tested boundary shows a
    mismatch — this guarantees at least one boundary lands within the leak's horizon of
    a rebalance date regardless of phase (verified: 21/21 catch rate for every leak depth
    tested, vs 5/21-10/21 for a single fixed boundary). ``holding=1`` (the default — no
    known rebalance cadence, or an already-daily-rebalanced book) sweeps a single point
    and is byte-identical to the pre-qs-owbg gate.
    """
    period = max(1, int(holding))
    full_signal = signal_fn(bundle)
    worst_max_diff = 0.0
    for t in range(truncate, truncate + period):
        trunc_bundle = {k: v.iloc[:-t] for k, v in bundle.items()}
        trunc = signal_fn(trunc_bundle)
        full = full_signal.loc[trunc.index]
        # A 1-bar lookahead only shows up at the truncation boundary, where the leaky
        # value is finite in `full` but NaN in `trunc` (the future bar it needed was
        # removed). So a flip in NaN-pattern on shared dates is itself a lookahead tell;
        # deeper leaks also drift the values where both are finite.
        finite_mismatch = int((full.notna().to_numpy() != trunc.notna().to_numpy()).sum())
        both = full.notna() & trunc.notna()
        vdiff = (full - trunc).abs().where(both)
        max_diff = float(np.nanmax(vdiff.to_numpy())) if bool(both.to_numpy().any()) else 0.0
        worst_max_diff = max(worst_max_diff, max_diff)
        if finite_mismatch > 0 or max_diff > tol:
            return GateResult(
                "truncation_invariance",
                Severity.FAIL,
                f"signal changes when future bars removed at truncate={t} "
                f"(swept {truncate}..{truncate + period - 1}): NaN-flips={finite_mismatch}, "
                f"max value diff={max_diff:.2e} — lookahead",
                {
                    "finite_mismatch": finite_mismatch,
                    "max_diff": max_diff,
                    "truncate": t,
                    "holding": period,
                },
            )
    return GateResult(
        "truncation_invariance",
        Severity.OK,
        "no lookahead"
        if period == 1
        else f"no lookahead (swept truncate {truncate}..{truncate + period - 1})",
        {"max_diff": worst_max_diff},
    )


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


def scoring_coverage_gate(
    oos_index: pd.Index,
    *,
    target_events: Mapping[str, tuple[str, str]] | Sequence[str],
    data_index: pd.Index | None = None,
    min_scored_bars: int = 1,
) -> GateResult:
    """The declared target event(s) must actually fall inside the **scored** window (qs-qqk).

    ``purged_embargo_split`` tiles its test folds over the back half of the series *by design*
    (``test_starts = linspace(n // 2, n, ...)``), so a 2004→2026 panel is graded only from
    ~2015. A crisis- or top-targeted study run on such a panel produces an experiment that never
    contained its own subject: every stress row for ``gfc_2008`` reads ``n/a``, which looks
    exactly like "the panel doesn't cover 2008" and reads as coverage to anyone who checked the
    panel's span instead of the scoring span. That is the confusion PR #399 shipped.

    So: crisis/top research **declares** what it is aiming at, and this gate checks the claim.
    ``target_events`` is either names from :data:`quant.backtest.regime.DEFAULT_REGIMES` or an
    explicit ``{name: (start, end)}`` mapping (top-escape studies target specific tops, not only the
    three canonical crises). An event the scorer never graded is a **FAIL**, distinguishing
    ``"train half"`` (the data was there, the split never tested it → re-slice the panel or
    change the split) from ``"outside panel"`` (the data isn't there at all → a different fix).

    ``detail`` always carries ``oos_start`` / ``oos_end`` / ``oos_n_bars`` — the realized scoring
    interval — whether or not any event was declared, so no report can quietly substitute the
    panel's span for it again. Declaring nothing is an explicit OK, not an error: most
    experiments do not aim at a specific historical episode.
    """
    from quant.backtest.regime import DEFAULT_REGIMES

    windows = _resolve_target_windows(target_events)
    detail: dict[str, Any] = {
        "oos_start": str(pd.Timestamp(oos_index[0]).date()) if len(oos_index) else None,
        "oos_end": str(pd.Timestamp(oos_index[-1]).date()) if len(oos_index) else None,
        "oos_n_bars": len(oos_index),
        "scored": {},
        "not_scored": {},
    }
    if not windows:
        detail["known_events"] = sorted(DEFAULT_REGIMES)
        return GateResult(
            "scoring_coverage",
            Severity.OK,
            f"no target event declared; scored {detail['oos_start']}..{detail['oos_end']}",
            detail,
        )

    for name, (start, end) in windows.items():
        n_scored = _n_in_window(oos_index, start, end)
        if n_scored >= min_scored_bars:
            detail["scored"][name] = n_scored
        else:
            in_data = data_index is not None and _n_in_window(data_index, start, end) > 0
            detail["not_scored"][name] = "train half" if in_data else "outside panel"

    if detail["not_scored"]:
        missed = ", ".join(f"{k} ({v})" for k, v in sorted(detail["not_scored"].items()))
        return GateResult(
            "scoring_coverage",
            Severity.FAIL,
            f"declared target event(s) never scored: {missed} — the OOS window is "
            f"{detail['oos_start']}..{detail['oos_end']}, not the panel's span. Re-slice the "
            "panel (or change the split) so the target event lands out-of-sample; an experiment "
            "that never graded its own subject cannot speak about it.",
            detail,
        )
    return GateResult(
        "scoring_coverage",
        Severity.OK,
        f"target event(s) {sorted(detail['scored'])} scored inside "
        f"{detail['oos_start']}..{detail['oos_end']}",
        detail,
    )


def _resolve_target_windows(
    target_events: Mapping[str, tuple[str, str]] | Sequence[str],
) -> dict[str, tuple[str, str]]:
    """Names resolve against ``DEFAULT_REGIMES``; an explicit mapping is taken as-is."""
    from quant.backtest.regime import DEFAULT_REGIMES

    if isinstance(target_events, Mapping):
        return {str(k): (str(v[0]), str(v[1])) for k, v in target_events.items()}
    windows: dict[str, tuple[str, str]] = {}
    for name in target_events:
        if name not in DEFAULT_REGIMES:
            raise ValueError(
                f"unknown target event {name!r} — use one of {sorted(DEFAULT_REGIMES)} or pass an "
                "explicit {name: (start, end)} mapping"
            )
        windows[str(name)] = DEFAULT_REGIMES[name]
    return windows


def _n_in_window(index: pd.Index, start: str, end: str) -> int:
    """Bars of ``index`` inside the inclusive ``[start, end]`` window, tz-matched."""
    if len(index) == 0:
        return 0
    tz = getattr(index, "tz", None)

    def _align(ts: pd.Timestamp) -> pd.Timestamp:
        if tz is None:
            return ts
        return ts.tz_localize(tz) if ts.tzinfo is None else ts.tz_convert(tz)

    lo, hi = _align(pd.Timestamp(start)), _align(pd.Timestamp(end))
    return int(((index >= lo) & (index <= hi)).sum())


def _dsr_prob_detail(
    r: pd.Series,
    n_trials: int,
    *,
    periods_per_year: int,
    trials_sr_std: float | None,
) -> dict[str, Any] | None:
    """Shared deflated-Sharpe machinery: the expected-max-Sharpe-over-``n_trials`` null and
    the probabilistic Sharpe ratio against it. ``None`` for a degenerate series (zero std or
    < 30 obs) — the caller FAILs outright, same as the historical ``deflated_sharpe_gate``.

    Factored out so BOTH mandatory chokepoints that certify a return stream — the alpha-stack
    ``deflated_sharpe_gate`` (vs zero) and the overlay-stack ``overlay_net_gain_gate`` (vs a
    benchmark, charged on the excess) — apply the identical n_trials haircut (qs-ctdi: overlay
    used to skip this machinery entirely when a benchmark was given).
    """
    if r.std() == 0 or len(r) < 30:
        return None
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
    prob = probabilistic_sharpe_ratio(
        sr, len(r), benchmark, skew, kurt, periods_per_year=periods_per_year
    )
    return {
        "sharpe": sr,
        "prob": prob,
        "n_trials": n_trials,
        "benchmark_sr": benchmark,
        "trials_sr_std": sr_std,
        "trials_sr_std_source": sr_std_source,
    }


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
    detail = _dsr_prob_detail(
        r, n_trials, periods_per_year=periods_per_year, trials_sr_std=trials_sr_std
    )
    if detail is None:
        return GateResult("deflated_sharpe", Severity.FAIL, "degenerate / too few returns", {})
    sev = Severity.OK if detail["prob"] >= min_prob else Severity.FAIL
    return GateResult(
        "deflated_sharpe",
        sev,
        f"Sharpe {detail['sharpe']:.2f}, P(real|{n_trials} trials)={detail['prob']:.2f} "
        f"(need {min_prob})",
        detail,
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


def borrow_availability_gate(
    weights: pd.DataFrame,
    shortable: pd.DataFrame,
    *,
    min_covered_share: float = 0.95,
) -> GateResult:
    """Check that the short leg could actually have been BORROWED, bar by bar (qs-e0dc).

    ``MarketStructure`` already answers whether a market may be shorted, and
    ``short_requires_borrow`` even names the mechanism — "going short here means borrowing the
    underlying from somebody". Nothing verified the borrow existed, so a book could be scored
    on a leg that was never fillable.

    ``shortable`` is a point-in-time (date x code) boolean panel: True where the name was on
    the venue's borrowable list on that bar. For A-shares that is jqdata's ``margin_universe``
    with ``kind='sec'`` (see ``quant.data.cn_ashare.cn_shortable_panel``). PIT matters as much
    here as it does for index membership — a name that becomes borrowable in 2023 must not
    retroactively legitimise a 2018 short, which is the same error class as a terminal-survivor
    universe.

    Coverage is **weighted by short gross, not counted by name**: one large unborrowable
    position behind a long tail of small locatable ones is not "mostly fine". Missing or NaN
    availability counts as UNBORROWABLE — an unknown locate is not a granted locate, so a
    partial data pull fails closed rather than passing a book by omission.

    The result reports the covered share (headline and per-year) rather than a bare verdict.
    The 2026-08 audit that motivated this found a model whose short leg averaged 47.5%
    borrowable but ran at 27% in 2018 and 65% in 2025; the mean alone would have read as
    uniformly marginal instead of structurally impossible early on. Correcting only for
    availability moved that strategy from Sharpe 2.04 to 1.12.

    A book with no short exposure passes trivially — there is nothing to locate."""
    if not 0.0 <= min_covered_share <= 1.0:
        raise ValueError("min_covered_share must lie in [0, 1]")
    short = weights.where(weights < 0.0).abs()
    gross_per_bar = short.sum(axis=1)
    total_gross = float(gross_per_bar.sum())
    if total_gross <= 0.0:
        return GateResult(
            "borrow_availability",
            Severity.OK,
            "no short exposure — nothing to borrow",
            {"short_gross": 0.0, "covered_share": 1.0, "min_covered_share": min_covered_share},
        )
    # Reindex fails closed: codes absent from the availability panel land as NaN -> False.
    avail = shortable.reindex(index=weights.index, columns=weights.columns)
    avail = avail.apply(pd.to_numeric, errors="coerce").fillna(0.0).astype(bool)
    covered_per_bar = short.where(avail).sum(axis=1)
    covered_share = float(covered_per_bar.sum() / total_gross)

    active = gross_per_bar > 0.0  # bars with no short leg say nothing about borrow
    by_year: dict[str, float] = {}
    if active.any():
        year = pd.Index(weights.index[active]).year.astype(str)
        num = covered_per_bar[active].groupby(year).sum()
        den = gross_per_bar[active].groupby(year).sum()
        by_year = {str(k): float(v) for k, v in (num / den).items()}

    detail: dict[str, Any] = {
        "short_gross": total_gross,
        "covered_share": covered_share,
        "min_covered_share": min_covered_share,
        "covered_share_by_year": by_year,
        "uncovered_share": 1.0 - covered_share,
    }
    if covered_share < min_covered_share:
        return GateResult(
            "borrow_availability",
            Severity.FAIL,
            f"only {covered_share:.1%} of short gross was borrowable "
            f"(need {min_covered_share:.0%}) — the rest could not have been filled",
            detail,
        )
    return GateResult(
        "borrow_availability",
        Severity.OK,
        f"{covered_share:.1%} of short gross borrowable",
        detail,
    )


def realized_beta_gate(
    oos_returns: pd.Series,
    market_returns: pd.Series,
    weights: pd.DataFrame,
    *,
    window: int = 126,
    threshold: float = 0.15,
    declared_mode: TradeMode | None = None,
    hedge_cols: Sequence[str] = (),
) -> GateResult:
    """Causal rolling realized beta for a cross-sectional long/short book (qs-d847).

    v0.4's headline lesson: an equal-**dollar** long/short book (``weights_mode ==
    TradeMode.LONG_SHORT``) is NOT thereby beta-neutral. qs-jms's three candidates carried
    -0.27..-0.49 realized beta to the EW market purely from construction (long the low-beta
    leg, short the high-beta leg, no hedge) — their negative Sharpes were 100% that unhedged
    short-beta bleed, and the judgment was voided and re-tried beta-neutral (qs-5cu / PR
    #401). This had been a researcher-run diagnostic (``research/scout_gate_beta_neutral.py``
    ``book_diagnostics``, deliberately full-sample OLS there because it audits the
    CONSTRUCTION after the fact); this gate makes the check automatic and strictly causal so
    the next cross-sectional L/S experiment cannot silently repeat the mistake.

    Scope: only cross-sectional books — ``weights`` must span more than one asset AND
    actually trade both directions (:func:`~quant.core.market_structure.weights_mode` is
    ``LONG_SHORT``). A single-symbol timing book has no cross-sectional "market" to be
    neutral against, so it is reported ``Severity.OK`` with ``eligible=False`` and a NaN
    beta rather than skipped silently.

    The realized beta is the MEAN of the trailing rolling beta
    (:func:`quant.portfolio.factor_risk.rolling_beta`, itself ``shift(1)`` — the estimate
    dated t uses only the ``window`` observations ending at t-1) of the book's realized OOS
    return against the equal-weighted return of every name in the traded universe (the same
    EW-market proxy ``quant.experiment.market_neutral`` and the qs-jms/qs-5cu diagnostics
    use) — NEVER a full-sample OLS, which would need future returns to size a hedge no one
    could have applied at the time.

    This is WARN-only (never FAIL, like ``plateau_ratio`` / ``crowding_warn`` — an advisory
    that never itself blocks a verdict) and fires only when the book has DECLARED itself
    market-neutral: ``declared_mode=TradeMode.LONG_SHORT`` (the dollar-neutral L/S
    convention this codebase uses to mean "market-neutral claim") or a non-empty
    ``hedge_cols`` (an explicit index-futures beta hedge leg, PR #245's guidance-PEAD
    pattern) — AND ``|realized beta| > threshold``.
    """
    eligible = weights.shape[1] > 1 and weights_mode(weights) is TradeMode.LONG_SHORT
    declared_neutral = declared_mode is TradeMode.LONG_SHORT or bool(hedge_cols)
    detail: dict[str, Any] = {
        "realized_beta": float("nan"),
        "window": window,
        "threshold": threshold,
        "declared_neutral": declared_neutral,
        "eligible": eligible,
    }
    if not eligible:
        return GateResult(
            "realized_beta",
            Severity.OK,
            "not a cross-sectional long/short book; realized beta skipped",
            detail,
        )
    beta_series = rolling_beta(oos_returns, market_returns, window=window).dropna()
    if beta_series.empty:
        return GateResult(
            "realized_beta",
            Severity.OK,
            f"insufficient history for a {window}-obs rolling beta; skipped",
            detail,
        )
    beta = float(beta_series.mean())
    detail = {**detail, "realized_beta": beta, "n_obs": len(beta_series)}
    if declared_neutral and abs(beta) > threshold:
        return GateResult(
            "realized_beta",
            Severity.WARN,
            f"declared market-neutral but realized beta {beta:+.2f} exceeds threshold "
            f"{threshold:g} — dollar-neutral is not beta-neutral (qs-jms lesson)",
            detail,
        )
    return GateResult(
        "realized_beta",
        Severity.OK,
        f"realized beta {beta:+.2f}"
        + (f" (declared neutral, within {threshold:g})" if declared_neutral else ""),
        detail,
    )


def overlay_net_gain_gate(
    returns: pd.Series,
    benchmark_returns: pd.Series,
    *,
    min_delta_sharpe: float = 0.0,
    periods_per_year: int = 252,
    n_trials: int | None = None,
    min_prob: float = 0.95,
    trials_sr_std: float | None = None,
) -> GateResult:
    """Overlay verdict vs a naked benchmark — ΔSharpe (and recorded tail delta), not DSR-vs-zero.

    Overlay claims reshaped risk, not standalone edge. A positive Sharpe that merely matches
    (or underperforms) the un-overlaid book is a FAIL even when ``deflated_sharpe_gate`` would
    pass. Matches the 52wh-vs-MA200 guard in ``research/high52w_timing_e2e.py``.

    qs-ctdi: replacing the DSR-vs-zero gate with this one used to be a complete multiple-testing
    bypass — an ``overlay``-stack family plus a ``benchmark=`` bought a free pass from ``n_trials``
    altogether. When ``n_trials`` is given (the harness always passes it now), the EXCESS return
    stream (``returns - benchmark_returns``) is charged the identical ``expected_max_sharpe`` /
    ``probabilistic_sharpe_ratio`` haircut ``deflated_sharpe_gate`` applies — so a family that
    picks its winner from many overlay variants must still show its incremental edge survives
    that many trials, not just that the point-estimate ΔSharpe is positive. ``n_trials=None``
    (the default for direct callers) skips this and is byte-identical to the pre-qs-ctdi gate.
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
    msg = (
        f"ΔSharpe {delta:+.2f} (strat {sr:+.2f} vs bench {sr_b:+.2f}); "
        f"ΔMaxDD {delta_dd:+.1%} (need ΔSharpe≥{min_delta_sharpe:g})"
    )
    detail: dict[str, Any] = {
        "sharpe": sr,
        "benchmark_sharpe": sr_b,
        "delta_sharpe": delta,
        "max_dd": dd,
        "benchmark_max_dd": dd_b,
        "delta_max_dd": delta_dd,
        "min_delta_sharpe": min_delta_sharpe,
        "n_obs": len(aligned),
    }
    if n_trials is not None:
        excess = (strat - bench).dropna()
        dsr_detail = _dsr_prob_detail(
            excess, n_trials, periods_per_year=periods_per_year, trials_sr_std=trials_sr_std
        )
        if dsr_detail is None:
            sev = Severity.FAIL
            detail["prob"] = float("nan")
            detail["n_trials"] = n_trials
            msg += "; excess-over-benchmark degenerate/too few obs for DSR"
        else:
            detail["prob"] = dsr_detail["prob"]
            detail["n_trials"] = n_trials
            detail["benchmark_sr"] = dsr_detail["benchmark_sr"]
            detail["trials_sr_std"] = dsr_detail["trials_sr_std"]
            detail["trials_sr_std_source"] = dsr_detail["trials_sr_std_source"]
            if dsr_detail["prob"] < min_prob:
                sev = Severity.FAIL
            msg += f"; P(excess real|{n_trials} trials)={dsr_detail['prob']:.2f} (need {min_prob})"
    return GateResult("overlay_net_gain", sev, msg, detail)


#: Draws in the tail gate's empirical null. 1000 puts the Monte-Carlo error on a p-value near the
#: 0.05 decision boundary at ~0.007 — well inside the Bonferroni step that actually decides.
TAIL_NULL_DRAWS = 1000


def tail_gain_gate(
    strategy_returns: pd.Series,
    benchmark_returns: pd.Series,
    exposure: pd.Series,
    *,
    n_trials: int = 1,
    min_prob: float = 0.95,
    n_draws: int = TAIL_NULL_DRAWS,
    seed: int = 0,
) -> GateResult:
    """A de-risking overlay judged on its TAIL rather than on ΔSharpe (qs-32gd).

    Why a second gate instead of a softer first one
    -----------------------------------------------
    ``overlay_net_gain_gate`` asks the Sharpe question, and for de-risking overlays that question is
    unanswerable on the samples this repo has: every overlay in the ledger shows ΔSharpe in
    [-0.09, +0.18], while 22.6 years can only establish >=0.455, and **establishing ΔSharpe = 0.18
    would take ~320 years** at 10 trials. Meanwhile the same overlays cut drawdown hard and
    reproducibly — ``macro_vt`` takes SPX's max drawdown from -33.7% to -19.2% and COVID from -9.2%
    to -4.7%. So the tail is where the claim lives, and it needs its own gate — **not a relaxed
    version of the Sharpe one**. An experiment must DECLARE it is making the tail claim
    (``overlay_claim="tail"``); it cannot fall back to this gate after failing the other.

    The null
    --------
    "An exposure schedule with this overlay's own marginal distribution and persistence, but **no
    genuine timing**" — implemented as a circular shift of the realized exposure series, i.e. the
    same sequence of position sizes started at a random point in history. It keeps turnover, mean
    exposure and autocorrelation intact and destroys only the alignment between "shrink now" and
    "the crash is now", which is exactly the claim under test.

    Two properties were measured before this gate was written (``research/overlay_tail_resolvability.py``):

    * **specificity** — the same schedule deliberately mis-timed by a fixed offset comes back NOT
      significant (p = 0.94 / 0.41 / 0.52 at +500d / +1500d / +2500d) while the real one is 0.019.
      A version that flagged those would be measuring "does this overlay hold less equity on
      average", and the gate would be worthless;
    * **the null mean is POSITIVE** (+2.0% / +3.3%), because holding less than 100% equity
      mechanically shrinks drawdown. That is why the observed value is compared **to this
      distribution** and never to zero — testing +25.5% against 0 would score the pure low-exposure
      effect as timing skill.

    It pays the same multiple-testing charge
    ----------------------------------------
    Bonferroni on the empirical p, exactly as the Sharpe path pays ``expected_max_sharpe``. This is
    what keeps it from being a softer door into the same room: at 23.7 years the tail claim is
    significant for **one pre-registered hypothesis** (p 0.018-0.025) and NOT significant at the 6+
    trials the existing overlay families have already spent (0.108-0.153). **An overlay that has
    already been searched cannot be rescued by switching criteria** — that would be the real
    back door.
    """
    aligned = pd.concat(
        {"strat": strategy_returns, "bench": benchmark_returns, "exp": exposure},
        axis=1,
        join="inner",
    ).dropna()
    detail: dict[str, Any] = {"n_obs": len(aligned), "n_trials": n_trials, "claim": "tail"}
    if len(aligned) < 250:
        return GateResult(
            "tail_gain",
            Severity.FAIL,
            "degenerate / too few overlapping bars for a tail null",
            detail,
        )

    def _max_dd(r: pd.Series) -> float:
        eq = (1.0 + r).cumprod()
        return float((eq / eq.cummax() - 1.0).min())

    bench = aligned["bench"]
    dd_bench = _max_dd(bench)
    observed = _max_dd(aligned["strat"]) - dd_bench

    rng = np.random.default_rng(seed)
    vals = aligned["exp"].to_numpy()
    null = np.empty(n_draws)
    for i in range(n_draws):
        k = int(rng.integers(1, len(vals)))
        shifted = pd.Series(np.roll(vals, k), index=aligned.index).shift(1).fillna(0.0)
        null[i] = _max_dd(shifted * bench) - dd_bench
    p = float((null >= observed).mean())
    p_adj = min(p * max(int(n_trials), 1), 1.0)
    resolution = float(1.645 * null.std())

    detail.update(
        {
            "delta_max_dd": observed,
            "null_mean": float(null.mean()),
            "null_sd": float(null.std()),
            "resolution": resolution,
            "p_tail": p,
            "p_adjusted": p_adj,
        }
    )
    sev = Severity.OK if observed > 0.0 and p_adj < (1.0 - min_prob) else Severity.FAIL
    return GateResult(
        "tail_gain",
        sev,
        f"ΔMaxDD {observed:+.1%} vs a re-timed null of the same schedule "
        f"({null.mean():+.1%}±{null.std():.1%}); p {p:.3f} -> {p_adj:.3f} after {n_trials} trials "
        f"(need <{1 - min_prob:g}); resolution at this length ~{resolution:.1%}",
        detail,
    )
