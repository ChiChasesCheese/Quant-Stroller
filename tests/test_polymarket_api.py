"""Polymarket Gamma/CLOB api 解析契约。fixture 是 2026-07-09 录制的真实报文,零网络。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

from quant.data.polymarket.api import (
    MARKET_COLS,
    fetch_markets,
    fetch_price_history,
    parse_markets,
)

FIXTURES = Path(__file__).parent / "fixtures" / "polymarket"


def _recorded(name: str) -> Any:
    return json.loads((FIXTURES / f"{name}.json").read_text())


def test_parse_markets_resolved_fixture() -> None:
    df = parse_markets(_recorded("markets_resolved"))
    assert list(df.columns) == MARKET_COLS
    assert len(df) == 4
    trump = df[df["slug"] == "will-donald-trump-win-the-2024-us-presidential-election"].iloc[0]
    assert trump["closed"]
    assert trump["outcome_yes"] == 1.0
    assert trump["token_id_yes"].startswith("21742633143463906290569")
    assert str(trump["end_date"].tz) == "UTC"


def test_parse_markets_active_fixture_has_fee_type_and_nan_outcome() -> None:
    df = parse_markets(_recorded("markets_active"))
    assert (df["fee_type"] == "sports_fees_v2").all()
    assert df["outcome_yes"].isna().all()  # 未结算,outcome 未知
    assert not df["closed"].any()


def test_parse_markets_skips_rows_without_tokens() -> None:
    rows = _recorded("markets_resolved")
    rows[0] = {**rows[0], "clobTokenIds": None}
    assert len(parse_markets(rows)) == 3


def _resp(payload: object) -> Mock:
    m = Mock()
    m.status_code = 200
    m.json.return_value = payload
    return m


def test_fetch_markets_paginates_until_short_page() -> None:
    page1 = _recorded("markets_resolved")  # 4 行
    page2 = _recorded("markets_resolved")[:1]  # 短页 → 停
    with patch(
        "quant.data.polymarket.api.requests.get", side_effect=[_resp(page1), _resp(page2)]
    ) as g:
        df = fetch_markets(closed=True, limit=4)
    # 两页同 condition_id 去重后剩 4 行,但翻页行为看调用次数与 offset
    assert g.call_count == 2
    assert g.call_args_list[1].kwargs["params"]["offset"] == 4
    assert len(df) == 4


def test_fetch_price_history_always_interval_max() -> None:
    # 实测契约(2026-07-09):resolved 的 startTs/endTs 返回空、显式窗有最大跨度限制,
    # 而 interval=max 对 resolved/active 两态通吃 → 永远 interval=max,窗口过滤在客户端。
    with patch(
        "quant.data.polymarket.api.requests.get",
        return_value=_resp(_recorded("prices_history_resolved_12h")),
    ) as g:
        df = fetch_price_history("tok", fidelity_minutes=720)
    assert g.call_args.kwargs["params"]["interval"] == "max"
    assert "startTs" not in g.call_args.kwargs["params"]
    assert list(df.columns) == ["ts", "price"]
    assert len(df) == 614
    assert str(df["ts"].dt.tz) == "UTC"
    assert df["ts"].is_monotonic_increasing
    assert df["price"].between(0, 1).all()


def test_fetch_market_by_slug_retries_with_closed_for_resolved() -> None:
    # 实测契约(2026-07-09):Gamma ?slug= 默认只查 active;resolved 市场必须补 closed=true。
    from quant.data.polymarket.api import fetch_market_by_slug

    resolved_rows = _recorded("markets_resolved")[:1]
    with patch(
        "quant.data.polymarket.api.requests.get", side_effect=[_resp([]), _resp(resolved_rows)]
    ) as g:
        row = fetch_market_by_slug("will-donald-trump-win-the-2024-us-presidential-election")
    assert row is not None and bool(row["closed"])
    assert g.call_count == 2
    assert g.call_args_list[1].kwargs["params"]["closed"] == "true"
