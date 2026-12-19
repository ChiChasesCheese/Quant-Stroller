"""cost_model — the single source of truth for *how much a trade actually costs*, per market.

A flat ``fee_bps`` is a blunt instrument and it lives in three inconsistent places today
(the yaml ``fees`` blocks, ``instrument_spec``, and hard-coded ``fee_bps=5.0`` in scripts).
This module replaces the guess with a **measured, recorded, three-scenario** cost model that
backtests, the DSR gate, live, and dry-run stats all read from one seam.

Best-practice decomposition (never one lumped number — each part has a different truth-source):

    one-way cost bps = fee (schedule, deterministic)
                     + spread (MEASURED from bars via Corwin-Schultz — but only an upper
                               bound from daily H/L, which conflates spread with volatility;
                               true floor from published effective-spread studies)
                     + impact (square-root law at an assumed clip — the size knob that
                               separates the optimistic and pessimistic scenarios)

Three scenarios per market, so a strategy is judged honestly:
- ``aggressive``   — floor: most-liquid name, tiny clip, calm regime. "Is there ANY edge?"
- ``central``      — realistic median name / normal clip. Expected P&L.
- ``conservative`` — thin names, large clip, stress. **Gate strategies on this** so optimism
                     can't push a dead edge through the deflated-Sharpe gate.

The numbers live in a committed, re-measurable artifact (``market_data/reference/
cost_profiles.csv``) produced by ``scripts/seed_cost_profiles.py`` — so every session inherits
the same honest costs and realized live cost can be diffed against the assumed band. PaperTrack /
LiveEngine fills carry decision/arrival/fill three prices (``quant.execution.tca``); aggregate by
``market x scenario`` via ``aggregate_fills_to_profiles`` / ``write_cost_profiles`` to backfill the
artifact from own trades. A market absent from the artifact degrades gracefully to the yaml fee
schedule (spread/impact 0).

Cadence axis (qs-uci7, ADR-0011): every scenario triple above is a **daily** calibration —
built from daily bars, daily ADV clips, and a patient (work-the-order-over-the-day) execution
assumption. Reusing it for a minute-frequency book silently understates cost: real 1m EODHD
measurement (``research/probes/adhoc_measure_ushape.py``) shows the classic microstructure
U-shape — the first 30 minutes of the US session trade at ~1.6-2.6x the midday Corwin-Schultz
half-spread (SPY 1.63x, AAPL 2.65x, own-measured, not a literature guess) — and a minute
strategy cannot patiently work an order across a full session the way the daily-central
assumption implicitly allows. ``cost_profile(market, cadence="minute")`` reads a *separate*
artifact tier (same CSV, extra ``cadence`` column) calibrated at ~2x the daily spread+impact
legs (fee stays schedule-driven, frequency-invariant) — see the CSV ``source`` column on the
``cadence=minute`` rows for the exact derivation per market. A ``(market, cadence)`` pair not
in the artifact **raises** rather than degrading to a flat fee — silently returning a cheap
fallback for an unmeasured minute market would recreate exactly the false-pass the cadence axis
exists to prevent. Only ``us.stock`` and ``crypto.spot`` are measured today; ``cn.stock``
(fornax jqdata is daily-only — no intraday CN source wired yet) and ``fx.spot`` (Corwin-Schultz
is already documented as meaningless for dealer-quoted FX at daily grain, and minute-grain FX
tick/quote data isn't available here) are explicit TODOs, not filled with invented numbers."""

from __future__ import annotations

import csv
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path

import pandas as pd

_SCENARIOS = ("aggressive", "central", "conservative")
#: The committed cost artifact every gate is judged against. Resolved from ``__file__``, not
#: cwd, so a cron/Prefect process finds it from any working directory. Public because the
#: cost-drift patrol has to name it explicitly (``evaluate_cost_drift(committed_path=...)``)
#: and must diff against the same file the gates read, never a second copy.
COST_PROFILE_ARTIFACT = (
    Path(__file__).resolve().parents[3] / "market_data" / "reference" / "cost_profiles.csv"
)
_DEFAULT_ARTIFACT = COST_PROFILE_ARTIFACT


def min_fee_floor_bps(min_fee: float, notional: float) -> float:
    """A per-order minimum fee (broker floor, in the market's quote currency) re-expressed as bps
    of a *single order's* notional.

    A 5-CNY A-share floor on a 1,000-CNY order is ``5/1000*1e4 = 50`` bps; on a 1,000,000-CNY order
    it is 0.05 bps. Returns 0.0 when there is no floor (``min_fee <= 0``) or no order
    (``notional <= 0``) — never divides by zero. This is the microcap rebalancing penalty made explicit:
    the smaller the ticket, the higher the floored cost."""
    if min_fee <= 0.0 or not (notional > 0.0):  # `not (>0)` also catches NaN
        return 0.0
    return min_fee / notional * 10_000.0


