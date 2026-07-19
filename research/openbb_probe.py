"""OpenBB datasource probe + cross-provider reconciliation — reproducible recon tool.

Run in the isolated openbb venv (the main tree carries NO openbb dependency):
    uv venv .venv-openbb --python 3.12 && uv pip install --python .venv-openbb openbb
    .venv-openbb/bin/python research/openbb_probe.py

Keys are read from ~/.openbb_platform/user_settings.json (never hard-coded here).
Prints a live/blocked matrix + a macro & equity reconciliation, so a future session can
re-check which OpenBB providers are reachable and whether their data still agrees with a
second source. Findings snapshot: research/openbb_datasource_probe_2026-07-18.md
"""

from __future__ import annotations

import warnings

warnings.filterwarnings("ignore")

import pandas as pd  # noqa: E402
from openbb import obb  # type: ignore[import-not-found]  # noqa: E402


def _probe(name: str, fn) -> None:  # type: ignore[no-untyped-def]
    try:
        df = fn().to_dataframe()
        print(f"OK  {name}: rows={len(df)} cols={list(df.columns)[:5]}")
    except Exception as e:  # probe reports every failure verbatim
        print(f"ERR {name}: {repr(e)[:110]}")


def coverage() -> None:
    print("=== live/blocked probe ===")
    _probe(
        "FRED CPIAUCSL",
        lambda: obb.economy.fred_series(
            symbol="CPIAUCSL", start_date="2024-06-01", provider="fred"
        ),
    )
    _probe(
        "FMP ratios AAPL",
        lambda: obb.equity.fundamental.ratios(
            symbol="AAPL", provider="fmp", period="annual", limit=5
        ),
    )
    _probe(
        "yfinance 5m SPY",
        lambda: obb.equity.price.historical(
            symbol="SPY", start_date="2024-06-03", interval="5m", provider="yfinance"
        ),
    )
    _probe("Benzinga news", lambda: obb.news.company(symbol="AAPL", provider="benzinga", limit=3))
    _probe("Tiingo news", lambda: obb.news.company(symbol="AAPL", provider="tiingo", limit=3))


def reconcile() -> None:
    print("=== reconciliation (correctness, not just reachability) ===")
    # Macro: FRED DGS10 vs yfinance ^TNX (both are the 10y yield in %).
    fred = obb.economy.fred_series(
        symbol="DGS10", start_date="2024-01-01", end_date="2024-06-30", provider="fred"
    ).to_dataframe()
    tnx = obb.index.price.historical(
        symbol="^TNX", start_date="2024-01-01", end_date="2024-06-30", provider="yfinance"
    ).to_dataframe()
    a = fred.iloc[:, 0].rename("fred")
    b = tnx["close"].rename("tnx")
    a.index, b.index = pd.to_datetime(a.index), pd.to_datetime(b.index)
    j = pd.concat([a, b], axis=1).dropna()
    print(f"MACRO DGS10: n={len(j)} corr={j['fred'].corr(j['tnx']):.4f}")
    # Equity: yfinance vs FMP daily close should be byte-identical.
    yf = obb.equity.price.historical(
        symbol="AAPL", start_date="2024-05-01", end_date="2024-05-31", provider="yfinance"
    ).to_dataframe()
    fmp = obb.equity.price.historical(
        symbol="AAPL", start_date="2024-05-01", end_date="2024-05-31", provider="fmp"
    ).to_dataframe()
    yc, fc = yf["close"].rename("yf"), fmp["close"].rename("fmp")
    yc.index, fc.index = pd.to_datetime(yc.index), pd.to_datetime(fc.index)
    je = pd.concat([yc, fc], axis=1).dropna()
    print(
        f"EQUITY AAPL: n={len(je)} corr={je['yf'].corr(je['fmp']):.5f} "
        f"max|Δ|=${(je['yf'] - je['fmp']).abs().max():.4f}"
    )


if __name__ == "__main__":
    coverage()
    reconcile()
