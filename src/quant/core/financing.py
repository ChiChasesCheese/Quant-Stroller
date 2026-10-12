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

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

#: Fallback annual financing rate when no rate series is available (off-host, or an index that
#: predates the macro series). Deliberately NOT zero: zero is the bug. 4% is the round-number
#: long-run USD short rate this repo's own WARN message has quoted since qs-mrf2.
DEFAULT_ANNUAL_RATE = 0.04

#: Below this |net exposure| a book is self-financing and the charge is skipped entirely
#: (mirrors ``quant.experiment.tearsheet.NET_EXPOSURE_TOL`` so the gate and the charge agree).
NET_EXPOSURE_TOL = 0.05


#: Per-leg carry classes (qs-kuuy.9): how a leg's PRICE series relates to the excess return of
#: the instrument a book would actually hold (a fully-collateralised future / swap on it).
#: ``(financed, credit)`` — whether a long unit pays the short rate, and what income the series
#: omits that a holder would earn. Excess return of a long unit = price return + credit - financed
#: x rate. The legacy net-exposure charge is exactly every leg in class ``"price"``.
CARRY_CLASSES: dict[str, tuple[bool, str]] = {
    # a price series with no income, financed: the legacy convention (and the default for an
    # undeclared leg)
    "price": (True, "none"),
    # income already compounded into the series (DAX is a performance index; adjusted ETF closes)
    "total_return": (True, "none"),
    # a price index whose dividends a holder (or a future's fair value) would collect
    "equity_price": (True, "dividend yield"),
    # a commodity SPOT index: the future earns spot + roll; TR - spot = collateral + roll
    "commodity_spot": (True, "TR - spot (collateral + roll yield)"),
    # already an excess return (a futures series, an ER index): no financing, no credit
    "excess_return": (False, "none"),
    # an FX spot index held through forwards: earns the base-minus-quote rate differential
    "fx_spot": (False, "rate differential (base - quote)"),
}

#: Legacy label for the single-rate-on-net-exposure charge (every leg treated as ``"price"``).
NET_EXPOSURE_CONVENTION = "net_exposure"
#: Label for an explicit :class:`CarryConvention`.
PER_LEG_CONVENTION = "per_leg"

_SECONDS_PER_YEAR = 365.25 * 86400.0


@dataclass(frozen=True)
class CarryConvention:
    """Per-leg carry for a net-exposure book: each column is charged by its OWN asset class.

    Why one rate on net exposure is wrong for a mixed book: it treats every leg as a price series
    financed at the short rate. An equity *price* index omits the dividend a future's holder earns;
    a commodity *spot* index omits the roll; an FX index held through forwards pays no financing
    at all, it earns the rate differential; a futures / excess-return series is already net of the
    collateral yield. On ``deep_macro_trend_mop2012`` the choice of a constant convention moved the
    net Sharpe by 0.186 — more than its whole margin over the deployment bar.

    * ``legs`` — column → a key of :data:`CARRY_CLASSES`. Columns not named are ``"price"`` (the
      legacy convention), and the ledger record says so per leg.
    * ``credit`` — ANNUAL credit per leg, decimal (0.03 = 3%/yr), earned by a LONG unit. Only
      legs whose class carries a credit may appear. ``NaN`` means *not measured*: charged as zero
      and reported as missing coverage, never silently imputed.
    * ``sources`` — free-form provenance per leg (and ``"rate"`` for the financing rate), copied
      into the ledger so a reader can re-derive the net number.

    Rates (financing and credits) accrue on elapsed calendar time (ACT/365.25), not per bar: a
    union-calendar panel has ~280 bars/yr, so a per-bar ``rate / 252`` overcharges it by ~11%.
    """

    legs: Mapping[str, str]
    credit: pd.DataFrame | None = None
    sources: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        bad = {k: v for k, v in self.legs.items() if v not in CARRY_CLASSES}
        if bad:
            raise ValueError(f"unknown carry class(es) {bad}; valid: {sorted(CARRY_CLASSES)}")
        if self.credit is not None:
            uncredited = [
                c
                for c in self.credit.columns
                if CARRY_CLASSES[self.legs.get(str(c), "price")][1] == "none"
            ]
            if uncredited:
                raise ValueError(
                    f"credit given for leg(s) {uncredited} whose class earns no credit — declare "
                    "the class (equity_price / commodity_spot / fx_spot) or drop the column"
                )

    def class_of(self, leg: str) -> str:
        return self.legs.get(leg, "price")