@dataclass(frozen=True)
class CostScenario:
    """One additive cost decomposition (one-way, basis points).

    ``min_fee`` (the broker's per-order minimum commission, in quote currency — 0 = none) is *not*
    a bps and does *not* enter ``total_bps``; it only bites once you know a single order's notional,
    via :meth:`effective_fee_bps`. So a scenario built without ``min_fee`` is byte-for-byte
    unchanged."""

    fee_bps: float  # exchange/broker schedule (deterministic, proportional)
    spread_bps: float  # half bid-ask spread crossed (measured, regime-varying)
    impact_bps: float  # square-root market impact at the scenario's clip size
    min_fee: float = 0.0  # per-order minimum commission (quote currency; 0 = no floor)

    @property
    def total_bps(self) -> float:
        """One-way all-in cost = fee + spread + impact (proportional only; ignores ``min_fee``)."""
        return self.fee_bps + self.spread_bps + self.impact_bps

    def effective_fee_bps(self, notional: float | None = None) -> float:
        """Fee bps for a single order of ``notional``, floored by the per-order minimum:
        ``max(fee_bps, min_fee/notional*1e4)``.

        With no ``notional`` (or no ``min_fee``) this is just the proportional ``fee_bps`` — so
        omitting the notional reproduces the pre-floor behavior exactly."""
        if notional is None:
            return self.fee_bps
        return max(self.fee_bps, min_fee_floor_bps(self.min_fee, notional))

    def effective_total_bps(self, notional: float | None = None) -> float:
        """One-way all-in cost with the fee component floored by the per-order minimum. Spread and
        impact are unaffected by ``min_fee``. ``notional=None`` == :attr:`total_bps`."""
        return self.effective_fee_bps(notional) + self.spread_bps + self.impact_bps


@dataclass(frozen=True)
class CostProfile:
    """The measured cost triple for one market, plus provenance.

    ``cadence`` (default ``"daily"``) names which execution-frequency calibration this triple
    is: the daily default is the original single-cadence artifact, byte-identical to before the
    cadence axis existed. ``"minute"`` is a distinct, separately-measured tier (qs-uci7) — never
    the same numbers scaled in code, so the CSV stays the one place the calibration lives."""

    market: str
    aggressive: CostScenario
    central: CostScenario
    conservative: CostScenario
    measured_on: str = ""
    source: str = ""
    cadence: str = "daily"

    def scenario(self, name: str = "central") -> CostScenario:
        if name not in _SCENARIOS:
            raise ValueError(f"scenario must be one of {_SCENARIOS}, got {name!r}")
        sc: CostScenario = getattr(self, name)
        return sc

    def one_way_bps(self, scenario: str = "central") -> float:
        return self.scenario(scenario).total_bps

    def round_trip_bps(self, scenario: str = "central") -> float:
        return 2.0 * self.one_way_bps(scenario)


def _fallback_profile(market: str, cadence: str = "daily") -> CostProfile:
    """Market not in the measured artifact -> flat yaml fee as all three scenarios (spread/impact 0).

    Only ever called for ``cadence="daily"`` (:func:`cost_profile` raises instead of falling back
    for any other cadence — see its docstring)."""
    from quant.core.instruments import instrument_spec

    fee = instrument_spec(market).fee_bps
    flat = CostScenario(fee_bps=fee, spread_bps=0.0, impact_bps=0.0)
    return CostProfile(
        market=market,
        aggressive=flat,
        central=flat,
        conservative=flat,
        source="fallback: yaml fee schedule (market not measured — run scripts/seed_cost_profiles.py)",
        cadence=cadence,
    )


@cache
def _load_artifact(path: str) -> dict[tuple[str, str], CostProfile]:
    """Parse the committed CSV into ``(market, cadence) -> CostProfile``.

    ``cadence`` is an optional column (qs-uci7): rows written before the cadence axis existed —
    or any external/test fixture CSV that never mentions it — read back as ``"daily"``, so this
    stays byte-for-byte compatible with every pre-existing artifact."""
    p = Path(path)
    if not p.exists():
        return {}
    rows: dict[tuple[str, str], dict[str, CostScenario]] = {}
    meta: dict[tuple[str, str], tuple[str, str]] = {}
    with p.open(newline="") as f:
        for r in csv.DictReader(f):
            key = (r["market"], r.get("cadence") or "daily")
            rows.setdefault(key, {})[r["scenario"]] = CostScenario(
                fee_bps=float(r["fee_bps"]),
                spread_bps=float(r["spread_bps"]),
                impact_bps=float(r["impact_bps"]),
            )
            meta[key] = (r.get("measured_on", ""), r.get("source", ""))
    profiles: dict[tuple[str, str], CostProfile] = {}
    for (market, cadence), sc in rows.items():
        if not all(name in sc for name in _SCENARIOS):
            continue  # skip a (market, cadence) missing any scenario row
        measured_on, source = meta.get((market, cadence), ("", ""))
        profiles[(market, cadence)] = CostProfile(
            market=market,
            aggressive=sc["aggressive"],
            central=sc["central"],
            conservative=sc["conservative"],
            measured_on=measured_on,
            source=source,
            cadence=cadence,
        )
    return profiles


