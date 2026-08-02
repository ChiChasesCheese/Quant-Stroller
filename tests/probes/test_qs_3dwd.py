"""Yahoo 是注册表里唯一默认不做股息复权的价格源(qs-3dwd)。

`CONTEXT.md` 的「复权基准」条目写死了这条规矩:**收益型研究必须 adjusted**(WMT 拆股假崩盘
教训),而 `raw` 与 `eodhd` 两个 builder 都照做了(默认 `adjusted=True`,并读 yaml 的
`data.adjusted`)。`yahoo` 那一行是 `lambda c: YahooChartSource()` —— 既不默认复权,
**也不读那个配置键**,于是同一个 `data.adjusted: true` 在两个 vendor 上意思相反。

Yahoo 的 `close` 已含拆股调整,所以缺的正好是**股息**,方向是系统性**低估总回报**。

评审报告在这条上有两处不准,探针按事实写,不按报告写:

* 报告说「32 个构造点,只有 2 个传了 adjusted」—— 实际 research/ 有 **28** 个
  `YahooChartSource(` 构造点,传 `adjusted=` 的是 **0** 个;那 2 个是
  `EODHDEODSource(adjusted=True)`,另一个 vendor。
* 报告说「它不在 `_SOURCE_BUILDERS` 里,所以『被排除』不是闸」—— 它**在**注册表里
  (`ingest.py` 的 `"yahoo"` 一行)。真正的缺陷不是「不可达」,而是**可达且口径与同侪相反**。

所以本探针钉的是**注册表这一处**,不是 28 个调用点:调用点是下游证据,默认值才是缺陷。
改默认值一次修正全部下游,而挨个改调用点会漏掉第 29 个。
"""

from __future__ import annotations

import pytest

from quant.data.ingest import _SOURCE_BUILDERS


def _built(name: str, cfg: dict[str, object] | None = None) -> object:
    return _SOURCE_BUILDERS[name](dict(cfg or {}))


@pytest.mark.xfail(
    strict=True, reason="qs-3dwd: yahoo builder 默认 adjusted=False,与 raw/eodhd 相反"
)
def test_the_yahoo_builder_yields_total_return_prices_by_default() -> None:
    """核心契约:注册表建出来的价格源,默认口径必须是收益型研究能直接用的那个。"""
    src = _built("yahoo")

    assert getattr(src, "adjusted", None) is True


@pytest.mark.xfail(strict=True, reason="qs-3dwd: yahoo builder 忽略 data.adjusted 配置键")
def test_the_yahoo_builder_honours_the_adjusted_config_key() -> None:
    """第二半:同一个 yaml 键在不同 vendor 上必须是同一个意思。

    没有这一条,把默认翻成 True 也只是把不一致挪了个位置 —— `data.adjusted: false`
    在 raw/eodhd 上会拿到原始价,在 yahoo 上仍然拿到那个写死的值。

    判据必须用 ``True`` 那一侧。写成 ``{"adjusted": False} -> False`` 会**恒真**(默认本来
    就是 False),分辨不出「读了配置」和「永远是那个写死的值」—— 这条最初就是那么写的,
    strict xfail 当场 XPASS 把它抓了出来。一个无信息量的判据比没有判据更危险。
    """
    assert getattr(_built("yahoo", {"adjusted": True}), "adjusted", None) is True


def test_the_peer_builders_do_default_to_total_return_positive_control() -> None:
    """阳性对照:同一段断言施加在同侪身上会通过 —— 证明它测的是口径,不是拼写。

    这一条同时钉住了「同侪契约」本身:若哪天 raw/eodhd 也被改成默认不复权,
    这里会先红,而不是让上面两条悄悄变得没有参照系。
    """
    assert _built("raw").basis == "adjusted"  # type: ignore[attr-defined]
    assert _built("eodhd").adjusted is True  # type: ignore[attr-defined]

    # 且它们**读**那个配置键 —— 这正是 yahoo 缺的那一半
    assert _built("raw", {"adjusted": False}).basis == "raw"  # type: ignore[attr-defined]
    assert _built("eodhd", {"adjusted": False}).adjusted is False  # type: ignore[attr-defined]
