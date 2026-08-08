from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from quant.config_markets import resolve_market_config as _resolve_market_config
from quant.config_markets import validate_market_config


def _resolve_project_root(package_file: Path, cwd: Path) -> Path:
    """Repo root for committed-data paths (``market_data/``, ``config/``, ledgers).

    In a source checkout ``src/quant/config.py`` sits two parents below the repo root. When
    the package is *pip-installed* (e.g. Streamlit Community Cloud installing ``.[app]``),
    ``parents[2]`` lands in ``site-packages/../..`` where no repo markers exist — then fall
    back to the process cwd, which on such hosts is the mounted repo checkout.
    """
    candidate = package_file.resolve().parents[2]
    if (candidate / "pyproject.toml").is_file() or (candidate / "market_data").is_dir():
        return candidate
    return cwd


PROJECT_ROOT = _resolve_project_root(Path(__file__), Path.cwd())
CONFIG_DIR = PROJECT_ROOT / "config"


class ResolvedMarketConfigStaleError(RuntimeError):
    """Raised by ``write_resolved_market_configs(check=True)`` when dumps are stale."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        env_prefix="",
    )

    # Execution venue mode (qs-lve.2 / ADR-0008): which broker the router routes to.
    # paper (in-memory sim, default) / sandbox (venue testnet) / live (real fills).
    # live is default-off + key-gated in quant.execution.broker_factory. Distinct
    # from trade_mode (the long/short market-structure gate) — see CONTEXT.md.
    venue_mode: Literal["paper", "sandbox", "live"] = "paper"
    # live-arming guardrail (qs-lve.6): venue_mode="live" is NOT sufficient to trade
    # real money — the operator must independently set live_armed=True AND have a
    # recorded sandbox smoke for the venue. Fail-closed: any missing precondition is
    # a hard reject, never a silent downgrade. See quant.execution.live_arming.
    live_armed: bool = False
    live_arming_dir: str = ".live_arming"
    # Fat-finger per-order notional cap (USD) for the IB Nautilus TradingNode shell (qs-9d0t).
    # That shell's own RiskEngine (nautilus_trader RiskEngineConfig.max_notional_per_order) is
    # its ONLY absolute-money order-size guard -- the BrokerRouter shell's RiskManager
    # (price_band_pct / max_symbol_position_pct / drawdown breaker) is not wired into Nautilus
    # TradingNode, and qs-df69 keeps the two shells separate rather than merged. Default =
    # 0.25 * the propshop AUM ceiling (<$0.5M, CLAUDE.md "资金规模"), mirroring the
    # max_symbol_position_pct=0.25 flow_production_risk_manager() already uses on the other
    # shell (quant.scheduler.flows.daily) rather than picking an unrelated number. Whole
    # dollars -- Nautilus's own RiskEngineConfig.max_notional_per_order is typed dict[str, int].
    ib_max_notional_per_order_usd: int = 125_000

    alpaca_api_key: str = ""
    alpaca_api_secret: str = ""
    alpaca_base_url: str = "https://paper-api.alpaca.markets"

    binance_api_key: str = ""
    binance_api_secret: str = ""
    binance_testnet: bool = True

    okx_api_key: str = ""
    okx_api_secret: str = ""
    okx_passphrase: str = ""

    polygon_api_key: str = ""
    tushare_token: str = ""
    eodhd_api_key: str = ""
    pmdata_api_key: str = ""  # PMData(pmdata.dev) 试用 key,Polymarket tick 级对账第二源

    quant_data_dir: Path = Field(default_factory=lambda: PROJECT_ROOT / "data")
    quant_log_level: str = "INFO"
    quant_duckdb_path: Path = Field(default_factory=lambda: PROJECT_ROOT / "data" / "quant.duckdb")
    # Root of the research-artifact vault (quant.vault): factors/strategies/books.
    # On fornax point QUANT_ARTIFACTS_DIR at ~/workspace/zc/quant/artifacts.
    quant_artifacts_dir: Path = Field(default_factory=lambda: PROJECT_ROOT / "artifacts")
    # Root of the local bars-baseline cache (quant.data.provision): filled from the
    # remote source of truth (EODHD, key above) over config/baseline_universe.yaml.
    # Bars are NOT committed to git (2026-07-11 migration); macro / reference /
    # sentiment stay committed under market_data/.
    quant_data_cache: Path = Field(default_factory=lambda: PROJECT_ROOT / ".baseline_cache")

    # Experiment-tracking sidecar (ADR-0004): ledger parquet stays the write-model SoT;
    # MLflow / W&B are derived projections only. "null" (default) = no-op; the mlflow/wandb
    # backends need their optional extras installed (never forced into the main env).
    tracking_backend: Literal["null", "mlflow", "wandb"] = "null"


@lru_cache(maxsize=1)
def settings() -> Settings:
    return Settings()


#: Credential names as they appear in the URLs and env dumps this repo produces
#: (``api_token`` — EODHD; ``api_key``/``apikey``/``access_token`` — the rest). Matched
#: case-insensitively; the value runs to the next ``&``, whitespace or quote.
#:
#: The leading ``[\w.-]*`` absorbs any prefix on the identifier, so ``EODHD_API_KEY=…``
#: redacts as readily as ``?api_key=…``. A word boundary cannot do this job: ``_`` is a
#: word character, so ``\b`` never matches inside ``EODHD_API_KEY`` and the most likely
#: env-dump spelling of the secret slipped straight through.
_SECRET_IN_TEXT = re.compile(
    r"(?i)([\w.\-]*(?:api[-_]?token|api[-_]?key|apikey|access[-_]?token|token))=([^&\s\"'<>]+)"
)


def redact_secrets(text: str) -> str:
    """Replace credential values inside ``text`` with ``***``.

    The module that *holds* the credentials owns keeping them out of prose. The concrete
    incident (qs-wm55): a rejected EODHD key made ``requests`` raise ``401 Client Error …
    for url: https://eodhd.com/api/eod/AAPL.US?api_token=<key>&…`` — and that message went
    straight into pytest output, CI logs, and a pasted traceback. A key that is *dead* is
    still a key that must not be published: rotation is a deliberate act (qs-08h7), not
    something a stack trace gets to pre-empt.

    Deliberately a text filter rather than a logging handler: the leak vector is the
    *exception message*, which travels far outside logging (assertion output, ``repr`` in a
    debugger, an issue comment). Filter it where it is built, and logging is covered too.

    Errs toward over-redaction: a pagination cursor spelled ``next_token=`` loses its value
    too. Under-redaction publishes a credential; over-redaction costs a diagnostic string.
    """
    return _SECRET_IN_TEXT.sub(lambda m: f"{m.group(1)}=***", text)


def load_yaml(name: str) -> dict[str, Any]:
    """Load a yaml file from the config/ directory. name = 'base' | 'markets/us_stock'."""
    path = CONFIG_DIR / f"{name}.yaml"
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


@lru_cache(maxsize=16)
def market_config(market: str) -> dict[str, Any]:
    """Load market-specific yaml. market = 'us.stock' -> config/markets/us_stock.yaml."""
    fname = market.replace(".", "_")
    cfg = load_yaml(f"markets/{fname}")
    validate_market_config(market, cfg)
    return cfg


def market_ids() -> list[str]:
    """Every configured market, derived from config/markets/*.yaml filenames.

    ``us_stock.yaml -> us.stock``. Adding a market = dropping a yaml here (no code change),
    mirroring the file-driven config principle; the source registry iterates this list."""
    return sorted(p.stem.replace("_", ".") for p in (CONFIG_DIR / "markets").glob("*.yaml"))


def resolve_market_config(market: str) -> dict[str, Any]:
    """Resolve one market yaml with accessor defaults materialized for committed diffs."""
    return _resolve_market_config(
        market,
        market_config(market),
        base_config=load_yaml("base"),
    )


def resolved_market_config_path(market: str) -> Path:
    """Committed resolved-config path for ``market``."""
    return CONFIG_DIR / "markets" / "resolved" / f"{market.replace('.', '_')}.yaml"


def resolved_market_config_text(market: str) -> str:
    """Stable YAML representation used by both writer and ``--check``."""
    return yaml.safe_dump(
        resolve_market_config(market),
        sort_keys=False,
        allow_unicode=False,
    )


def write_resolved_market_configs(
    markets: list[str] | None = None,
    *,
    check: bool = False,
) -> list[Path]:
    """Write committed resolved market configs, or fail if existing dumps are stale."""
    selected = markets or market_ids()
    stale: list[Path] = []
    written: list[Path] = []
    for market in selected:
        path = resolved_market_config_path(market)
        expected = resolved_market_config_text(market)
        if check:
            if not path.exists() or path.read_text(encoding="utf-8") != expected:
                stale.append(path)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(expected, encoding="utf-8")
        written.append(path)
    if stale:
        formatted = ", ".join(_display_path(path) for path in stale)
        raise ResolvedMarketConfigStaleError(
            f"resolved market config dump is stale; run "
            f"`uv run python -m scripts.resolve_market_configs` ({formatted})"
        )
    return written if not check else [resolved_market_config_path(market) for market in selected]


def _display_path(path: Path) -> str:
    try:
        return str(path.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(path)
