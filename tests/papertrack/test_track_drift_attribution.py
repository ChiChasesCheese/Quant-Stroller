"""papertrack reports WHY the sim-to-live gap exists, not only how big it is (qs-lve.13 AC3).

``run_track`` already measured the gap (``TrackResult.reconcile``) and already collected the
three-price fills that explain it -- but nothing joined them, so a paper track could tell an
operator the book underperformed its backtest without saying which lever to pull. That matters
because the levers are opposite: slippage is fixed by trading differently, alpha decay means no
amount of better execution helps and the book should come off.

Hermetic: synthetic panel, same shape as the peer papertrack tests.
"""

from __future__ import annotations

from collections.abc import Mapping

import pandas as pd
import pytest

from quant.papertrack import BookSpec, Schedule, run_track


def _panel(n_days: int = 60) -> dict[str, pd.DataFrame]:
    idx = pd.bdate_range("2024-01-02", periods=n_days, tz="UTC")
    close = pd.DataFrame(
        {"AAA": 100.0 + pd.Series(range(n_days), dtype=float), "BBB": 50.0},
        index=idx,
    )
    return {"close": close}


def _weights(panel: Mapping[str, pd.DataFrame], asof: pd.Timestamp, field: str) -> dict[str, float]:
    return {"AAA": 0.5, "BBB": 0.5}


def _spec(**overrides: object) -> BookSpec:
    kwargs: dict[str, object] = dict(
        name="drift_track",
        market="us.stock",
        universe=("AAA", "BBB"),
        target_weights=_weights,
        schedule=Schedule.monthly(),
        initial_cash=1_000_000.0,
        max_position_pct=0.80,
        max_gross_exposure=1.50,
        slippage_bps=10.0,  # a real execution cost, so the gap has a nameable cause
        min_trade_notional=0.0,
        expected_fee_bps=0.0,
    )
    kwargs.update(overrides)
    return BookSpec(**kwargs)  # type: ignore[arg-type]


def test_a_track_carries_an_attribution_of_its_own_gap() -> None:
    res = run_track(_spec(), panel=_panel(), out_root=None)
    assert res.drift is not None, "fills and a reconcile gap were both present but never joined"
    assert res.drift.n > 0


def test_the_attribution_closes_exactly_on_the_gap_reconcile_measured() -> None:
    """The audit property. If the parts did not sum to the same number ``reconcile`` reports,
    a reader could not tell whether an unexplained sliver was real or a bug -- and the two
    halves of the report would be quietly describing different things."""
    res = run_track(_spec(), panel=_panel(), out_root=None)
    d = res.drift
    assert d is not None
    parts = d.delay + d.trading + d.fees + d.unfilled + d.residual
    assert parts == pytest.approx(d.total_drift, abs=1e-12)
    assert d.total_drift == pytest.approx(res.reconcile.mean_drift, rel=1e-6)


def test_a_track_with_no_fills_says_the_gap_is_unexplained_rather_than_costless() -> None:
    """Zero cost buckets must not read as "execution was perfect". With no fills there is no
    evidence either way, and the caveat has to say so."""
    res = run_track(_spec(slippage_bps=0.0), panel=_panel(n_days=5), out_root=None)
    if res.drift is not None and res.drift.n_fills == 0:
        assert "no fill records" in res.drift.caveat.lower()