@dataclass(frozen=True)
class FinancingCharge:
    """What was charged, at what rate, from which source — all three, always."""

    cost: pd.Series  # per-bar financing cost, same index as the returns it is charged against
    mean_rate: float  # average annual rate applied
    mean_net_exposure: float  # average signed net exposure that was financed
    drag_ann: float  # annualized cost actually charged, NET of any carry credit
    source: str  # "ust3m" | "default" | "explicit" | "self-financing"
    convention: str = NET_EXPOSURE_CONVENTION  # or PER_LEG_CONVENTION
    credit_ann: float = 0.0  # annualized carry credit earned (per-leg only); drag_ann is net of it
    legs: dict[str, dict[str, Any]] | None = None  # per-leg record (per-leg only)

    def legs_json(self) -> str | None:
        """The per-leg record as a stable JSON string (ledger cell), or ``None``."""
        if self.legs is None:
            return None
        return json.dumps(self.legs, sort_keys=True, default=str)


def financing_charge(
    weights: pd.DataFrame,
    returns_index: pd.DatetimeIndex,
    *,
    periods_per_year: int,
    annual_rate: float | pd.Series | None = None,
    carry: CarryConvention | None = None,
) -> FinancingCharge:
    """The per-bar cost of financing this book's net exposure.

    ``weights`` is the realized (already lagged) book, so its row-sum at ``t`` is the exposure
    carried INTO ``t`` and the cost is charged on the previous bar's exposure — the same one-bar
    convention the engine uses for returns. A book whose mean |net exposure| is within
    :data:`NET_EXPOSURE_TOL` is treated as self-financing and charged nothing, so a dollar-neutral
    long/short is unaffected by construction rather than by exemption.

    With ``carry`` (qs-kuuy.9) each leg is charged by its own class instead — see
    :class:`CarryConvention` and :func:`_per_leg_charge`. ``carry=None`` is byte-for-byte the
    legacy net-exposure charge.
    """
    empty = pd.Series(0.0, index=returns_index, dtype=float)
    if weights.empty:
        return FinancingCharge(empty, 0.0, 0.0, 0.0, "self-financing")
    if carry is not None:
        return _per_leg_charge(weights, returns_index, annual_rate=annual_rate, carry=carry)
    net = weights.sum(axis=1).reindex(returns_index).ffill().fillna(0.0)
    mean_net = float(net.mean())
    if abs(mean_net) <= NET_EXPOSURE_TOL:
        return FinancingCharge(empty, 0.0, mean_net, 0.0, "self-financing")

    rate, source = _resolve_rate(annual_rate, returns_index)
    cost = net.shift(1).fillna(0.0) * rate / float(periods_per_year)
    mean_rate = float(rate.mean())
    return FinancingCharge(
        cost=cost.astype(float),
        mean_rate=mean_rate,
        mean_net_exposure=mean_net,
        drag_ann=float(mean_net * mean_rate),
        source=source,
    )


def _resolve_rate(
    annual_rate: float | pd.Series | None, index: pd.DatetimeIndex
) -> tuple[pd.Series, str]:
    if annual_rate is None:
        return pd.Series(DEFAULT_ANNUAL_RATE, index=index, dtype=float), "default"
    if isinstance(annual_rate, pd.Series):
        return annual_rate.reindex(index).ffill().bfill().astype(float), "explicit"
    return pd.Series(float(annual_rate), index=index, dtype=float), "explicit"


def year_fractions(index: pd.DatetimeIndex) -> pd.Series:
    """ACT/365.25 elapsed time from the previous bar, in years (first bar: 0)."""
    secs = index.to_series().diff().dt.total_seconds().fillna(0.0)
    return (secs / _SECONDS_PER_YEAR).astype(float)


