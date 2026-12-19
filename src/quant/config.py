"""``Settings`` — the ``.env``-backed pydantic config. ``settings()`` is ``lru_cache``d; tests
must call ``settings.cache_clear()`` after ``monkeypatch.setenv``.

Env-var allowlist (outside ``Settings``, qs-6yyk.8): these env keys are **not** moved into
``Settings`` -- ``settings()``'s ``lru_cache`` clashes with fornax's runtime env overrides, and
moving them in would mean fighting ``cache_clear()``. Each key has one read site;
``tests/architecture/test_env_reads_whitelist.py`` backstops it with an ast scan of the repo.

- ``CN_DATASET`` / ``FORNAX_DATASET`` — ``quant.data.cn_ashare.cn_root`` / ``cn_archive_root``
- ``QUANT_RAW_ROOT`` -- ``quant.data.raw.raw_root`` (read indirectly via the ``RAW_ROOT_ENV`` constant)
- ``QUANT_LAKE`` — ``quant.data.tick.histdata``
- ``QUANT_LEDGER`` -- ``quant.experiment.ledger`` (read indirectly via the ``LEDGER_ENV`` constant)
- ``QUANT_WAREHOUSE_INVENTORY`` — ``quant.web.routers.warehouse``
- ``QUANT_YT_COOKIES`` / ``QUANT_YT_PROXY`` — ``quant.scout.video``
- ``QUANT_REPO_ROOT`` — ``quant.probes``
- ``BD_BIN`` — ``quant.core.bd_cli`` / ``quant.review.bd_cli``
- ``DOCSGOV_PR_NUMBER`` — ``quant.docsgov.__main__``
"""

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
    the package is *pip-installed* into a venv from a mounted repo checkout (a hosted-notebook
    style deployment), ``parents[2]`` lands in ``site-packages/../..`` where no repo markers
    exist — then fall back to the process cwd, which on such hosts is the mounted checkout.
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
    # 0.25 * the propshop AUM ceiling (<$0.5M, CLAUDE.md "Capital scale"), mirroring the
    # max_symbol_position_pct=0.25 flow_production_risk_manager() already uses on the other
    # shell (quant.scheduler.flows.daily) rather than picking an unrelated number. Whole
    # dollars -- Nautilus's own RiskEngineConfig.max_notional_per_order is typed dict[str, int].
    ib_max_notional_per_order_usd: int = 125_000

    alpaca_api_key: str = ""
    alpaca_api_secret: str = ""
    alpaca_base_url: str = "https://paper-api.alpaca.markets"

    okx_api_key: str = ""
    okx_api_secret: str = ""
    okx_passphrase: str = ""

    eodhd_api_key: str = ""

    quant_data_dir: Path = Field(default_factory=lambda: PROJECT_ROOT / "data")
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


