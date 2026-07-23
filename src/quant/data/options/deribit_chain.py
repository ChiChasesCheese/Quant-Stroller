"""Deribit option-chain snapshots — the raw zone for a crypto options book (qs-cob1).

Spec: ``docs/superpowers/specs/2026-07-22-crypto-options-book-design.md`` Phase 1.

**Honest scope.** Deribit's public API serves the *current* chain, not history, so this
module accumulates snapshots **forward** from the day it first runs. Depth for a real
backtest needs a paid vendor backfill (Tardis / Amberdata / Laevitas) — that half stays
**DATA-BLOCKED** and must be labelled so, never faked by calling a few months of
self-collected snapshots a backtest.

**What is stored (data contract).** Only ``raw`` is materialized (ADR-0002): the venue's
own numbers, verbatim, one parquet per snapshot under

    <raw_root>/raw/deribit_options/<currency>/<YYYY-MM-DD>/<HHMMSS>.parquet

Two keyless public calls per currency compose one snapshot:

* ``get_book_summary_by_currency`` (kind=option) — quotes, ``mark_price``, ``mark_iv``,
  open interest, volume, and the underlying index/price, for every live contract (~842
  BTC contracts as of 2026-07).
* ``get_instruments`` (kind=option) — the contract metadata the summary omits: strike,
  expiry, call/put, contract/tick size.

Greeks are deliberately **not** fetched (that would be one ``/ticker`` call per contract).
They are schema-on-read from :mod:`quant.data.options.black_scholes` over the stored
``mark_iv`` / ``underlying_price`` / strike / expiry — derived, not materialized.

**Units are vendor-verbatim**: ``mark_iv`` is annualized implied vol in *percent* (54.13 =
54.13%), prices are in the base coin (Deribit options are coin-margined, priced in BTC/ETH),
``expiry`` is the UTC settlement instant (Deribit settles 08:00 UTC). Convert on read.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import requests
from loguru import logger

from quant.data.raw import raw_root

API = "https://www.deribit.com/api/v2/public"
VENDOR_DIR = "deribit_options"

#: Canonical snapshot columns (order is part of the contract — mirror an adapter test).
CHAIN_COLUMNS = [
    "ts",
    "currency",
    "instrument",
    "right",
    "strike",
    "expiry",
    "bid",
    "ask",
    "mid",
    "mark_price",
    "mark_iv",
    "underlying_price",
    "underlying_index",
    "open_interest",
    "volume",
    "volume_usd",
    "interest_rate",
    "contract_size",
    "tick_size",
]


def _f(row: dict[str, Any], key: str) -> float:
    """Vendor field -> float, with ``None``/missing/unparseable degrading to NaN.

    Deribit sends ``null`` bids for untraded far-OTM strikes; those are genuinely absent
    quotes, not zeros, so they must not collapse to 0.0."""
    val = row.get(key)
    if val is None:
        return float("nan")
    try:
        return float(val)
    except (TypeError, ValueError):
        return float("nan")


def parse_chain_snapshot(
    book_summary: list[dict[str, Any]],
    instruments: list[dict[str, Any]],
    *,
    currency: str,
    ts: datetime,
) -> pd.DataFrame:
    """Join the two payloads into one canonical chain snapshot (pure — no I/O).

    ``instruments`` is the authority for strike / expiry / right (typed venue metadata);
    the book summary supplies quotes and marks. Contracts present in one payload but not
    the other are dropped: a quote whose strike we cannot know is unusable, and a listed
    contract with no summary row has nothing to record. Empty input -> an empty frame with
    the canonical columns, never a raise."""
    meta: dict[str, dict[str, Any]] = {
        str(i.get("instrument_name")): i for i in instruments if i.get("instrument_name")
    }
    rows: list[dict[str, Any]] = []
    for row in book_summary:
        name = str(row.get("instrument_name") or "")
        info = meta.get(name)
        if not name or info is None:
            continue
        option_type = str(info.get("option_type") or "").lower()
        if option_type not in ("call", "put"):
            continue
        expiry_ms = info.get("expiration_timestamp")
        rows.append(
            {
                "ts": ts,
                "currency": currency,
                "instrument": name,
                "right": "C" if option_type == "call" else "P",
                "strike": _f(info, "strike"),
                "expiry": pd.to_datetime(expiry_ms, unit="ms", utc=True)
                if expiry_ms is not None
                else pd.NaT,
                "bid": _f(row, "bid_price"),
                "ask": _f(row, "ask_price"),
                "mid": _f(row, "mid_price"),
                "mark_price": _f(row, "mark_price"),
                "mark_iv": _f(row, "mark_iv"),
                "underlying_price": _f(row, "underlying_price"),
                "underlying_index": row.get("underlying_index"),
                "open_interest": _f(row, "open_interest"),
                "volume": _f(row, "volume"),
                "volume_usd": _f(row, "volume_usd"),
                "interest_rate": _f(row, "interest_rate"),
                "contract_size": _f(info, "contract_size"),
                "tick_size": _f(info, "tick_size"),
            }
        )
    if not rows:
        return pd.DataFrame(columns=CHAIN_COLUMNS)
    out = pd.DataFrame(rows)
    out["ts"] = pd.to_datetime(out["ts"], utc=True)
    return out.sort_values(["expiry", "strike", "right"]).reset_index(drop=True)[CHAIN_COLUMNS]


def _get(endpoint: str, params: dict[str, Any], *, timeout: float) -> list[dict[str, Any]]:
    resp = requests.get(f"{API}/{endpoint}", params=params, timeout=timeout)
    resp.raise_for_status()
    result = resp.json().get("result")
    return result if isinstance(result, list) else []


def fetch_chain_snapshot(currency: str, *, timeout: float = 30.0) -> pd.DataFrame:
    """Live chain for one currency (two keyless calls). Network — not used in tests."""
    ts = datetime.now(tz=UTC)
    summary = _get(
        "get_book_summary_by_currency", {"currency": currency, "kind": "option"}, timeout=timeout
    )
    instruments = _get(
        "get_instruments",
        {"currency": currency, "kind": "option", "expired": "false"},
        timeout=timeout,
    )
    df = parse_chain_snapshot(summary, instruments, currency=currency, ts=ts)
    logger.info(
        "deribit chain {}: {} contracts ({} summary / {} instruments)",
        currency,
        len(df),
        len(summary),
        len(instruments),
    )
    return df


def snapshot_path(currency: str, ts: datetime, *, root: Path | str | None = None) -> Path:
    """``<raw_root>/raw/deribit_options/<ccy>/<YYYY-MM-DD>/<HHMMSS>.parquet``."""
    day = ts.strftime("%Y-%m-%d")
    return (
        raw_root(root)
        / "raw"
        / VENDOR_DIR
        / currency.upper()
        / day
        / f"{ts.strftime('%H%M%S')}.parquet"
    )


def write_chain_snapshot(
    df: pd.DataFrame, *, currency: str, root: Path | str | None = None
) -> Path | None:
    """Write one snapshot parquet; returns the path (``None`` for an empty frame).

    An empty chain is never written — a zero-row parquet would read back as a real
    "the venue listed nothing" observation, which it is not."""
    if df.empty:
        logger.warning("deribit chain {}: empty snapshot, nothing written", currency)
        return None
    ts = pd.Timestamp(df["ts"].iloc[0]).to_pydatetime()
    path = snapshot_path(currency, ts, root=root)
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path, index=False)
    return path


class DeribitOptionChainStore:
    """Reader over the accumulated raw snapshots — fornax-gated, mirrors ``OptionVolProvider``.

    Off-host the vendor dir is absent, so :meth:`available` is ``False`` and :meth:`read_day`
    returns an empty frame rather than raising: callers report "no chain on this host"
    instead of crashing (same degradation contract as the crossasset fornax loaders)."""

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = raw_root(root) / "raw" / VENDOR_DIR

    def available(self, currency: str | None = None) -> bool:
        return (self.root / currency.upper()).is_dir() if currency else self.root.is_dir()

    def days(self, currency: str) -> list[str]:
        """Sorted ``YYYY-MM-DD`` partitions accumulated so far for one currency."""
        base = self.root / currency.upper()
        return sorted(p.name for p in base.iterdir() if p.is_dir()) if base.is_dir() else []

    def read_day(self, currency: str, day: str) -> pd.DataFrame:
        """All snapshots for one day, concatenated (empty frame when absent)."""
        base = self.root / currency.upper() / day
        if not base.is_dir():
            return pd.DataFrame(columns=CHAIN_COLUMNS)
        frames = [pd.read_parquet(p) for p in sorted(base.glob("*.parquet"))]
        if not frames:
            return pd.DataFrame(columns=CHAIN_COLUMNS)
        return pd.concat(frames, ignore_index=True).sort_values(["ts", "expiry", "strike"])

    def coverage(self, currency: str) -> dict[str, Any]:
        """Accumulated-depth report — the honest answer to 'can we backtest yet?'."""
        days = self.days(currency)
        return {
            "currency": currency.upper(),
            "days": len(days),
            "first": days[0] if days else None,
            "last": days[-1] if days else None,
            "root": str(self.root),
        }


def default_root_hint() -> str:
    """Where snapshots land on this host (for CLI/report messages)."""
    return os.environ.get("QUANT_RAW_ROOT") or str(raw_root())
