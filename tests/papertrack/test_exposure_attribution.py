"""Cost-induced exposure differences belong in `unfilled`, not in `residual`.

The dry-run suite (research/dryrun_book_suite.py) found the attribution's core premise failing
on high-turnover strategies: the residual moved with slippage, which it must not, because
slippage is pure cost and belongs in `trading`. Measured drift was 0.0041 for reversal and
0.0030 for a 4-sleeve book, both around half the residual's own magnitude.

The mechanism is not a bookkeeping error. Cost changes the execution PATH: a slipped fill
shifts the achieved quantity, which shifts the next period's delta, which flips trade/skip
decisions near the ``min_trade_notional`` band. So the live book genuinely holds something
different from the vectorised twin -- and that difference is an EXPOSURE difference, which
``unfilled`` already names ("exposure paper had and live did not"). It was simply never
computed, so the difference had nowhere to go and fell into the residual, the bucket labelled
alpha decay.

Attributing it turns residual back into what it claims to be.
"""

from __future__ import annotations

from collections.abc import Mapping

import numpy as np
import pandas as pd

from quant.papertrack import BookSpec, Schedule, run_track


def _panel(n: int = 120) -> dict[str, pd.DataFrame]:
    idx = pd.bdate_range("2024-01-02", periods=n, tz="UTC")
    return {
        "close": pd.DataFrame({"AAA": np.arange(n, dtype=float) + 100.0, "BBB": 50.0}, index=idx)
    }


def _w(_p: Mapping[str, pd.DataFrame], _a: pd.Timestamp, _f: str) -> dict[str, float]:
    return {"AAA": 0.7, "BBB": 0.3}


def _spec(**kw: object) -> BookSpec:
    base: dict[str, object] = dict(
        name="exposure_track",
        market="us.stock",
        universe=("AAA", "BBB"),
        target_weights=_w,
        schedule=Schedule.monthly(),
        initial_cash=1_000_000.0,
        max_position_pct=0.80,
        max_gross_exposure=1.50,
        slippage_bps=0.0,
        min_trade_notional=0.0,
        expected_fee_bps=0.0,
    )
    base.update(kw)
    return BookSpec(**base)  # type: ignore[arg-type]


def test_a_track_records_what_it_actually_held_not_only_what_it_targeted() -> None:
    """Realized weights are the missing input. Without them the exposure difference between
    the live book and its vectorised twin cannot be measured at all, which is why it ended up
    in the residual by default."""
    res = run_track(_spec(), panel=_panel(), out_root=None)
    assert res.realized_weights is not None
    assert not res.realized_weights.empty
    assert set(res.realized_weights.columns) == {"AAA", "BBB"}


def test_the_exposure_gap_is_named_unfilled_rather_than_left_in_residual() -> None:
    """Whole-lot rounding alone leaves the live book slightly off its target every period.
    That is an exposure difference, not alpha decay, and must be reported as one."""
    res = run_track(_spec(), panel=_panel(), out_root=None)
    d = res.drift
    assert d is not None
    assert d.unfilled != 0.0, "rounding alone guarantees a nonzero exposure gap"
    parts = d.delay + d.trading + d.fees + d.unfilled + d.residual
    assert parts == __import__("pytest").approx(d.total_drift, abs=1e-12)