#: Credential names as they appear in the URLs, env dumps and object reprs this repo
#: produces (``api_token`` — EODHD; ``api_key``/``apikey``/``access_token`` — the rest).
#: Matched case-insensitively.
#:
#: Five capture groups, because the *delimiters* have to survive the substitution while
#: the value does not: identifier, separator, opening quote, value, closing quote.
#:
#: * ``[\w.-]{0,64}?`` absorbs any prefix on the identifier, so ``EODHD_API_KEY=…`` redacts
#:   as readily as ``?api_key=…``. A word boundary cannot do this job: ``_`` is a word
#:   character, so ``\b`` never matches inside ``EODHD_API_KEY``.
#:
#:   **Bounded, not ``*``, and that bound is a safety guard rather than a semantic one.**
#:   An unbounded prefix makes this pattern quadratic in the length of an unbroken run of
#:   ``[\w.-]``: every start position re-walks the whole run looking for a credential word to
#:   end on. Measured on one such run — 1k chars 14 ms, 4k 221 ms, 16k 3.7 s, **32k 14.4 s**;
#:   with the bound, 32k costs 63 ms. The quadratic predates this pattern (``origin/main``'s
#:   ``=``-only version times identically, 14.6 s at 32k), but it only mattered while the
#:   filter ran on *exception messages*. ``tests/conftest.py`` now runs it on whole rendered
#:   reports — tens of KB, and a base64url blob or a long ``repr`` in captured output is
#:   exactly the unbroken run that triggers it, so a leaking report could hang the run it was
#:   supposed to protect (qs-e1nu.18).
#:
#:   64 is far past any real spelling (``EODHD_``/``self.``/``binance_`` before the word), and
#:   the bound cannot change the output even when it does bite: group 1 is re-emitted
#:   **verbatim**, so a prefix left outside the match survives as surrounding text either way.
#:   Verified on all 11 must-redact and 9 must-not-touch shapes: zero differences.
#: * The separator has exactly two shapes, and keeping them apart is what keeps this
#:   filter off ordinary source code:
#:
#:   - a **bare** ``=``, no whitespace either side — query strings, env dumps and
#:     pydantic reprs all spell a credential that way;
#:   - ``=`` or ``:`` with optional *horizontal* whitespace, **and only when a quote
#:     follows** (the lookahead) — the mapping spelling, JSON and dict-repr alike, which
#:     is how pytest prints requests' ``params=`` frame argument.
#:
#:   Both conditions are load-bearing. A separator of ``['\"]?\s*[=:]\s*`` — no quote
#:   required, ``\s`` free to cross a newline — matches ordinary Python: it rewrites
#:   ``api_key: str`` to ``api_key: ***``, ``token = str(api_key)`` to ``token = ***``,
#:   and ``if not settings().eodhd_api_key:\n    raise RuntimeError(`` to
#:   ``…:\n    *** RuntimeError(``, swallowing the first word of the *next* line.
#:   Measured over this repo's own ``src/`` + ``tests/`` (170k lines), that spelling
#:   silently rewrites **113** lines whenever one appears in a traceback, against **65**
#:   for the pattern below and **20** for the ``=``-only pattern this replaced — and one of
#:   the 113 is the dead-key CI canary's own source line (qs-e1nu.18 F2). A redactor that
#:   corrupts the traceback it is protecting has stopped being a safety feature. The 45
#:   lines the pattern below adds over the ``=``-only one are all ``api_key="…"``: a quoted
#:   credential assignment, which is the shape N3 is about.
#: * The value class excludes quotes, so a quoted value has to be matched as
#:   quote/value/quote or not at all. The ``=``-only pattern had no quote groups, which
#:   made ``eodhd_api_key='SECRET'`` — the shape pydantic's **real** ``repr`` emits —
#:   match nothing at all and print in full (qs-e1nu.18 N3).
#:
#: ``+`` (not ``*``) on the value: ``eodhd_api_key=''`` then stays verbatim instead of
#: becoming ``eodhd_api_key='***'``. "Configured but empty" and "configured and secret"
#: are different diagnoses, and only the second one is worth hiding.
_SECRET_IN_TEXT = re.compile(
    r"(?i)([\w.\-]{0,64}?(?:api[-_]?token|api[-_]?key|apikey|access[-_]?token|token))"
    r"(=|['\"]?[ \t]*[=:][ \t]*(?=['\"]))"
    r"(['\"]?)([^&\s\"'<>]+)(['\"]?)"
)

