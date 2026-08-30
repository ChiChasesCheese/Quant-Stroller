"""Top-detection overlay evaluation rig (逃顶 qs-tp0) — book x TopState x naive baselines.

Spec: docs/superpowers/specs/2026-07-19-bull-top-detection-overlay-design.md.
Takes the committed cross-sectional 12-1 momentum book (long-only top-quartile on
the PIT S&P 500 adjusted panel, 2004→) and grades any pluggable ``TopState``
(a ``(dates,)`` scalar in [0,1], 0 = risk-on, 1 = top) as a ``TopOverlay``
``construct=`` hook through ``run_experiment(stack="overlay", benchmark=<naked
book>)`` — the overlay net-gain gate (ΔSharpe / ΔMaxDD vs the naked book), with
the truncation gate validating causality for free.

Every candidate state must beat the *naive* de-risk baselines run through the
exact same gate: the MA200 filter, a drawdown guard state, and plain vol
targeting. A state that cannot beat those is that baseline in a costume → REJECT.

Running this file proves the rig with an ORACLE step state (risk-off exactly in
the 2008/2020/2022 stress windows — look-ahead by construction, an upper bound,
never a result) next to the naive baselines. Signal phases (qs-tp1..tp4) import
``evaluate_top_state`` / ``report`` and plug their real states in.

    uv run python research/top_overlay_e2e.py

Panel note: coverage starts 2004 — the 2000 dotcom top is out of sample and the
per-window decomposition says so honestly (n/a).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd

from quant.backtest.regime import DEFAULT_REGIMES, regime_breakdown
from quant.config import PROJECT_ROOT
from quant.data.artifacts import load_artifact
from quant.experiment.harness import ExperimentResult, run_experiment
from quant.experiment.ledger import LedgerRoot
from quant.portfolio.construction import vol_target
from quant.strategy.top_overlay import TopOverlay

LEDGER = LedgerRoot.canonical()
#: Look-ahead rows must never sit in the canonical ledger. The rig-proof ORACLE state is
#: look-ahead **by construction** (qs-hbo7): its 2026-07 run nonetheless booked
#: ``top_overlay_rig_derisk_0.5`` / ``_derisk_1`` as canonical PASS at Sharpe 0.886 / 1.010,
#: i.e. the two best "wins" of the whole 逃顶 family were the upper bound the docstring
#: already called "never a result". Quarantined here, matching the precedent
#: ``top_search_saturation_e2e`` set for its own contaminated diagnostic.
LOOKAHEAD_LEDGER = PROJECT_ROOT / "data" / "scratch_lookahead_ledger"
ARTIFACT_ROOT = PROJECT_ROOT / "data" / "artifacts"
SP500_PIT_ADJUSTED_VERSION = "9bea68f524e0ce91"  # robust_v2, adjusted, 2004->2026-05

#: Tag prefixes that mark a CONTROL arm (qs-armc/qs-hbo7). These constructs are the bar the
#: candidate must clear — the naive de-risk trio, the per-signal pre-declared guards, and the
#: naked leg itself. None of them is a candidate strategy, so none may be presented as a
#: family result. The cost of not saying so is on the record: the 2026-07 rows carry no ``arm``
#: column at all, and the only PASS rows ``top_funding_saturation`` ever produced were
#: ``base_ma200`` (0.102) and ``base_voltarget`` (0.189) — two naive baselines that cleared the
#: gate solely because the naked crypto book scored 0.087. The family's actual strategy arms
#: were REJECT. Same shape in ``top_cn_issuance``: PASS = ``base_voltarget`` + ``guard_nearhigh``.
CONTROL_PREFIXES: tuple[str, ...] = ("base_", "guard_", "naked")

ConstructFn = Callable[[pd.DataFrame, dict[str, pd.DataFrame] | None], pd.DataFrame]


def arm_for(tag: str) -> str:
    """``"control"`` for baselines/guards/the naked leg, ``"strategy"`` for candidates."""
    return "control" if tag.startswith(CONTROL_PREFIXES) else "strategy"


def load_close() -> pd.DataFrame:
    """PIT S&P 500 adjusted close panel, indexed at UTC midnight of the trading date."""
    close = load_artifact("sp500_pit_adjusted", SP500_PIT_ADJUSTED_VERSION, root=ARTIFACT_ROOT)
    close.index = pd.DatetimeIndex(pd.to_datetime(close.index.date), tz="UTC")
    return close


def momentum(bundle: dict[str, pd.DataFrame], *, frac: float = 0.25) -> pd.DataFrame:
    """The committed book: causal 12-1 momentum, long-only equal-weight top-quartile."""
    c = bundle["close"]
    score = c.shift(21) / c.shift(252) - 1.0
    k = max(2, int(score.notna().any().sum() * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    return (top / k).where(score.notna().any(axis=1), 0.0).fillna(0.0)


def _ew_index(close: pd.DataFrame) -> pd.Series:
    return (1 + close.pct_change(fill_method=None).mean(axis=1).fillna(0)).cumprod()


def ma200_state(close: pd.DataFrame) -> pd.Series:
    """Naive baseline: equal-weight index below its own MA200 -> stand down."""
    idx = _ew_index(close)
    return (idx < idx.rolling(200).mean()).astype(float).rename("ma200_state")


def drawdown_state(close: pd.DataFrame, *, threshold: float = 0.15) -> pd.Series:
    """Naive baseline: equal-weight index in a >threshold drawdown -> stand down."""
    idx = _ew_index(close)
    dd = idx / idx.cummax() - 1.0
    return (dd < -threshold).astype(float).rename("drawdown_state")


def oracle_state(index: pd.DatetimeIndex) -> pd.Series:
    """Look-ahead step state: 1 inside the known stress windows. Rig proof ONLY."""
    state = pd.Series(0.0, index=index, name="oracle_state")
    for start, end in DEFAULT_REGIMES.values():
        state[(index >= pd.Timestamp(start, tz="UTC")) & (index <= pd.Timestamp(end, tz="UTC"))] = (
            1.0
        )
    return state


def _vol_target_construct(target: float = 0.10) -> ConstructFn:
    def construct(
        weights: pd.DataFrame, bundle: dict[str, pd.DataFrame] | None = None
    ) -> pd.DataFrame:
        assert bundle is not None and "close" in bundle
        returns = bundle["close"].pct_change(fill_method=None)
        return vol_target(weights, returns, target_vol=target)

    return construct


def evaluate_top_state(
    state: pd.Series,
    *,
    family: str,
    close: pd.DataFrame,
    derisks: tuple[float, ...] = (0.5, 1.0),
    n_trials: int,
    extra_constructs: dict[str, ConstructFn] | None = None,
    ledger_root: Path = LEDGER,
    market: str | None = "us.stock",
    cost_scenario: str | None = "central",
    lookback: int = 252,
) -> dict[str, ExperimentResult]:
    """Grade a TopState (and optional extra construct hooks) through the overlay gate.

    ``ledger_root`` other than the default quarantines the rows (e.g. a
    look-ahead-contaminated diagnostic must never pollute ``research/ledger``).

    Every row declares ``arm=`` (qs-hbo7): ``derisk_*`` are the candidate (``strategy``),
    everything in :data:`CONTROL_PREFIXES` is the bar it must clear (``control``). The naked
    12-1 book is registered as its own ``naked_control`` row so the family's reference number
    is a ledger row anyone can re-derive, not only a ``benchmark_sharpe`` cell on the overlay
    rows. That control row takes the DSR-vs-zero path on purpose — "is the naked leg worth
    anything at all?" is the right question for a leg, and ``arm="control"`` is exactly the
    exemption the harness carves out for it.

    ``n_trials`` is the LOCAL charge; the harness adds this family's whole ledger history on
    top (``use_ledger_trials``), so a re-run is charged for every prior round of the same
    direction. The per-family numbers are deliberately left at their 2026-07 values — lowering
    a declared trial count is the one edit that would loosen a gate.
    """
    bundle = {"close": close}
    constructs: dict[str, ConstructFn] = {
        f"derisk_{d:g}": TopOverlay(state, max_derisk=d) for d in derisks
    }
    constructs.update(extra_constructs or {})
    results: dict[str, ExperimentResult] = {}
    # The naked leg first: it is the benchmark every row below is read against.
    results["naked_control"] = run_experiment(
        momentum,
        bundle,
        family=family,
        lookback=lookback,
        holding=21,
        n_trials=n_trials,
        ledger_root=ledger_root,
        exp_id=f"{family}_naked_control",
        stack="overlay",
        arm="control",
        construct=None,
        market=market,
        cost_scenario=cost_scenario,
    )
    for tag, construct in constructs.items():
        results[tag] = run_experiment(
            momentum,
            bundle,
            family=family,
            lookback=lookback,
            holding=21,
            n_trials=n_trials,
            ledger_root=ledger_root,
            exp_id=f"{family}_{tag}",
            stack="overlay",
            arm=arm_for(tag),
            benchmark=momentum,
            construct=construct,
            market=market,
            cost_scenario=cost_scenario,
        )
    return results


def report(results: dict[str, ExperimentResult]) -> None:
    """Verdict table + per-stress-window decomposition of the OOS returns.

    The ``arm`` column is not decoration: without it a table like this one is how a naive
    baseline gets read as a family win (qs-hbo7). The closing line states the only question
    the family is actually asking — does the best *candidate* beat the best *control*.
    """
    print(
        f"{'variant':22} {'arm':8} {'verdict':7} {'Sharpe':>7} {'ΔSharpe':>8} "
        f"{'ΔMaxDD':>8} {'MaxDD':>7}  gates"
    )
    for tag, res in results.items():
        row = next((g.detail for g in res.gates if g.name == "overlay_net_gain"), {})
        fails = ",".join(g.name for g in res.gates if g.severity.value == "fail") or "-"
        print(
            f"{tag:22} {arm_for(tag):8} {res.verdict:7} {res.sharpe:>+7.2f} "
            f"{row.get('delta_sharpe', float('nan')):>+8.2f} "
            f"{row.get('delta_max_dd', float('nan')):>+8.1%} "
            f"{res.detail['max_dd']:>+7.1%}  {fails}"
        )
    strat = {t: r for t, r in results.items() if arm_for(t) == "strategy"}
    ctrl = {t: r for t, r in results.items() if arm_for(t) == "control"}
    if strat and ctrl:
        bs = max(strat.items(), key=lambda kv: kv[1].sharpe)
        bc = max(ctrl.items(), key=lambda kv: kv[1].sharpe)
        beats = bs[1].sharpe > bc[1].sharpe
        print(
            f"\nbest strategy arm {bs[0]} {bs[1].sharpe:+.3f} vs best control {bc[0]} "
            f"{bc[1].sharpe:+.3f}  ->  beats_control={beats}"
            + ("" if beats else "  (the candidate loses to a control -> the idea failed)")
        )
    print("\n--- stress-window decomposition (OOS total return) ---")
    tags = list(results)
    print(f"{'window':12} " + "  ".join(f"{t:>16}" for t in tags))
    bds = {t: regime_breakdown(r.detail["oos_returns"]) for t, r in results.items()}
    for window in (*DEFAULT_REGIMES, "full"):
        cells = []
        for t in tags:
            bd = bds[t]
            val = bd.loc[window, "total_return"] if window in bd.index else np.nan
            cells.append(f"{val:>+15.1%}" if not np.isnan(val) else f"{'n/a':>16}")
        print(f"{window:12} " + "  ".join(cells))


def baseline_constructs(close: pd.DataFrame) -> dict[str, ConstructFn]:
    """The pre-declared naive de-risk baselines every candidate must beat."""
    return {
        "base_ma200": TopOverlay(ma200_state(close)),
        "base_ddguard": TopOverlay(drawdown_state(close)),
        "base_voltarget": _vol_target_construct(0.10),
    }


def main() -> None:
    close = load_close()
    print(f"panel {close.shape}  {close.index[0].date()} -> {close.index[-1].date()}\n")

    # 1. CANONICAL — the rig's honest rows only. ``top_overlay_rig`` has no candidate of its
    # own (its only "signal" is an oracle), so every canonical row it owns is a control: the
    # naked 12-1 book plus the three naive de-risk baselines every real state must beat.
    # Re-running the original exp_ids self-heals them with arm / market / span (qs-armc).
    print("=== CANONICAL: rig controls (naked leg + naive de-risk trio) ===")
    controls = evaluate_top_state(
        pd.Series(0.0, index=close.index, name="never_derisk"),
        family="top_overlay_rig",
        close=close,
        derisks=(),  # no candidate arm: the rig has none
        n_trials=5,
        extra_constructs=baseline_constructs(close),
    )
    report(controls)

    # 2. QUARANTINED — the look-ahead rig proof. Separate ledger AND a _LOOKAHEAD family so
    # neither the scoreboard nor family_history can ever read it as a result.
    print("\n=== QUARANTINED: look-ahead oracle (rig proof, never a result) ===")
    oracle = evaluate_top_state(
        oracle_state(close.index),
        family="top_overlay_rig_LOOKAHEAD",
        close=close,
        n_trials=5,
        extra_constructs=baseline_constructs(close),
        ledger_root=LOOKAHEAD_LEDGER,
    )
    report(oracle)
    print(
        "\n(The oracle rows are look-ahead by construction — an upper bound proving the "
        "rig, never a result. Before qs-hbo7 they were written to the CANONICAL ledger, "
        "where top_overlay_rig_derisk_0.5 (0.886) and _derisk_1 (1.010) stood as the two "
        "highest-Sharpe PASS rows of the whole 逃顶 family. Those two stale exp_ids cannot "
        "self-heal — nothing honest may carry those names — and need an explicit owner "
        "retirement. Real states must beat the base_* control rows through the same gate; "
        "2000 is outside panel coverage and is reported n/a.)"
    )


if __name__ == "__main__":
    main()
