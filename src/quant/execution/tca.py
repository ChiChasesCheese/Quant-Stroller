"""Realized TCA — decision / arrival / fill three prices -> cost_profiles backfill.

PaperTrack / LiveEngine record every fill with the three classical TCA prices
(decision at sizing, arrival mid when the order hits the broker, fill VWAP).
Aggregating by ``market x scenario`` yields the next measurement of
``market_data/reference/cost_profiles.csv`` — the free propshop calibration loop
the cost_model docstring already promised ("realized live cost can be diffed
against the assumed band").

Decomposition (one-way, side-signed so a buy that pays up and a sell that sells
down are both positive costs):

    delay_bps   = side * (arrival - decision) / decision * 1e4   # timing
    trading_bps = side * (fill - arrival) / arrival * 1e4        # half-spread + clip impact
    is_bps      = side * (fill - decision) / decision * 1e4      # implementation shortfall

Aggregation maps ``median(trading)`` -> ``spread_bps`` and ``median(max(0, delay))``
-> ``impact_bps`` (timing/impact residual); ``fee_bps`` stays on the yaml / prior
artifact schedule (deterministic, not measurable from three prices alone).
"""

from __future__ import annotations

import csv
import statistics
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from quant.core.cost_model import CostScenario
from quant.core.types import OrderSide

_SCENARIOS = ("aggressive", "central", "conservative")
_CSV_FIELDS = (
    "market",
    "scenario",
    "cadence",
    "fee_bps",
    "spread_bps",
    "impact_bps",
    "measured_on",
    "source",
)


@dataclass(frozen=True)
class FillTCA:
    """One filled order with the three TCA prices."""

    market: str
    symbol: str
    side: OrderSide
    qty: float
    decision_price: float
    # None = the venue never told us when the order arrived. Distinct from "arrival equalled
    # decision", which a paper broker legitimately reports (paper fills are instantaneous).
    # Collapsing the two makes an unmeasured delay indistinguishable from a genuine zero.
    arrival_price: float | None
    fill_price: float
    scenario: str = "central"
    ts: datetime | None = None

    def _sign(self) -> float:
        return 1.0 if self.side == OrderSide.BUY else -1.0

    @property
    def arrival_known(self) -> bool:
        """Whether the venue stamped an arrival price. ``False`` means delay is UNMEASURED --
        its cost is real but invisible, and lands in whatever bucket absorbs the remainder."""
        return self.arrival_price is not None

    @property
    def delay_bps(self) -> float:
        if self.decision_price <= 0 or self.arrival_price is None:
            return 0.0
        return self._sign() * (self.arrival_price - self.decision_price) / self.decision_price * 1e4

    @property
    def trading_bps(self) -> float:
        """Arrival -> fill. With no arrival, the split is unknowable, so the WHOLE
        decision -> fill move is reported here rather than dropped: losing the delay must not
        also lose the slippage."""
        base = self.arrival_price if self.arrival_price is not None else self.decision_price
        if base <= 0:
            return 0.0
        return self._sign() * (self.fill_price - base) / base * 1e4

    @property
    def is_bps(self) -> float:
        """Implementation shortfall: decision -> fill. Always measurable — it needs no
        arrival, which is why it stays trustworthy when the venue stamps nothing."""
        if self.decision_price <= 0:
            return 0.0
        return self._sign() * (self.fill_price - self.decision_price) / self.decision_price * 1e4


def _median(xs: Sequence[float]) -> float:
    if not xs:
        return 0.0
    return float(statistics.median(xs))


def _read_fee_map(path: Path) -> dict[tuple[str, str], float]:
    if not path.exists():
        return {}
    out: dict[tuple[str, str], float] = {}
    with path.open(newline="") as f:
        for row in csv.DictReader(f):
            # qs-uci7: the artifact can carry both a daily and a minute row for the same
            # (market, scenario) now. FillTCA/aggregate_fills_to_profiles has no cadence
            # concept yet (no minute PaperTrack book exists to record minute fills) — it is
            # implicitly daily-cadence-only, so only daily rows are eligible fee donors here.
            # Without this filter a minute row could silently win the dict (file order) and
            # backfill the wrong (much larger, e.g. taker-forced) fee onto a daily scenario.
            if (row.get("cadence") or "daily") != "daily":
                continue
            out[(row["market"], row["scenario"])] = float(row["fee_bps"])
    return out


