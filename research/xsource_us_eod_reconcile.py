"""US EOD cross-source reconciliation — catch vendor adjustment bugs (MO/WMT class).

Thin driver over the reconciliation engine (:func:`quant.data.reconcile.reconcile_domain`):
domain = US EOD, canonical = **EODHD** (spinoff-correct adjusted_close), corroborator = the
independent **Yahoo** (auto_adjust). Reconciled on close-to-close returns (adjustment-aware), so
a divergence cluster at ex-div / split / spinoff dates = one vendor's adjustment is wrong — the
MO Kraft/PMI spinoff pollution. `yfinance`/`yahoo_chart` share the Yahoo backend (not
independent); FMP via the OpenBB isolated venv is the natural third tie-breaker (qs-m74.2).

Run:  EODHD_API_KEY=... PYTHONPATH=src python research/xsource_us_eod_reconcile.py

2026-07-19 result (12 names, 2005-2026): 10/12 corr 1.00000 / 0 divergent (EODHD↔Yahoo agree);
MO FAIL corr 0.99248 / 13 divergent (Kraft/PMI spinoff — EODHD correct, Yahoo phantom), NVDA
minor. Flagged 2/12.

qs-thq (2026-07-21, live 3-source): plain majority vote flags NVDA (2/2 corroborators fail,
corr≥0.9997, max|Δret|≤0.9%). Ground-truthed against NVDA's public splits (2021-07-20 4:1,
2024-06-10 10:1) via ``check_split_boundary``: EODHD/Yahoo/FMP are ALL clean at both boundaries
(no phantom jump) — EODHD's split adjustment is correct. The divergence is FMP's own
2016-05→2020-03 dividend-adjustment-convention drift (self-corrects by 2020; same low-magnitude
class also hits AAPL/MSFT/JPM/T/VZ/JNJ/WMT↔fmp in this same table) plus 4 isolated Yahoo blips
(2008/2010, unrelated). Neither is MO-class (corr crash + 20%+ moves) — ``canonical_suspects_severe``
correctly excludes NVDA while still catching MO. Verdict: EODHD not suspect; see
docs/research-log.md and docs/deep/data-warehouse.md §5 for the full writeup.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.reconcile import SourceRef, reconcile_domain
from quant.data.sources.eodhd_eod_src import EODHDEODSource

SAMPLE = ["AAPL", "MSFT", "MO", "WMT", "KO", "JPM", "XOM", "PG", "T", "VZ", "JNJ", "NVDA"]
START = datetime(2005, 1, 1, tzinfo=UTC)
END = datetime(2026, 7, 1, tzinfo=UTC)


def _eodhd_adjusted(code: str) -> pd.DataFrame:
    """EODHD adjusted close (spinoff-correct) as a ts/close frame."""
    src = EODHDEODSource(adjusted=True)
    return src.fetch_bars(Symbol.parse(f"us.stock.{code}"), START, END)[["ts", "close"]]


def _yahoo_adjusted(code: str) -> pd.DataFrame:
    """Yahoo adjusted close (auto_adjust folds splits+divs) as a ts/close frame."""
    import yfinance as yf

    df = yf.download(code, start="2005-01-01", end="2026-07-01", auto_adjust=True, progress=False)
    if df is None or df.empty:
        return pd.DataFrame(columns=["ts", "close"])
    close = df["Close"]
    if isinstance(close, pd.DataFrame):  # yfinance MultiIndex for a single ticker
        close = close.iloc[:, 0]
    return pd.DataFrame(
        {"ts": pd.to_datetime(df.index, utc=True), "close": close.to_numpy().ravel()}
    )


def _fmp_adjusted(code: str) -> pd.DataFrame:
    """FMP dividend-adjusted close (stable API; v3 legacy is 403 since 2025-08-31).

    Key from the OpenBB platform settings. Some symbols are 402 (not in this subscription
    tier) — those just drop out of the comparison for that name."""
    import urllib.request

    cfg = json.loads((Path.home() / ".openbb_platform/user_settings.json").read_text())
    key = cfg.get("credentials", {}).get("fmp_api_key", "")
    url = (
        "https://financialmodelingprep.com/stable/historical-price-eod/dividend-adjusted"
        f"?symbol={code}&from=2005-01-01&to=2026-07-01&apikey={key}"
    )
    with urllib.request.urlopen(url, timeout=60) as r:
        rows = json.loads(r.read())
    if not isinstance(rows, list) or not rows:
        return pd.DataFrame(columns=["ts", "close"])
    return pd.DataFrame(
        {
            "ts": pd.to_datetime([r["date"] for r in rows], utc=True),
            "close": [float(r["adjClose"]) for r in rows],
        }
    ).sort_values("ts")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=None, help="write the domain report JSON here")
    args = ap.parse_args()
    report = reconcile_domain(
        "us_eod",
        SourceRef("eodhd", _eodhd_adjusted),
        [SourceRef("yahoo", _yahoo_adjusted), SourceRef("fmp", _fmp_adjusted)],
        SAMPLE,
    )
    print(report.format())
    if args.out:
        args.out.write_text(json.dumps([report.to_dict()], ensure_ascii=False, indent=1))
        print(f"wrote {args.out}")
    suspects = (
        f" | canonical suspects: {report.canonical_suspects}" if report.canonical_suspects else ""
    )
    print(
        f"\nflagged {len(report.flagged_symbols)}/{len(SAMPLE)}: {report.flagged_symbols}{suspects}"
    )


if __name__ == "__main__":
    main()
