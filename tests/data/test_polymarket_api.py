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

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "polymarket"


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


def test_fetch_markets_by_volume_walks_bands_past_offset_cap() -> None:
    # 实测契约(2026-07-10):Gamma offset 上限≈2000(offset=2100 → 422)→ 深度翻页必须用
    # volume_num_max 游标降档;band 间边界行重叠靠 condition_id 去重。
    from quant.data.polymarket.api import fetch_markets_by_volume

    base = _recorded("markets_resolved")
    band1 = [
        {**base[0], "conditionId": "c1", "volumeNum": 900.0},
        {**base[1], "conditionId": "c2", "volumeNum": 500.0},
    ]
    band2 = [
        {**base[2], "conditionId": "c2", "volumeNum": 500.0},  # 边界重叠行
        {**base[3], "conditionId": "c3", "volumeNum": 200.0},
    ]
    with patch(
        "quant.data.polymarket.api.requests.get",
        side_effect=[_resp(band1), _resp(band2), _resp([])],
    ) as g:
        df = fetch_markets_by_volume(closed=True, min_volume=100.0, limit=2, pages_per_band=1)
    assert list(df["condition_id"]) == ["c1", "c2", "c3"]  # 去重后按序
    p2 = g.call_args_list[1].kwargs["params"]
    assert p2["volume_num_max"] == 500.0  # 第二 band 用上一 band 最低量作游标
    assert p2["volume_num_min"] == 100.0
    assert p2["offset"] == 0  # 游标降档后 offset 归零,永不逼近 2000 上限


def test_transient_5xx_retried_with_backoff() -> None:
    # vendor 在深分页/高峰期偶发 500(2026-07-10 实测)→ 5xx/429 指数退避重试,4xx 立即抛。
    from quant.data.polymarket import api as api_mod

    flaky = Mock(status_code=500)
    ok = _resp(_recorded("prices_history_resolved_12h"))
    with (
        patch("quant.data.polymarket.api.requests.get", side_effect=[flaky, ok]) as g,
        patch("quant.data.polymarket.api.time.sleep") as slept,
    ):
        df = api_mod.fetch_price_history("tok", fidelity_minutes=720)
    assert len(df) == 614
    assert g.call_count == 2
    slept.assert_called()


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