def _read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def aggregate_fills_to_profiles(
    fills: Iterable[FillTCA],
    *,
    fee_from: str | Path | None = None,
) -> dict[tuple[str, str], CostScenario]:
    """Group fills by ``(market, scenario)`` → measured ``CostScenario``.

    ``fee_bps`` is taken from ``fee_from`` (existing cost_profiles.csv) when the
    key is present; otherwise 0.0 (caller can stamp yaml fees later). Spread =
    median trading cost; impact = median non-negative delay (timing residual).
    """
    buckets: dict[tuple[str, str], list[FillTCA]] = {}
    for f in fills:
        if f.scenario not in _SCENARIOS:
            raise ValueError(f"scenario must be one of {_SCENARIOS}, got {f.scenario!r}")
        buckets.setdefault((f.market, f.scenario), []).append(f)

    fees = _read_fee_map(Path(fee_from)) if fee_from is not None else {}
    measured: dict[tuple[str, str], CostScenario] = {}
    for key, group in buckets.items():
        trading = [g.trading_bps for g in group]
        delays = [max(0.0, g.delay_bps) for g in group]
        measured[key] = CostScenario(
            fee_bps=fees.get(key, 0.0),
            # Favorable price improvement is alpha/noise, not a negative trading cost.
            # CostProfile is consumed by conservative gates, so never let a lucky fill
            # subsidize later backtests.
            spread_bps=max(0.0, _median(trading)),
            impact_bps=_median(delays),
        )
    return measured


def write_cost_profiles(
    path: str | Path,
    measured: Mapping[tuple[str, str], CostScenario],
    *,
    base: str | Path | None = None,
    measured_on: str | None = None,
    source: str = "realized TCA from PaperTrack/LiveEngine fills",
) -> Path:
    """Merge ``measured`` into a cost_profiles.csv (preserving unmeasured rows).

    Rows whose ``(market, scenario)`` appear in ``measured`` are replaced; other
    base rows are kept. Markets that only appear in ``measured`` get only the
    scenarios that were actually observed (partial backfill is intentional —
    seed/audit still owns the full triple until all three scenarios have fills).

    ``measured``'s keys stay ``(market, scenario)`` (this function's public contract is
    unchanged) because ``FillTCA`` has no cadence field yet — every write here is a daily-
    cadence backfill. Internally rows are indexed by ``(market, scenario, cadence)`` so a
    base artifact carrying a separate minute tier (qs-uci7) round-trips untouched instead of
    colliding with — and silently dropping — the daily row for the same ``(market, scenario)``.
    """
    out = Path(path)
    on = measured_on or datetime.now(tz=UTC).date().isoformat()
    base_rows = _read_rows(Path(base)) if base is not None else []
    by_key: dict[tuple[str, str, str], dict[str, str]] = {}
    for row in base_rows:
        cadence = row.get("cadence") or "daily"
        br = dict(row)
        br.setdefault("cadence", "daily")
        by_key[(row["market"], row["scenario"], cadence)] = br
    for (market, scenario), sc in measured.items():
        by_key[(market, scenario, "daily")] = {
            "market": market,
            "scenario": scenario,
            "cadence": "daily",
            "fee_bps": f"{sc.fee_bps:.10g}",
            "spread_bps": f"{sc.spread_bps:.10g}",
            "impact_bps": f"{sc.impact_bps:.10g}",
            "measured_on": on,
            "source": source,
        }

    # Stable order: market alpha, then aggressive/central/conservative, then cadence.
    scenario_rank = {name: i for i, name in enumerate(_SCENARIOS)}
    keys = sorted(by_key, key=lambda k: (k[0], scenario_rank.get(k[1], 99), k[2]))
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(_CSV_FIELDS))
        writer.writeheader()
        for key in keys:
            writer.writerow(by_key[key])
    return out
