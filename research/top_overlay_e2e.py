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
ARTIFACT_ROOT = PROJECT_ROOT / "data" / "artifacts"
SP500_PIT_ADJUSTED_VERSION = "9bea68f524e0ce91"  # robust_v2, adjusted, 2004->2026-05

ConstructFn = Callable[[pd.DataFrame, dict[str, pd.DataFrame] | None], pd.DataFrame]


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
    """
    bundle = {"close": close}
    constructs: dict[str, ConstructFn] = {
        f"derisk_{d:g}": TopOverlay(state, max_derisk=d) for d in derisks
    }
    constructs.update(extra_constructs or {})
    results: dict[str, ExperimentResult] = {}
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
            benchmark=momentum,
            construct=construct,
            market=market,
            cost_scenario=cost_scenario,
        )
    return results


def report(results: dict[str, ExperimentResult]) -> None:
    """Verdict table + per-stress-window decomposition of the OOS returns."""
    print(
        f"{'variant':22} {'verdict':7} {'Sharpe':>7} {'ΔSharpe':>8} "
        f"{'ΔMaxDD':>8} {'MaxDD':>7}  gates"
    )
    for tag, res in results.items():
        row = next((g.detail for g in res.gates if g.name == "overlay_net_gain"), {})
        fails = ",".join(g.name for g in res.gates if g.severity.value == "fail") or "-"
        print(
            f"{tag:22} {res.verdict:7} {res.sharpe:>+7.2f} "
            f"{row.get('delta_sharpe', float('nan')):>+8.2f} "
            f"{row.get('delta_max_dd', float('nan')):>+8.1%} "
            f"{res.detail['max_dd']:>+7.1%}  {fails}"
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
    results = evaluate_top_state(
        oracle_state(close.index),
        family="top_overlay_rig",
        close=close,
        n_trials=5,
        extra_constructs=baseline_constructs(close),
    )
    report(results)
    print(
        "\n(The oracle rows are look-ahead by construction — an upper bound proving "
        "the rig, never a result. Real states must beat the base_* rows through the "
        "same gate; 2000 is outside panel coverage and is reported n/a.)"
    )


if __name__ == "__main__":
    main()
