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
the same honest costs and realized live cost can be diffed against the assumed band. A market
absent from the artifact degrades gracefully to the yaml fee schedule (spread/impact 0)."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import cache
from pathlib import Path

import pandas as pd

_SCENARIOS = ("aggressive", "central", "conservative")
_DEFAULT_ARTIFACT = (
    Path(__file__).resolve().parents[3] / "market_data" / "reference" / "cost_profiles.csv"
)


@dataclass(frozen=True)
class CostScenario:
    """One additive cost decomposition (one-way, basis points)."""

    fee_bps: float  # exchange/broker schedule (deterministic)
    spread_bps: float  # half bid-ask spread crossed (measured, regime-varying)
    impact_bps: float  # square-root market impact at the scenario's clip size

    @property
    def total_bps(self) -> float:
        """One-way all-in cost = fee + spread + impact."""
        return self.fee_bps + self.spread_bps + self.impact_bps


@dataclass(frozen=True)
class CostProfile:
    """The measured cost triple for one market, plus provenance."""

    market: str
    aggressive: CostScenario
    central: CostScenario
    conservative: CostScenario
    measured_on: str = ""
    source: str = ""

    def scenario(self, name: str = "central") -> CostScenario:
        if name not in _SCENARIOS:
            raise ValueError(f"scenario must be one of {_SCENARIOS}, got {name!r}")
        sc: CostScenario = getattr(self, name)
        return sc

    def one_way_bps(self, scenario: str = "central") -> float:
        return self.scenario(scenario).total_bps

    def round_trip_bps(self, scenario: str = "central") -> float:
        return 2.0 * self.one_way_bps(scenario)


def _fallback_profile(market: str) -> CostProfile:
    """Market not in the measured artifact -> flat yaml fee as all three scenarios (spread/impact 0)."""
    from quant.core.instruments import instrument_spec

    fee = instrument_spec(market).fee_bps
    flat = CostScenario(fee_bps=fee, spread_bps=0.0, impact_bps=0.0)
    return CostProfile(
        market=market,
        aggressive=flat,
        central=flat,
        conservative=flat,
        source="fallback: yaml fee schedule (market not measured — run scripts/seed_cost_profiles.py)",
    )


@cache
def _load_artifact(path: str) -> dict[str, CostProfile]:
    p = Path(path)
    if not p.exists():
        return {}
    rows: dict[str, dict[str, CostScenario]] = {}
    meta: dict[str, tuple[str, str]] = {}
    with p.open(newline="") as f:
        for r in csv.DictReader(f):
            market = r["market"]
            rows.setdefault(market, {})[r["scenario"]] = CostScenario(
                fee_bps=float(r["fee_bps"]),
                spread_bps=float(r["spread_bps"]),
                impact_bps=float(r["impact_bps"]),
            )
            meta[market] = (r.get("measured_on", ""), r.get("source", ""))
    profiles: dict[str, CostProfile] = {}
    for market, sc in rows.items():
        if not all(name in sc for name in _SCENARIOS):
            continue  # skip a market missing any scenario row
        measured_on, source = meta.get(market, ("", ""))
        profiles[market] = CostProfile(
            market=market,
            aggressive=sc["aggressive"],
            central=sc["central"],
            conservative=sc["conservative"],
            measured_on=measured_on,
            source=source,
        )
    return profiles


def cost_profile(market: str, *, artifact: str | Path | None = None) -> CostProfile:
    """The measured cost triple for ``market`` (e.g. ``"cn.stock"``).

    Reads the committed ``market_data/reference/cost_profiles.csv``; markets not present there
    degrade to the yaml fee schedule (a flat fee as all three scenarios). Cached."""
    path = str(artifact) if artifact is not None else str(_DEFAULT_ARTIFACT)
    profiles = _load_artifact(path)
    return profiles.get(market) or _fallback_profile(market)


def cost_bps(
    market: str, scenario: str = "central", *, artifact: str | Path | None = None
) -> float:
    """One-way all-in cost (bps) for ``market`` under ``scenario`` — the scalar most callers want."""
    return cost_profile(market, artifact=artifact).one_way_bps(scenario)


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
) -> float | pd.DataFrame:
    """Resolve the effective ``fee_bps`` for a backtest, least-surprising precedence:

    1. an explicit ``fee_bps`` (float or panel) always wins — the caller was specific;
    2. else, an explicit ``scenario`` uses that market's measured cost;
    3. else a NAMED ``market`` uses its config-defined default scenario's measured cost — so
       naming a market means "charge that market's real cost" without repeating it everywhere;
    4. else (market-agnostic, no market) the academic 5.0 bps default — unchanged.

    Kept a pure function so ``run_experiment`` stays a thin caller and the precedence is testable
    on its own."""
    if fee_bps is not None:
        return fee_bps
    if scenario is not None and market is not None:
        return cost_bps(market, scenario)
    if market is not None:
        return cost_bps(market, default_cost_scenario(market))
    return 5.0
