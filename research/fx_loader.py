"""Federal Reserve H.10 daily FX rates loader (sandbox-friendly).

The agent sandbox only allows ``raw.githubusercontent.com``, so we can't
hit yfinance / Yahoo / Alpha Vantage. The ``datasets/exchange-rates``
GitHub repo mirrors the Federal Reserve H.10 H/D release: daily noon
exchange rates for ~22 currencies vs the USD, 1971 -> present, PDDL
licence. Higher H.10 rate = stronger USD (foreign currency per USD)
for every quote in this dataset.

We pivot to a wide ``(date x currency)`` close panel, cache as parquet,
and expose a small helper ``synth_bars`` that wraps a single currency's
series into the canonical OHLCV ``bars`` frame the strategy ABC consumes.
"""

from __future__ import annotations

import io
import urllib.request
from pathlib import Path

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent / "data"
CACHE_DIR.mkdir(exist_ok=True)

FX_URL = "https://raw.githubusercontent.com/datasets/exchange-rates/master/data/daily.csv"
UA = {"User-Agent": "Mozilla/5.0"}


def _http_get(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return bytes(r.read())


def load_fx_wide() -> pd.DataFrame:
    """Daily H.10 FX rates pivoted to ``(date x country)`` wide format.

    Returns dates indexed in UTC. Each cell is the **foreign currency
    per 1 USD** (e.g. column ``Japan`` at 2024-01-02 = ~145 means
    USD/JPY = 145). NaN where the foreign FX market was closed.
    """
    cache = CACHE_DIR / "fx_wide.parquet"
    if cache.exists():
        return pd.read_parquet(cache)
    raw = _http_get(FX_URL)
    df = pd.read_csv(io.BytesIO(raw))
    df["Date"] = pd.to_datetime(df["Date"], utc=True)
    wide = df.pivot(index="Date", columns="Country", values="Exchange rate")
    # Sort rows + columns deterministically. We do *not* fill: a NaN at a
    # date means the cross was untraded — the strategy must skip it.
    wide = wide.sort_index().reindex(columns=sorted(wide.columns))
    wide.to_parquet(cache)
    return wide


def synth_bars(series: pd.Series, name: str = "fx") -> pd.DataFrame:
    """Wrap a 1-D price series into the canonical OHLCV bars frame the
    Strategy ABC expects. Daily FX from H.10 has no intraday OHLC, so
    we synthesize O=H=L=C as is the convention in ``research/data_loader.py``.
    """
    s = series.dropna().astype(float)
    idx = pd.to_datetime(s.index, utc=True)
    out = pd.DataFrame(
        {
            "ts": idx,
            "open": s.to_numpy(),
            "high": s.to_numpy(),
            "low": s.to_numpy(),
            "close": s.to_numpy(),
            "volume": 0.0,
        }
    ).reset_index(drop=True)
    out.attrs["symbol"] = name
    return out


__all__ = ["load_fx_wide", "synth_bars"]
