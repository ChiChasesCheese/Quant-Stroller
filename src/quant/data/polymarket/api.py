"""Gamma / CLOB HTTP 客户端 — 本包唯一直接访问 Polymarket 端点的模块。

取数契约(2026-07-09 一手实测): resolved 市场 /prices-history 只认 interval=max
(startTs/endTs 对 resolved 返回空 history); active 市场 startTs/endTs + 细 fidelity 可用。
读端点全部无鉴权(L1/L2 key 只管下单与私有读)。细粒度历史不可回填 → 场外解法与
用户裁定(现阶段只用官方 12h/日频 + PMData 试用归档)见 spec D4 与 backlog data.md。"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import pandas as pd
import requests
from loguru import logger

GAMMA_BASE = "https://gamma-api.polymarket.com"
CLOB_BASE = "https://clob.polymarket.com"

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
    """Gamma /markets 报文 → 一行一个二元市场;缺 token 的行跳过(未上 CLOB)。"""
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
    limit: int = 500,
    max_pages: int = 400,
    order_by_volume: bool = False,
    timeout: float = 30.0,
) -> pd.DataFrame:
    """分页拉 Gamma /markets;短页即停。closed=None 拉全部。

    order_by_volume=True 按累计成交降序翻页——研究场景常配 volume 阈值,读到阈值下方
    即可提前停,不必翻完全部 40 万+ 市场。"""
    frames: list[pd.DataFrame] = []
    for page in range(max_pages):
        params: dict[str, Any] = {"limit": limit, "offset": page * limit}
        if closed is not None:
            params["closed"] = str(closed).lower()
        if order_by_volume:
            params["order"] = "volumeNum"
            params["ascending"] = "false"
        resp = requests.get(f"{GAMMA_BASE}/markets", params=params, timeout=timeout)
        resp.raise_for_status()
        rows: list[dict[str, Any]] = resp.json()
        frames.append(parse_markets(rows))
        if len(rows) < limit:
            break
    else:
        logger.warning("fetch_markets hit max_pages={} — universe truncated", max_pages)
    df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=MARKET_COLS)
    return df.drop_duplicates(subset=["condition_id"]).reset_index(drop=True)


def fetch_market_by_slug(slug: str, timeout: float = 30.0) -> pd.Series | None:
    """单市场元数据(Gamma 按 slug 精确查);不存在返回 None。"""
    resp = requests.get(f"{GAMMA_BASE}/markets", params={"slug": slug}, timeout=timeout)
    resp.raise_for_status()
    df = parse_markets(resp.json())
    return None if df.empty else df.iloc[0]


def fetch_price_history(
    token_id: str,
    *,
    resolved: bool,
    fidelity_minutes: int = 720,
    start: datetime | None = None,
    end: datetime | None = None,
    timeout: float = 30.0,
) -> pd.DataFrame:
    """CLOB /prices-history → [ts, price]。resolved 走 interval=max(实测唯一可用形态)。"""
    params: dict[str, Any] = {"market": token_id, "fidelity": fidelity_minutes}
    if resolved:
        params["interval"] = "max"
    else:
        if start is not None:
            params["startTs"] = int(start.timestamp())
        if end is not None:
            params["endTs"] = int(end.timestamp())
        if "startTs" not in params:
            params["interval"] = "max"
    resp = requests.get(f"{CLOB_BASE}/prices-history", params=params, timeout=timeout)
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
