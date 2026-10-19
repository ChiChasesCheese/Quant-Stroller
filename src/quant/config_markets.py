from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    ValidationInfo,
    field_validator,
)

Number = StrictInt | StrictFloat

# --- cadence ladder vocabulary (qs-lve.12) ----------------------------------------
# The *vocabulary* lives here, in the schema module, and the *behaviour* lives in
# ``quant.core.cadence`` (which imports these). Not the other way round: this module
# must not import ``quant.core``, because ``quant.core`` imports ``quant.config``
# imports this module — an import-linter acyclicity violation
# (tests/architecture/test_import_linter_contract.py).
CADENCE_VALUES: tuple[str, ...] = ("daily", "minute", "second", "tick")
"""The frequency ladder, coarse to fine. The tuple order IS the ladder order."""

DEFAULT_CADENCE_VALUE = "daily"
"""What a market/book declaring nothing gets — the shape every book had pre-qs-lve.12."""

# Unambiguous pandas offset aliases accepted as config input. "1m" is deliberately
# ABSENT: pandas reads it as month-end, humans read it as one minute.
CADENCE_ALIASES: dict[str, str] = {
    "1d": "daily",
    "1day": "daily",
    "1min": "minute",
    "1s": "second",
    "1sec": "second",
}


def normalize_cadence(value: str) -> str:
    """Canonical ladder name for a config token, or raise. The one parser."""
    if not isinstance(value, str):
        raise TypeError(f"cadence must be a string, got {type(value).__name__}: {value!r}")
    token = value.strip().lower()
    token = CADENCE_ALIASES.get(token, token)
    if token not in CADENCE_VALUES:
        raise ValueError(
            f"unknown cadence {value!r}; expected one of {list(CADENCE_VALUES)} "
            f"(aliases: {sorted(CADENCE_ALIASES)})"
        )
    return token


_FALLBACK_DATA_SOURCES = frozenset(
    {
        "ccxt",
        "eodhd",
        "jqdata",
        "jqdata_futures",
        "polymarket",
        "raw",
        "yahoo",
    }
)

_RISK_DEFAULTS: dict[str, Any] = {
    "style_factors": None,
    "mom_lookback": 252,
    "mom_gap": 21,
    "reversal_window": 21,
    "vol_window": 60,
    "beta_window": 252,
    "liquidity_window": 60,
    "market_intercept": False,
    "min_names": 20,
}


class MarketConfigSchemaError(ValueError):
    """Raised when a market yaml's declared market id disagrees with its filename."""


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DataConfig(_StrictModel):
    source: StrictStr
    adjusted: StrictBool | None = None
    exchange: StrictStr | None = None

    @field_validator("source")
    @classmethod
    def _source_must_be_registered(cls, value: str, info: ValidationInfo) -> str:
        sources: Collection[str] | None = None
        if isinstance(info.context, dict):
            maybe_sources = info.context.get("data_sources")
            if isinstance(maybe_sources, Collection) and not isinstance(maybe_sources, str):
                sources = maybe_sources
        known = set(data_source_names() if sources is None else sources)
        if value not in known:
            raise ValueError(f"unknown data.source {value!r}; expected one of {sorted(known)}")
        return value


class SessionConfig(_StrictModel):
    regular_open: StrictStr | None = None
    lunch_start: StrictStr | None = None
    lunch_end: StrictStr | None = None
    regular_close: StrictStr | None = None
    # Opt-in extended-hours bounds (clock.session_mask(..., extended=True)); RTH default unchanged.
    extended_open: StrictStr | None = None
    extended_close: StrictStr | None = None
    timezone: StrictStr


class TradingConfig(_StrictModel):
    settlement: StrictStr | None = None
    same_day_resell: StrictBool | None = None
    allow_short: StrictBool | None = None
    price_limit_pct: Number | None = None
    lot_size: Number | None = None
    tick_size: Number | None = None
    # Derivative structure (qs-cob0). Absent/`linear` = one unit of the traded thing is one
    # unit of the underlying (spot, perp, equity) and these are inert. `option` markets are
    # per-contract and margin their short side — see quant.core.market_structure.
    instrument_kind: StrictStr | None = None
    contract_size: Number | None = None
    short_margin_pct: Number | None = None
    # Quote currency of the market's bars (qs-2ytu.26), e.g. USD / CNY. ``None`` = per
    # instrument (an FX / crypto pair is quoted in its quote leg) -- see
    # ``quant.core.instruments.quote_currency``. The whole-book ledger refuses a column whose
    # currency is not the account's unless the caller declares the bars FX-translated.
    currency: StrictStr | None = None


class FeesConfig(_StrictModel):
    taker_bps: Number | None = None
    maker_bps: Number | None = None
    slippage_bps: Number | None = None
    commission_bps: Number | None = None
    stamp_tax_bps: Number | None = None
    commission_per_share: Number | None = None
    commission_min: Number | None = None
    min_fee: Number | None = None
    category_taker_bps: dict[StrictStr, Number] | None = None


class CostConfig(_StrictModel):
    default_scenario: StrictStr | None = None


class RiskConfig(_StrictModel):
    style_factors: list[StrictStr] | None = None
    mom_lookback: StrictInt | None = None
    mom_gap: StrictInt | None = None
    reversal_window: StrictInt | None = None
    vol_window: StrictInt | None = None
    beta_window: StrictInt | None = None
    liquidity_window: StrictInt | None = None
    market_intercept: StrictBool | None = None
    min_names: StrictInt | None = None


