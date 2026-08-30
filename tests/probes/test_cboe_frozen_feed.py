"""``CBOEVolumeSource`` 供的 ``PCR_TOTAL`` / ``CBOE_OPT_VOL`` 读的是一个 **2019-10-04 就冻结的
CSV**,而它对任何窗口都静默作答 —— 七年的空白没有任何一层会响。(PR #633 顺手查出,未立票)

**没有票号。** 本轮 recon 在只读容器里跑,不能写 bd,所以文件名用缺陷本身而不是票号;
立票后按 `probe_path` 重命名为 `test_<票号>.py` 即可,内容不必改。

## 实测(2026-08-30,`research/data_recon/probe_sources.py`)

`https://cdn.cboe.com/resources/options/volume_and_call_put_ratios/totalpc.csv` 答 **HTTP 200**、
3253 行、格式完好 —— 只是最后一行是 **2019-10-04**,距今 2522 天。**状态码与可用性在这里是
两件事**:一个只看 status 的探测会把它记成 ALIVE,而这正是它七年没被发现的原因。

CBOE 自己的**日度**接口(`.../market_statistics/daily/<YYYY-MM-DD>_daily_options`)是活的
(同一次实测 200,含 `TOTAL PUT/CALL RATIO`),仓内 `parse_cboe_daily_options` 也已经写好 ——
**没有任何 source 调它**。所以这不是「数据没了」,是「读端指向了一个死镜像」。

## 两条主张

1. **冻结的供给必须在读取时喊出来**,而不是把一个 2019 年就停摆的序列当作当前观测递出去。
   窗口整体落在冻结跨度**之内**时数据是好的(历史就是历史),所以断言只针对
   「请求越过了最后一次观测」这一种情形 —— 这也是唯一会被静默截断的情形。
2. **同一个 CSV 还是 `US_DERIV_SPOT_VOL_RATIO` 的分子**(`USStructureRatioSource._default_cboe`)。
   分子冻在 2019、分母(SPY 成交量)一路到今天,这条比率因此**结构上不可能**有 2019 年之后的
   观测;若哪天分子换成别的来源而分母不变,它会安静地算出一串错的比率。两处读端共用同一道闸。

零网络:CSV 文本是本文件里的常量,`_get_text` 被 monkeypatch 掉。断言的是**读端的行为**,
不是 CBOE 今天发什么。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd
import pytest

from quant.data.macro.base import StaleFeedError
from quant.data.macro.sources import cboe_volume_src, structure_ratio_src
from quant.data.macro.sources.cboe_volume_src import CBOEVolumeSource
from quant.data.macro.sources.structure_ratio_src import USStructureRatioSource

_HEADER = (
    "Volume and Put/Call Ratio data is compiled for the convenience of site visitors.,,,,\n"
    ", PRODUCT: TOTAL,,EXCHANGE: Cboe,\n"
    "DATE,CALLS,PUTS,TOTAL,P/C Ratio\n"
)

#: 真档案的形状:开头 2006,结尾 2019-10-04。行数压到最小,日期是真的。
FROZEN_CSV = _HEADER + (
    "11/1/2006,1401036,1271445,2672481,0.91\n"
    "09/30/2019, 1554467, 1812353, 3366820, 1.17\n"
    "10/01/2019, 2031626, 2215232, 4246858, 1.09\n"
    "10/04/2019, 2175006, 2289715, 4464721, 1.05\n"
)


def _fresh_csv() -> str:
    """同样的形状,但最后一行是昨天 —— 阳性对照的另一半。"""
    y = datetime.now(tz=UTC) - timedelta(days=1)
    return _HEADER + (
        f"11/1/2006,1401036,1271445,2672481,0.91\n{y:%m/%d/%Y},2175006,2289715,4464721,1.05\n"
    )


def _wire(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    monkeypatch.setattr(cboe_volume_src, "_get_text", lambda url, timeout=20.0: text)


def test_frozen_totalpc_is_refused_for_a_window_past_its_last_observation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """主张 1:请求越过冻结点 ⇒ 读端必须抛,不许静默递出一个停在 2019 的序列。"""
    _wire(monkeypatch, FROZEN_CSV)
    with pytest.raises(StaleFeedError) as excinfo:
        CBOEVolumeSource().fetch(
            ["PCR_TOTAL", "CBOE_OPT_VOL"],
            datetime(2019, 1, 1, tzinfo=UTC),
            datetime.now(tz=UTC),
        )
    # 报错要说清冻结在哪一天,否则读的人还得自己去下载那个 CSV。
    assert "2019-10-04" in str(excinfo.value)


def test_structure_ratio_shares_the_same_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    """主张 2:``US_DERIV_SPOT_VOL_RATIO`` 的分子读的是同一个 CSV,必须撞同一道闸。

    SPY 腿注入成一条活到今天的序列 —— 正是「分子冻结、分母不冻」的真实形状。
    """
    _wire(monkeypatch, FROZEN_CSV)
    monkeypatch.setattr(
        structure_ratio_src.cboe_volume_src,  # 同一个模块对象,显式指出来
        "_get_text",
        lambda url, timeout=20.0: FROZEN_CSV,
    )
    idx = pd.date_range("2019-01-31", periods=90, freq="D", tz="UTC")
    src = USStructureRatioSource(
        cme_es_vol=lambda: pd.Series(dtype=float),
        spy_volume=lambda: pd.Series(1.0e9, index=idx),
    )
    with pytest.raises(StaleFeedError):
        src.fetch(
            ["US_DERIV_SPOT_VOL_RATIO"],
            datetime(2019, 1, 1, tzinfo=UTC),
            datetime.now(tz=UTC),
        )


def test_a_window_inside_the_frozen_span_still_answers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """闸只针对**会被截断**的请求。整段落在冻结跨度里的历史窗口数据是好的,必须照常作答 ——
    否则这道闸会把一份完好的 2006-2019 档案也一并封死。"""
    _wire(monkeypatch, FROZEN_CSV)
    out = CBOEVolumeSource().fetch(
        ["PCR_TOTAL"],
        datetime(2019, 9, 1, tzinfo=UTC),
        datetime(2019, 10, 2, tzinfo=UTC),
    )
    assert not out.empty
    assert set(out["series_id"]) == {"PCR_TOTAL"}


def test_gate_does_not_fire_on_a_fresh_feed_positive_control(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """阳性对照:给它一个**昨天**还在更新的同形状 CSV,闸必须闭嘴。

    没有这一条,一个「永远抛 StaleFeedError」的实现也能让上面三条全绿 —— 那样的闸测的是
    「会不会抛」,不是「冻结了没有」。
    """
    _wire(monkeypatch, _fresh_csv())
    out = CBOEVolumeSource().fetch(
        ["PCR_TOTAL"],
        datetime(2019, 1, 1, tzinfo=UTC),
        datetime.now(tz=UTC),
    )
    assert not out.empty
