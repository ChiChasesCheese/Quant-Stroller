"""qs-uci7 demo: the ticket's reason for existing, pinned as a test.

"没有分钟档的成本模型,任何分钟策略的闸门判决都是假的" — without a minute-cadence cost tier,
a researcher who backtests a full-turnover-every-bar (minute-like) signal and (mistakenly, or
by not knowing better) charges it the DAILY ``cost_profile`` gets a result that can clear the
gate. The same signal, same data, same DSR threshold, charged the honest MINUTE tier, does not.

The synthetic signal here is deliberately NOT a real alpha claim — it is a fixed-seed AR(1)-
autocorrelated panel with a small serial-correlation edge, calibrated (see
``research/probes/adhoc_calibrate_minute_demo_harness.py``) so a top-1-by-yesterday's-return,
full-turnover, hold-1-bar signal produces exactly this contrast through the REAL
``run_experiment`` harness (purged-CV DSR gate, ``min_prob=0.95``, unchanged) — not a toy Sharpe
calculation outside the gate. This is plumbing verification, not a research result: n_trials=1
because exactly one signal was frozen into this test (the calibration search that picked the
rho/seed does not count against a real alpha submission's honest n_trials — this is a fixture,
not a claim)."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.backtest.costs import ProfileCost
from quant.experiment.harness import run_experiment

_N_BARS = 5000
_N_ASSETS = 6
_RHO = 0.08  # small AR(1) serial-correlation edge, per-asset independent
_SEED = 6


def _ar1_panel(n: int, cols: int, rho: float, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    r = np.zeros((n, cols))
    prev = rng.normal(0.0, 0.01, cols)
    for t in range(n):
        eps = rng.normal(0.0, 0.01, cols)
        r[t] = rho * prev + eps
        prev = r[t]
    idx = pd.date_range("2018-01-01", periods=n, freq="B", tz="UTC")
    close = 100.0 * np.cumprod(1.0 + r, axis=0)
    return pd.DataFrame(close, index=idx, columns=[f"S{i}" for i in range(cols)])


def _full_turnover_top1(bundle: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Every bar: hold whichever single name had the best return last bar. Turnover ~1.6-1.8 per
    bar (near-total flip on most bars) — the minute-frequency shape this ticket is about."""
    close = bundle["close"]
    r = close.pct_change(1, fill_method=None)
    top = r.rank(axis=1, ascending=False) <= 1
    w = top.astype(float)
    return w.div(w.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)


@pytest.fixture(scope="module")
def _bundle() -> dict[str, pd.DataFrame]:
    return {"close": _ar1_panel(_N_BARS, _N_ASSETS, _RHO, _SEED)}


def test_daily_cost_profile_lets_the_minute_signal_look_like_it_passes(tmp_path, _bundle) -> None:  # type: ignore[no-untyped-def]
    res = run_experiment(
        _full_turnover_top1,
        _bundle,
        family="minute_demo_qs_uci7",
        lookback=1,
        holding=1,
        n_trials=1,
        ledger_root=tmp_path,
        market="us.stock",
        # qs-be5w: this demo isolates the COST-PROFILE axis, and the signal is a long-only
        # single-name churn (net exposure +1.0), so the financing charge would confound
        # exactly the comparison being made. Held at zero explicitly — now a typed,
        # ledger-recorded choice rather than the old invisible default.
        financing_rate=0.0,
        cost_model=ProfileCost(market="us.stock", scenario="central"),  # daily (default cadence)
    )
    dsr = next(g for g in res.gates if g.name == "deflated_sharpe")
    assert res.verdict == "PASS"
    assert dsr.detail["prob"] >= 0.95


def test_minute_cost_profile_kills_the_same_signal(tmp_path, _bundle) -> None:  # type: ignore[no-untyped-def]
    res = run_experiment(
        _full_turnover_top1,
        _bundle,
        family="minute_demo_qs_uci7",
        lookback=1,
        holding=1,
        n_trials=1,
        ledger_root=tmp_path,
        market="us.stock",
        # qs-be5w: this demo isolates the COST-PROFILE axis, and the signal is a long-only
        # single-name churn (net exposure +1.0), so the financing charge would confound
        # exactly the comparison being made. Held at zero explicitly — now a typed,
        # ledger-recorded choice rather than the old invisible default.
        financing_rate=0.0,
        cost_model=ProfileCost(market="us.stock", scenario="central", cadence="minute"),
    )
    dsr = next(g for g in res.gates if g.name == "deflated_sharpe")
    assert res.verdict == "REJECT"
    assert dsr.detail["prob"] < 0.95


def test_gate_verdict_flips_between_daily_and_minute_cost_on_the_identical_signal(
    tmp_path, _bundle
) -> None:  # type: ignore[no-untyped-def]
    # The actual demonstration the ticket asks for, side by side: SAME bundle, SAME frozen
    # signal, SAME DSR threshold — only the cost_model differs. This is exactly the honest-gate
    # failure mode qs-uci7 exists to close: without a minute cost tier, a researcher reusing the
    # daily profile would have shipped this "PASS" and only found out it was fake in execution.
    kwargs = dict(
        signal_fn=_full_turnover_top1,
        bundle=_bundle,
        family="minute_demo_qs_uci7",
        lookback=1,
        holding=1,
        n_trials=1,
        market="us.stock",
        # qs-be5w: financing held constant so ONLY the cost_model differs — see the note on the
        # single-arm demos above. A typed, ledger-recorded zero, not the old invisible default.
        financing_rate=0.0,
    )
    daily = run_experiment(
        ledger_root=tmp_path / "daily",
        cost_model=ProfileCost(market="us.stock", scenario="central"),
        **kwargs,
    )
    minute = run_experiment(
        ledger_root=tmp_path / "minute",
        cost_model=ProfileCost(market="us.stock", scenario="central", cadence="minute"),
        **kwargs,
    )
    assert daily.verdict == "PASS"
    assert minute.verdict == "REJECT"
    assert daily.sharpe > minute.sharpe
    daily_dsr = next(g for g in daily.gates if g.name == "deflated_sharpe")
    minute_dsr = next(g for g in minute.gates if g.name == "deflated_sharpe")
    # not a razor's-edge flip: the minute tier's honest cost decisively kills it, it isn't
    # hovering just under the threshold the way the daily leg hovers just above it.
    assert daily_dsr.detail["prob"] - minute_dsr.detail["prob"] > 0.3
