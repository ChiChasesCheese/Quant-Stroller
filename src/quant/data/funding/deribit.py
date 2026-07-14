"""Deribit funding history — the reconciliation source for the Binance archive.

Deribit's public API (no auth) serves perpetual funding back to 2019:
``/api/v2/public/get_funding_rate_history?instrument_name=BTC-PERPETUAL``
returns hourly points whose ``interest_8h`` is the trailing-8h funding. We
spot-check a few months of BTC/ETH against the Binance Vision archive.

Why reconcile on the DAILY SUM, not per event: venues run different funding
grids and formulas (Deribit accrues continuously, Binance settles discretely),
so per-event equality is not expected — but the daily accrual a delta-neutral
short-perp books should broadly agree. A large daily-level divergence between
two solvent venues means one dataset is wrong (or an arb existed).

OKX note: the natural execution venue here is OKX, but its funding-history
endpoint returns empty for old history (measured 2026-07-13) — so history is
Binance, cross-checked with Deribit, and the residual Binance-vs-OKX funding
basis is a documented risk in ``config/data_contracts/crypto_funding.yaml``.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from quant.data.funding.binance_vision import FUNDING_COLUMNS

API_URL = "https://www.deribit.com/api/v2/public/get_funding_rate_history"


def funding_history_url(instrument: str, start_ms: int, end_ms: int) -> str:
    """Public (auth-free) funding-history query for one perpetual instrument."""
    return (
        f"{API_URL}?instrument_name={instrument}&start_timestamp={start_ms}&end_timestamp={end_ms}"
    )


def parse_funding_history(payload: dict[str, Any], *, symbol: str) -> pd.DataFrame:
    """Normalize a get_funding_rate_history payload to ``FUNDING_COLUMNS``.

    ``interest_8h`` at each point is the 8h funding rate — same convention as a
    Binance 8h settlement print, so the two venues compare directly.
    """
    rows = payload.get("result") or []
    out = pd.DataFrame(
        {
            "symbol": symbol,
            "funding_time": pd.to_datetime([r["timestamp"] for r in rows], unit="ms", utc=True),
            "funding_rate": [float(r["interest_8h"]) for r in rows],
            "interval_hours": 8,
            "venue": "deribit",
        }
    )
    out = out.drop_duplicates(subset=["symbol", "funding_time"]).sort_values("funding_time")
    return out.reset_index(drop=True)[FUNDING_COLUMNS]


def _daily(df: pd.DataFrame) -> pd.Series:
    d = df["funding_time"].dt.tz_convert("UTC").dt.tz_localize(None).dt.normalize()
    return df.groupby(d)["funding_rate"].sum()


def reconcile_funding(a: pd.DataFrame, b: pd.DataFrame) -> dict[str, float | int]:
    """Compare two venues' funding for one symbol on the daily-sum level.

    Returns ``n_overlap`` (common days), Pearson ``corr`` of daily sums, and
    ``mean_abs_diff`` (mean absolute daily-sum gap, in rate units).
    """
    da, db = _daily(a), _daily(b)
    idx = da.index.intersection(db.index)
    da, db = da.loc[idx], db.loc[idx]
    diff = (da - db).abs()
    return {
        "n_overlap": len(idx),
        "corr": float(da.corr(db)) if len(idx) >= 3 else float("nan"),
        "mean_abs_diff": float(diff.mean()) if len(idx) else float("nan"),
    }
