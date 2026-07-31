"""What does our EODHD key actually unlock? — measured endpoint by endpoint.

    uv run python research/eodhd_capability_probe.py

The repo talks to exactly two EODHD routes (``/api/eod`` and ``/api/intraday``) plus the macro
indicator route. Everything else the vendor publishes — fundamentals, dividends, splits, the
exchange symbol lists, earnings calendars, news, sentiment, insider transactions, short interest,
screener, bulk downloads and **options** — has never been asked for on this key. The plan notes
say the $29.99 tier does not cover them, but a plan note is not a measurement, and one of those
routes matters more than all the others: **options are the blocked axis**, the single premium class
documented in the Sharpe range a 20% target needs.

The IBKR round established the discipline this follows. A failure is not a capability verdict until
its *reason* is known, and the reasons are distinguishable from the response:

* **HTTP 401/403** — the key is not entitled. A purchase decision, not a research finding;
* **HTTP 402** — explicitly "payment required" on some routes;
* **HTTP 404** — the route or the symbol does not exist. Could still be my request;
* **HTTP 200 with an empty body** — entitled, route exists, no data for *this* request. Almost
  always my parameters;
* **HTTP 200 with data** — available; then the only question left is the span, which is what
  decides whether it can carry a verdict at all.

So every probe records the status, the reason class, and — where data comes back — the shape and
the date span, because the span is the currency everything here is priced in.

The key is read from ``settings().eodhd_api_key`` and **never printed**; the probe reports only
whether a route answered.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import requests

from quant.config import settings

OUT_JSON = Path("research/eodhd_capability_probe.json")
BASE = "https://eodhd.com/api"
TIMEOUT = 30

#: One representative call per documented route family. ``why`` states what the campaign would do
#: with it, so a route that answers but is useless here is still recorded as useless.
PROBES: list[tuple[str, str, dict[str, Any], str]] = [
    ("eod_daily", "/eod/AAPL.US", {"from": "1990-01-01"}, "the baseline we already use — control"),
    ("eod_delisted", "/eod/LEH.US", {"from": "1990-01-01"}, "survivorship-free universe"),
    ("intraday_1m", "/intraday/AAPL.US", {"interval": "1m"}, "already used; span is the question"),
    (
        "dividends",
        "/div/AAPL.US",
        {"from": "1990-01-01"},
        "total-return construction, independent of adjusted_close",
    ),
    ("splits", "/splits/AAPL.US", {"from": "1990-01-01"}, "split-correcting the raw close"),
    ("fundamentals", "/fundamentals/AAPL.US", {}, "PIT-ish alternative to EDGAR"),
    (
        "bulk_fundamentals",
        "/bulk-fundamentals/US",
        {"limit": "5"},
        "cross-section of fundamentals in one call",
    ),
    ("exchanges_list", "/exchanges-list/", {}, "what markets exist on this key"),
    ("exchange_symbols", "/exchange-symbol-list/US", {}, "the tradable universe, incl. delisted"),
    (
        "exchange_symbols_delisted",
        "/exchange-symbol-list/US",
        {"delisted": "1"},
        "survivorship: the dead names",
    ),
    (
        "calendar_earnings",
        "/calendar/earnings",
        {"from": "2026-01-01", "to": "2026-03-01"},
        "event studies with a real announcement date",
    ),
    (
        "calendar_ipos",
        "/calendar/ipos",
        {"from": "2026-01-01", "to": "2026-03-01"},
        "issuance axis",
    ),
    (
        "calendar_splits",
        "/calendar/splits",
        {"from": "2026-01-01", "to": "2026-03-01"},
        "corporate-action audit",
    ),
    ("news", "/news", {"s": "AAPL.US", "limit": "5"}, "sentiment axis (previously key-blocked)"),
    ("sentiments", "/sentiments", {"s": "AAPL.US"}, "aggregated sentiment"),
    (
        "insider_transactions",
        "/insider-transactions",
        {"code": "AAPL.US", "limit": "5"},
        "Form 4 without scraping EDGAR",
    ),
    ("short_interest", "/short-interest/AAPL.US", {}, "the short axis, currently FINRA-only"),
    (
        "screener",
        "/screener",
        {"limit": "5", "sort": "market_capitalization.desc"},
        "universe construction",
    ),
    (
        "technical",
        "/technical/AAPL.US",
        {"function": "sma", "period": "50"},
        "vendor indicators — low value, cheap to check",
    ),
    ("macro_indicator", "/macro-indicator/USA", {"indicator": "gdp_current_usd"}, "macro axis"),
    # --- the one that matters ---------------------------------------------------------------
    ("options_legacy", "/options/AAPL.US", {}, "OPTIONS: the blocked vol-selling axis"),
    (
        "options_marketplace",
        "/mp/unicornbay/options/eod",
        {"filter[underlying_symbol]": "AAPL", "page[limit]": "5"},
        "OPTIONS: the current marketplace route",
    ),
    (
        "options_contracts",
        "/mp/unicornbay/options/contracts",
        {"filter[underlying_symbol]": "AAPL", "page[limit]": "5"},
        "OPTIONS: contract enumeration",
    ),
]


@dataclass
class Probe:
    name: str
    route: str
    why: str
    status: int | None = None
    reason: str = ""
    n_records: int | None = None
    span: str = ""
    sample_keys: list[str] = field(default_factory=list)
    note: str = ""


def classify(status: int | None, body: Any, text: str) -> str:
    """Turn a response into the reason class that decides what to do about it."""
    if status is None:
        return "network error"
    if status in (401, 403):
        return "NOT ENTITLED (key lacks this route)"
    if status == 402:
        return "NOT ENTITLED (payment required)"
    if status == 404:
        return "route or symbol not found"
    if status == 422:
        return "bad request (my parameters)"
    if status == 429:
        return "rate limited — retry, not a verdict"
    if status != 200:
        return f"HTTP {status}: {text[:80]}"
    if body is None:
        return "200 but unparseable body"
    if isinstance(body, list | dict) and len(body) == 0:
        return "200 but EMPTY (entitled; my parameters or no data for this request)"
    return "OK"


def span_of(body: Any) -> str:
    """Best-effort date span, because span is what decides whether a source can carry a verdict."""
    rows = body if isinstance(body, list) else body.get("data") if isinstance(body, dict) else None
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        return ""
    for key in ("date", "Date", "report_date", "tradetime", "exp_date", "timestamp"):
        vals = [r.get(key) for r in rows if isinstance(r, dict) and r.get(key)]
        if vals:
            return f"{min(map(str, vals))} .. {max(map(str, vals))}"
    # marketplace routes nest the fields under "attributes"
    attrs = [r.get("attributes") for r in rows if isinstance(r.get("attributes"), dict)]
    for key in ("tradetime", "exp_date", "date"):
        vals = [a.get(key) for a in attrs if a.get(key)]
        if vals:
            return f"{min(map(str, vals))} .. {max(map(str, vals))}"
    return ""


def main() -> None:
    key = settings().eodhd_api_key
    if not key:
        raise SystemExit("EODHD_API_KEY is not set — nothing to probe")
    print(f"probing {len(PROBES)} EODHD routes (key present, never printed)\n")
    print(f"{'probe':28} {'HTTP':>5} {'n':>6}  reason / span")

    results: list[Probe] = []
    for name, route, params, why in PROBES:
        p = Probe(name=name, route=route, why=why)
        try:
            r = requests.get(
                f"{BASE}{route}",
                params={**params, "api_token": key, "fmt": "json"},
                timeout=TIMEOUT,
            )
            p.status = r.status_code
            try:
                body = r.json()
            except ValueError:
                body = None
            p.reason = classify(r.status_code, body, r.text)
            if p.reason == "OK":
                rows = body if isinstance(body, list) else body.get("data", body)
                p.n_records = len(rows) if isinstance(rows, list | dict) else None
                p.span = span_of(body)
                first = rows[0] if isinstance(rows, list) and rows else rows
                if isinstance(first, dict):
                    p.sample_keys = sorted(first)[:12]
        except requests.RequestException as exc:
            p.reason = f"network error: {type(exc).__name__}"
        results.append(p)
        n = "-" if p.n_records is None else str(p.n_records)
        print(
            f"{name:28} {p.status or '-'!s:>5} {n:>6}  {p.reason}{('  ' + p.span) if p.span else ''}"
        )

    ok = [p for p in results if p.reason == "OK"]
    blocked = [p for p in results if "NOT ENTITLED" in p.reason]
    empty = [p for p in results if "EMPTY" in p.reason]
    other = [p for p in results if p not in ok and p not in blocked and p not in empty]

    print(f"\n{len(ok)}/{len(results)} routes answered with data")
    print(f"{len(blocked)} are NOT ENTITLED — a purchase decision, not a research finding:")
    for p in blocked:
        print(f"    {p.name:26} {p.why}")
    if empty:
        print(f"{len(empty)} answered 200 but EMPTY — entitled, so re-ask with better parameters:")
        for p in empty:
            print(f"    {p.name:26} {p.route}")
    if other:
        print(f"{len(other)} other:")
        for p in other:
            print(f"    {p.name:26} {p.reason}")

    OUT_JSON.write_text(
        json.dumps(
            {"generated": datetime.now(tz=UTC).isoformat(), "probes": [asdict(p) for p in results]},
            indent=2,
            default=str,
        )
    )
    print(f"\nwrote {OUT_JSON}")


if __name__ == "__main__":
    main()
