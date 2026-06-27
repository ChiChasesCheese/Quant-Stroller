"""Universe definition + cache-first loader + data-quality audit for the
Betting-Against-Beta (BAB) study.

Cross-sectional factors need breadth, so we expand the committed ``market_data/``
baseline (25 US equity/ETF series) to a basket of liquid US large/mid-cap single
names. Loading goes through ``load_bars(..., store=CsvBarStore())`` so anything
already in ``market_data/`` is served zero-network and only missing names/ranges
hit Yahoo; the new CSVs are committed on this branch.

SPY is the market proxy for beta estimation (already in the baseline).

Run directly to (re)fetch the universe and print the audit receipts::

    uv run python research/bab_universe.py
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.ingest import load_bars
from quant.data.quality import audit_universe
from quant.data.storage.csv_store import CsvBarStore

# Market proxy for beta regressions (in baseline already).
BENCHMARK = "us.stock.SPY"

# ~70 liquid US large/mid-cap single names spanning the beta spectrum:
# low-beta defensives (staples/utilities/healthcare) through high-beta
# cyclicals/tech. Beta DISPERSION is what BAB monetises, so the basket is
# deliberately built across sectors rather than picking a style. Tickers are
# current S&P-100-ish constituents → survivorship caveat handled in the note.
UNIVERSE: tuple[str, ...] = (
    # Mega-cap tech / comms (high beta)
    "AAPL",
    "MSFT",
    "NVDA",
    "GOOGL",
    "AMZN",
    "META",
    "ORCL",
    "CSCO",
    "INTC",
    "QCOM",
    "TXN",
    "IBM",
    "ADBE",
    "CRM",
    "AMD",
    # Financials (high beta)
    "JPM",
    "BAC",
    "WFC",
    "C",
    "GS",
    "MS",
    "AXP",
    "USB",
    "PNC",
    "SCHW",
    # Consumer discretionary
    "HD",
    "LOW",
    "NKE",
    "SBUX",
    "MCD",
    "DIS",
    "TGT",
    "TJX",
    # Industrials
    "CAT",
    "BA",
    "HON",
    "MMM",
    "GE",
    "UNP",
    "UPS",
    "DE",
    "EMR",
    # Energy (cyclical)
    "XOM",
    "CVX",
    "COP",
    "SLB",
    "OXY",
    # Healthcare (mixed/defensive)
    "JNJ",
    "PFE",
    "MRK",
    "ABT",
    "TMO",
    "BMY",
    "AMGN",
    "MDT",
    "GILD",
    # Consumer staples (low beta)
    "PG",
    "KO",
    "PEP",
    "WMT",
    "CL",
    "MO",
    "MDLZ",
    "KMB",
    # Utilities / telecom (low beta)
    "SO",
    "DUK",
    "NEE",
    "D",
    "VZ",
    "T",
)


def _sym(code: str) -> Symbol:
    return Symbol.parse(code if code.startswith("us.stock.") else f"us.stock.{code}")


# Last COMPLETE trading session used for analysis. Yahoo's bar for the current
# day is an incomplete intraday print whose OHLC can be internally inconsistent
# (low>open etc.) and fails ohlc_sanity — so we cap the study at the last closed
# session rather than dropping otherwise-clean symbols over a partial bar.
ANALYSIS_END = "2026-06-25"


def load_universe(
    start: str = "2004-01-01",
    end: str | None = ANALYSIS_END,
    include_benchmark: bool = True,
) -> dict[str, pd.DataFrame]:
    """Return ``{symbol_str: bars}`` for the BAB basket (+ benchmark), cache-first."""
    store = CsvBarStore()
    s = datetime.fromisoformat(start).replace(tzinfo=UTC)
    e = datetime.now(tz=UTC) if end is None else datetime.fromisoformat(end).replace(tzinfo=UTC)
    codes = list(UNIVERSE)
    if include_benchmark:
        codes = [BENCHMARK.split(".")[-1], *codes]
    frames: dict[str, pd.DataFrame] = {}
    for code in codes:
        sym = _sym(code)
        df = load_bars(sym, start=s, end=e, store=store)
        frames[str(sym)] = df.reset_index(drop=True)
    return frames


def audit(
    frames: dict[str, pd.DataFrame],
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Run audit_bars on every series + audit_universe on the basket.

    Returns (per_symbol_receipts, universe_checks) as JSON-able dicts and raises
    on any FAIL (per routine: a FAIL = unusable data).
    """
    reports, uni = audit_universe(frames)
    receipts = [r.to_dict() for r in reports]
    fails = [r for r in receipts if not r["ok"]]
    if fails:
        names = [r["symbol"] for r in fails]
        raise RuntimeError(f"data-quality FAIL for: {names}")
    uni_checks = [
        {"name": c.name, "severity": c.severity.value, "message": c.message, **c.detail}
        for c in uni
    ]
    return receipts, uni_checks


def main() -> None:
    import json

    frames = load_universe()
    receipts, uni_checks = audit(frames)
    worst = {r["symbol"]: r["worst"] for r in receipts}
    print(f"loaded {len(frames)} series (incl. benchmark SPY)")
    print("worst severity per symbol:")
    print(json.dumps(worst))
    print("\nuniverse checks:")
    print(json.dumps(uni_checks, indent=2))
    out = {"per_symbol": receipts, "universe": uni_checks}
    Path(__file__).resolve().parent.joinpath("bab_audit.json").write_text(json.dumps(out, indent=2))
    print("\nfull receipts → research/bab_audit.json")


if __name__ == "__main__":
    main()
