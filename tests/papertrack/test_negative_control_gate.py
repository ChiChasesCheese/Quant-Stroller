"""A signal with known-zero tradable edge must come out of the pipeline as ~zero.

This is the check the forex model earns its keep as (research/fx_negative_control.py): its
G10-major direction hit rate is exactly 0.5000, so its tradable expected value is known to be
zero. Running a known-dead signal through the whole chain is the only test that can catch the
pipeline *manufacturing* return -- look-ahead, uncharged costs, over-generous matching. A live
strategy cannot serve: when it earns something you cannot tell edge from artefact.

The assertion direction is the point. A positive result here is a FAILURE, not a discovery.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd

from quant.papertrack import BookSpec, Schedule, run_track

#: A coin-flip signal cannot earn more than sampling noise. 1.0 annualised Sharpe over a
#: 4-year window is far outside that, and a pipeline reporting it is inventing return.
MAX_TRUSTED_SHARPE = 1.0


def _panel(n: int = 500, seed: int = 3) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2022-01-03", periods=n, tz="UTC")
    return {
        "close": pd.DataFrame(
            {c: 100 * np.cumprod(1 + rng.normal(0.0, 0.01, n)) for c in ("AAA", "BBB", "CCC")},
            index=idx,
        )
    }


def _coin_flip_weights(seed: int = 11):
    """Deterministic per-date pseudo-random longs -- the shape of a signal with no edge, with
    the same turnover profile a real sleeve would have."""

    def _w(panel: Mapping[str, pd.DataFrame], asof: pd.Timestamp, field: str) -> dict[str, float]:
        cols = list(panel[field].columns)
        rng = np.random.default_rng(seed + int(asof.value % 100_000))
        pick = cols[int(rng.integers(len(cols)))]
        return {c: (1.0 if c == pick else 0.0) for c in cols}

    return _w


def _spec(slip: float) -> BookSpec:
    return BookSpec(
        name=f"negative_control_{int(slip)}bps",
        market="us.stock",
        universe=("AAA", "BBB", "CCC"),
        target_weights=_coin_flip_weights(),
        schedule=Schedule.monthly(),
        initial_cash=500_000.0,
        max_position_pct=1.0,
        max_gross_exposure=1.0,
        slippage_bps=slip,
        min_trade_notional=100.0,
        expected_fee_bps=0.0,
    )


def test_a_zero_edge_signal_does_not_come_out_profitable() -> None:
    """The direction of this assertion is the whole test: a big positive Sharpe here would be
    the pipeline manufacturing return, not the signal finding any."""
    res = run_track(_spec(10.0), panel=_panel(), out_root=None)
    assert abs(res.metrics.sharpe) < MAX_TRUSTED_SHARPE, (
        f"a coin-flip signal produced Sharpe {res.metrics.sharpe:+.3f} after 10bps costs — "
        f"suspect the pipeline (look-ahead / uncharged cost / over-generous fills) before "
        f"suspecting the signal"
    )


def test_adding_cost_never_improves_a_zero_edge_book() -> None:
    """The cheapest lie detector there is. Cost cannot earn money; if it appears to, the cost
    is changing something other than the return level."""
    sharpes = [
        run_track(_spec(s), panel=_panel(), out_root=None).metrics.sharpe for s in (0.0, 10.0, 30.0)
    ]
    assert sharpes[0] >= sharpes[1] >= sharpes[2], (
        f"Sharpe must not rise with cost: {[round(s, 4) for s in sharpes]}"
    )


def test_the_attribution_blames_cost_for_the_cost() -> None:
    """With no edge to decay, the gap between live and paper should be execution, and the
    residual -- the bucket labelled alpha decay -- should stay small next to it."""
    res = run_track(_spec(30.0), panel=_panel(), out_root=None)
    d = res.drift
    assert d is not None
    assert d.trading < 0.0, "30bps of slippage must show up as a negative trading bucket"
    assert abs(d.residual) < abs(d.trading), (
        f"residual {d.residual:+.5f} exceeds the measured cost {d.trading:+.5f} on a signal "
        f"with no edge — the decomposition is attributing to alpha decay what it cannot explain"
    )
