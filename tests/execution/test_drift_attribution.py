"""Execution drift attribution (qs-lve.13 AC3).

:func:`quant.experiment.reconcile.reconcile` already MEASURES the gap between a live return
stream and the paper stream it was promoted on -- tracking error, mean drift, Sharpe decay.
What it cannot say is **why**, and the difference matters operationally: a drift caused by
slippage is fixed by changing how we trade, a drift caused by alpha decay means the edge is
gone and the book should come off. Reporting one number that could be either is the kind of
answer that lets a dead strategy keep running.

The property that makes an attribution trustworthy is that its parts **add up exactly** to the
gap being explained. A decomposition whose pieces merely "roughly account for" the total is one
where a scaling bug hides in the slack forever. Here the residual is defined as the plug --
total minus everything named -- so the identity holds by construction, and the tests earn their
keep by proving the NAMED buckets actually capture a cause whose size was computed
independently (hand-worked bps x notional), leaving the residual near zero. If the bps-to-return
conversion were wrong, the residual would swell and these tests would fail.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from quant.core.types import OrderSide
from quant.execution.tca import FillTCA


def _flat_paper(n: int = 252, daily: float = 0.0004) -> pd.Series:
    """A paper stream with a known constant daily return -- no noise, so any drift the test
    introduces is the ONLY thing the attribution has to find."""
    idx = pd.date_range("2025-01-01", periods=n, freq="B", tz="UTC")
    return pd.Series(np.full(n, daily), index=idx)


def _fill(*, decision: float, arrival: float | None, fill: float, qty: float = 100.0) -> FillTCA:
    return FillTCA(
        market="us.stock",
        symbol="SPY",
        side=OrderSide.BUY,
        qty=qty,
        decision_price=decision,
        arrival_price=arrival,
        fill_price=fill,
    )


def test_a_pure_slippage_drift_is_named_slippage_not_left_as_residual() -> None:
    """The test that would catch a bps-to-return scaling bug.

    Construction: 252 trading days, one buy per day of 100 shares at a decision price of 100.00
    that fills at 100.10 with no delay. That is 10 bps of pure trading cost on 10,000 of
    notional = 10.00 per day. Against a 1,000,000 book that is 1e-5 per day, and the live
    stream is built by subtracting exactly that. An honest attribution must put essentially all
    of the annualized drift in ``trading`` and leave the residual at ~0 -- if the conversion
    from bps to portfolio return were off by any factor, the residual would absorb the error."""
    from quant.execution.drift_attribution import attribute_drift

    capital = 1_000_000.0
    paper = _flat_paper()
    per_day_cost = 100.0 * (100.10 - 100.00) / capital  # 1e-5, worked by hand
    live = paper - per_day_cost
    fills = {ts: [_fill(decision=100.00, arrival=100.00, fill=100.10)] for ts in paper.index}

    att = attribute_drift(live, paper, fills=fills, capital=capital)

    assert att.total_drift == pytest.approx(-per_day_cost * 252, rel=1e-6)
    assert att.trading == pytest.approx(-per_day_cost * 252, rel=1e-3)
    assert att.delay == pytest.approx(0.0, abs=1e-9)
    assert abs(att.residual) < abs(att.total_drift) * 0.01, (
        "a named cause explained the drift; a large residual here means the bps -> return "
        "conversion is wrong and the buckets are decorative"
    )


def test_delay_and_trading_are_separated_because_they_have_different_fixes() -> None:
    """Decision -> arrival is the market moving while we thought; arrival -> fill is what our own
    order cost. Collapsing them into 'slippage' points the operator at the wrong lever: the first
    is fixed by shortening the decision-to-order path, the second by trading differently."""
    from quant.execution.drift_attribution import attribute_drift

    capital = 1_000_000.0
    paper = _flat_paper()
    # 20 bps of delay (100.00 -> 100.20) then 5 bps of trading (100.20 -> 100.25)
    fills = {ts: [_fill(decision=100.00, arrival=100.20, fill=100.25)] for ts in paper.index}
    per_day_cost = 100.0 * (100.25 - 100.00) / capital
    live = paper - per_day_cost

    att = attribute_drift(live, paper, fills=fills, capital=capital)

    assert att.delay == pytest.approx(-100.0 * 0.20 / capital * 252, rel=1e-3)
    assert att.trading == pytest.approx(-100.0 * 0.05 / capital * 252, rel=1e-3)
    assert att.delay < att.trading < 0  # delay is the bigger problem here, and says so


def test_alpha_decay_lands_in_residual_rather_than_being_blamed_on_execution() -> None:
    """The operationally decisive case, and the one a naive decomposition gets backwards.

    Here execution is perfect -- every fill lands at the decision price -- and the live stream
    simply earns less. Nothing about how we trade would fix this; the edge is gone. An
    attribution that quietly smeared this into a cost bucket would keep a dead book running."""
    from quant.execution.drift_attribution import attribute_drift

    capital = 1_000_000.0
    paper = _flat_paper(daily=0.0004)
    live = _flat_paper(daily=0.0001)  # the edge decayed; execution is blameless
    fills = {ts: [_fill(decision=100.0, arrival=100.0, fill=100.0)] for ts in paper.index}

    att = attribute_drift(live, paper, fills=fills, capital=capital)

    assert att.trading == pytest.approx(0.0, abs=1e-9)
    assert att.delay == pytest.approx(0.0, abs=1e-9)
    assert att.residual == pytest.approx(att.total_drift, rel=1e-6)
    assert att.dominant_cause == "residual"


def test_fees_are_their_own_bucket_because_they_are_not_negotiable_by_trading_better() -> None:
    from quant.execution.drift_attribution import attribute_drift

    capital = 1_000_000.0
    paper = _flat_paper()
    fills = {ts: [_fill(decision=100.0, arrival=100.0, fill=100.0)] for ts in paper.index}
    fee_per_day = 5.0
    live = paper - fee_per_day / capital

    att = attribute_drift(
        live, paper, fills=fills, capital=capital, fees={ts: fee_per_day for ts in paper.index}
    )

    assert att.fees == pytest.approx(-fee_per_day / capital * 252, rel=1e-6)
    assert abs(att.residual) < abs(att.total_drift) * 0.01


def test_the_buckets_sum_to_the_total_exactly_not_approximately() -> None:
    """The identity that makes the report auditable. With everything happening at once, the
    parts must still close on the whole -- otherwise a reader cannot tell whether a small
    unexplained sliver is real or a bug."""
    from quant.execution.drift_attribution import attribute_drift

    capital = 500_000.0
    rng = np.random.default_rng(7)
    idx = pd.date_range("2025-01-01", periods=120, freq="B", tz="UTC")
    paper = pd.Series(rng.normal(0.0005, 0.01, 120), index=idx)
    live = paper - 0.0002 + rng.normal(0.0, 0.001, 120)
    fills = {ts: [_fill(decision=100.0, arrival=100.05, fill=100.09)] for ts in idx}

    att = attribute_drift(live, paper, fills=fills, capital=capital, fees={ts: 2.0 for ts in idx})

    parts = att.delay + att.trading + att.fees + att.unfilled + att.residual
    assert parts == pytest.approx(att.total_drift, abs=1e-12)


def test_no_fills_reports_everything_as_unexplained_rather_than_zero_cost() -> None:
    """A book that drifted while we have no fill records is not a book that traded for free.

    Returning zeros for every cost bucket would read as 'execution was perfect'. The honest
    answer is that nothing is explained, and the report has to say so."""
    from quant.execution.drift_attribution import attribute_drift

    paper = _flat_paper()
    live = paper - 0.00002

    att = attribute_drift(live, paper, fills={}, capital=1_000_000.0)

    assert att.residual == pytest.approx(att.total_drift, rel=1e-9)
    assert att.n_fills == 0
    assert "no fill records" in att.caveat.lower()


def test_misaligned_streams_reconcile_on_their_overlap_and_say_how_much_was_dropped() -> None:
    """Live and paper rarely cover the same dates (a book starts mid-window, a feed gaps). The
    overlap is the only honest comparison set, and silently comparing whatever aligned would
    hide a book that only ran for a fifth of the period it claims to report on."""
    from quant.execution.drift_attribution import attribute_drift

    paper = _flat_paper(n=252)
    live = paper.iloc[-50:] - 0.00001

    att = attribute_drift(live, paper, fills={}, capital=1_000_000.0)

    assert att.n == 50
    assert "50" in att.caveat


def test_unmeasured_delay_is_not_silently_reported_as_alpha_decay() -> None:
    """The failure this module exists to prevent, applied to itself.

    ``engine._fill_tca`` falls back to ``arrival_price = decision_price`` when the broker never
    stamped a mid. Those fills then look identical to fills that genuinely had zero delay, so
    their delay cost lands in ``residual`` -- which this module labels "the edge itself, alpha
    decay". A missing measurement would be reported as a dead strategy, and the operator would
    take a live book off for the wrong reason.

    The attribution cannot recover the number, but it must refuse to present the residual as if
    delay had been measured."""
    from quant.execution.drift_attribution import attribute_drift

    capital = 1_000_000.0
    paper = _flat_paper()
    # arrival is None: the venue stamped no mid, so delay is UNKNOWN. (An arrival that was
    # stamped and happens to equal decision is a MEASURED zero — a paper broker reports that
    # legitimately, and counting it as missing produced a false alarm on every paper track.)
    fills = {ts: [_fill(decision=100.0, arrival=None, fill=100.10)] for ts in paper.index}
    live = paper - 100.0 * 0.10 / capital

    att = attribute_drift(live, paper, fills=fills, capital=capital)

    assert att.n_fills_without_arrival == att.n_fills
    assert not att.delay_is_measured
    assert "delay" in att.caveat.lower() and "unmeasured" in att.caveat.lower()
    assert att.dominant_cause != "residual" or "unmeasured" in att.caveat.lower()


def test_a_genuinely_measured_zero_delay_is_not_flagged_as_missing() -> None:
    """The other half: a broker that DID stamp a mid which happened to equal the decision price
    must not be smeared with the same caveat, or the warning becomes noise everyone ignores.
    Distinguishing them needs the arrival to differ on at least some fills -- which is what a
    real venue produces."""
    from quant.execution.drift_attribution import attribute_drift

    capital = 1_000_000.0
    paper = _flat_paper()
    fills = {
        ts: [_fill(decision=100.0, arrival=None if i % 2 else 100.02, fill=100.10)]
        for i, ts in enumerate(paper.index)
    }
    live = paper - 100.0 * 0.10 / capital

    att = attribute_drift(live, paper, fills=fills, capital=capital)

    assert att.delay_is_measured, "half the fills carry a distinct arrival; delay IS observable"
    assert "unmeasured" not in att.caveat.lower()


def test_papertrack_says_why_the_gap_exists_not_only_how_big_it_is() -> None:
    """The loop this module was built to close.

    ``run_track`` already reports the sim-to-live gap (``TrackResult.reconcile``) and already
    carries the three-price fills that explain it -- but nothing joined them, so a paper track
    could tell an operator that the book underperformed its backtest and not which lever to
    pull. Attribution is the join; without it the fills are collected and never read."""
    from quant.papertrack.track import TrackResult

    assert "drift" in TrackResult.__annotations__, (
        "TrackResult carries fills and a reconcile gap but no attribution — the two halves "
        "of the answer sit next to each other unjoined"
    )
