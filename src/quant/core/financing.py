"""Financing on net exposure — the cost a non-self-financing book actually pays (qs-be5w).

Why this is a cost and not a disclosure
---------------------------------------
``compute_metrics`` computes a Sharpe against a zero risk-free rate, which is only correct for a
book that finances itself — a dollar-neutral long/short. A book that runs net long has borrowed,
and the borrowing is a real cost that never entered its returns. ``financing_gate`` has said so in
words since qs-mrf2 ("Sharpe +0.61 is NOT an excess Sharpe") but only as a **WARN**, so it never
changed a verdict.

Measured cost of leaving it a WARN:

* ``risk_parity`` sits in the ledger as a PASS at Sharpe 0.944 while running **+1.00 net
  exposure** — a book that is 94% market beta (``ts_beta`` 0.939) with **negative** alpha.
  **Measured after the change: 0.944 -> 0.69**, charged at **2.35%/yr** — the realized average
  UST3M over its own 2016-2026 scoring window, most of which was ZIRP. It **still passes**, at
  ``dsr_prob`` exactly 0.95, and its information ratio deepens to **-1.43** (financing hits the
  book but not its benchmark). Worth recording as a correction: this module was first written
  asserting a flat 4% would make it **REJECT** — that prediction was wrong, and it is exactly why
  the rate is time-varying. **A flat 4% would have killed a book the real curve does not.**
* The tradable trend book measures 0.590 with **+0.40 net exposure**; charged, it is 0.39-0.46
  against a 0.660 bar — the difference between "short by 0.07" and "short by 0.20-0.27".

Why it defaults to correct instead of defaulting to zero
--------------------------------------------------------
The charge is **proportional to net exposure**, so a genuinely market-neutral book pays ~nothing
automatically and a levered long pays in proportion to what it borrowed — no flag to remember, no
exemption to argue about.

There *is* still an escape: ``run_experiment(..., financing_rate=0.0)``. The improvement is not
that zero became impossible, it is that **zero stopped being the default and became a typed,
recorded choice**: the ledger stores ``financing_rate`` and ``financing_source="explicit"``, so a
reader can see that a book declared itself free to borrow. The old zero was invisible — it was
what you got by not thinking about it. Legitimate uses of the escape: a controlled comparison that
must hold financing constant to isolate another axis (see
``tests/experiment/test_minute_cadence_gate_demo.py``), or a caller who knows the book's actual
broker rate and passes it.

Rate source lives in the data layer, not here
---------------------------------------------
This module is **pure arithmetic** — it takes a rate and applies it. Resolving *what* the rate is
(the USD short rate from ``market_data/macro/UST3M.csv``) is a data-layer job and lives in
:func:`quant.data.macro.rates.short_rate_series`; ``core`` importing ``data`` would make the
top-level packages cyclic, which ``lint-imports`` rejects — correctly, since a costing primitive
has no business knowing where prices come from. The harness wires the two together.

Whatever the caller passes, the one outcome this module must never produce is a **silent zero**:
with no rate supplied it charges :data:`DEFAULT_ANNUAL_RATE` and labels the source, so a run can
never quietly revert to the behaviour this exists to remove.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

#: Fallback annual financing rate when no rate series is available (off-host, or an index that
#: predates the macro series). Deliberately NOT zero: zero is the bug. 4% is the round-number
#: long-run USD short rate this repo's own WARN message has quoted since qs-mrf2.
DEFAULT_ANNUAL_RATE = 0.04

#: Below this |net exposure| a book is self-financing and the charge is skipped entirely
#: (mirrors ``quant.experiment.tearsheet.NET_EXPOSURE_TOL`` so the gate and the charge agree).
NET_EXPOSURE_TOL = 0.05


@dataclass(frozen=True)
class FinancingCharge:
    """What was charged, at what rate, from which source — all three, always."""

    cost: pd.Series  # per-bar financing cost, same index as the returns it is charged against
    mean_rate: float  # average annual rate applied
    mean_net_exposure: float  # average signed net exposure that was financed
    drag_ann: float  # annualized cost actually charged (mean_net_exposure * mean_rate)
    source: str  # "ust3m" | "default" | "explicit" | "self-financing"


def financing_charge(
    weights: pd.DataFrame,
    returns_index: pd.DatetimeIndex,
    *,
    periods_per_year: int,
    annual_rate: float | pd.Series | None = None,
) -> FinancingCharge:
    """The per-bar cost of financing this book's net exposure.

    ``weights`` is the realized (already lagged) book, so its row-sum at ``t`` is the exposure
    carried INTO ``t`` and the cost is charged on the previous bar's exposure — the same one-bar
    convention the engine uses for returns. A book whose mean |net exposure| is within
    :data:`NET_EXPOSURE_TOL` is treated as self-financing and charged nothing, so a dollar-neutral
    long/short is unaffected by construction rather than by exemption.
    """
    empty = pd.Series(0.0, index=returns_index, dtype=float)
    if weights.empty:
        return FinancingCharge(empty, 0.0, 0.0, 0.0, "self-financing")
    net = weights.sum(axis=1).reindex(returns_index).ffill().fillna(0.0)
    mean_net = float(net.mean())
    if abs(mean_net) <= NET_EXPOSURE_TOL:
        return FinancingCharge(empty, 0.0, mean_net, 0.0, "self-financing")

    if annual_rate is None:
        rate = pd.Series(DEFAULT_ANNUAL_RATE, index=returns_index, dtype=float)
        source = "default"
    elif isinstance(annual_rate, pd.Series):
        rate, source = annual_rate.reindex(returns_index).ffill().bfill(), "explicit"
    else:
        rate, source = pd.Series(float(annual_rate), index=returns_index), "explicit"

    cost = net.shift(1).fillna(0.0) * rate / float(periods_per_year)
    mean_rate = float(rate.mean())
    return FinancingCharge(
        cost=cost.astype(float),
        mean_rate=mean_rate,
        mean_net_exposure=mean_net,
        drag_ann=float(mean_net * mean_rate),
        source=source,
    )


def sharpe_cost_of(drag_ann: float, ann_vol: float) -> float:
    """How much Sharpe an annual drag costs a book of this volatility — the number that decides.

    A drag is easy to wave away as "a small percent per year" until it is expressed in the units
    the gate actually reads: 4%/yr on a 9.2%-vol book is **0.44 of Sharpe**.
    """
    if not np.isfinite(ann_vol) or ann_vol <= 0:
        return float("nan")
    return float(drag_ann / ann_vol)
