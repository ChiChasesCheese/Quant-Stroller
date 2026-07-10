"""Gamma / CLOB HTTP 客户端 — 本包唯一直接访问 Polymarket 端点的模块。

取数契约(2026-07-09 一手实测,共四条,全部钉进测试):
1. /prices-history 永远走 interval=max —— resolved 的 startTs/endTs 返回空、显式窗有
   最大跨度限制("interval is too long"),interval=max 两态通吃;
2. interval=max 在细 fidelity 下只回最近窗(fid=60 ≈ 30 天)→ 细数据靠归档器前向累积;
3. Gamma ?slug= 默认只匹配 active,resolved 必须补 closed=true 重查;
4. 读端点全部无鉴权(L1/L2 key 只管下单与私有读)。
细粒度历史不可回填 → 场外解法与用户裁定(现阶段只用官方 12h/日频 + PMData 试用归档)
见 spec D4 与 backlog data.md。"""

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
    """带指数退避的 GET:5xx/429/连接错误重试(vendor 深分页偶发 500,2026-07-10 实测),
    其余 4xx 立即返回由调用方 raise。"""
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
    limit: int = 100,
    max_pages: int = 4000,
    order_by_volume: bool = False,
    timeout: float = 30.0,
) -> pd.DataFrame:
    """分页拉 Gamma /markets;短页即停。closed=None 拉全部。

    实测(2026-07-09):Gamma 每页上限 100——传更大的 limit 会被静默截到 100,
    使"短页即停"提前误停,所以默认页宽钉在 100。order_by_volume=True 按累计成交
    降序翻页——研究场景常配 volume 阈值,读到阈值下方即可提前停。"""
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
    """全量拉取 volume ≥ min_volume 的市场,绕过 Gamma offset≈2000 上限。

    实测契约(2026-07-10):offset=2100 → 422("Unprocessable Entity"),深度翻页不可用;
    但 volume_num_min/max 过滤可用 → 按 volumeNum 降序走**游标降档**:每个 band 内
    offset 翻页不超过 pages_per_band(远离上限),band 结束后把游标 volume_num_max 设为
    本 band 最低量、offset 归零。边界行跨 band 重复,靠 condition_id 去重;游标不再下降
    时强制减一个 epsilon 保证前进。"""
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
            band_lowest = cursor - 0.01  # 同量值扎堆时强制前进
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
    """单市场元数据(Gamma 按 slug 精确查);不存在返回 None。

    实测契约(2026-07-09):``?slug=`` 默认只匹配 active 市场,resolved 必须补
    ``closed=true`` 再查一次——所以最多两个请求。"""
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
    """CLOB /prices-history → [ts, price],永远 ``interval=max``。

    实测契约(2026-07-09):resolved 市场 startTs/endTs 返回空、显式窗有最大跨度限制;
    interval=max 对 resolved/active 两态通吃(细 fidelity 下只回最近窗,如 fid=60 ≈ 30 天
    → 细数据靠归档器每轮合并前向累积)。时间窗过滤在调用方客户端做。"""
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
