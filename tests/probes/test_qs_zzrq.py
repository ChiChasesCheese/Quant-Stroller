"""审计硬闸装在分发器上,于是直接 import 装配器就能绕过它(qs-zzrq)。

`ohlcv_panels`(分发器)在返回前跑 `audit_panels(panels).raise_if_failed()`,注释写明
「a phantom split move ... makes every downstream return fiction — fail loud here rather than
let it reach a backtest」。但闸在**分发器**里,不在**装配器**里,而
`smallcap_ohlcv_panels` 是一个可以被直接 import 的公开函数 —— research/ 里有三个脚本正是
这么用的(`smallcap_us_recheck_e2e` / `smallcap_lowrisk_combo_e2e` / `smallcap_insider_e2e`)。

更糟的是它服务的宇宙恰好是**最需要这道闸**的那个:小微盘 + 长退市尾巴,复权 artifact 最
密集的地方。而它的尾巴只做了 `clean_panel`,连 `repair_adjustment_artifacts` 都没做 ——
四份抄本各自应用了不同的处理子集,这是「同一段尾巴抄了四遍」的直接后果。

探针不碰 fornax:注入一个**已知带幻影跳空**的合成面板到装配器的读盘缝上,问它放不放行。

**已修复(2026-08-02)**:闸**下沉进装配器**(`panel.gate_assembled_panels`),分发器只对它
自己内联装配的那条私有路径兜底。修的时候发现缺陷比票上写的更广 —— 三个装配器都是公开
可直接 import 的,research/ 里有 16 处这么用(us 1 / cn 9 / smallcap 6),不止 smallcap 一条。
一道只装在某一个入口上的硬闸不是硬闸,是那个入口的礼貌。xfail 标记随之摘除。
"""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd
import pytest

from quant.data.quality import DataQualityError, audit_panels

_CODES = ["AAA", "BBB"]


def _panel_with_a_phantom_split() -> dict[str, pd.DataFrame]:
    """一段本该已复权、却混进了未复权 2:1 拆股的面板。

    价格在中点直接砍半再无变化 —— 这正是 `panel_phantom_move` 要抓的形状(单日 -50%),
    而成交量保持平稳,所以它不会被 `panel_real_jump` 那条「真跳空放巨量」的豁免救走。
    """
    idx = pd.date_range("2021-01-01", periods=240, freq="B", tz="UTC")
    half = len(idx) // 2
    close = pd.DataFrame(
        {c: [100.0] * half + [50.0] * (len(idx) - half) for c in _CODES}, index=idx
    )
    volume = pd.DataFrame({c: [1_000_000.0] * len(idx) for c in _CODES}, index=idx)
    return {
        "open": close,
        "high": close,
        "low": close,
        "close": close,
        "volume": volume,
        "vwap": close,
    }


@pytest.fixture
def _wired_smallcap(monkeypatch: pytest.MonkeyPatch) -> None:
    """把装配器的三个外部依赖换成本地桩 —— 探针必须离线可跑,fornax 不是前置条件。"""
    import quant.data.smallcap as sc

    bad = _panel_with_a_phantom_split()

    monkeypatch.setattr(sc, "us_listed_common_stock", lambda **_kw: list(_CODES))
    monkeypatch.setattr(sc, "raw_ohlcv_panels", lambda *_a, **_kw: bad)

    class _NoIndexMembers:
        def membership_matrix(self, idx: pd.DatetimeIndex) -> pd.DataFrame:
            # 一个成分股都不在指数里 -> 全部落进「小盘」桶,不被 sp500 排除
            return pd.DataFrame(False, index=idx, columns=_CODES)

    monkeypatch.setattr(sc, "SP500Universe", _NoIndexMembers)


def test_the_smallcap_assembler_refuses_a_phantom_split(_wired_smallcap: None) -> None:
    """核心契约:没有任何入口能把未审计的面板交给回测 —— 包括直接 import 装配器。"""
    from quant.data.smallcap import smallcap_ohlcv_panels

    with pytest.raises(DataQualityError):
        smallcap_ohlcv_panels(
            datetime(2021, 1, 1, tzinfo=UTC), datetime(2021, 12, 31, tzinfo=UTC), adv_floor=0.0
        )


def test_the_auditor_does_catch_this_panel_positive_control() -> None:
    """阳性对照:这块面板**确实**是坏的,且审计器**确实**认得它。

    没有这一条,上面那条红只能说明「装配器没抛异常」,而那也可能是因为我构造的面板根本
    没问题 —— 那样探针就一直在量别的东西(qs-ge8a 的教训)。
    """
    report = audit_panels(_panel_with_a_phantom_split())

    with pytest.raises(DataQualityError):
        report.raise_if_failed()


def test_a_clean_panel_passes_the_auditor_positive_control() -> None:
    """第二个阳性对照:审计器不是「什么都拒」—— 否则上一条没有信息量。"""
    idx = pd.date_range("2021-01-01", periods=240, freq="B", tz="UTC")
    close = pd.DataFrame(
        {c: [100.0 + i * 0.01 for i in range(len(idx))] for c in _CODES}, index=idx
    )
    volume = pd.DataFrame({c: [1_000_000.0] * len(idx) for c in _CODES}, index=idx)
    clean = {"open": close, "high": close, "low": close, "close": close, "volume": volume}

    audit_panels(clean).raise_if_failed()  # 不抛即通过


def test_the_gate_now_lives_in_every_assembler_positive_control() -> None:
    """第三个对照钉住**位置**:每个公开装配器返回前都过闸,不再只有分发器一处。

    修复前这条钉的是相反的事实(闸在分发器里、装配器里没有),它在修好那天变红 ——
    那正是回来把它改成现在这个方向的信号。
    """
    from pathlib import Path

    for mod in ("panel.py", "smallcap.py"):
        src = Path(f"src/quant/data/{mod}").read_text(encoding="utf-8")
        assert "gate_assembled_panels" in src, mod
