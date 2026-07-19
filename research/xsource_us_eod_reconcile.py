"""US EOD cross-source reconciliation — catch vendor adjustment bugs (MO/WMT class).

Thin driver over the reconciliation engine (:func:`quant.data.reconcile.reconcile_domain`):
domain = US EOD, canonical = **EODHD** (spinoff-correct adjusted_close), corroborator = the
independent **Yahoo** (auto_adjust). Reconciled on close-to-close returns (adjustment-aware), so
a divergence cluster at ex-div / split / spinoff dates = one vendor's adjustment is wrong — the
MO Kraft/PMI spinoff pollution. `yfinance`/`yahoo_chart` share the Yahoo backend (not
independent); FMP via the OpenBB isolated venv is the natural third tie-breaker (qs-m74.2).
Best-practice same-domain cross-validation: **EODHD** (canonical, spinoff-correct adjusted_close)
vs **Yahoo** (independent), both on the *adjusted* basis, compared on close-to-close **returns**
via :func:`quant.data.health.cross_source_reconcile`. A cluster of divergent returns at
ex-div / split / spinoff dates means one vendor's adjustment is wrong — the MO Kraft/PMI spinoff
and WMT 2024 3:1 split pollution documented in the EODHD access notes. `yfinance` and
`yahoo_chart` share the Yahoo backend so they are NOT independent; EODHD is the genuinely
independent second source that catches Yahoo's pollution. (FMP via the OpenBB isolated venv is
the natural third tie-breaker — a follow-up.)

Run:  EODHD_API_KEY=... PYTHONPATH=src python research/xsource_us_eod_reconcile.py

2026-07-19 result (12 names, 2005-2026): 10/12 corr 1.00000 / 0 divergent (EODHD↔Yahoo agree);
MO FAIL corr 0.99248 / 13 divergent (Kraft/PMI spinoff — EODHD correct, Yahoo phantom), NVDA
minor. Flagged 2/12.
MO FAIL corr 0.99248 / 13 divergent (the Kraft/PMI spinoff pollution — EODHD spinoff-correct,
Yahoo phantom), NVDA FAIL corr 0.99999 / 4 divergent (minor, 2008/2010). Flagged 2/12.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.reconcile import SourceRef, reconcile_domain
from quant.data.sources.eodhd_eod_src import EODHDEODSource

from quant.data.health import cross_source_reconcile
from quant.data.sources.eodhd_eod_src import EODHDEODSource

# liquid names + the two documented pollution cases (MO spinoffs 2007/2008, WMT 3:1 split 2024)
# + recent split (AAPL 4:1 2020) to exercise split-adjustment agreement.
SAMPLE = ["AAPL", "MSFT", "MO", "WMT", "KO", "JPM", "XOM", "PG", "T", "VZ", "JNJ", "NVDA"]
START = datetime(2005, 1, 1, tzinfo=UTC)
END = datetime(2026, 7, 1, tzinfo=UTC)


def _eodhd_adjusted(code: str) -> pd.DataFrame:
    """EODHD adjusted close (spinoff-correct) as a ts/close frame."""
    src = EODHDEODSource(adjusted=True)
    return src.fetch_bars(Symbol.parse(f"us.stock.{code}"), START, END)[["ts", "close"]]


def _yahoo_adjusted(code: str) -> pd.DataFrame:
    """Yahoo adjusted close (auto_adjust folds splits+divs) as a ts/close frame."""
def _yahoo_adjusted(code: str) -> pd.DataFrame:
    """Yahoo adjusted close as a ts/close frame (auto_adjust folds splits+divs)."""
    import yfinance as yf

    df = yf.download(code, start="2005-01-01", end="2026-07-01", auto_adjust=True, progress=False)
    if df is None or df.empty:
        return pd.DataFrame(columns=["ts", "close"])
    close = df["Close"]
    if isinstance(close, pd.DataFrame):  # yfinance MultiIndex for a single ticker
        close = close.iloc[:, 0]
    return pd.DataFrame({"ts": pd.to_datetime(df.index, utc=True), "close": close.to_numpy().ravel()})


def main() -> None:
    report = reconcile_domain(
        "us_eod",
        SourceRef("eodhd", _eodhd_adjusted),
        [SourceRef("yahoo", _yahoo_adjusted)],
        SAMPLE,
    )
    print(report.format())
    print(
        f"\nflagged {len(report.flagged_symbols)}/{len(SAMPLE)}: {report.flagged_symbols}"
        + (f" | canonical suspects: {report.canonical_suspects}" if report.canonical_suspects else "")
    )
    if isinstance(close, pd.DataFrame):  # yfinance MultiIndex for single ticker
        close = close.iloc[:, 0]
    return pd.DataFrame(
        {"ts": pd.to_datetime(df.index, utc=True), "close": close.to_numpy().ravel()}
    )


def main() -> None:
    eodhd = EODHDEODSource(adjusted=True)  # close := adjusted_close (spinoff-correct)
    print(f"{'code':6} {'verdict':9} {'corr':>8} {'maxΔret':>9} {'ndiv':>5}  first-divergent-dates")
    print("-" * 78)
    flagged = 0
    for code in SAMPLE:
        sym = Symbol.parse(f"us.stock.{code}")
        try:
            a = eodhd.fetch_bars(sym, START, END)
            b = _yahoo_adjusted(code)
        except Exception as exc:
            print(f"{code:6} ERROR    {exc}")
            continue
        if a.empty or b.empty:
            print(f"{code:6} SKIP     (empty: eodhd={len(a)} yahoo={len(b)})")
            continue
        rep = cross_source_reconcile(a[["ts", "close"]], b).to_dict()
        v = rep["verdict"]
        if v != "ok":
            flagged += 1
        print(
            f"{code:6} {v:9} {rep['correlation']:8.5f} {rep['max_abs_diff']:9.4f} "
            f"{rep['n_divergent']:5}  {rep.get('divergent_dates', [])[:4]}"
        )
    print("-" * 78)
    print(f"flagged {flagged}/{len(SAMPLE)} names with EODHD↔Yahoo adjustment divergence")


if __name__ == "__main__":
    main()