class MarketConfig(_StrictModel):
    market: StrictStr
    data: DataConfig
    calendar: StrictStr
    # Rebalance-frequency ladder (qs-lve.12). Absent == "daily" — the shape every
    # market had before the axis existed. Drives the live engine path, the
    # annualization factor and the session edges together (quant.core.cadence).
    cadence: StrictStr | None = None
    session: SessionConfig
    trading: TradingConfig
    fees: FeesConfig
    cost: CostConfig | None = None
    risk: RiskConfig | None = None

    @field_validator("cadence")
    @classmethod
    def _cadence_must_be_on_the_ladder(cls, value: str | None) -> str | None:
        return None if value is None else normalize_cadence(value)


def data_source_names() -> tuple[str, ...]:
    """Known ``data.source`` values, preferably from the ingest registry.

    ``quant.data.ingest`` imports ``quant.config``, so validation uses a small fallback when
    that module is unavailable or still partially initialized during import.
    """
    try:
        from quant.data import ingest
    except ImportError:
        return tuple(sorted(_FALLBACK_DATA_SOURCES))
    builders = getattr(ingest, "_SOURCE_BUILDERS", None)
    if isinstance(builders, dict) and builders:
        return tuple(sorted(str(key) for key in builders))
    return tuple(sorted(_FALLBACK_DATA_SOURCES))


def validate_market_config(
    market: str,
    raw: Mapping[str, Any],
    *,
    data_sources: Collection[str] | None = None,
) -> MarketConfig:
    """Validate one market yaml and fail loudly on schema drift."""
    model = MarketConfig.model_validate(
        raw,
        context={"data_sources": data_sources or data_source_names()},
    )
    if model.market != market:
        raise MarketConfigSchemaError(
            f"market yaml for {market!r} declares market: {model.market!r}"
        )
    return model


def resolve_market_config(
    market: str,
    raw: Mapping[str, Any],
    *,
    base_config: Mapping[str, Any] | None = None,
    data_sources: Collection[str] | None = None,
) -> dict[str, Any]:
    """Return the market yaml with accessor defaults materialized for review diffs."""
    validate_market_config(market, raw, data_sources=data_sources)
    base = dict(base_config or {})
    resolved: dict[str, Any] = {
        "market": str(raw["market"]),
        "data": _resolve_data(dict(raw["data"])),
        "calendar": str(raw["calendar"]),
        "cadence": normalize_cadence(str(raw.get("cadence") or DEFAULT_CADENCE_VALUE)),
        "session": dict(raw["session"]),
        "trading": _resolve_trading(dict(raw["trading"])),
        "fees": _resolve_fees(dict(raw["fees"])),
        "cost": _resolve_cost(raw.get("cost"), base),
        "risk": _resolve_risk(raw.get("risk")),
    }
    return resolved


def _resolve_data(data: dict[str, Any]) -> dict[str, Any]:
    source = str(data["source"])
    resolved = dict(data)
    if source in {"raw", "eodhd"}:
        resolved["adjusted"] = bool(resolved.get("adjusted", True))
    if source == "ccxt":
        resolved["exchange"] = str(resolved.get("exchange", "okx"))
    return resolved


def _resolve_trading(trading: dict[str, Any]) -> dict[str, Any]:
    return {
        **({"settlement": trading["settlement"]} if "settlement" in trading else {}),
        "same_day_resell": bool(trading.get("same_day_resell", True)),
        "allow_short": bool(trading.get("allow_short", True)),
        "price_limit_pct": trading.get("price_limit_pct"),
        "lot_size": float(trading.get("lot_size", 1.0)),
        "tick_size": float(trading.get("tick_size", 0.01)),
        "instrument_kind": str(trading.get("instrument_kind", "linear")),
        "contract_size": float(trading.get("contract_size", 1.0)),
        "short_margin_pct": trading.get("short_margin_pct"),
        "currency": trading.get("currency"),
    }


def _resolve_fees(fees: dict[str, Any]) -> dict[str, Any]:
    taker = float(fees.get("taker_bps", fees.get("commission_bps", 0.0)) or 0.0)
    maker = taker if fees.get("maker_bps") is None else float(fees["maker_bps"])
    resolved = dict(fees)
    resolved["taker_bps"] = taker
    resolved["maker_bps"] = maker
    resolved["slippage_bps"] = float(resolved.get("slippage_bps", 0.0) or 0.0)
    resolved["min_fee"] = float(resolved.get("min_fee", 0.0) or 0.0)
    return resolved


def _resolve_cost(cost: Any, base_config: Mapping[str, Any]) -> dict[str, Any]:
    market_cost = dict(cost or {})
    base_cost = base_config.get("cost", {})
    if "default_scenario" in market_cost:
        default_scenario = str(market_cost["default_scenario"])
    elif isinstance(base_cost, Mapping):
        default_scenario = str(base_cost.get("default_scenario", "central"))
    else:
        default_scenario = "central"
    return {**market_cost, "default_scenario": default_scenario}


def _resolve_risk(risk: Any) -> dict[str, Any]:
    cfg = dict(risk or {})
    return {**_RISK_DEFAULTS, **cfg}