def _per_leg_charge(
    weights: pd.DataFrame,
    returns_index: pd.DatetimeIndex,
    *,
    annual_rate: float | pd.Series | None,
    carry: CarryConvention,
) -> FinancingCharge:
    """Charge each leg ``w(t)·(financed·rate(t) - credit(t))·Δt(t)`` — the exact per-class carry.

    ``weights`` are the HELD book, the engine's convention (``VectorEngine.oos_returns`` returns
    each fold's ``w_test``, already the signal shifted one bar, and books ``w_test(t)·r(t)``), so
    the weight earning bar ``t``'s return also carries bar ``t``'s financing and credit — no
    further lag. That alignment is what makes a total-return-sibling credit
    (:func:`quant.data.index_carry.tr_pair_credit`) reproduce the TR series bar for bar. (The
    legacy net-exposure branch shifts once more; it is kept byte-for-byte, and for a constant
    rate the extra bar is immaterial.)

    No self-financing shortcut: the arithmetic is exact, so a dollar-neutral book's financing
    nets to ~0 by itself, while a long-high-yield/short-low-yield book still earns the credit
    spread it would really earn (the shortcut would have hidden it).
    """
    held = weights.reindex(returns_index).ffill().fillna(0.0).astype(float)
    w = held
    dt = year_fractions(returns_index)
    rate, source = _resolve_rate(annual_rate, returns_index)
    cols = [str(c) for c in w.columns]
    held.columns = cols
    financed = pd.Series([CARRY_CLASSES[carry.class_of(c)][0] for c in cols], index=cols)
    credit = (
        carry.credit.rename(columns=str).reindex(index=returns_index, columns=cols)
        if carry.credit is not None
        else pd.DataFrame(np.nan, index=returns_index, columns=cols)
    ).astype(float)

    fin_leg = held.mul(financed.astype(float), axis=1).mul(rate * dt, axis=0)
    credit_leg = held * credit.fillna(0.0).mul(dt, axis=0)
    cost = (fin_leg - credit_leg).sum(axis=1)
    years = float(dt.sum())
    per_year = 1.0 / years if years > 0 else float("nan")

    legs: dict[str, dict[str, Any]] = {}
    for c in cols:
        cls = carry.class_of(c)
        credited = CARRY_CLASSES[cls][1] != "none"
        on = held[c] != 0.0
        legs[c] = {
            "class": cls,
            "financed": bool(financed[c]),
            "mean_weight": round(float(held[c].mean()), 6),
            "mean_abs_weight": round(float(held[c].abs().mean()), 6),
            # coverage over the bars this leg was actually held: an unmeasured credit there is
            # a charged zero, and the record must say how much of the book it touched
            # None (not NaN) when nothing was measured, so the ledger cell stays strict JSON
            "credit_mean_ann": (
                round(float(credit[c].mean()), 6) if bool(credit[c].notna().any()) else None
            )
            if credited
            else 0.0,
            "credit_coverage": round(float(credit.loc[on, c].notna().mean()), 4)
            if credited and bool(on.any())
            else (1.0 if not credited else 0.0),
            "financing_ann": round(float(fin_leg[c].sum() * per_year), 6),
            "credit_ann": round(float(credit_leg[c].sum() * per_year), 6),
            "source": str(carry.sources.get(c, "none" if not credited else "unmeasured")),
        }
    if "rate" in carry.sources:
        legs["_rate"] = {"source": str(carry.sources["rate"]), "mean": round(float(rate.mean()), 6)}
    credit_ann = float(credit_leg.to_numpy().sum() * per_year)
    return FinancingCharge(
        cost=cost.astype(float),
        mean_rate=float(rate.mean()),
        mean_net_exposure=float(w.sum(axis=1).mean()),
        drag_ann=float(cost.sum() * per_year),
        source=source,
        convention=PER_LEG_CONVENTION,
        credit_ann=credit_ann,
        legs=legs,
    )


def sharpe_cost_of(drag_ann: float, ann_vol: float) -> float:
    """How much Sharpe an annual drag costs a book of this volatility — the number that decides.

    A drag is easy to wave away as "a small percent per year" until it is expressed in the units
    the gate actually reads: 4%/yr on a 9.2%-vol book is **0.44 of Sharpe**.
    """
    if not np.isfinite(ann_vol) or ann_vol <= 0:
        return float("nan")
    return float(drag_ann / ann_vol)
