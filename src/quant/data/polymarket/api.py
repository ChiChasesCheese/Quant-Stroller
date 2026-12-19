"""Gamma / CLOB HTTP client: the only module in this package that hits Polymarket endpoints
directly.

Fetch contract (measured first-hand on 2026-07-09, four rules, all pinned in tests):
1. /prices-history always uses interval=max: for resolved markets startTs/endTs return empty
   and an explicit window has a maximum span ("interval is too long"); interval=max works for
   both states;
2. at fine fidelity interval=max returns only the most recent window (fid=60 ~ 30 days), so
   fine-grained data accumulates forward through the archiver;
3. Gamma ?slug= matches only active markets by default; resolved ones need a re-query with
   closed=true;
4. read endpoints need no auth at all (L1/L2 keys only cover placing orders and private reads).
Fine-grained history cannot be backfilled; the off-platform workaround and the user's ruling
(for now use only the official 12h/daily data + the PMData trial archive) are in spec D4 and
backlog data.md."""

from __future__ import annotations

import json
import time
from typing import Any

import pandas as pd
import requests
from loguru import logger

GAMMA_BASE = "https://gamma-api.polymarket.com"
CLOB_BASE = "https://clob.polymarket.com"


def _get(url: str, params: dict[str, Any], timeout: float, attempts: int = 4) -> requests.Response:
    """GET with exponential backoff: retry on 5xx/429/connection errors (vendor deep pagination
    occasionally returns 500, measured 2026-07-10); other 4xx are returned immediately for the
    caller to raise."""
    last: requests.Response | None = None
    for i in range(attempts):
        try:
            resp = requests.get(url, params=params, timeout=timeout)
        except requests.RequestException:
            if i == attempts - 1:
                raise
            time.sleep(2**i)
            continue
        if resp.status_code == 429 or resp.status_code >= 500:
            last = resp
            time.sleep(2**i)
            continue
        return resp
    assert last is not None
    return last


MARKET_COLS = [
    "slug",
    "condition_id",
    "token_id_yes",
    "token_id_no",
    "question",
    "fee_type",
    "end_date",
    "closed",
    "outcome_yes",
    "volume",
    "liquidity",
    "description",
]


def parse_markets(rows: list[dict[str, Any]]) -> pd.DataFrame:
    """Gamma /markets payload -> one row per binary market; rows without a token are skipped (not
    on the CLOB)."""
    out: list[dict[str, Any]] = []
    for m in rows:
        raw_tokens = m.get("clobTokenIds")
        if not raw_tokens:
            continue
        tokens = json.loads(raw_tokens) if isinstance(raw_tokens, str) else raw_tokens
        if not tokens or len(tokens) < 2:
            continue
        closed = bool(m.get("closed"))
        outcome = float("nan")
        raw_prices = m.get("outcomePrices")
        if closed and raw_prices:
            prices = json.loads(raw_prices) if isinstance(raw_prices, str) else raw_prices
            outcome = float(prices[0])
        out.append(
            {
                "slug": m.get("slug", ""),
                "condition_id": m.get("conditionId", ""),
                "token_id_yes": str(tokens[0]),
                "token_id_no": str(tokens[1]),
                "question": m.get("question", ""),
                "fee_type": m.get("feeType") or "",
                "end_date": pd.to_datetime(m.get("endDate"), utc=True),
                "closed": closed,
                "outcome_yes": outcome,
                "volume": pd.to_numeric(m.get("volumeNum"), errors="coerce"),
                "liquidity": pd.to_numeric(m.get("liquidityNum"), errors="coerce"),
                "description": m.get("description", ""),
            }
        )
    return pd.DataFrame(out, columns=MARKET_COLS)


def fetch_markets(
    *,
    closed: bool | None = None,
    limit: int = 100,
    max_pages: int = 4000,
    order_by_volume: bool = False,
    timeout: float = 30.0,
) -> pd.DataFrame:
    """Page through Gamma /markets; stop on a short page. closed=None fetches all.

    Measured (2026-07-09): Gamma caps each page at 100; a larger limit is silently truncated to
    100, which makes "stop on a short page" stop early by mistake, so the default page size is
    pinned at 100. order_by_volume=True pages in descending cumulative volume; research use
    usually pairs it with a volume threshold, so reading can stop early once below it."""
    frames: list[pd.DataFrame] = []
    for page in range(max_pages):
        params: dict[str, Any] = {"limit": limit, "offset": page * limit}
        if closed is not None:
            params["closed"] = str(closed).lower()
        if order_by_volume:
            params["order"] = "volumeNum"
            params["ascending"] = "false"
        resp = _get(f"{GAMMA_BASE}/markets", params, timeout)
        resp.raise_for_status()
        rows: list[dict[str, Any]] = resp.json()
        frames.append(parse_markets(rows))
        if len(rows) < limit:
            break
    else:
        logger.warning("fetch_markets hit max_pages={} — universe truncated", max_pages)
    df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=MARKET_COLS)
    return df.drop_duplicates(subset=["condition_id"]).reset_index(drop=True)