def market_min_fee(market: str) -> float:
    """The per-order minimum commission (broker floor, in quote currency) for ``market``, read from
    the yaml ``fees.min_fee`` block — the single source of market rules, not code. 0 when absent
    (crypto/FX have no per-order floor). A-shares 5 CNY/order, IB $1/order."""
    from quant.config import market_config

    fees = market_config(market).get("fees", {})
    if not isinstance(fees, dict):
        return 0.0
    return float(fees.get("min_fee", 0.0) or 0.0)


def _with_min_fee(profile: CostProfile, min_fee: float) -> CostProfile:
    """Return ``profile`` with ``min_fee`` stamped onto all three scenarios (the measured artifact
    holds only proportional bps; the per-order floor is a broker schedule read from yaml)."""
    if min_fee <= 0.0:
        return profile
    return replace(
        profile,
        aggressive=replace(profile.aggressive, min_fee=min_fee),
        central=replace(profile.central, min_fee=min_fee),
        conservative=replace(profile.conservative, min_fee=min_fee),
    )


def cost_profile(
    market: str, *, cadence: str = "daily", artifact: str | Path | None = None
) -> CostProfile:
    """The measured cost triple for ``market`` (e.g. ``"cn.stock"``) at a given ``cadence``.

    Reads the committed ``market_data/reference/cost_profiles.csv``. ``cadence="daily"``
    (the default — every existing caller is unaffected) degrades a market not present there to
    the yaml fee schedule (a flat fee as all three scenarios), exactly as before qs-uci7. Any
    OTHER cadence (currently only ``"minute"``) has no such fallback: a ``(market, cadence)``
    pair absent from the artifact raises :class:`ValueError` rather than silently returning a
    cheap flat-fee profile — reusing the daily fallback (or worse, the daily numbers themselves)
    for an unmeasured minute market is exactly the false-pass this cadence axis exists to
    prevent (see the module docstring's "Cadence axis" section). The per-order minimum
    commission (``fees.min_fee`` in the market yaml, cadence-invariant — it is a broker schedule
    fact) is stamped onto every scenario so a caller with a single-order notional can floor the
    fee via :meth:`CostScenario.effective_total_bps`."""
    path = str(artifact) if artifact is not None else str(_DEFAULT_ARTIFACT)
    profiles = _load_artifact(path)
    profile = profiles.get((market, cadence))
    if profile is None:
        if cadence == "daily":
            profile = _fallback_profile(market)
        else:
            raise ValueError(
                f"no {cadence!r} cost profile measured for market {market!r} — "
                "see the cost_model module docstring's 'Cadence axis' section (qs-uci7): "
                "either it genuinely hasn't been measured yet (TODO, not a bug) or you meant "
                "cadence='daily'"
            )
    return _with_min_fee(profile, market_min_fee(market))


def cost_bps(
    market: str,
    scenario: str = "central",
    *,
    cadence: str = "daily",
    artifact: str | Path | None = None,
) -> float:
    """One-way all-in cost (bps) for ``market`` under ``scenario``/``cadence`` — the scalar most
    callers want."""
    return cost_profile(market, cadence=cadence, artifact=artifact).one_way_bps(scenario)


def default_cost_scenario(market: str) -> str:
    """The cost scenario applied when ``market`` is named but no scenario is passed — defined in
    config, not code: the market yaml's ``cost.default_scenario`` overrides ``config/base.yaml``'s,
    which falls back to ``"central"``."""
    from quant.config import load_yaml, market_config

    mc = market_config(market).get("cost", {})
    if isinstance(mc, dict) and "default_scenario" in mc:
        return str(mc["default_scenario"])
    base = load_yaml("base").get("cost", {})
    return str(base.get("default_scenario", "central")) if isinstance(base, dict) else "central"


def resolve_fee_bps(
    fee_bps: float | pd.DataFrame | None,
    *,
    market: str | None,
    scenario: str | None,
    notional: float | None = None,
) -> float | pd.DataFrame:
    """Resolve the effective ``fee_bps`` for a backtest, least-surprising precedence:

    1. an explicit ``fee_bps`` (float or panel) always wins — the caller was specific;
    2. else, an explicit ``scenario`` uses that market's measured cost;
    3. else a NAMED ``market`` uses its config-defined default scenario's measured cost — so
       naming a market means "charge that market's real cost" without repeating it everywhere;
    4. else (market-agnostic, no market) the academic 5.0 bps default — unchanged.

    ``notional`` (a single order's ticket size in quote currency) is optional: when given with a
    named market it floors the fee component by that market's per-order minimum commission
    (``fees.min_fee``), so a microcap ~1,000-CNY ticket is charged the 5-CNY/​$1 floor as bps instead of a
    systematically-too-low proportional rate. ``notional=None`` reproduces the pre-floor result
    byte-for-byte.

    Kept a pure function so ``run_experiment`` stays a thin caller and the precedence is testable
    on its own."""
    if fee_bps is not None:
        return fee_bps
    if scenario is not None and market is not None:
        return cost_profile(market).scenario(scenario).effective_total_bps(notional)
    if market is not None:
        return (
            cost_profile(market)
            .scenario(default_cost_scenario(market))
            .effective_total_bps(notional)
        )
    return 5.0
