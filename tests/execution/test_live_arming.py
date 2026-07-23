"""live_arming — the fail-closed guardrail between a configured venue and real money
(qs-lve.6). Tests-as-spec: ``venue_mode="live"`` is never sufficient on its own; every
missing precondition is a hard reject, never a silent downgrade to paper. Hermetic — the
real CCXT/Alpaca adapters are patched, credentials passed explicitly, attestation dir is
a tmp_path (no ambient env, no network, no real keys).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from quant.broker.paper import PaperBroker
from quant.config import Settings
from quant.execution.broker_factory import LiveBrokerConfigError, resolve_brokers
from quant.execution.live_arming import (
    LiveArmingError,
    has_sandbox_smoke,
    record_sandbox_smoke,
    require_live_armed,
    venue_for_market,
)


def _settings(tmp: Path, **kw: object) -> Settings:
    base: dict[str, object] = dict(
        venue_mode="paper",
        live_armed=False,
        live_arming_dir=str(tmp / ".live_arming"),
        okx_api_key="",
        okx_api_secret="",
        okx_passphrase="",
        alpaca_api_key="",
        alpaca_api_secret="",
        alpaca_base_url="https://paper-api.alpaca.markets",
    )
    base.update(kw)
    return Settings(**base)  # type: ignore[arg-type]


# --------------------------------------------------------------- default (fail-safe)


def test_default_paper_needs_no_arming(tmp_path: Path) -> None:
    cfg = _settings(tmp_path)  # venue_mode="paper", live_armed=False
    brokers = resolve_brokers("crypto.spot", settings=cfg)
    assert len(brokers) == 1 and isinstance(brokers[0], PaperBroker)


def test_sandbox_needs_keys_but_not_arming(tmp_path: Path) -> None:
    # sandbox is venue testnet (no real money) — key-gated, but arming is NOT required.
    cfg = _settings(
        tmp_path, venue_mode="sandbox", okx_api_key="k", okx_api_secret="s", live_armed=False
    )
    with patch("quant.execution.broker_factory.CCXTBroker") as mock_ccxt:
        resolve_brokers("crypto.spot", settings=cfg)
    mock_ccxt.assert_called_once()
    assert mock_ccxt.call_args.kwargs["sandbox"] is True


# --------------------------------------------------------------- guardrail 1: arming


def test_live_without_arming_flag_rejected_even_with_keys(tmp_path: Path) -> None:
    # the common misconfig: venue_mode flipped to live, keys present, but live_armed
    # never set. Must reject — venue_mode alone never trades real money.
    cfg = _settings(
        tmp_path, venue_mode="live", okx_api_key="k", okx_api_secret="s", live_armed=False
    )
    record_sandbox_smoke("crypto.spot", settings=cfg)  # smoke present, arming still absent
    with pytest.raises(LiveArmingError, match="live_armed is False"):
        resolve_brokers("crypto.spot", settings=cfg)


# --------------------------------------------------------------- guardrail 2: smoke


def test_live_armed_but_no_sandbox_smoke_rejected(tmp_path: Path) -> None:
    cfg = _settings(
        tmp_path, venue_mode="live", okx_api_key="k", okx_api_secret="s", live_armed=True
    )
    with pytest.raises(LiveArmingError, match="no sandbox-smoke attestation"):
        resolve_brokers("crypto.spot", settings=cfg)


# --------------------------------------------------------------- key gate still applies


def test_live_armed_and_smoked_but_no_key_rejected(tmp_path: Path) -> None:
    # arming satisfied, but the underlying key gate (broker_factory) still fires.
    cfg = _settings(tmp_path, venue_mode="live", okx_api_key="", okx_api_secret="", live_armed=True)
    record_sandbox_smoke("crypto.spot", settings=cfg)
    with pytest.raises(LiveBrokerConfigError, match="credentials not set"):
        resolve_brokers("crypto.spot", settings=cfg)


# --------------------------------------------------------------- fully armed → allowed


def test_all_preconditions_met_builds_live_broker(tmp_path: Path) -> None:
    cfg = _settings(
        tmp_path, venue_mode="live", okx_api_key="k", okx_api_secret="s", live_armed=True
    )
    record_sandbox_smoke("crypto.spot", settings=cfg)
    with patch("quant.execution.broker_factory.CCXTBroker") as mock_ccxt:
        resolve_brokers("crypto.spot", settings=cfg)
    mock_ccxt.assert_called_once()
    assert mock_ccxt.call_args.kwargs["sandbox"] is False  # real live, not testnet


def test_alpaca_live_fully_armed_allowed(tmp_path: Path) -> None:
    cfg = _settings(
        tmp_path,
        venue_mode="live",
        alpaca_api_key="k",
        alpaca_api_secret="s",
        alpaca_base_url="https://api.alpaca.markets",  # live endpoint
        live_armed=True,
    )
    record_sandbox_smoke("us.stock", settings=cfg)
    with patch("quant.execution.broker_factory.AlpacaBroker") as mock_alpaca:
        resolve_brokers("us.stock", settings=cfg)
    mock_alpaca.assert_called_once()


# --------------------------------------------------------------- attestation mechanics


def test_record_and_has_sandbox_smoke_roundtrip(tmp_path: Path) -> None:
    cfg = _settings(tmp_path)
    assert has_sandbox_smoke("crypto.spot", settings=cfg) is False
    path = record_sandbox_smoke(
        "crypto.spot", settings=cfg, when=datetime(2026, 7, 22, tzinfo=UTC), detail="ok"
    )
    assert path.is_file()
    assert has_sandbox_smoke("crypto.spot", settings=cfg) is True
    # okx smoke does not attest alpaca
    assert has_sandbox_smoke("us.stock", settings=cfg) is False


def test_smoke_is_per_venue_not_per_market(tmp_path: Path) -> None:
    # crypto.spot and crypto.perp share the okx venue — one smoke arms both.
    cfg = _settings(tmp_path)
    record_sandbox_smoke("crypto.spot", settings=cfg)
    assert has_sandbox_smoke("crypto.perp", settings=cfg) is True


def test_corrupt_attestation_fails_closed(tmp_path: Path) -> None:
    cfg = _settings(tmp_path)
    p = Path(cfg.live_arming_dir) / "okx.smoke.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("{ not valid json")
    assert has_sandbox_smoke("crypto.spot", settings=cfg) is False


def test_non_armable_market_raises(tmp_path: Path) -> None:
    cfg = _settings(tmp_path, venue_mode="live", live_armed=True)
    with pytest.raises(LiveArmingError, match="no live venue to arm"):
        require_live_armed("cn.stock", settings=cfg)
    with pytest.raises(LiveArmingError):
        venue_for_market("onchain.eth")