#: ANSI escape sequences (CSI — colour/SGR included, OSC, and the two-character Fe forms).
#: Needed only to *strip* them before matching; see ``redact_terminal_text``.
_ANSI_ESCAPE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])")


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

    Errs toward over-redaction, and the two shapes that costs are worth naming. A pagination
    cursor spelled ``next_token=…`` loses its value. So does a *quoted* value assigned to a
    credential-named identifier across whitespace: ``token      = 'none'`` becomes
    ``token      = '***'``. The second one is not collateral, it is the point — ``--showlocals``
    prints frame locals column-aligned exactly that way, which is how ``api_token  = '<key>'``
    reaches a report. Measured on a real ``--showlocals`` render of a leaking test: 43 raw
    occurrences, **0** left by the pattern above, **1** left by a variant that demands the
    quote *before* the separator rather than after it (qs-e1nu.18 F2).

    What it no longer costs: the word after a bare ``token:`` in prose, because the ``:``
    branch demands a following quote. Under-redaction publishes a credential; over-redaction
    costs a diagnostic string.
    """
    return _SECRET_IN_TEXT.sub(
        lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}***{m.group(5)}", text
    )


def redact_terminal_text(text: str) -> str:
    """``redact_secrets`` for text that may carry ANSI colour escapes.

    An escape *inside* a credential-shaped token defeats the pattern above completely.
    pytest highlights an assertion-comparison diff token by token, so a failing
    ``assert params == expected`` reaches the report as
    ``\\x1b[33m'\\x1b[39;49;00m\\x1b[33mapi_token\\x1b[39;49;00m…`` — and no separator
    group can cross ``\\x1b[39;49;00m``. The key then prints in full. Measured under
    ``--color=yes``, under a real tty (where the default ``--color=auto`` resolves to
    colour), and under ``PY_COLORS=1`` / ``FORCE_COLOR=1`` — which
    ``_pytest._io.terminalwriter.should_do_markup`` honours *regardless of* ``--color``,
    so "we don't pass ``--color``" is not a defence (qs-e1nu.18 F1).

    So match on the escape-free projection instead. When it turns out to hold a
    credential the escapes go with it: there is no colour left to wrap around a value
    that no longer exists, and every caller of this is already replacing a rich object
    with text. When it does not, the input comes back **unchanged** — escapes and all —
    which is what keeps "an innocent report is not touched" true.
    """
    plain = _ANSI_ESCAPE.sub("", text)
    redacted = redact_secrets(plain)
    return text if redacted == plain else redacted


def redact_exception_chain(exc: BaseException) -> BaseException:
    """Redact ``exc`` and everything ``traceback`` would print from it, in place.

    Rewriting one exception's ``args`` is not redaction — it is redaction of the *top of a
    chain*. ``requests`` proves the point: ``HTTPAdapter.send`` catches urllib3's
    ``MaxRetryError`` and, *inside that except block*, raises ``ConnectionError(e)`` with no
    ``from`` — so the original lands on ``__context__``, holding the full request URL with
    ``api_token=<key>`` in it. ``traceback.format_exception`` (and therefore pytest, CI logs
    and every pasted traceback) walks that chain and prints each link. Measured on the real
    stack: top-level ``str(exc)`` had 0 hits — #637 works — while the rendered chain had 1.

    The traversal follows exactly what ``traceback.TracebackException`` follows, because
    "reachable" here means "printable": ``__cause__`` *and* ``__context__`` (both — the two
    can point at different exceptions on the same link, so the reachable set is a graph, not
    a list) plus, for a ``BaseExceptionGroup``, its ``exceptions``. An id-set keeps cycles
    and diamonds from looping.

    Three things get rewritten on each link:

    * ``args`` — with ``str()`` applied to non-string members, because the leak is usually
      an *exception object* sitting in ``args`` (that is exactly how the first cut of the
      qs-wm55 fix was defeated);
    * ``errno`` / ``strerror`` / ``filename`` / ``filename2`` when they are strings.
      ``OSError`` — which ``requests.RequestException`` inherits from — caches the first two
      positional arguments into ``errno``/``strerror`` at construction, and ``__str__`` reads
      *those attributes*, not ``args``. So on a two-positional-arg ``RequestException`` the
      "rewrite args" idiom is a **silent no-op**: ``str(exc)`` keeps printing the original
      (qs-e1nu.18 N4). ``requests`` itself always constructs with a single positional arg, so
      there is no live leak through this shape today — but ``provision.py`` advertises its
      catch as the seam *every* vendor reaches the baseline through, and that promise has to
      hold for a vendor that raises with two.
    * ``__notes__`` (PEP 678). ``traceback`` prints every note under the exception line, and
      a note is *exactly* the place a caller adds context like "while fetching
      ``…?api_token=…``". Nothing in this repo calls ``add_note`` today; the earlier
      wording of this docstring claimed "every exception reachable from it" while walking
      neither notes nor groups, which is the kind of over-claim that gets believed
      (qs-e1nu.18 F5).

    **One thing is out of reach, for the same reason as the ``OSError`` case above:** a
    ``BaseExceptionGroup``'s *own* message. It is cached at construction, ``.message`` is a
    read-only attribute, and ``derive()`` copies it verbatim — so rewriting ``args`` is a
    silent no-op there and there is no in-place alternative. The group's **sub**-exceptions
    are walked and redacted; a credential put into the *group's* message by a caller would
    survive. Nothing in this repo raises an ``ExceptionGroup`` on a credential-carrying path
    today (``requests`` raises none), so this is a documented limit, not a live leak.

    **Known residual — this closes the messages, not the frame arguments.** The credential
    is in the URL because EODHD authenticates by query string, so the request layer holds it
    in plaintext no matter what this function does. Measured against a real
    requests+urllib3 failure (adapter path, no report hook): pytest's long-style traceback
    rendered the key **12** times on ``origin/main`` and **11** with this function in place —
    it closes the one remaining exception *message*, the ``__context__`` link, since #637 had
    already closed the top-level one. The other 11 are *frame arguments* — urllib3's ``url``,
    requests' ``params``/``kwargs``, and the literal HTTP request bytes. No redaction of
    exception objects can reach those; only not rendering such a traceback can, which is why
    ``tests/conftest.py`` scrubs pytest's report text as a second layer. A structural fix
    needs the credential out of the query string (a header), i.e. vendor support.

    Returns ``exc`` so a caller building a replacement message can interpolate it directly
    (``f"... {redact_exception_chain(exc)}"``). A caller that re-raises the *same* exception
    should call this and then ``raise`` bare, which keeps the original traceback.

    Only the ``OSError``-cached attributes are rewritten, not every string attribute: a
    vendor exception's ``url``/``request`` are load-bearing for retry logic, and silently
    rewriting them would turn a disclosure bug into a behaviour bug.
    """
    seen: set[int] = set()
    pending: list[BaseException] = [exc]
    while pending:
        link = pending.pop()
        if id(link) in seen:
            continue
        seen.add(id(link))
        link.args = tuple(
            redact_secrets(a) if isinstance(a, str) else redact_secrets(str(a)) for a in link.args
        )
        for attr in ("errno", "strerror", "filename", "filename2"):
            cached = getattr(link, attr, None)
            if isinstance(cached, str):
                setattr(link, attr, redact_secrets(cached))
        notes = getattr(link, "__notes__", None)
        if isinstance(notes, list):
            link.__notes__ = [redact_secrets(n) if isinstance(n, str) else n for n in notes]
        pending.extend(nxt for nxt in (link.__cause__, link.__context__) if nxt is not None)
        if isinstance(link, BaseExceptionGroup):
            pending.extend(link.exceptions)
    return exc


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
