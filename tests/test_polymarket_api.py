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


def test_fetch_price_history_resolved_uses_interval_max() -> None:
    with patch(
        "quant.data.polymarket.api.requests.get",
        return_value=_resp(_recorded("prices_history_resolved_12h")),
    ) as g:
        df = fetch_price_history("tok", resolved=True, fidelity_minutes=720)
    assert g.call_args.kwargs["params"]["interval"] == "max"
    assert "startTs" not in g.call_args.kwargs["params"]  # resolved+startTs 返回空,实测契约
    assert list(df.columns) == ["ts", "price"]
    assert len(df) == 614
    assert str(df["ts"].dt.tz) == "UTC"
    assert df["ts"].is_monotonic_increasing
    assert df["price"].between(0, 1).all()


def test_fetch_price_history_active_uses_window() -> None:
    from datetime import UTC, datetime

    with patch(
        "quant.data.polymarket.api.requests.get",
        return_value=_resp(_recorded("prices_history_active_1h")),
    ) as g:
        df = fetch_price_history(
            "tok",
            resolved=False,
            fidelity_minutes=60,
            start=datetime(2026, 7, 1, tzinfo=UTC),
            end=datetime(2026, 7, 8, tzinfo=UTC),
        )
    params = g.call_args.kwargs["params"]
    assert "interval" not in params
    assert params["startTs"] == int(datetime(2026, 7, 1, tzinfo=UTC).timestamp())
    assert len(df) == 169
