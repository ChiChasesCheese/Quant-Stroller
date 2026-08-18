"""data 缝收缩(qs-6yyk.22,收缩 epic qs-6yyk)。

审计 D3/D4/D9/D11(PROBED/READ)。原计划四组独立折叠,均在 ``src/quant/data/``——
用户新判据(2026-08-18)后收窄为三组 A/C/D,B 组(panel_view)回退保留:

A. 五条单适配器 alt-data ABC(``InsiderSource`` / ``IPOCalendarSource`` /
   ``IssuanceSource`` / ``TrendSource`` / ``SentimentSource``)各自只有一个同包
   具体子类;折叠进具体 ``source.py``(sentiment 折进
   ``sentiment/sources/alt_me_fng_src.py``,唯一具体源所在文件),``base.py`` 删除。
B. **保留,不删**。``data/panel_view.py`` 是 qs-v1nr 设计的 cadence-generic 面板原语
   (design: ``docs/superpowers/specs/2026-07-28-cadence-invariant-panel-contract.md``)。
   静态「零 importer」不等于没用——agent/研究者常临场调用取结果、不留 import 痕迹;
   收缩只删 RETIRED / OUTDATED / DUPLICATE,panel_view 是能力型原语(cadence 泛化
   能力,`_rescale_prices` 仍是 panel.py 的真实生产依赖),不属于这三类,保留。
C. ``crypto_universe.crypto_panel`` 与 ``panel.sp500_panel`` 都是 0 生产调用 /
   与 ``ohlcv_panels`` 重复的面板构造器,删除。``Panel``/``UniversePanel`` Protocol
   零 nominal 实现,删除。
D. ``data/reconcile.py`` 里的一次性 adj 诊断函数
   (``diagnose_adj_divergence`` / ``check_split_boundary`` /
   ``ohlc_close_adj_consistency``)src 消费者为 0,只有 research 脚本用——迁到
   ``research/adj_diagnostics.py``。

这是 task 票的收尾探针,不是 bug 探针:同一 PR 内先红后绿,不带 xfail —— 它是永久回归
守卫。阳性对照钉住探针测的是"这些符号"而不是拼写:``quant.data.macro.base.MacroSource``
(12 适配器的真实缝)必须仍是 ABC;``ohlcv_panels`` / ``reconcile_domain`` /
``crypto_top_n`` / ``panel_view`` 必须仍可导入。
"""

from __future__ import annotations

from importlib.util import find_spec

import pytest


@pytest.mark.parametrize(
    "module",
    [
        "quant.data.insider.base",
        "quant.data.ipo.base",
        "quant.data.issuance.base",
        "quant.data.trends.base",
        "quant.data.sentiment.base",
    ],
)
def test_alt_data_base_modules_are_gone(module: str) -> None:
    assert find_spec(module) is None, f"{module} 应已折叠(单适配器 ABC 不成立为缝)"


def test_alt_data_concrete_sources_still_carry_column_contracts() -> None:
    """折叠后列契约常量随具体类搬家,不是被删掉。"""
    import quant.data.insider.source as insider_mod
    import quant.data.ipo.source as ipo_mod
    import quant.data.issuance.source as issuance_mod
    import quant.data.sentiment.sources.alt_me_fng_src as sentiment_mod
    import quant.data.trends.source as trends_mod

    assert insider_mod.RECORD_COLS and "filing_date" in insider_mod.RECORD_COLS
    assert ipo_mod.RECORD_COLS and "ipo_date" in ipo_mod.RECORD_COLS
    assert issuance_mod.RECORD_COLS and "filing_date" in issuance_mod.RECORD_COLS
    assert trends_mod.RECORD_COLS and "as_of" in trends_mod.RECORD_COLS
    assert sentiment_mod.SENTIMENT_COLS == ["series_id", "date", "value"]

    # concrete classes are now plain classes (no ABC parent) — instantiable directly.
    assert insider_mod.SecForm4Source().name == "sec"
    assert ipo_mod.StockAnalysisIPOSource().name == "stockanalysis"
    assert issuance_mod.SecIssuanceSource().name == "sec"
    assert trends_mod.PytrendsSource().name == "pytrends"
    assert sentiment_mod.AlternativeMeCryptoFngSource().name == "alternative_me_fng"


def test_panel_keeps_rescale_prices_helper() -> None:
    import quant.data.panel as panel

    assert hasattr(panel, "_rescale_prices")
    assert not hasattr(panel, "sp500_panel")


def test_crypto_universe_drops_duplicate_crypto_panel() -> None:
    import quant.data.crypto_universe as crypto_universe

    assert not hasattr(crypto_universe, "crypto_panel")
    assert hasattr(crypto_universe, "crypto_top_n")


def test_reconcile_adj_diagnostics_moved_to_research() -> None:
    import quant.data.reconcile as reconcile

    assert not hasattr(reconcile, "diagnose_adj_divergence")
    assert not hasattr(reconcile, "check_split_boundary")
    assert not hasattr(reconcile, "ohlc_close_adj_consistency")


# ---- 阳性对照:探针测的是这些符号,不是拼写 --------------------------------------


def test_macro_source_family_untouched_positive_control() -> None:
    """MacroSource 是真实的 12 适配器缝,不在本票折叠范围内。"""
    import inspect

    from quant.data.macro.base import MacroSource

    assert inspect.isabstract(MacroSource) or getattr(MacroSource, "__abstractmethods__", None)


def test_surviving_data_symbols_still_importable_positive_control() -> None:
    from quant.data.panel import ohlcv_panels
    from quant.data.reconcile import reconcile_domain

    assert callable(ohlcv_panels)
    assert callable(reconcile_domain)


def test_panel_view_kept_as_capability_primitive_positive_control() -> None:
    """B 组回退(用户新判据 2026-08-18):静态零 importer 不等于没用,panel_view 是能力型
    cadence 泛化原语(design: docs/superpowers/specs/2026-07-28-cadence-invariant-panel-
    contract.md),不是 RETIRED/OUTDATED/DUPLICATE,不删。panel.py 的 ``_rescale_prices``
    仍从这里回导(一份实现,两个调用方,不是 fork)。"""
    from quant.data.panel_view import _rescale_prices, panel_view

    assert callable(panel_view)
    assert callable(_rescale_prices)