def fetch_markets_by_volume(
    *,
    closed: bool,
    min_volume: float,
    limit: int = 100,
    pages_per_band: int = 5,
    max_bands: int = 2000,
    timeout: float = 30.0,
) -> pd.DataFrame:
    """Fetch all markets with volume >= min_volume, getting around Gamma's offset~2000 cap.

    Measured contract (2026-07-10): offset=2100 -> 422 ("Unprocessable Entity"), deep paging is
    unusable; but the volume_num_min/max filters work, so walk in descending volumeNum with a
    **cursor stepping down band by band**: within each band offset paging stays below
    pages_per_band (far from the cap); when a band ends, set the cursor volume_num_max to that
    band's lowest volume and reset offset to zero. Boundary rows repeat across bands and are
    de-duplicated by condition_id; if the cursor stops decreasing, force a subtraction of an
    epsilon to guarantee progress."""
    frames: list[pd.DataFrame] = []
    cursor: float | None = None
    for _band in range(max_bands):
        band_lowest: float | None = None
        exhausted = False
        for page in range(pages_per_band):
            params: dict[str, Any] = {
                "limit": limit,
                "offset": page * limit,
                "closed": str(closed).lower(),
                "order": "volumeNum",
                "ascending": "false",
                "volume_num_min": min_volume,
            }
            if cursor is not None:
                params["volume_num_max"] = cursor
            resp = _get(f"{GAMMA_BASE}/markets", params, timeout)
            resp.raise_for_status()
            rows: list[dict[str, Any]] = resp.json()
            df = parse_markets(rows)
            frames.append(df)
            if not df.empty:
                band_lowest = float(df["volume"].min())
            if len(rows) < limit:
                exhausted = True
                break
        if exhausted or band_lowest is None:
            break
        if cursor is not None and band_lowest >= cursor:
            band_lowest = cursor - 0.01  # force progress when many markets share the same volume
        cursor = band_lowest
        if _band % 10 == 0:
            n_rows = sum(len(f) for f in frames)
            logger.info(
                "band {}: cursor={:,.0f} rows={} (target min={:,.0f})",
                _band,
                cursor,
                n_rows,
                min_volume,
            )
        if cursor <= min_volume:
            break
    else:
        logger.warning("fetch_markets_by_volume hit max_bands={} — universe truncated", max_bands)
    frames = [f for f in frames if not f.empty]
    out = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=MARKET_COLS)
    return out.drop_duplicates(subset=["condition_id"]).reset_index(drop=True)


def fetch_market_by_slug(slug: str, timeout: float = 30.0) -> pd.Series | None:
    """Single-market metadata (Gamma exact lookup by slug); returns None if absent.

    Measured contract (2026-07-09): ``?slug=`` matches only active markets by default; resolved
    ones need a second query with ``closed=true``, so at most two requests."""
    for extra in ({}, {"closed": "true"}):
        params: dict[str, Any] = {"slug": slug, **extra}
        resp = _get(f"{GAMMA_BASE}/markets", params, timeout)
        resp.raise_for_status()
        df = parse_markets(resp.json())
        if not df.empty:
            return df.iloc[0]
    return None


def fetch_price_history(
    token_id: str,
    *,
    fidelity_minutes: int = 720,
    timeout: float = 30.0,
) -> pd.DataFrame:
    """CLOB /prices-history -> [ts, price], always ``interval=max``.

    Measured contract (2026-07-09): for resolved markets startTs/endTs return empty and an
    explicit window has a maximum span; interval=max works for both resolved and active (at fine
    fidelity it returns only the most recent window, e.g. fid=60 ~ 30 days, so fine-grained data
    accumulates forward as the archiver merges each round). Time-window filtering is done
    client-side by the caller."""
    params: dict[str, Any] = {
        "market": token_id,
        "fidelity": fidelity_minutes,
        "interval": "max",
    }
    resp = _get(f"{CLOB_BASE}/prices-history", params, timeout)
    resp.raise_for_status()
    hist: list[dict[str, float]] = resp.json().get("history", [])
    if not hist:
        return pd.DataFrame(columns=["ts", "price"])
    df = pd.DataFrame(hist).rename(columns={"t": "ts", "p": "price"})
    df["ts"] = pd.to_datetime(df["ts"], unit="s", utc=True)
    df["price"] = pd.to_numeric(df["price"], errors="coerce")
    return (
        df.dropna(subset=["price"])
        .drop_duplicates(subset=["ts"])
        .sort_values("ts")
        .reset_index(drop=True)[["ts", "price"]]
    )
