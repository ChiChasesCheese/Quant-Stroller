"""BookSpec + Schedule — the declarative half of the paper-track framework.

A *book* on the paper track is fully described by data: its universe, a causal
``target_weights`` callback, WHEN that callback is re-evaluated (``Schedule``),
at which **mark points** of each bar the execution loop ticks (``mark_fields``
— the key that makes a close→open overnight holding a first-class citizen), and
the execution/risk/cost knobs. ``run_track`` (track.py) is the imperative half
that replays any spec through the full ``LiveEngine`` path.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import pandas as pd

from quant.core.cadence import Cadence, CadencePlan
from quant.execution.wallets import Wallets
from quant.strategy.contract import PeriodicMoment, SessionMoment, bar_fields_for

# Causal weight callback: (field-panels, asof, mark field) -> new target weights.
# Return a dict to rebalance ({} = flatten to cash), or None to keep the current
# targets (e.g. during signal warm-up). Only data at index <= asof may be read.
WeightFn = Callable[[Mapping[str, pd.DataFrame], pd.Timestamp, str], dict[str, float] | None]


@dataclass(frozen=True)
class WalletsConfig:
    """Declarative capital policy for a book — yaml / BookSpec seam for ``Wallets``.

    ``None`` on :class:`BookSpec` keeps the legacy path (raw targets → tick).
    When set, ``run_track`` builds a :class:`~quant.execution.wallets.Wallets` and
    composes ``size_targets`` before every ``LiveEngine.tick`` — shrink-only.
    """

    tradable_balance_ratio: float = 1.0
    max_open_trades: int | None = None
    max_stake_ratio: float | None = None
    min_stake_ratio: float = 0.0

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> WalletsConfig:
        """Load from a yaml-shaped mapping (``config/books/*.yaml`` ``wallets:`` block)."""
        return cls(
            tradable_balance_ratio=float(data.get("tradable_balance_ratio", 1.0)),
            max_open_trades=(
                int(data["max_open_trades"]) if data.get("max_open_trades") is not None else None
            ),
            max_stake_ratio=(
                float(data["max_stake_ratio"]) if data.get("max_stake_ratio") is not None else None
            ),
            min_stake_ratio=float(data.get("min_stake_ratio", 0.0)),
        )

    def build(self) -> Wallets:
        return Wallets(
            tradable_balance_ratio=self.tradable_balance_ratio,
            max_open_trades=self.max_open_trades,
            max_stake_ratio=self.max_stake_ratio,
            min_stake_ratio=self.min_stake_ratio,
        )


@dataclass(frozen=True)
class Schedule:
    """When ``target_weights`` is re-evaluated, as a pure function of the clock.

    ``fires(prev_bar, bar, field)`` is stateless and deterministic: ``freq``
    picks the calendar boundary ("D" every bar, "W" ISO-week change, "M" month
    change) and ``fields`` names the mark points of the bar at which the
    re-evaluation happens (an overnight book fires at BOTH "open" and "close").
    """

    freq: str = "M"
    fields: tuple[str, ...] = ("close",)

    @classmethod
    def monthly(cls, fields: tuple[str, ...] = ("close",)) -> Schedule:
        return cls(freq="M", fields=fields)

    @classmethod
    def weekly(cls, fields: tuple[str, ...] = ("close",)) -> Schedule:
        return cls(freq="W", fields=fields)

    @classmethod
    def daily(cls, fields: tuple[str, ...] = ("close",)) -> Schedule:
        return cls(freq="D", fields=fields)

    def fires(self, prev_bar: pd.Timestamp | None, bar: pd.Timestamp, field: str) -> bool:
        if field not in self.fields:
            return False
        if prev_bar is None:
            return True  # first bar of the track
        if self.freq == "D":
            return True
        if self.freq == "W":
            return bool(bar.isocalendar()[:2] != prev_bar.isocalendar()[:2])
        if self.freq == "M":
            return (bar.year, bar.month) != (prev_bar.year, prev_bar.month)
        raise ValueError(f"unknown schedule freq {self.freq!r}")


@dataclass(frozen=True)
class BookSpec:
    """Everything that defines one book on the paper track — as data.

    ``moments`` (ADR-0011 decision 3, qs-ohjv) is the first-class declaration of WHEN this book
    decides — a tuple of :class:`~quant.strategy.contract.SessionMoment`/
    :class:`~quant.strategy.contract.PeriodicMoment`, usually built with
    :func:`~quant.strategy.contract.session_moment`. ``mark_fields`` — the ordered price fields
    the execution loop ticks at within each bar (session order) — is now DERIVED from it
    (:attr:`mark_fields`, never hand-set): ``moments=None`` (the default) gets the pre-ADR-0011
    default ``("close",)``, the classic one-mark-a-day book; a book that declares two
    ``SessionMoment``s (open + close) gets ``("open", "close")``, so "buy at close, sell at next
    open" is a schedule + weight callback + two moments, not a hack. A book built from
    ``PeriodicMoment``s has no ``mark_fields`` at all (:func:`~quant.strategy.contract.bar_fields_for`
    raises) — an honest capability boundary: a "every 15 minutes" moment is not "the close" or
    "the open" of any single OHLC bar.

    ``target_weights`` is re-evaluated whenever ``schedule.fires``; it must be
    causal (only panel data at index <= asof). Returning ``None`` keeps the
    current targets (signal warm-up); ``{}`` flattens the book to cash.

    ``expected_fee_bps`` is the one-way cost charged to BOTH the live replay
    (``LiveEngine.tick(..., fee_bps=)``, qs-6b3) and the *vectorized expected
    stream* it is reconciled against; ``None`` (default) resolves each from the
    market's measured :func:`~quant.core.cost_model.cost_bps` at
    ``cost_scenario`` — never a hard-coded number. Set it explicitly (e.g. ``0.0``)
    to pin both streams to the same fixed rate for a frictionless-mechanics test —
    not a way to silently under-cost a promoted book.

    ``wallets`` is the optional capital-policy block (freqtrade ``wallets.py``
    analogue). When set, ``run_track`` sizes raw signal weights through
    :meth:`~quant.execution.wallets.Wallets.size_targets` before each tick;
    recorded / expected-stream weights are the *sized* book so reconcile stays
    an execution-mechanics gap, not a silent leverage amp.

    ``cadence`` (qs-lve.12) is the book's rung on the frequency ladder
    (``daily``/``minute``/``second``/``tick``). ``None`` (default) inherits the
    market yaml's declared cadence — **precedence: book > market yaml > daily** —
    so every pre-cadence book keeps its exact shape. It is one knob driving three
    things at once (:class:`~quant.core.cadence.CadencePlan`): which live engine
    runs the book (daily = the cron reconcile-tick ``run_track`` replays; finer =
    the event-driven ``Strategy.on_bar`` path), the annualization factor, and the
    session edges. Declaring it wrong is a hard error, not a silent mis-annualization.
    """

    name: str
    market: str  # config/markets key, e.g. "us.stock" / "cn.stock"
    universe: tuple[str, ...]
    target_weights: WeightFn
    schedule: Schedule
    moments: tuple[SessionMoment | PeriodicMoment, ...] | None = None  # None = ("close",)-shaped
    initial_cash: float = 1_000_000.0
    max_position_pct: float = 0.25  # RiskManager: single-trade notional cap
    max_gross_exposure: float = 0.95  # RiskManager: gross ceiling on BUYs
    slippage_bps: float = 2.0  # PaperBroker fill slippage
    min_trade_notional: float = 500.0  # LiveEngine rebalance band
    cost_scenario: str = "central"  # cost_model scenario for the expected stream
    expected_fee_bps: float | None = None  # explicit override (tests / promoted configs)
    wallets: WalletsConfig | None = None  # None = pass raw targets (legacy)
    cadence: str | Cadence | None = None  # None = inherit the market yaml (daily today)

    def __post_init__(self) -> None:
        # Fail at construction, not at annualization time — a bad cadence must never
        # reach a metric.
        if self.cadence is not None:
            Cadence.parse(self.cadence)

    @property
    def mark_fields(self) -> tuple[str, ...]:
        """Ordered bar fields the execution loop ticks at — DERIVED from ``moments``, never
        hand-set (ADR-0011 decision 3, qs-ohjv: keeping this settable independently of
        ``moments`` was the second source of truth that let a migrated book's live schedule
        silently drift from its declared moments — see ``bar_fields_for``'s docstring).

        ``moments=None`` (a book that declares neither) keeps the pre-ADR-0011 default:
        ``("close",)``, the classic one-mark-a-day book. A declared ``moments`` tuple made
        entirely of :class:`~quant.strategy.contract.SessionMoment` renders as the ordered
        tuple of their ``.field``s; one containing a
        :class:`~quant.strategy.contract.PeriodicMoment` has no single bar field to render as
        and :func:`~quant.strategy.contract.bar_fields_for` raises — a periodic/event book has
        moved past ``mark_fields`` and any caller still reading it needs to say so instead of
        being handed a guess.
        """
        if self.moments is None:
            return ("close",)
        return bar_fields_for(list(self.moments))

    @property
    def resolved_cadence(self) -> Cadence:
        """This book's cadence: its own declaration, else the market yaml's, else daily."""
        return self.cadence_plan.cadence

    @property
    def cadence_plan(self) -> CadencePlan:
        """Engine path + annualization + session edges implied by this book's cadence."""
        return CadencePlan.resolve(self.market, cadence=self.cadence)
