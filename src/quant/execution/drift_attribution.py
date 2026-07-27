"""drift_attribution -- why did the live book earn less than the paper it was promoted on
(qs-lve.13 AC3).

:func:`quant.experiment.reconcile.reconcile` MEASURES the sim-to-live gap: tracking error, mean
drift, Sharpe decay. It cannot say **why**, and operationally that is the whole question. A
drift caused by slippage is fixed by changing how we trade. A drift caused by the edge decaying
means no amount of better execution helps and the book should come off. One number that could
be either is how a dead strategy keeps running.

This module splits the gap into causes an operator can act on:

============  =========================================  ==================================
bucket        what it is                                 the lever it points at
============  =========================================  ==================================
``delay``     decision price -> arrival price            shorten decide-to-order latency
``trading``   arrival price -> fill price                trade differently (size, urgency)
``fees``      explicit commissions / taxes               venue choice; not negotiable by skill
``unfilled``  exposure paper had and live did not        order sizing, lot rounding, rejects
``residual``  everything left over                       **the edge itself** -- alpha decay
============  =========================================  ==================================

**The parts add up exactly.** ``residual`` is defined as total minus everything named, so the
identity holds by construction and the report is auditable. That is deliberately the weak claim;
the strong one is that the NAMED buckets are computed from measured prices and quantities, so a
scaling mistake would swell the residual rather than hide in slack. The tests pin exactly that:
a drift built from a hand-worked slippage must land in ``trading`` with a residual near zero.

**The residual is an upper bound, not a measurement.** ``engine._fill_tca`` falls back to
``arrival_price = decision_price`` when the broker never stamped a mid, so a fill with no delay
and a fill whose delay was never observed look identical. The unobserved delay cost then lands
in ``residual`` -- the bucket labelled *alpha decay*. Reporting that silently would blame a data
gap on a dead edge and take a live book off for the wrong reason, which is the precise
mis-attribution this module exists to prevent. :attr:`DriftAttribution.delay_is_measured` and
the caveat say so out loud whenever arrival prices are absent.

**Sign convention:** every bucket is a contribution to ``live - paper`` in annualized return
units. Costs are therefore negative. ``residual`` may be either sign -- a live book that
outperformed its paper (better fills than modeled, or luck) shows a positive residual, which is
just as much a reconciliation finding as a negative one.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import pandas as pd

from quant.execution.tca import FillTCA

#: Buckets whose cause is measured rather than inferred. ``residual`` is excluded on purpose:
#: it is the plug, and naming it alongside the measured ones would suggest it was derived the
#: same way.
NAMED_BUCKETS = ("delay", "trading", "fees", "unfilled")

#: Which price each TCA bps figure is quoted against. ``FillTCA.delay_bps`` divides by the
#: decision price, ``trading_bps`` by the arrival price -- so converting either to a portfolio
#: return must weight by that same base, not by a single convenient one.
_BPS_BASE = {"delay_bps": "decision_price", "trading_bps": "arrival_price"}


@dataclass(frozen=True, slots=True)
class DriftAttribution:
    """A sim-to-live gap split into causes, in annualized return units.

    ``delay + trading + fees + unfilled + residual == total_drift`` exactly."""

    n: int
    n_fills: int
    #: Fills the venue never stamped an arrival price for. Their delay cost is real but
    #: unobservable, so it lands in ``residual`` -- the bucket labelled alpha decay. A paper
    #: broker that stamps ``arrival == decision`` is NOT counted here: that is a measured zero,
    #: and treating it as missing produced a false alarm on every paper track.
    n_fills_without_arrival: int
    total_drift: float
    delay: float
    trading: float
    fees: float
    unfilled: float
    residual: float
    caveat: str

    @property
    def delay_is_measured(self) -> bool:
        """Whether ANY fill carries an arrival price distinct from its decision price.

        If none does, the venue never told us when the order arrived, and ``delay`` is zero by
        absence of evidence. Since ``residual`` is the plug, that unmeasured delay is sitting in
        the bucket this module labels alpha decay -- so a data gap would read as a dead edge and
        an operator would pull a live book for the wrong reason. This is the exact
        mis-attribution the module exists to prevent, turned on itself."""
        return self.n_fills > 0 and self.n_fills_without_arrival < self.n_fills

    @property
    def dominant_cause(self) -> str:
        """The bucket carrying the most of the gap.

        Reported by magnitude, including ``residual`` -- because "we cannot explain most of
        this" is the single most important thing a reconciliation can tell an operator, and
        ranking only the measured buckets would bury it."""
        candidates = {
            "delay": self.delay,
            "trading": self.trading,
            "fees": self.fees,
            "unfilled": self.unfilled,
            "residual": self.residual,
        }
        return max(candidates, key=lambda k: abs(candidates[k]))

    def summary(self) -> dict[str, Any]:
        return {
            "n": self.n,
            "n_fills": self.n_fills,
            "n_fills_without_arrival": self.n_fills_without_arrival,
            "delay_is_measured": self.delay_is_measured,
            "total_drift": self.total_drift,
            "delay": self.delay,
            "trading": self.trading,
            "fees": self.fees,
            "unfilled": self.unfilled,
            "residual": self.residual,
            "dominant_cause": self.dominant_cause,
            "caveat": self.caveat,
        }


def _cost_series(
    index: pd.Index,
    fills: Mapping[Any, Sequence[FillTCA]],
    capital: float,
    component: str,
) -> pd.Series:
    """Per-period portfolio-return cost from one TCA component.

    ``FillTCA`` reports cost in bps **of that fill's own price**, which is not a portfolio
    return until it is weighted by what the fill was worth. Multiplying by notional and dividing
    by capital is the conversion; getting it wrong is precisely the error the residual is built
    to expose rather than absorb.

    Each component is weighted by the price its OWN bps is quoted against -- ``delay_bps``
    divides by the decision price, ``trading_bps`` by the arrival price. Weighting both by the
    decision price is off by the delay itself (0.2% on a 20 bps move), small enough to look like
    rounding and wrong for exactly the reason this module exists."""
    base_attr = _BPS_BASE[component]
    out = pd.Series(0.0, index=index)
    for ts, day_fills in fills.items():
        if ts not in out.index:
            continue
        total = 0.0
        for f in day_fills:
            bps = float(getattr(f, component))
            base = getattr(f, base_attr)
            if base is None:  # unstamped arrival: weight by the price we do have
                base = f.decision_price
            notional = f.qty * float(base)
            total += bps / 1e4 * notional
        out.loc[ts] = -total / capital  # a cost reduces the live stream
    return out


def attribute_drift(
    live_returns: pd.Series,
    paper_returns: pd.Series,
    *,
    fills: Mapping[Any, Sequence[FillTCA]],
    capital: float,
    fees: Mapping[Any, float] | None = None,
    unfilled: Mapping[Any, float] | None = None,
    periods_per_year: int = 252,
) -> DriftAttribution:
    """Split the live-minus-paper gap into causes.

    ``fills`` maps a timestamp to the fills executed at it; ``fees`` and ``unfilled`` map a
    timestamp to that period's commission (in currency) and to the return the exposure we
    failed to put on would have earned. ``capital`` converts per-fill currency amounts into
    portfolio returns and must be the book's capital base -- passing a wrong one rescales every
    measured bucket and shows up immediately as an inflated residual.

    The two streams are compared on their **overlap only**; anything else would silently mix a
    book that ran for fifty days into a report covering a year, and the caveat says how many
    periods survived."""
    if capital <= 0:
        raise ValueError(f"capital must be positive to convert fills to returns; got {capital}")

    aligned = pd.concat([live_returns, paper_returns], axis=1, join="inner").dropna()
    n = len(aligned)
    if n == 0:
        raise ValueError(
            "live and paper streams do not overlap; there is no period on which the gap is "
            "even defined"
        )
    live = aligned.iloc[:, 0]
    paper = aligned.iloc[:, 1]
    idx = aligned.index

    total_drift = float((live - paper).mean()) * periods_per_year

    n_fills = sum(len(v) for k, v in fills.items() if k in idx)
    n_no_arrival = sum(1 for k, v in fills.items() if k in idx for f in v if not f.arrival_known)
    delay = float(_cost_series(idx, fills, capital, "delay_bps").mean()) * periods_per_year
    trading = float(_cost_series(idx, fills, capital, "trading_bps").mean()) * periods_per_year

    fee_series = pd.Series(0.0, index=idx)
    if fees:
        for ts, amount in fees.items():
            if ts in fee_series.index:
                fee_series.loc[ts] = -float(amount) / capital
    fee_total = float(fee_series.mean()) * periods_per_year

    unfilled_series = pd.Series(0.0, index=idx)
    if unfilled:
        for ts, ret in unfilled.items():
            if ts in unfilled_series.index:
                unfilled_series.loc[ts] = float(ret)
    unfilled_total = float(unfilled_series.mean()) * periods_per_year

    residual = total_drift - (delay + trading + fee_total + unfilled_total)

    caveats: list[str] = []
    if n_fills == 0:
        caveats.append(
            "no fill records for the overlap, so every execution bucket is zero by absence of "
            "evidence, not by evidence of absence -- read the whole gap as unexplained"
        )
    if n_fills > 0 and n_no_arrival == n_fills:
        caveats.append(
            f"delay is UNMEASURED: all {n_fills} fills carry arrival == decision, which is what "
            f"engine._fill_tca writes when the broker stamped no mid. Their delay cost is "
            f"therefore sitting in residual, so residual is an UPPER BOUND on alpha decay, not "
            f"a measurement of it -- do not retire a book on this number alone"
        )
    elif n_no_arrival:
        caveats.append(
            f"{n_no_arrival} of {n_fills} fills carry arrival == decision (no mid stamped); "
            f"their delay cost is folded into residual"
        )

    dropped = max(len(live_returns), len(paper_returns)) - n
    if dropped > 0:
        caveats.append(
            f"compared on {n} overlapping periods; {dropped} period(s) present in only one "
            f"stream were dropped"
        )

    return DriftAttribution(
        n=n,
        n_fills=n_fills,
        n_fills_without_arrival=n_no_arrival,
        total_drift=total_drift,
        delay=delay,
        trading=trading,
        fees=fee_total,
        unfilled=unfilled_total,
        residual=residual,
        caveat="; ".join(caveats) if caveats else "full overlap, fills present",
    )
