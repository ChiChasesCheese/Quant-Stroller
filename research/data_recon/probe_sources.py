"""Live reachability recon over every data source this repo can reach.

    uv run python research/data_recon/probe_sources.py            # everything
    uv run python research/data_recon/probe_sources.py --only fred,cboe
    uv run python research/data_recon/probe_sources.py --list

**What this is.** A re-runnable, read-only census: one *tiny* request per source, recording
``{source, endpoint, http_status, latency_ms, verdict, note}``. It answers the only question a
recon can answer cheaply — *does this vendor still answer us, from this host, today?* — and
deliberately answers nothing about data quality, span or entitlement depth beyond what a single
response reveals. It is a **script, not a test**: the repo forbids network in tests, and a probe
whose verdict depends on the public internet must never be able to redden CI.

**The three verdicts that are not failures**, because conflating them with failure is how a
recon turns into a fiction:

* ``SKIPPED`` — the source needs a credential this host does not have. Nothing was learned
  about the vendor; do not report it as down.
* ``UNREACHABLE-FROM-CLOUD`` — fornax-resident (``raw`` store, jqdata parquet, the npz
  matrices) or a localhost gateway (IBKR). Absent **by design** off-host: ``RawSource`` raising
  :class:`~quant.data.sources.raw_src.RawUnavailableError` here is the contract working, not a
  defect. Recorded without a network call.
* ``MISSING-DEP`` — the adapter's optional package is not installed in this venv (openbb,
  akshare, pytrends). A packaging fact, not a vendor fact.

**Secrets.** Vendors that authenticate through a query string (EODHD) are the reason
:func:`redact` exists: every recorded ``endpoint`` is the *template*, never the sent URL, and
every note passes through the redactor before it is written. No response body is stored — only
its size, its status, and, where a source's freshness is the actual finding, the last date the
payload carries. Nothing here prints or persists a key.

**Politeness.** One request per source, a hard per-request timeout, a small sleep between
calls, HEAD wherever a body is not needed (multi-GB archives, zips), and no pagination
anywhere. SEC endpoints carry the same contact User-Agent the adapters use.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import socket
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import requests

HERE = Path(__file__).resolve().parent
OUT_JSON = HERE / "probe_results.json"
OUT_MD = HERE / "probe_results.md"

TIMEOUT = 25.0
POLITE_SLEEP = 0.4

_UA_BROWSER = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
_UA_SEC = "quant-research chizhang2048@gmail.com"

#: Env vars whose values must never reach an artifact. Read once, redacted everywhere.
_SECRET_ENV = (
    "EODHD_API_KEY",
    "FRED_API_KEY",
    "OKX_API_KEY",
    "OKX_API_SECRET",
    "OKX_API_PASSPHRASE",
    "ALPACA_API_KEY",
    "ALPACA_SECRET_KEY",
    "FMP_API_KEY",
    "OPENBB_PAT",
)

# --- verdict vocabulary -------------------------------------------------------------------
ALIVE = "ALIVE"
ALIVE_STALE = "ALIVE-BUT-STALE"
AUTH_REJECTED = "AUTH-REJECTED"
NOT_ENTITLED = "NOT-ENTITLED"
NOT_FOUND = "NOT-FOUND"
BLOCKED = "BLOCKED"
DEAD = "DEAD"
SKIPPED = "SKIPPED"
UNREACHABLE = "UNREACHABLE-FROM-CLOUD"
MISSING_DEP = "MISSING-DEP"


def redact(text: str) -> str:
    """Strip anything key-shaped out of ``text`` before it can be written anywhere.

    Two passes, because the leak has two shapes. First the *literal* values of every secret env
    var on this host — that is the only pass that can catch a key we did not expect to be in a
    message. Second a pattern pass over the query-string parameter names vendors use to carry
    credentials, so a key belonging to some other environment (a pasted URL, a vendor's echo of
    our request) is caught too. Order matters: the literal pass runs first so a value that also
    matches the pattern is redacted by identity rather than by guess.
    """
    out = text
    for name in _SECRET_ENV:
        val = os.environ.get(name) or ""
        if len(val) >= 8:
            out = out.replace(val, f"<{name}:redacted>")
    return re.sub(
        r"((?:api_token|api_key|apikey|token|access_key|password)=)[^&\s\"']+",
        r"\1<redacted>",
        out,
        flags=re.IGNORECASE,
    )


@dataclass
class Result:
    """One source, one probe, one verdict."""

    source: str
    axis: str
    endpoint: str
    credential: str
    http_status: int | None
    latency_ms: int | None
    verdict: str
    note: str = ""
    bytes: int | None = None

    def scrub(self) -> Result:
        self.endpoint = redact(self.endpoint)
        self.note = redact(self.note)
        return self


@dataclass
class Spec:
    """A declarative probe: what to call, and how to read the answer.

    ``run`` is the escape hatch for the handful of sources whose verdict is not a status code
    (a frozen CSV, a missing python package, a TCP gateway). Everything else is a plain GET or
    HEAD and shares one classifier, so a new vendor is three lines, not a new function.
    """

    key: str
    source: str
    axis: str
    endpoint: str
    credential: str = "none"
    method: str = "GET"
    params: dict[str, str] = field(default_factory=dict)
    headers: dict[str, str] = field(default_factory=dict)
    why: str = ""
    run: Callable[[Spec], Result] | None = None


def _classify(status: int, *, credential: str) -> str:
    if 200 <= status < 300:
        return ALIVE
    if status == 401:
        return AUTH_REJECTED if credential != "none" else SKIPPED
    if status in (402, 403):
        return NOT_ENTITLED
    if status == 404:
        return NOT_FOUND
    if status == 429:
        return BLOCKED
    return DEAD


def _blank(spec: Spec, verdict: str, note: str) -> Result:
    return Result(
        source=spec.source,
        axis=spec.axis,
        endpoint=spec.endpoint,
        credential=spec.credential,
        http_status=None,
        latency_ms=None,
        verdict=verdict,
        note=note,
    ).scrub()


def _http(spec: Spec) -> Result:
    """The default probe: one request, classified by status. Never stores a body."""
    if spec.credential != "none" and not os.environ.get(spec.credential):
        return _blank(spec, SKIPPED, f"{spec.credential} not set in this environment")
    params = dict(spec.params)
    if spec.credential == "EODHD_API_KEY":
        params["api_token"] = os.environ["EODHD_API_KEY"]
    headers = {"User-Agent": _UA_BROWSER, **spec.headers}
    t0 = time.perf_counter()
    try:
        resp = requests.request(
            spec.method,
            spec.endpoint,
            params=params or None,
            headers=headers,
            timeout=TIMEOUT,
            stream=spec.method == "HEAD",
        )
    except requests.RequestException as exc:
        # The message can carry the full request URL, and for EODHD that URL carries the key.
        return Result(
            source=spec.source,
            axis=spec.axis,
            endpoint=spec.endpoint,
            credential=spec.credential,
            http_status=None,
            latency_ms=int((time.perf_counter() - t0) * 1000),
            verdict=DEAD,
            note=f"{type(exc).__name__}: {exc}"[:300],
        ).scrub()
    ms = int((time.perf_counter() - t0) * 1000)
    size = len(resp.content) if spec.method != "HEAD" else _content_length(resp)
    return Result(
        source=spec.source,
        axis=spec.axis,
        endpoint=spec.endpoint,
        credential=spec.credential,
        http_status=resp.status_code,
        latency_ms=ms,
        verdict=_classify(resp.status_code, credential=spec.credential),
        note=spec.why,
        bytes=size,
    ).scrub()


def _content_length(resp: requests.Response) -> int | None:
    raw = resp.headers.get("Content-Length")
    return int(raw) if raw and raw.isdigit() else None


# --- bespoke probes -------------------------------------------------------------------------


def _probe_cboe_totalpc(spec: Spec) -> Result:
    """CBOE ``totalpc.csv`` — the one source whose *status* and whose *verdict* disagree.

    It answers 200 with a full 3k-row CSV, and the last row is from 2019. A status-only probe
    would file it under ALIVE and the frozen feed would keep serving a dead series. So this
    probe reads the last date out of the payload and grades on **staleness**, which is the
    property that actually decides whether the series is usable.
    """
    t0 = time.perf_counter()
    try:
        resp = requests.get(spec.endpoint, headers={"User-Agent": _UA_BROWSER}, timeout=TIMEOUT)
    except requests.RequestException as exc:
        return _blank(spec, DEAD, f"{type(exc).__name__}: {exc}"[:200])
    ms = int((time.perf_counter() - t0) * 1000)
    if resp.status_code != 200:
        return Result(
            spec.source,
            spec.axis,
            spec.endpoint,
            spec.credential,
            resp.status_code,
            ms,
            _classify(resp.status_code, credential=spec.credential),
            spec.why,
            len(resp.content),
        ).scrub()
    from quant.data.macro.structure import parse_cboe_totalpc

    parsed = parse_cboe_totalpc(resp.text)
    last = parsed["date"].max()
    age_days = (datetime.now(tz=UTC) - last.to_pydatetime()).days
    verdict = ALIVE if age_days <= 10 else ALIVE_STALE
    return Result(
        spec.source,
        spec.axis,
        spec.endpoint,
        spec.credential,
        200,
        ms,
        verdict,
        f"{len(parsed)} rows, last observation {last:%Y-%m-%d} ({age_days}d old)",
        len(resp.content),
    ).scrub()


def _probe_cboe_daily_json(spec: Spec) -> Result:
    """The live per-day replacement for the frozen totalpc.csv. Walks back a few calendar days
    because the most recent weekday may be a holiday and a 404 there says nothing."""
    from datetime import timedelta

    today = datetime.now(tz=UTC).date()
    for back in range(1, 7):
        day = today - timedelta(days=back)
        url = f"{spec.endpoint}/{day:%Y-%m-%d}_daily_options"
        t0 = time.perf_counter()
        try:
            resp = requests.get(url, headers={"User-Agent": _UA_BROWSER}, timeout=TIMEOUT)
        except requests.RequestException as exc:
            return _blank(spec, DEAD, f"{type(exc).__name__}: {exc}"[:200])
        ms = int((time.perf_counter() - t0) * 1000)
        if resp.status_code == 200:
            return Result(
                spec.source,
                spec.axis,
                f"{spec.endpoint}/<YYYY-MM-DD>_daily_options",
                spec.credential,
                200,
                ms,
                ALIVE,
                f"{spec.why} — answered for {day:%Y-%m-%d}",
                len(resp.content),
            ).scrub()
        time.sleep(POLITE_SLEEP)
    return _blank(spec, NOT_FOUND, "no 200 in the last 6 calendar days")


def _probe_reachability(spec: Spec) -> Result:
    """A control arm: does this *organization* answer us at all, whatever it says?

    Used where a 4xx is the informative answer rather than a failure — ``api.stlouisfed.org``
    replies 400 "missing api_key" instantly while ``fred.stlouisfed.org`` and
    ``alfred.stlouisfed.org`` stall until timeout. Grading that 400 as DEAD would file a
    *reachable* host under the same heading as an unreachable one and destroy the only evidence
    separating "FRED is down" from "the CSV hosts refuse this egress IP".
    """
    t0 = time.perf_counter()
    try:
        resp = requests.get(
            spec.endpoint,
            params=spec.params or None,
            headers={"User-Agent": _UA_BROWSER},
            timeout=TIMEOUT,
        )
    except requests.RequestException as exc:
        return Result(
            spec.source,
            spec.axis,
            spec.endpoint,
            spec.credential,
            None,
            int((time.perf_counter() - t0) * 1000),
            DEAD,
            f"{type(exc).__name__}: {exc}"[:250],
        ).scrub()
    ms = int((time.perf_counter() - t0) * 1000)
    verdict = ALIVE if resp.status_code < 500 else DEAD
    return Result(
        spec.source,
        spec.axis,
        spec.endpoint,
        spec.credential,
        resp.status_code,
        ms,
        verdict,
        f"host answered HTTP {resp.status_code} — {spec.why}",
        len(resp.content),
    ).scrub()


def _probe_module(spec: Spec) -> Result:
    """An adapter whose blocker is a python package, not a vendor."""
    import importlib

    mod = spec.params["module"]
    try:
        importlib.import_module(mod)
    except ImportError:
        return _blank(spec, MISSING_DEP, f"`import {mod}` fails in this venv — {spec.why}")
    return _blank(spec, ALIVE, f"`import {mod}` succeeds — {spec.why}")


#: Where each fornax-resident zone lives, asked of the production accessors rather than
#: re-derived here. Two reasons, and the second is the load-bearing one:
#:
#: * a recon that hardcodes the roots drifts from the code it is reconning the moment an env
#:   key or a default changes — it would then confidently report on a directory nothing reads;
#: * ``tests/data/test_layer_discipline.py`` scans research code for raw-zone path literals,
#:   and its prescribed remedy is exactly this: call the accessor, which is the raw zone's one
#:   honest door (``cn_root`` / ``cn_archive_root`` / ``raw_root``).
def _fornax_roots() -> dict[str, Path]:
    from quant.data.cn_ashare import cn_archive_root, cn_root
    from quant.data.raw import raw_root

    archive = cn_archive_root()
    return {
        "raw": raw_root(),
        "cn_stock": cn_root(),
        "npz": archive / "stock_data",
        "eodhd_mirror": archive / "eodhd",
    }


def _probe_fornax_path(spec: Spec) -> Result:
    """A fornax-resident zone. No network: the question is whether the directory exists."""
    root = _fornax_roots()[spec.params["zone"]]
    if root.exists():
        return _blank(spec, ALIVE, f"{root} present — {spec.why}")
    return _blank(spec, UNREACHABLE, f"{root} absent on this host (by design) — {spec.why}")


def _probe_raw_source(spec: Spec) -> Result:
    """Exercise the real ``RawSource`` seam rather than stat'ing a path.

    ``RawUnavailableError`` off-host is the *designed* behaviour (no silent vendor fallback), so
    the probe records it as UNREACHABLE-FROM-CLOUD and treats anything else as the surprise.
    """
    from datetime import datetime as _dt

    from quant.core.symbols import Symbol
    from quant.data.sources.raw_src import RawSource, RawUnavailableError

    try:
        RawSource().fetch_bars(
            Symbol.parse("us.stock.AAPL"),
            start=_dt(2024, 1, 1, tzinfo=UTC),
            end=_dt(2024, 1, 10, tzinfo=UTC),
        )
    except RawUnavailableError as exc:
        return _blank(spec, UNREACHABLE, f"RawUnavailableError (correct off-fornax): {exc}"[:220])
    except Exception as exc:  # any other failure is the finding, not the contract
        return _blank(spec, DEAD, f"unexpected {type(exc).__name__}: {exc}"[:220])
    return _blank(spec, ALIVE, "raw store present and answered")


def _probe_tcp(spec: Spec) -> Result:
    """A localhost gateway (IBKR TWS / IB Gateway). Connection refused is the expected answer."""
    host, port = spec.params["host"], int(spec.params["port"])
    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=3.0):
            pass
    except OSError as exc:
        return Result(
            spec.source,
            spec.axis,
            spec.endpoint,
            spec.credential,
            None,
            int((time.perf_counter() - t0) * 1000),
            UNREACHABLE,
            f"{type(exc).__name__} on {host}:{port} — no gateway in this container; {spec.why}",
        ).scrub()
    return _blank(spec, ALIVE, f"a listener answered on {host}:{port}")


def _probe_ccxt_okx(spec: Spec) -> Result:
    """CCXT's own OKX client, not a hand-rolled URL — the probe must exercise the seam the repo
    actually uses (``crypto.perp``'s only data plane), because the seam is where the failure is.

    ``trust_env`` decides what is being measured. ccxt sets ``Exchange.trust_env = False`` on its
    own ``requests.Session``, so in a proxied environment the session ignores ``HTTPS_PROXY`` and
    every call dies as a bare ``NetworkError`` that reads like the exchange being down. Probing
    both arms separates the two diagnoses: ``trust_env=False`` is what ``CCXTSource`` gets today,
    ``trust_env=True`` is whether OKX itself answers us.
    """
    trust_env = spec.params.get("trust_env") == "1"
    t0 = time.perf_counter()
    try:
        import ccxt

        ex = ccxt.okx({"enableRateLimit": True, "timeout": int(TIMEOUT * 1000)})
        if trust_env:
            ex.session.trust_env = True
        rows = ex.fetch_ohlcv("BTC/USDT", timeframe="1d", limit=3)
    except ImportError:
        return _blank(spec, MISSING_DEP, "`import ccxt` fails in this venv")
    except Exception as exc:  # ccxt raises a wide family of vendor-specific errors
        return _blank(spec, DEAD, f"{type(exc).__name__}: {exc}"[:220])
    ms = int((time.perf_counter() - t0) * 1000)
    last = datetime.fromtimestamp(rows[-1][0] / 1000, tz=UTC) if rows else None
    stamp = f"{last:%Y-%m-%d}" if last else "no rows"
    return Result(
        spec.source,
        spec.axis,
        spec.endpoint,
        spec.credential,
        200,
        ms,
        ALIVE if rows else DEAD,
        f"trust_env={trust_env}: fetch_ohlcv('BTC/USDT','1d') -> {len(rows)} rows, "
        f"last bar opens {stamp}",
    ).scrub()


# --- the registry ---------------------------------------------------------------------------

#: EODHD's 23 documented route families (the qs-08h7 census). One representative call each;
#: the key never leaves ``_http`` and the recorded endpoint is the template.
_EODHD_ROUTES: list[tuple[str, str, dict[str, str], str]] = [
    ("eod", "/eod/AAPL.US", {"from": "2024-01-01"}, "control arm — the baseline cache builder"),
    ("eod_delisted", "/eod/LEH.US", {"from": "2008-01-01"}, "survivorship-free universe"),
    ("intraday", "/intraday/AAPL.US", {"interval": "1h"}, "us.intraday contract"),
    ("div", "/div/AAPL.US", {"from": "2024-01-01"}, "us_dividends contract"),
    ("splits", "/splits/AAPL.US", {"from": "2024-01-01"}, "corporate actions"),
    ("fundamentals", "/fundamentals/AAPL.US", {}, "value/quality axis"),
    ("bulk_fundamentals", "/bulk-fundamentals/US", {"limit": "1"}, "cross-section fundamentals"),
    ("exchanges_list", "/exchanges-list/", {}, "what this key unlocks"),
    ("exchange_symbols", "/exchange-symbol-list/US", {}, "us_symbol_lists contract"),
    ("exchange_symbols_delisted", "/exchange-symbol-list/US", {"delisted": "1"}, "the dead names"),
    ("bulk_last_day", "/eod-bulk-last-day/US", {"limit": "1"}, "eodhd_bulk_eod contract"),
    ("calendar_earnings", "/calendar/earnings", {"from": "2026-01-01"}, "true SUE / PEAD"),
    ("calendar_ipos", "/calendar/ipos", {"from": "2026-01-01"}, "issuance axis"),
    ("calendar_splits", "/calendar/splits", {"from": "2026-01-01"}, "corporate-action audit"),
    ("news", "/news", {"s": "AAPL.US", "limit": "1"}, "us_news contract"),
    ("sentiments", "/sentiments", {"s": "AAPL.US"}, "us_news_sentiment contract"),
    ("insider_transactions", "/insider-transactions", {"code": "AAPL.US", "limit": "1"}, "Form 4"),
    ("short_interest", "/short-interest/AAPL.US", {}, "short axis (else FINRA-only)"),
    ("screener", "/screener", {"limit": "1"}, "universe construction"),
    ("technical", "/technical/AAPL.US", {"function": "sma", "period": "50"}, "vendor indicators"),
    ("macro_indicator", "/macro-indicator/USA", {"indicator": "gdp_current_usd"}, "macro axis"),
    ("options_legacy", "/options/AAPL.US", {}, "OPTIONS — the blocked vol-selling axis"),
    (
        "options_marketplace",
        "/mp/unicornbay/options/eod",
        {"filter[underlying_symbol]": "AAPL", "page[limit]": "1"},
        "OPTIONS — current marketplace route",
    ),
]


def _eodhd_specs() -> list[Spec]:
    return [
        Spec(
            key=f"eodhd.{name}",
            source="EODHD",
            axis="us.stock / fx.spot / crypto.spot / options / macro",
            endpoint=f"https://eodhd.com/api{route}",
            credential="EODHD_API_KEY",
            params={**params, "fmt": "json"},
            why=why,
        )
        for name, route, params, why in _EODHD_ROUTES
    ]


def build_specs() -> list[Spec]:
    """Every source this repo can reach, in one list. Order groups by axis for the report."""
    specs: list[Spec] = []
    specs += _eodhd_specs()

    # --- bars: keyless / opt-in vendors -----------------------------------------------------
    specs += [
        Spec(
            key="yahoo.chart_equity",
            source="YahooChartSource",
            axis="us.stock (opt-in, --source yahoo)",
            endpoint="https://query1.finance.yahoo.com/v8/finance/chart/AAPL",
            params={"range": "5d", "interval": "1d"},
            why="the only keyless US equity bars path off fornax",
        ),
        Spec(
            key="yahoo.chart_fx",
            source="YahooChartSource",
            axis="fx.spot (11 research scripts, qs-sbws)",
            endpoint="https://query1.finance.yahoo.com/v8/finance/chart/EURUSD=X",
            params={"range": "5d", "interval": "1d"},
            why="reachable, but qs-sbws rules it unusable for FX return research",
        ),
        Spec(
            key="yahoo.macro_vix",
            source="YahooMacroSource",
            axis="macro (VIX/DXY/^TNX fallback)",
            endpoint="https://query1.finance.yahoo.com/v8/finance/chart/^VIX",
            params={"range": "5d", "interval": "1d"},
            why="last leg of the default macro composite chain",
        ),
        Spec(
            key="ccxt.okx",
            source="CCXTSource (as the repo constructs it)",
            axis="crypto.perp (sole data plane) / crypto.spot opt-in",
            endpoint="ccxt.okx public REST",
            why="crypto.perp has no raw/EODHD spot-priced series",
            run=_probe_ccxt_okx,
        ),
        Spec(
            key="ccxt.okx_trust_env",
            source="ccxt.okx with session.trust_env=True (control arm)",
            axis="crypto.perp / crypto.spot",
            endpoint="ccxt.okx public REST",
            params={"trust_env": "1"},
            why="isolates 'ccxt ignores HTTPS_PROXY' from 'the exchange is down'",
            run=_probe_ccxt_okx,
        ),
        Spec(
            key="stockanalysis.history",
            source="StockAnalysisSource",
            axis="us.stock incl. delisted",
            endpoint="https://stockanalysis.com/api/symbol/s/AAPL/history",
            params={"range": "1M", "period": "Daily"},
            why="the keyless delisted-inclusive US bars path (post-IPO cohorts)",
        ),
        Spec(
            key="stockanalysis.ipos",
            source="StockAnalysisIPOSource",
            axis="us.ipo (us_ipo contract)",
            endpoint="https://stockanalysis.com/ipos/2024/__data.json",
            why="IPO calendar, pit=partial",
        ),
        Spec(
            key="gecko.networks",
            source="GeckoTerminalSource",
            axis="crypto DEX pools (stub, unregistered)",
            endpoint="https://api.geckoterminal.com/api/v2/networks",
            why="qs-dhj evaluation stub, not SoT",
        ),
        Spec(
            key="histdata.year_page",
            source="HistDataQuoteSource",
            axis="fx.spot tick/quote (qs-m8ez second source)",
            endpoint="https://www.histdata.com/download-free-forex-data/",
            params={"/ascii/tick-data-quotes/eurusd/2024": ""},
            why="the FX second source qs-sbws routes new work to",
        ),
    ]

    # --- macro -------------------------------------------------------------------------------
    specs += [
        Spec(
            key="fred.csv_dgs10",
            source="FredCsvMacroSource",
            axis="macro rates (UST curve, SOFR/EFFR, WALCL...)",
            endpoint="https://fred.stlouisfed.org/graph/fredgraph.csv",
            params={"id": "DGS10"},
            headers={"User-Agent": "quant-research"},
            why="keyless FRED — the macroflow backbone",
        ),
        Spec(
            key="fred.csv_interbank",
            source="FredCsvMacroSource",
            axis="macro rates (SR_* G10 short end, qs-jmcq)",
            endpoint="https://fred.stlouisfed.org/graph/fredgraph.csv",
            params={"id": "IR3TIB01EZM156N"},
            headers={"User-Agent": "quant-research"},
            why="the EUR leg of the FX financing differential qs-jmcq needs",
        ),
        Spec(
            key="fred.api_host_control",
            source="(control arm) api.stlouisfed.org",
            axis="macro — separates 'FRED blocks this host' from 'that path is broken'",
            endpoint="https://api.stlouisfed.org/fred/series",
            params={"series_id": "DGS10"},
            why="400 (missing api_key) proves the org answers us; the keyless CSV hosts stall",
            run=_probe_reachability,
        ),
        Spec(
            key="alfred.vintage",
            source="AlfredVintageSource",
            axis="macro PIT vintages (macro_vintage contract)",
            endpoint="https://alfred.stlouisfed.org/graph/alfredgraph.csv",
            params={"id": "UNRATE", "vintage_date": "2020-06-01"},
            why="the only PIT-correct macro path in the repo",
        ),
        Spec(
            key="cboe.index_vix3m",
            source="CBOEIndexSource",
            axis="macro vol term structure (VIX9D/3M/6M/VVIX)",
            endpoint="https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX3M_History.csv",
            why="free deep vol term structure",
        ),
        Spec(
            key="cboe.totalpc",
            source="CBOEVolumeSource",
            axis="macro structure (PCR_TOTAL, CBOE_OPT_VOL, US_DERIV_SPOT_VOL_RATIO)",
            endpoint="https://cdn.cboe.com/resources/options/volume_and_call_put_ratios/totalpc.csv",
            why="graded on staleness, not status — see the probe docstring",
            run=_probe_cboe_totalpc,
        ),
        Spec(
            key="cboe.daily_json",
            source="(unwired) CBOE daily market_statistics",
            axis="macro structure — the live replacement for totalpc.csv",
            endpoint="https://cdn.cboe.com/data/us/options/market_statistics/daily",
            why="parse_cboe_daily_options exists but no source calls it",
            run=_probe_cboe_daily_json,
        ),
        Spec(
            key="cme.equity_volume",
            source="CMEVolumeSource",
            axis="macro structure (CME_ES_VOL)",
            endpoint="https://www.cmegroup.com/market-data/volume-open-interest/equity-volume.csv",
            why="the CME leg of US_DERIV_SPOT_VOL_RATIO",
        ),
        Spec(
            key="deribit.dvol",
            source="DeribitVolSource",
            axis="macro crypto vol (DVOL_BTC / DVOL_ETH)",
            endpoint="https://www.deribit.com/api/v2/public/get_volatility_index_data",
            params={
                "currency": "BTC",
                "resolution": "43200",
                "start_timestamp": "1750000000000",
                "end_timestamp": "1755000000000",
            },
            why="the crypto VIX",
        ),
        Spec(
            key="deribit.funding",
            source="quant.data.funding.deribit",
            axis="crypto.perp funding",
            endpoint="https://www.deribit.com/api/v2/public/get_funding_rate_history",
            params={
                "instrument_name": "BTC-PERPETUAL",
                "start_timestamp": "1750000000000",
                "end_timestamp": "1750086400000",
            },
            why="funding panel leg",
        ),
        Spec(
            key="deribit.options_chain",
            source="quant.data.options.deribit_chain",
            axis="crypto.option (the only options chain we can reach)",
            endpoint="https://www.deribit.com/api/v2/public/get_instruments",
            params={"currency": "BTC", "kind": "option"},
            why="qs-knh4: live chain, but the archive is a 7-day snapshot",
        ),
        Spec(
            key="defillama.stablecoins",
            source="DefiLlamaStablecoinSource",
            axis="macro crypto liquidity",
            endpoint="https://stablecoins.llama.fi/stablecoincharts/all",
            why="stablecoin aggregate",
        ),
        Spec(
            key="dbnomics.ecb_m1",
            source="DBnomicsSource",
            axis="macro money (M1_EA / M2_EA / *_CN / M2_JP)",
            endpoint=(
                "https://api.db.nomics.world/v22/series/ECB/BSI/M.U2.Y.V.M10.X.1.U2.2300.Z01.E"
            ),
            params={"observations": "1"},
            why="ECB / NBS / IMF mirror",
        ),
        Spec(
            key="eastmoney.money_supply",
            source="EastmoneyMacroSource",
            axis="macro money CN (M0/M1/M2_CN)",
            endpoint="https://datacenter-web.eastmoney.com/api/data/v1/get",
            params={
                "reportName": "RPT_ECONOMY_CURRENCY_SUPPLY",
                "columns": "ALL",
                "pageSize": "1",
                "pageNumber": "1",
            },
            headers={"User-Agent": "Mozilla/5.0 (quant-research)"},
            why="CN money supply primary",
        ),
        Spec(
            key="okx.rubik_stat",
            source="OKXContractStatSource",
            axis="macro crypto structure (okx_stat)",
            endpoint="https://www.okx.com/api/v5/rubik/stat/contracts/open-interest-volume",
            params={"ccy": "BTC", "period": "1D"},
            why="OI/volume regime feature",
        ),
        Spec(
            key="okx.candles",
            source="OKXStructureSource",
            axis="macro crypto structure (CRYPTO_PERP_SPOT_VOL_RATIO)",
            endpoint="https://www.okx.com/api/v5/market/candles",
            params={"instId": "BTC-USDT-SWAP", "bar": "1M", "limit": "3"},
            why="perp/spot quote-volume ratio",
        ),
        Spec(
            key="polymarket.gamma",
            source="PolymarketSource / PolymarketFedSource",
            axis="polymarket.binary + macro prediction",
            endpoint="https://gamma-api.polymarket.com/events",
            params={"limit": "1", "closed": "false"},
            headers={"User-Agent": "Mozilla/5.0 (quant-research)"},
            why="event-market probability bars",
        ),
        Spec(
            key="polymarket.clob",
            source="quant.data.polymarket.api",
            axis="polymarket.binary price history",
            endpoint="https://clob.polymarket.com/markets",
            params={},
            why="price-history leg",
        ),
        Spec(
            key="altme.fng",
            source="AlternativeMeCryptoFngSource",
            axis="sentiment (crypto fear & greed)",
            endpoint="https://api.alternative.me/fng/",
            params={"limit": "2"},
            why="the only wired SentimentSource",
        ),
    ]

    # --- fundamentals / events / flows -------------------------------------------------------
    specs += [
        Spec(
            key="edgar.company_tickers",
            source="EdgarFundamentalSource",
            axis="us fundamentals PIT (us_edgar_fundamentals)",
            endpoint="https://www.sec.gov/files/company_tickers.json",
            headers={"User-Agent": _UA_SEC},
            why="the PIT fundamentals backbone (qs-y58 says PIT production stays here)",
        ),
        Spec(
            key="edgar.companyfacts",
            source="EdgarFundamentalSource",
            axis="us fundamentals PIT",
            endpoint="https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json",
            headers={"User-Agent": _UA_SEC},
            method="HEAD",
            why="XBRL companyfacts (AAPL)",
        ),
        Spec(
            key="edgar.form_idx",
            source="SecIssuanceSource",
            axis="us issuance (us_issuance)",
            endpoint="https://www.sec.gov/Archives/edgar/full-index/2024/QTR1/form.idx",
            headers={"User-Agent": _UA_SEC},
            method="HEAD",
            why="issuance axis",
        ),
        Spec(
            key="edgar.form4_zip",
            source="SecForm4Source",
            axis="us insider (us_insider_form4)",
            endpoint="https://www.sec.gov/files/structureddata/data/insider-transactions-data-sets/2024q1_form345.zip",
            headers={"User-Agent": _UA_SEC},
            method="HEAD",
            why="Form 4 quarterly TSVs",
        ),
        Spec(
            key="edgar.dera_fsds",
            source="quant.data.fundamentals.bulk",
            axis="us fundamentals bulk",
            endpoint="https://www.sec.gov/files/dera/data/financial-statement-data-sets/2024q1.zip",
            headers={"User-Agent": _UA_SEC},
            method="HEAD",
            why="DERA financial statement data sets",
        ),
        Spec(
            key="finra.regsho",
            source="quant.data.shortdata.finra",
            axis="us short volume (us_short_volume)",
            endpoint="https://cdn.finra.org/equity/regsho/daily/CNMSshvol20240102.txt",
            why="daily short volume",
        ),
        Spec(
            key="finra.short_interest_partitions",
            source="quant.data.shortdata.finra",
            axis="us short interest (us_short_interest)",
            endpoint=(
                "https://api.finra.org/partitions/group/otcMarket/name/consolidatedShortInterest"
            ),
            why="bi-monthly consolidated short interest",
        ),
        Spec(
            key="cftc.cot",
            source="quant.data.cot",
            axis="futures positioning (cftc_cot)",
            endpoint="https://publicreporting.cftc.gov/resource/6dca-aqww.json",
            params={"$limit": "1"},
            why="COT positioning",
        ),
        Spec(
            key="kenfrench.factors",
            source="KenFrenchSource",
            axis="factor returns (FactorReturnStore)",
            endpoint=(
                "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/"
                "F-F_Research_Data_Factors_CSV.zip"
            ),
            method="HEAD",
            why="the free factor-return benchmark, 1926->",
        ),
        Spec(
            key="jkp.factors",
            source="JKPFactorSource",
            axis="factor returns (global)",
            endpoint="https://jkpfactors.s3.amazonaws.com/",
            params={"list-type": "2", "prefix": "analysis/", "max-keys": "1"},
            why="JKP global factor data — entitlement-gated",
        ),
        Spec(
            key="binance_vision.funding",
            source="quant.data.funding.binance_vision",
            axis="crypto funding (crypto_funding)",
            endpoint=(
                "https://data.binance.vision/data/futures/um/monthly/fundingRate/"
                "BTCUSDT/BTCUSDT-fundingRate-2024-01.zip"
            ),
            method="HEAD",
            why="funding-rate archive",
        ),
    ]

    # --- fornax-resident zones and localhost gateways ---------------------------------------
    specs += [
        Spec(
            key="raw.us_stock",
            source="RawSource (registry default: us.stock / fx.spot / crypto.spot)",
            axis="us.stock / fx.spot / crypto.spot — the declared SoT",
            endpoint="fornax raw store (quant.data.raw.raw_root())",
            why="ohlcv_panels and every default bars read land here",
            run=_probe_raw_source,
        ),
        Spec(
            key="raw.root_dir",
            source="quant.data.raw",
            axis="raw zone root",
            endpoint="quant.data.raw.raw_root()",
            params={"zone": "raw"},
            why="raw/<vendor>/ adapters read from here",
            run=_probe_fornax_path,
        ),
        Spec(
            key="jqdata.cn_stock",
            source="CNStockSource (registry default: cn.stock)",
            axis="cn.stock",
            endpoint="quant.data.cn_ashare.cn_root()",
            params={"zone": "cn_stock"},
            why="licensed jqdata parquet, frozen at 2026-06-26 per SplicedCnSource",
            run=_probe_fornax_path,
        ),
        Spec(
            key="npz.matrices",
            source="NpzMatrixSource",
            axis="global equity / fx / crypto npz panels (crossasset contracts)",
            endpoint="cn_archive_root()/stock_data (+ fx_data / crypto_data)",
            params={"zone": "npz"},
            why="qs-22e7: survivorship-heavy, 64 years zero delistings",
            run=_probe_fornax_path,
        ),
        Spec(
            key="eodhd_shared.mirror",
            source="xch shared EODHD mirror (PR #710, read-only)",
            axis="us options / fundamentals / earnings / bonds / global eod",
            endpoint="cn_archive_root()/eodhd",
            params={"zone": "eodhd_mirror"},
            why="PR #710's 13 contracts live here; unverified-from-here",
            run=_probe_fornax_path,
        ),
        Spec(
            key="ibkr.gateway_4001",
            source="IBSource",
            axis="us equity / futures / fx bars via IB",
            endpoint="tcp://127.0.0.1:4001 (IB Gateway)",
            params={"host": "127.0.0.1", "port": "4001"},
            why="qs-3mad archive is 2.85y; qs-knh4 blocker is the OPRA subscription",
            run=_probe_tcp,
        ),
        Spec(
            key="ibkr.tws_7497",
            source="IBSource",
            axis="us equity / futures / fx bars via IB",
            endpoint="tcp://127.0.0.1:7497 (TWS paper)",
            params={"host": "127.0.0.1", "port": "7497"},
            why="same gateway, paper port",
            run=_probe_tcp,
        ),
    ]

    # --- adapters blocked by a missing python package ----------------------------------------
    specs += [
        Spec(
            key="dep.openbb",
            source="OpenBBSource / OpenBBFundamentalSource / OpenBBMacroSource",
            axis="us equity + fundamentals + macro (openbb_* contracts)",
            endpoint="python package `openbb` (isolated venv per docs)",
            params={"module": "openbb"},
            why="qs-y58's proposed cheaper path to fundamentals",
            run=_probe_module,
        ),
        Spec(
            key="dep.akshare",
            source="AksharedCNSource / SplicedCnSource tail",
            axis="cn.stock fresh tail (cn_akshare_increment)",
            endpoint="python package `akshare`",
            params={"module": "akshare"},
            why="the only thing that thaws the frozen jqdata skeleton",
            run=_probe_module,
        ),
        Spec(
            key="dep.pytrends",
            source="PytrendsSource",
            axis="us search trends (us_search_trends)",
            endpoint="python package `pytrends`",
            params={"module": "pytrends"},
            why="search-trends axis",
            run=_probe_module,
        ),
        Spec(
            key="dep.jqdatasdk",
            source="jqdata live SDK",
            axis="cn.stock live",
            endpoint="python package `jqdatasdk`",
            params={"module": "jqdatasdk"},
            why="only the on-disk parquet is used; the SDK is not installed",
            run=_probe_module,
        ),
        Spec(
            key="dep.vollib",
            source="quant.data.options.black_scholes (qs-o5l1 Jaeckel inversion)",
            axis="options implied vol",
            endpoint="python package `py_vollib`",
            params={"module": "py_vollib"},
            why="qs-d8im / qs-t0mh both reason about the vollib inversion",
            run=_probe_module,
        ),
    ]
    return specs


# --- driver -------------------------------------------------------------------------------


def run(specs: list[Spec]) -> list[Result]:
    results: list[Result] = []
    for i, spec in enumerate(specs, 1):
        probe = spec.run or _http
        print(f"[{i:>2}/{len(specs)}] {spec.key} ...", flush=True)
        res = probe(spec)
        print(f"        -> {res.verdict} ({res.http_status}) {res.latency_ms}ms", flush=True)
        results.append(res)
        time.sleep(POLITE_SLEEP)
    return results


def to_markdown(results: list[Result], generated: str) -> str:
    counts: dict[str, int] = {}
    for r in results:
        counts[r.verdict] = counts.get(r.verdict, 0) + 1
    lines = [
        "# Data-source live probe",
        "",
        f"Generated `{generated}` by `research/data_recon/probe_sources.py` from an isolated",
        "cloud container (fornax not reachable). Read-only, one tiny request per source.",
        "",
        "## Verdict counts",
        "",
        "| verdict | n |",
        "| --- | ---: |",
    ]
    lines += [f"| `{k}` | {v} |" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])]
    lines += [
        "",
        "## Per-source",
        "",
        "| source | axis | endpoint | cred | status | ms | verdict | note |",
        "| --- | --- | --- | --- | ---: | ---: | --- | --- |",
    ]
    for r in results:
        lines.append(
            f"| {r.source} | {r.axis} | `{r.endpoint}` | {r.credential} | "
            f"{r.http_status if r.http_status is not None else '—'} | "
            f"{r.latency_ms if r.latency_ms is not None else '—'} | "
            f"**{r.verdict}** | {r.note} |"
        )
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--only", default="", help="comma-separated key prefixes to probe")
    ap.add_argument("--list", action="store_true", help="print the probe keys and exit")
    args = ap.parse_args()

    specs = build_specs()
    if args.list:
        for s in specs:
            print(f"{s.key:<38} {s.source}")
        return
    if args.only:
        wanted = tuple(p.strip() for p in args.only.split(",") if p.strip())
        specs = [s for s in specs if s.key.startswith(wanted)]

    generated = datetime.now(tz=UTC).isoformat()
    results = run(specs)
    payload: dict[str, Any] = {
        "generated": generated,
        "host": "isolated cloud container — fornax not reachable (no ssh, no raw store)",
        "n_probes": len(results),
        "results": [asdict(r) for r in results],
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    OUT_MD.write_text(to_markdown(results, generated))
    print(f"\nwrote {OUT_JSON} and {OUT_MD}")


if __name__ == "__main__":
    main()
