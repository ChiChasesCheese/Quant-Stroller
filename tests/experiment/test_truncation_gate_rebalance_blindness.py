"""qs-owbg: pins the fix for ``truncation_invariance_gate``'s blindness to lookaheads in
month-start-rebalanced, ffilled books.

Audit repro: a fixed 20-bar truncation boundary is only visible to a period-rebalanced book
between two of its rebalance dates via ffill — the book only carries new information on
~1/holding of its rows, and the comparison only detects a lookahead when the nearest
rebalance date *before* the truncation boundary happens to sit within the leak's own horizon
of that boundary. A single fixed boundary hits that condition by luck, not by design: the
audit's synthetic repro (30-name synthetic panel, month-start dollar-neutral book, deliberate
``shift(-k)`` lookahead) caught a 5-bar lookahead only 5 times out of 21 panel end-dates
scanned (~76% blind); the daily-rebalanced control caught a 1-bar lookahead correctly every
time (the existing gate already works fine there — the bug is specific to period rebalance).

Bumping the truncation depth by a constant (``max(20, holding+1)``) does NOT fix this — it
was empirically verified (see the PR) to catch the EXACT SAME subset of offsets as the
original fixed depth, because shifting the boundary by a constant doesn't change its
calendar-phase alignment to the rebalance grid. The sound fix (below) sweeps the truncation
boundary across a full ``holding``-bar cycle and FAILs if ANY tested boundary shows a
mismatch, which is phase-invariant by construction.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd
import pytest

from quant.data.quality import Severity
from quant.experiment.gates import truncation_invariance_gate
from quant.experiment.harness import run_experiment


def _bundle(n: int, n_assets: int = 30, seed: int = 1) -> dict[str, pd.DataFrame]:
    idx = pd.date_range("2018-01-01", periods=n, freq="B")
    rng = np.random.default_rng(seed)
    close = pd.DataFrame(
        100 * np.cumprod(1 + rng.normal(0.0002, 0.01, (n, n_assets)), axis=0),
        index=idx,
        columns=[f"A{i}" for i in range(n_assets)],
    )
    return {"close": close}


def _monthly_dollar_neutral(peek: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """Month-start rebalanced, ffilled, dollar-neutral cross-sectional rank book. ``peek>0``
    injects a deliberate ``shift(-peek)`` lookahead into the ranking feature — the audit's
    exact repro shape ("month-start dollar-neutral book, deliberate shift(-k) look-ahead")."""

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close = bundle["close"]
        month = pd.Series(close.index.to_period("M"), index=close.index)
        is_rebalance = month != month.shift(1)
        is_rebalance.iloc[0] = True
        leaky_feature = close.shift(-peek) if peek > 0 else close
        rank = leaky_feature.rank(axis=1, pct=True) - 0.5
        w = rank.where(is_rebalance)
        return w.ffill().fillna(0.0)

    return signal


def _daily_dollar_neutral(peek: int) -> Callable[[dict[str, pd.DataFrame]], pd.DataFrame]:
    """Daily-rebalanced control (no ffill sparsity) — the pre-qs-owbg gate already works
    here; this pins that it keeps working."""

    def signal(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
        close = bundle["close"]
        leaky_feature = close.shift(-peek) if peek > 0 else close
        return leaky_feature.rank(axis=1, pct=True) - 0.5

    return signal


# ---------------------------------------------------------------------------
# Control: daily rebalance already worked before qs-owbg — must keep working.
# ---------------------------------------------------------------------------


def test_daily_rebalanced_1bar_lookahead_is_caught_by_default() -> None:
    bundle = _bundle(n=600)
    gate = truncation_invariance_gate(_daily_dollar_neutral(peek=1), bundle)
    assert gate.severity is Severity.FAIL


def test_daily_rebalanced_clean_signal_passes_by_default() -> None:
    bundle = _bundle(n=600)
    gate = truncation_invariance_gate(_daily_dollar_neutral(peek=0), bundle)
    assert gate.severity is Severity.OK


# ---------------------------------------------------------------------------
# Red-team: the audit's exact month-start-leak repro.
# ---------------------------------------------------------------------------


def test_monthly_rebalance_5bar_leak_slips_past_the_unscaled_default() -> None:
    """Documents the (still-present-by-default) blind spot: holding=1 (no cadence declared)
    sweeps a single boundary — same as the pre-qs-owbg gate — and this specific panel length
    is one the audit found it misses. This is NOT a regression: callers that don't declare
    a holding cadence get exactly the old behavior, byte-for-byte."""
    bundle = _bundle(n=600)
    gate = truncation_invariance_gate(_monthly_dollar_neutral(peek=5), bundle, holding=1)
    assert gate.severity is Severity.OK  # the audit's documented blind spot, unchanged

    # The leak IS real (not an artifact of a clean signal): the very next test shows the
    # SAME bundle/signal caught the instant a cadence is declared, and the parametrized
    # full-cycle sweep below shows it is caught at every one of the 21 possible panel phases.


def test_monthly_rebalance_5bar_leak_is_caught_when_holding_is_declared() -> None:
    """The fix: declaring the true rebalance cadence (holding=21, ~1 month of trading days)
    sweeps a full cycle of truncation boundaries and catches the SAME leak on the SAME panel
    the previous test showed slips past holding=1."""
    bundle = _bundle(n=600)
    gate = truncation_invariance_gate(_monthly_dollar_neutral(peek=5), bundle, holding=21)
    assert gate.severity is Severity.FAIL, gate.detail
    assert gate.detail["holding"] == 21


def test_monthly_rebalance_clean_signal_still_passes_when_holding_is_declared() -> None:
    """The fix must not cry wolf: a genuinely causal monthly-rebalanced signal still passes
    across the full swept cycle, not just at one lucky boundary."""
    bundle = _bundle(n=600)
    gate = truncation_invariance_gate(_monthly_dollar_neutral(peek=0), bundle, holding=21)
    assert gate.severity is Severity.OK


@pytest.mark.parametrize("peek", [1, 3, 5, 10])
def test_holding_scaled_sweep_catches_every_panel_phase(peek: int) -> None:
    """The audit's own methodology: scan all 21 possible panel end-dates (one full monthly
    cycle of calendar phase) and confirm the swept gate catches the leak at EVERY phase —
    not just the lucky ~5/21 (peek=5) or ~10/21 (peek=10) the unscaled default caught."""
    caught_unscaled = 0
    caught_scaled = 0
    for end_offset in range(21):
        bundle = _bundle(n=600 - end_offset)
        signal = _monthly_dollar_neutral(peek=peek)
        if truncation_invariance_gate(signal, bundle, holding=1).severity is Severity.FAIL:
            caught_unscaled += 1
        if truncation_invariance_gate(signal, bundle, holding=21).severity is Severity.FAIL:
            caught_scaled += 1
    assert caught_scaled == 21, (
        f"holding-scaled sweep should catch every phase, got {caught_scaled}/21"
    )
    assert caught_unscaled < 21  # documents the pre-existing (still-default) blind spot


# ---------------------------------------------------------------------------
# Integration: the fix reaches run_experiment via its own `holding=` kwarg.
# ---------------------------------------------------------------------------


def test_run_experiment_rejects_monthly_leak_when_holding_declares_cadence(
    tmp_path: object,
) -> None:
    """End-to-end through the real chokepoint: run_experiment already requires callers to
    declare `holding` (used for embargo sizing); qs-owbg reuses that same declared cadence to
    scale the truncation-invariance sweep, so a monthly book with a real lookahead REJECTs
    via gate_truncation_invariance instead of silently passing the harness's leak gate."""
    bundle = _bundle(n=600)
    leaky = _monthly_dollar_neutral(peek=5)
    res = run_experiment(
        leaky,
        bundle,
        family="monthly_leak_probe",
        lookback=20,
        holding=21,
        n_trials=1,
        ledger_root=tmp_path,
        use_ledger_trials=False,
    )
    assert res.verdict == "REJECT"
    trunc_gate = next(g for g in res.gates if g.name == "truncation_invariance")
    assert trunc_gate.severity is Severity.FAIL
