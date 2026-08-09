"""DataSource 契约不一致六件套的可执行形式(qs-e1nu.21,ADR-0012)。

六条主张来自 qs-e1nu.4 的共享契约测试(``tests/data/test_datasource_contract.py``)——那张票
是**只写测试**的,把每条不一致「照实钉住」并在两个方向断言,所以修复必然要回到那个文件把 pin
翻面。本文件是同一批发现的**探针**面:每条主张一个「缺陷不再存在」的断言 + 一个阳性对照。

为什么两个文件都要有,而不是只留契约测试:契约测试是**舰队级**的(14 个适配器一测,注册表
防漏),它的失败信息是「谁不合规」;探针是**缺陷级**的,它的失败信息是「这条主张是不是还
成立」,而且**跟着票号走**、不随契约测试的重构而漂移。ADR-0012 要的是后者。

六条(编号沿用票面):

1. **[P1] ``spliced_cn`` 遇重复 ts 崩溃。** ``cn_splice.splice_bars`` 用
   ``float(j.loc[anchor, "close"])`` 取锚点;锚点日重复时 ``.loc`` 回 Series,``float()``
   抛 ``TypeError``。两个构件(``cn_stock``/``akshare_cn``)都不去重使其可达,且
   ``SplicedCnSource.fetch_bars`` 的 ``try/except`` 只包住 AkShare 取数,``splice_bars``
   在圈外 —— 于是它直穿到调用方,而不是像该缝的其它失败模式一样降级成 jqdata-only。
2. ``npz_matrix`` 从不排序(按 ``timestamps.npy`` 文件序返回),违反 base.py 的 sorted ascending。
3. 域外 symbol 静默回空(``cn_stock``/``akshare_cn``/``spliced_cn``/``npz_matrix``)——
   与「这只票确实没数据」不可区分,把路由错误变成一个洞。
4. 空 frame 是 object dtype(14/14 一致):``df["ts"].dt`` 抛 ``AttributeError``,
   ``pd.concat([empty, populated])`` 触发 pandas2 的 FutureWarning(按 symbol 扇入 concat
   的每个地方都埋着)。
5. 去重不属契约(6/14 不去重)。``yahoo_chart`` 是其中唯一**制造**重复的:``_parse`` 不去重,
   之后 ``fetch_bars`` 的 ``.dt.normalize()`` 把同一天的两根 v8 bar 压到同一个日期键上。
6. volume 透传 vendor dtype(9/14 回 int64)。int64 装不下 NaN,于是「这根 bar 无量」在多数
   适配器里**无可表达的值**。

另附:``NpzMatrixSource.supported_markets`` 只设实例属性,类级 introspection 扫不到。
"""

from __future__ import annotations

import warnings
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

import numpy as np
import pandas as pd
import pytest

from quant.core.symbols import Symbol
from quant.data.base import DataSource

COLS = ["ts", "open", "high", "low", "close", "volume"]
_START = datetime(2024, 1, 1, tzinfo=UTC)
_END = datetime(2024, 1, 31, tzinfo=UTC)
_VOL = 1000  # int throughout: "float64 出来" 才能证明是适配器**转的**,不是喂进去就是 float


# ---------------------------------------------------------------------------
# 1 · [P1] spliced_cn 对重复 ts 崩溃
# ---------------------------------------------------------------------------


def test_splice_bars_survives_a_duplicated_anchor_date() -> None:
    """qs-e1nu.21(1):重复的锚点日不得让 ``splice_bars`` 抛 ``TypeError``。

    锚点是「两侧共有的最晚一天」,也正是最容易重复的一天(jqdata parquet 里重复的一行、
    AkShare 重发的一天)。任一侧重复都够。"""
    dup = ["2024-01-02", "2024-01-03", "2024-01-03"]
    clean = ["2024-01-02", "2024-01-03"]
    tail = ["2024-01-02", "2024-01-03", "2024-01-04"]

    from quant.data.cn_splice import splice_bars

    for case, jq, ak in (
        ("both sides duplicated", _bars_frame(dup), _bars_frame([*dup, "2024-01-04"])),
        ("increment side only", _bars_frame(clean), _bars_frame([*dup, "2024-01-04"])),
        ("history side only", _bars_frame(dup), _bars_frame(tail)),
    ):
        out = splice_bars(jq, ak)
        assert not out["ts"].duplicated().any(), f"{case}: spliced frame still carries duplicate ts"
        assert out["ts"].is_monotonic_increasing, f"{case}: spliced frame is out of order"


def test_spliced_cn_source_survives_duplicate_ts_end_to_end(tmp_path: Path) -> None:
    """同一条,穿过真正的 ``SplicedCnSource``(真 jqdata parquet + 真 AkShare 归一化)。

    直接测 ``splice_bars`` 不够:票面主张的严重性来自**可达性** —— 两个构件都不去重,而
    ``splice_bars`` 的调用点在 ``try/except`` 之外。这条断言走的正是那条路径。"""
    from quant.data.sources.akshare_cn_src import AksharedCNSource
    from quant.data.sources.cn_stock_src import CNStockSource
    from quant.data.sources.spliced_cn_src import SplicedCnSource

    dates = ["2024-01-02", "2024-01-03", "2024-01-03"]  # jqdata 侧重复
    _write_jqdata_parquet(tmp_path / "cn", "000001", dates)
    src = SplicedCnSource(
        jq=CNStockSource(root=tmp_path / "cn"),
        # AkShare 增量:共享日期(给 rebase 锚点)+ 一天越过 freeze(让 tail 非空)
        ak=AksharedCNSource(hist_fn=_akshare_hist_fn([*dates, "2024-01-04"], close=15.0)),
    )
    out = src.fetch_bars(Symbol.parse("cn.stock.000001"), _START, _END)

    assert list(out.columns) == COLS
    assert not out["ts"].duplicated().any()
    # 增量确实拼上来了 —— 否则这条断言在「静默降级成 jqdata-only」下也会绿,
    # 而降级正是本票**拒绝**的那半个修法。
    assert out["ts"].max() == pd.Timestamp("2024-01-04", tz="UTC")


def test_splice_close_survives_a_duplicated_anchor_date() -> None:
    """同一处缺陷的 **close-series** 面(#653 F4)。

    `splice_close` 与 `splice_bars` 是同一个锚点写法的两个副本(``float(jq.loc[anchor])``),
    第一轮两个都修了,但只有 bars 那个被钉住 —— 复审做的变异(把 `splice_close` 回滚成
    ``.dropna().sort_index()``)让 1223 条测试**全绿**。一个没有测试盯着的修复等于没修:
    下一次重构会顺手把它删掉,而没有任何东西会响。"""
    from quant.data.cn_splice import splice_close

    def series(dates: list[str], vals: list[float]) -> pd.Series:
        return pd.Series(vals, index=pd.to_datetime(dates, utc=True))

    dup_anchor = ["2026-06-25", "2026-06-26", "2026-06-26"]
    jq = series(dup_anchor, [100.0, 102.0, 102.0])
    ak = series(["2026-06-26", "2026-06-29"], [510.0, 515.1])  # 另一个复权基,x5

    out = splice_close(jq, ak)
    assert not out.index.duplicated().any(), f"spliced series still carries a duplicate: {out}"
    assert out.index.is_monotonic_increasing
    # 增量确实拼上来了,且用的是正确的 rebase 比(102/510),不是被重复行搅乱的比
    assert out.loc[pd.Timestamp("2026-06-29", tz="UTC")] == pytest.approx(103.02)
    # ...对称:重复在增量侧同样不得抛
    out2 = splice_close(
        series(["2026-06-25", "2026-06-26"], [100.0, 102.0]),
        series(["2026-06-26", "2026-06-26", "2026-06-29"], [510.0, 510.0, 515.1]),
    )
    assert out2.loc[pd.Timestamp("2026-06-29", tz="UTC")] == pytest.approx(103.02)


def test_float_on_a_duplicated_loc_really_raises_positive_control() -> None:
    """阳性对照:被主张的机制本身。``float()`` 作用在 ``.loc[重复标签]`` 回来的 Series 上
    确实抛 ``TypeError`` —— 若 pandas 哪天允许了,上面两条探针就不再是在量这件事。"""
    frame = pd.DataFrame(
        {"close": [1.0, 2.0]}, index=pd.to_datetime(["2024-01-03", "2024-01-03"], utc=True)
    )
    with pytest.raises(TypeError, match="convert the series"):
        float(frame.loc[pd.Timestamp("2024-01-03", tz="UTC"), "close"])


# ---------------------------------------------------------------------------
# 2 · npz_matrix 不排序
# ---------------------------------------------------------------------------


def test_npz_matrix_sorts_a_non_monotonic_date_axis(tmp_path: Path) -> None:
    """qs-e1nu.21(2):``timestamps.npy`` 乱序时 ``fetch_bars`` 仍须回升序。"""
    from quant.data.sources.npz_matrix_src import NpzMatrixSource

    _write_npz_market(tmp_path, ["2024-01-04", "2024-01-02", "2024-01-03"])
    bars = NpzMatrixSource(tmp_path).fetch_bars(Symbol.parse("us.stock.AAA"), _START, _END)
    assert bars["ts"].is_monotonic_increasing, f"npz_matrix returned {bars['ts'].tolist()}"
    assert bars.index.tolist() == list(range(len(bars))), "排序后必须 reset_index"


def test_the_axis_fixture_is_really_unsorted_positive_control(tmp_path: Path) -> None:
    """阳性对照:如果 fixture 写出去的日期轴本来就是升序的,上面那条探针**从来没有能力
    答错** —— 这正是 qs-ge8a 被撤回时踩的坑(在按日历填充的档案上量存活性)。"""
    _write_npz_market(tmp_path, ["2024-01-04", "2024-01-02", "2024-01-03"])
    axis = pd.to_datetime(pd.Index(np.load(tmp_path / "timestamps.npy", allow_pickle=True)))
    assert not axis.is_monotonic_increasing


# ---------------------------------------------------------------------------
# 3 · 域外 symbol 静默回空
# ---------------------------------------------------------------------------

#: 四个「既不查 supports() 也不做 symbol 映射」的适配器 —— 它们都是对着一个显式本地存储
#: 构造的(jqdata parquet 目录 / pairs.txt 矩阵),于是未知代码就是一个缺失的文件,
#: 而域外市场与它不可区分。
_LOCAL_STORE_ADAPTERS: dict[str, tuple[Callable[[Path], DataSource], str]] = {
    "cn_stock": (lambda t: _cn_stock_src(t), "us.stock.AAPL"),
    "akshare_cn": (lambda t: _akshare_src(), "us.stock.AAPL"),
    "spliced_cn": (lambda t: _spliced_src(t), "us.stock.AAPL"),
    "npz_matrix": (lambda t: _npz_src(t), "cn.stock.000001"),
}


@pytest.mark.parametrize("adapter_id", sorted(_LOCAL_STORE_ADAPTERS))
def test_a_foreign_market_symbol_is_refused(adapter_id: str, tmp_path: Path) -> None:
    """qs-e1nu.21(3):域外 symbol 是**调用点的路由 bug**,必须抛,不能静默回空。

    回空的代价:与「这只票合法但没数据」不可区分,调用方于是把一个洞记成事实 —— 横截面
    面板里这就是一列凭空消失的成分股,不会有任何东西报错。"""
    make, foreign = _LOCAL_STORE_ADAPTERS[adapter_id]
    src = make(tmp_path)
    with pytest.raises(ValueError):
        src.fetch_bars(Symbol.parse(foreign), _START, _END)


@pytest.mark.parametrize("adapter_id", sorted(_LOCAL_STORE_ADAPTERS))
def test_the_adapters_own_market_still_works_positive_control(
    adapter_id: str, tmp_path: Path
) -> None:
    """阳性对照:守卫不能宽到把自家市场也挡了。同一个适配器对它**声明的**市场里一个
    没有数据的代码,仍须回空 frame(而不是抛)—— 这是 base.py 的既有契约。"""
    make, _ = _LOCAL_STORE_ADAPTERS[adapter_id]
    src = make(tmp_path)
    own = Symbol.parse(f"{src.supported_markets[0]}.ZZZZZZ")
    out = src.fetch_bars(own, _START, _END)
    assert out.empty
    assert list(out.columns) == COLS


# ---------------------------------------------------------------------------
# 4 · 空 frame 的 dtype
# ---------------------------------------------------------------------------


def test_empty_bars_helper_is_typed() -> None:
    """qs-e1nu.21(4):共享的空 bars frame 带 dtype —— 单缝修,适配器各自
    ``pd.DataFrame(columns=...)`` 的写法收敛到这一处。"""
    from quant.data.base import empty_bars

    df = empty_bars()
    assert list(df.columns) == COLS
    assert df.empty
    assert isinstance(df["ts"].dtype, pd.DatetimeTZDtype)
    assert str(df["ts"].dt.tz) == "UTC"  # object dtype 时这一行本身就抛 AttributeError
    for col in COLS[1:]:
        assert df[col].dtype == np.float64, f"{col} is {df[col].dtype}"


def test_a_dataless_symbol_returns_a_typed_empty_frame(tmp_path: Path) -> None:
    """同一条,穿过适配器:空结果的 ``ts`` 必须和非空结果同 dtype。

    两个代表:一个本地存储型(``cn_stock``,缺文件)、一个远端型(``yfinance``,vendor 回空)——
    覆盖两种「没有数据」的来路。"""
    from quant.data.sources.cn_stock_src import CNStockSource
    from quant.data.sources.yfinance_src import YFinanceSource

    (tmp_path / "cn" / "daily" / "price").mkdir(parents=True, exist_ok=True)
    cn = CNStockSource(root=tmp_path / "cn").fetch_bars(
        Symbol.parse("cn.stock.000001"), _START, _END
    )
    with patch("yfinance.download", return_value=pd.DataFrame()):
        yf = YFinanceSource().fetch_bars(Symbol.parse("us.stock.AAPL"), _START, _END)

    for adapter_id, df in (("cn_stock", cn), ("yfinance", yf)):
        assert df.empty, adapter_id
        assert isinstance(df["ts"].dtype, pd.DatetimeTZDtype), f"{adapter_id}: {df['ts'].dtype}"
        assert str(df["ts"].dt.tz) == "UTC", adapter_id


def test_concatenating_an_empty_frame_is_warning_free_and_keeps_tz() -> None:
    """空 frame 是 object dtype 的**下游代价**,也是这条主张的引信:每个按 symbol 扇入
    ``concat`` 的地方都在等 pandas 把「空条目参与 dtype 决议」的 FutureWarning 变成行为改变
    —— 那天起 ``ts`` 会变回 object dtype,而没有任何东西会报错。"""
    from quant.data.base import empty_bars

    populated = _bars_frame(["2024-01-02", "2024-01-03"])
    with warnings.catch_warnings():
        warnings.simplefilter("error", FutureWarning)
        out = pd.concat([empty_bars(), populated], ignore_index=True)
    assert isinstance(out["ts"].dtype, pd.DatetimeTZDtype)
    assert len(out) == 2


def test_an_object_dtype_empty_frame_really_poisons_the_concat_positive_control() -> None:
    """阳性对照:被主张的代价是真的。老写法(``pd.DataFrame(columns=...)``)参与同一个
    concat 时,pandas 2 确实会警告 —— 没有这一条,上面那条探针可能只是在量「concat 不报警」。"""
    legacy_empty = pd.DataFrame(columns=COLS)
    populated = _bars_frame(["2024-01-02"])
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", FutureWarning)
        pd.concat([legacy_empty, populated], ignore_index=True)
    assert any(issubclass(w.category, FutureWarning) for w in caught), (
        "pandas 不再对空条目参与 dtype 决议发警告 —— 这条主张的引信已改变,重读 pandas "
        "changelog 再决定探针还量不量这件事"
    )


# ---------------------------------------------------------------------------
# 5 · 去重
# ---------------------------------------------------------------------------


def test_yahoo_chart_dedups_after_daily_normalization() -> None:
    """qs-e1nu.21(5):``yahoo_chart`` 是唯一**制造**重复的适配器,而修的位置是载荷。

    两根 v8 bar 各自带着不同的时刻(14:30 / 20:00),``_parse`` 里加 ``drop_duplicates``
    **删不掉任何一行** —— 重复是下游 ``fetch_bars`` 里 ``.dt.normalize()`` 把它们压到同一个
    日期键时**才产生**的。所以去重必须在 normalize 之后。本条断言直接量那个位置。"""
    from quant.data.sources.yahoo_chart_src import YahooChartSource

    payload = _yahoo_payload([_secs("2024-01-02 14:30"), _secs("2024-01-02 20:00")])
    with patch(
        "quant.data.sources.yahoo_chart_src.requests.get", return_value=_json_response(payload)
    ):
        daily = YahooChartSource().fetch_bars(Symbol.parse("us.stock.AAPL"), _START, _END)

    assert len(daily) == 1, f"yahoo_chart kept {len(daily)} rows for one trading date"
    assert not daily["ts"].duplicated().any()


def test_parse_level_dedup_would_not_have_caught_it_positive_control() -> None:
    """阳性对照,也是**指路**:同一份载荷在 ``_parse`` 出口处**没有**重复(两个时刻不同),
    所以「在 sort_values 旁边加一句 drop_duplicates」这个看起来最自然的修法删 0 行。
    这条对照的作用是让那个错误修法当场露馅,而不是让上面那条探针红着说不清为什么。"""
    from quant.data.sources.yahoo_chart_src import YahooChartSource

    parsed = YahooChartSource._parse(
        _yahoo_payload([_secs("2024-01-02 14:30"), _secs("2024-01-02 20:00")])
    )
    assert len(parsed) == 2
    assert not parsed["ts"].duplicated().any(), "重复尚不存在 —— _parse 处去重是空操作"


@pytest.mark.parametrize(
    "adapter_id", ["cn_stock", "akshare_cn", "npz_matrix", "yfinance", "ib", "yahoo_chart"]
)
def test_duplicate_vendor_timestamps_are_deduplicated(adapter_id: str, tmp_path: Path) -> None:
    """其余透传重复的适配器。去重不是防御性的:任何 ``reindex``/join on ``ts`` 的消费方
    都假设了它,而 ``spliced_cn`` 的崩溃正是「两个构件都不去重」直接兑现的。"""
    df = _FIXTURES[adapter_id](["2024-01-03", "2024-01-02", "2024-01-03"], tmp_path)
    assert not df["ts"].duplicated().any(), f"{adapter_id} emitted {df['ts'].tolist()}"
    assert len(df) == 2


def test_a_duplicated_archive_row_does_not_move_any_adjusted_close(tmp_path: Path) -> None:
    """qs-e1nu.21(5) 的**值**判据,不是形状判据 —— 复审(#653)抓到的第七个问题就在这条缝上。

    `CNStockSource._adjust` 在 fornax 的真实 schema 下走 ``pre_close`` 分支:
    ``close/pre_close - 1`` 反向**累乘**成总收益指数。重复的一行于是把那天的收益放进
    cumprod 链**两次** —— 10 → 11(+10%)→ 12.1(+10%) 的档案,把中间那天写两遍,输出会变成
    10.00 / 12.10 / 13.31:那天成了 +21%,而**整条尾巴**跟着抬高。

    这个坏法最要命的地方是它**形状完美**:排好序、无重复 ts、列和 dtype 全对。任何只断形状的
    测试都抓不到,而 `splice_bars` 会拿这个虚高的锚点去重定基整条 AkShare 尾巴。所以去重必须
    发生在 `_adjust` **之前**;这条断言把「去重后的价格 == 干净档案的价格」钉死,位置写错就红。

    fixture 刻意用 fornax 的真实 schema(``pre_close`` 有值、``factor`` 恒 1.0):这正是第一轮
    漏掉它的原因 —— 原 fixture 只写 ``factor``,而 ``factor`` 分支是逐行相乘、对重复免疫,
    于是探针从来没有走过生产数据实际走的那条分支。"""
    from quant.data.sources.cn_stock_src import CNStockSource

    dates = ["2024-01-02", "2024-01-03", "2024-01-04"]
    closes = [10.0, 11.0, 12.1]  # +10% 每天

    _write_fornax_jqdata_parquet(tmp_path / "clean", "000001", dates, closes)
    _write_fornax_jqdata_parquet(tmp_path / "dup", "000001", dates, closes, duplicate="2024-01-03")

    sym = Symbol.parse("cn.stock.000001")
    clean = CNStockSource(root=tmp_path / "clean").fetch_bars(sym, _START, _END)
    dup = CNStockSource(root=tmp_path / "dup").fetch_bars(sym, _START, _END)

    pd.testing.assert_frame_equal(dup, clean)
    # ...and spelled out, so a failure names the corruption rather than dumping a frame diff:
    assert dup["close"].tolist() == pytest.approx([10.0, 11.0, 12.1]), (
        "重复的档案行进了 cumprod —— 去重发生在 _adjust 之后"
    )
    assert dup["close"].pct_change().dropna().tolist() == pytest.approx([0.1, 0.1])


def test_the_duplicate_really_double_compounds_when_it_reaches_adjust_positive_control(
    tmp_path: Path,
) -> None:
    """阳性对照:上面那条断言量的是真事。直接把带重复行的档案喂给 ``_adjust``(即绕过修好的
    去重位置),中间那天确实变成 12.1 而不是 11.0 —— 也就是说,只要去重晚一步,损坏就发生。

    这条同时钉住 fixture 走的是 ``pre_close`` 分支:若哪天 fixture 退回只写 ``factor``,
    这里会拿到 11.0,对照当场失效并说明原因。"""
    from quant.data.sources.cn_stock_src import _adjust

    _write_fornax_jqdata_parquet(
        tmp_path / "dup",
        "000001",
        ["2024-01-02", "2024-01-03", "2024-01-04"],
        [10.0, 11.0, 12.1],
        duplicate="2024-01-03",
    )
    raw = pd.read_parquet(tmp_path / "dup" / "daily" / "price" / "000001.parquet")
    assert "pre_close" in raw.columns, "fixture 必须走 pre_close 分支(生产数据走的那条)"
    adj, _scale = _adjust(raw.sort_values("date", kind="stable").reset_index(drop=True))
    assert adj.tolist() == pytest.approx([10.0, 11.0, 12.1, 13.31]), (
        "重复行没有双重复利 —— 这条对照失去了检测能力,重读 _adjust"
    )


def test_the_dedup_fixtures_really_feed_a_duplicate_positive_control(tmp_path: Path) -> None:
    """阳性对照:喂进去的载荷确实带重复。若某个 fixture 在**到达适配器之前**就把重复吃掉了
    (例如 parquet 写入去重、hist_fn 自己 dedup),上面那条探针会在什么都没做的适配器上变绿。"""
    dates = ["2024-01-03", "2024-01-02", "2024-01-03"]
    _write_jqdata_parquet(tmp_path / "cn", "000001", dates)
    on_disk = pd.read_parquet(tmp_path / "cn" / "daily" / "price" / "000001.parquet")
    assert on_disk["date"].duplicated().sum() == 1
    assert _akshare_hist_fn(dates)("000001", "daily", "", "", "hfq")["日期"].duplicated().sum() == 1


def test_raw_bars_and_raw_adjustment_scale_pick_the_same_duplicate_row(tmp_path: Path) -> None:
    """#653 F2:``raw_bars`` 与 ``raw_adjustment_scale`` 在**内容不同**的重复行上必须选同一行。

    这两个函数存在的理由(qs-spuj §2.2)就是「复权乘数只在一处算出,绝不二次推导」——
    ``raw_adjustment_scale`` 的 docstring 逐字这么写。但 ``raw_bars`` 用的是 pandas 默认的
    ``keep="first"``,而 ``raw_adjustment_scale`` 用 ``keep="last"``:同一个 helper、不同的行,
    于是那条保证在**有差异的重复行上早就是假的**。

    而 raw 区的重复行确实可能不同:它是本地档案,重摄入会带来 EODHD 对 ``adjusted_close``
    的修订。第一轮我在 base.py 里把 raw 列进「重发的闭合蜡烛内容相同、选哪份不可观测」的
    具名例外——**那句话对 raw 是错的**,这条断言就是它的反证。"""
    from quant.data.raw import raw_adjustment_scale, raw_bars

    d = tmp_path / "raw" / "eodhd" / "eod" / "US"
    d.mkdir(parents=True, exist_ok=True)
    # 2024-01-03 出现两次,adjusted_close 不同 —— 后写的那行是 vendor 的修订
    pd.DataFrame(
        {
            "date": ["2024-01-02", "2024-01-03", "2024-01-03"],
            "open": [10.0, 10.0, 10.0],
            "high": [10.0, 10.0, 10.0],
            "low": [10.0, 10.0, 10.0],
            "close": [10.0, 10.0, 10.0],
            "adjusted_close": [10.0, 5.0, 8.0],  # 5.0 = 陈旧, 8.0 = 修订
            "volume": [_VOL] * 3,
        }
    ).to_parquet(d / "AAPL.parquet", index=False)

    bars = raw_bars("US", "AAPL", root=str(tmp_path))
    scale = raw_adjustment_scale("US", "AAPL", root=str(tmp_path))
    at = pd.Timestamp("2024-01-03", tz="UTC")

    assert bars.loc[bars["ts"] == at, "close"].tolist() == [8.0], "raw_bars 留下了陈旧的那行"
    # 同一天、同一个乘数:两个函数必须对齐,否则 §2.2 的「只算一处」只是文字
    assert scale.loc[at] == pytest.approx(0.8)
    assert bars.loc[bars["ts"] == at, "close"].iloc[0] / 10.0 == pytest.approx(float(scale.loc[at]))


# ---------------------------------------------------------------------------
# 6 · volume dtype
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "adapter_id", ["cn_stock", "akshare_cn", "yfinance", "yahoo_chart", "ccxt", "openbb"]
)
def test_volume_is_float64_even_for_an_integer_vendor_field(
    adapter_id: str, tmp_path: Path
) -> None:
    """qs-e1nu.21(6):``volume`` 一律 float64。

    这不是洁癖:int64 **装不下 NaN**,于是「这根 bar 没有量」在透传 vendor dtype 的适配器里
    没有可表达的值 —— 只能写 0,而 0 的意思是「量为零」(停牌 / 无成交),与「不知道」是两件
    完全不同的事。下游的流动性过滤、成本模型、capacity 上界都读这一列。

    fixture 一律喂 **int** 量,所以 float64 出来只可能是适配器转的。"""
    df = _FIXTURES[adapter_id](["2024-01-02", "2024-01-03"], tmp_path)
    assert df["volume"].dtype == np.float64, f"{adapter_id}: volume is {df['volume'].dtype}"


def test_spliced_cn_volume_follows_its_history_leg(tmp_path: Path) -> None:
    """``spliced_cn`` 不自己转 —— ``splice_bars`` 原样带过 volume,所以它的 dtype 是
    ``cn_stock`` 的 dtype。单独一条,是因为它是**组合**适配器:修好 cn_stock 而这里仍是
    int64,就说明 splice 路径上有第二处在改 dtype。"""
    from quant.data.sources.akshare_cn_src import AksharedCNSource
    from quant.data.sources.cn_stock_src import CNStockSource
    from quant.data.sources.spliced_cn_src import SplicedCnSource

    dates = ["2024-01-02", "2024-01-03"]
    _write_jqdata_parquet(tmp_path / "cn", "000001", dates)
    src = SplicedCnSource(
        jq=CNStockSource(root=tmp_path / "cn"),
        ak=AksharedCNSource(hist_fn=_akshare_hist_fn([*dates, "2024-01-04"], close=15.0)),
    )
    out = src.fetch_bars(Symbol.parse("cn.stock.000001"), _START, _END)
    assert out["volume"].dtype == np.float64
    assert np.isnan(pd.Series([np.nan], dtype=out["volume"].dtype)).all()  # NaN 可表达


def test_an_int64_column_cannot_hold_nan_positive_control() -> None:
    """阳性对照:被主张的代价是真的 —— int64 列**没有** NaN 的表示。
    这句话是整条 volume 契约的**理由**,写成断言而不是散文(ADR-0012)。

    两种兑现方式都量到:构造时直接抛;就地赋值时 pandas 2 **静默升型成 float64** ——
    后者更阴,因为一列 volume 的 dtype 会因为「有没有碰上缺量的那天」而在不同标的之间
    不一致,而没有任何东西会说一句话。"""
    with pytest.raises(ValueError, match="cannot convert float NaN to integer"):
        pd.Series([np.nan], dtype=np.int64)

    col = pd.Series([1, 2], dtype=np.int64)
    col.iloc[0] = np.nan
    assert col.dtype == np.float64, "int64 列存了 NaN 还留在 int64 —— 重读 pandas changelog"


# ---------------------------------------------------------------------------
# 附:NpzMatrixSource 的类级 supported_markets
# ---------------------------------------------------------------------------


def test_npz_matrix_declares_its_market_on_the_class() -> None:
    """``supported_markets`` 只设实例属性时,类级 introspection 扫不到:任何「哪些适配器服务
    us.stock」的按类扫描在这里都扫到空,而要构造一个实例又需要它无从得知的 root 路径。"""
    from quant.data.sources.npz_matrix_src import NpzMatrixSource

    assert NpzMatrixSource.supported_markets == ("us.stock",)
    # 实例仍可覆盖 —— 一个实例服务一个市场目录,这是该适配器存在的形状。
    assert NpzMatrixSource("/nonexistent", market_full="fx.spot").supported_markets == ("fx.spot",)


# ---------------------------------------------------------------------------
# fixture helpers —— 刻意与 tests/data/test_datasource_contract.py 独立:探针跟着**票**走,
# 不该随舰队级契约测试的重构漂移(ADR-0012:「探针留在仓里,不随票关闭而消失」)。
# ---------------------------------------------------------------------------


def _bars_frame(dates: Sequence[str], *, close: float = 1.5) -> pd.DataFrame:
    n = len(dates)
    return pd.DataFrame(
        {
            "ts": pd.to_datetime(list(dates), utc=True),
            "open": [1.0] * n,
            "high": [2.0] * n,
            "low": [0.5] * n,
            "close": [close] * n,
            "volume": [float(_VOL)] * n,
        }
    )


def _secs(ts: str) -> int:
    return int(pd.Timestamp(ts, tz="UTC").timestamp())


def _json_response(payload: object) -> Mock:
    resp = Mock(status_code=200)
    resp.json.return_value = payload
    resp.raise_for_status.return_value = None
    return resp


def _yahoo_payload(timestamps: list[int]) -> dict[str, Any]:
    n = len(timestamps)
    return {
        "chart": {
            "result": [
                {
                    "meta": {"symbol": "AAPL"},
                    "timestamp": timestamps,
                    "indicators": {
                        "quote": [
                            {
                                "open": [1.0] * n,
                                "high": [2.0] * n,
                                "low": [0.5] * n,
                                "close": [1.5] * n,
                                "volume": [_VOL] * n,
                            }
                        ]
                    },
                }
            ],
            "error": None,
        }
    }


def _write_fornax_jqdata_parquet(
    root: Path,
    code: str,
    dates: Sequence[str],
    closes: Sequence[float],
    *,
    duplicate: str | None = None,
) -> None:
    """The **fornax** jqdata schema: ``pre_close`` populated, ``factor`` a 1.0 no-op.

    Distinct from :func:`_write_jqdata_parquet` on purpose. That one writes ``factor`` only, so
    ``_adjust`` takes its per-row-multiply branch — which is immune to duplicated rows and
    therefore could never have caught the cumprod corruption (#653 F1). Production data takes
    the ``pre_close`` branch, so a probe about *values* has to write ``pre_close``.

    ``duplicate=<date>`` writes that date's row twice, in place (the archive artifact being
    modelled), leaving the ``pre_close`` chain otherwise intact."""
    pdir = root / "daily" / "price"
    pdir.mkdir(parents=True, exist_ok=True)
    # pre_close[i] = the previous row's close; the first bar anchors on itself (zero return).
    rows = [
        (d, c, closes[i - 1] if i else c)
        for i, (d, c) in enumerate(zip(dates, closes, strict=True))
    ]
    if duplicate is not None:
        at = next(i for i, (d, _c, _p) in enumerate(rows) if d == duplicate)
        rows.insert(at + 1, rows[at])
    n = len(rows)
    pd.DataFrame(
        {
            "date": pd.to_datetime([d for d, _c, _p in rows]),
            "open": [c * 0.99 for _d, c, _p in rows],
            "high": [c * 1.01 for _d, c, _p in rows],
            "low": [c * 0.98 for _d, c, _p in rows],
            "close": [c for _d, c, _p in rows],
            "pre_close": [p for _d, _c, p in rows],
            "volume": [_VOL] * n,
            "factor": [1.0] * n,  # fornax: factor is a no-op, pre_close is what adjusts
            "paused": [0.0] * n,
        }
    ).to_parquet(pdir / f"{code}.parquet")


def _write_jqdata_parquet(root: Path, code: str, dates: Sequence[str]) -> None:
    pdir = root / "daily" / "price"
    pdir.mkdir(parents=True, exist_ok=True)
    if not dates:
        return
    n = len(dates)
    pd.DataFrame(
        {
            "date": pd.to_datetime(list(dates)),
            "open": [1.0] * n,
            "high": [2.0] * n,
            "low": [0.5] * n,
            "close": [1.5] * n,
            "volume": [_VOL] * n,  # int:volume dtype 探针靠它证明适配器**转过**
            "factor": [1.0] * n,
            "paused": [0.0] * n,
        }
    ).to_parquet(pdir / f"{code}.parquet")


def _akshare_hist_fn(dates: Sequence[str], *, close: float = 1.5) -> Callable[..., pd.DataFrame]:
    def hist_fn(
        symbol: str, period: str, start_date: str, end_date: str, adjust: str
    ) -> pd.DataFrame:
        n = len(dates)
        if not n:
            return pd.DataFrame()
        return pd.DataFrame(
            {
                "日期": list(dates),
                "股票代码": [symbol] * n,
                "开盘": [1.0] * n,
                "收盘": [close] * n,
                "最高": [2.0] * n,
                "最低": [0.5] * n,
                "成交量": [_VOL] * n,
                "成交额": [1e7] * n,
            }
        )

    return hist_fn


def _write_npz_market(root: Path, dates: Sequence[str]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    n = len(dates)
    (root / "pairs.txt").write_text("AAA\n")
    np.save(root / "timestamps.npy", np.array(list(dates), dtype="datetime64[ns]"))
    np.savez(root / "adjusted_close.npz", data=np.array([[1.5] * n]))
    np.savez(root / "open.npz", data=np.array([[1.0] * n]))
    np.savez(root / "high.npz", data=np.array([[2.0] * n]))
    np.savez(root / "low.npz", data=np.array([[0.5] * n]))
    np.savez(root / "volume.npz", data=np.array([[_VOL] * n]))


def _cn_stock_src(tmp: Path) -> DataSource:
    from quant.data.sources.cn_stock_src import CNStockSource

    (tmp / "cn" / "daily" / "price").mkdir(parents=True, exist_ok=True)
    return CNStockSource(root=tmp / "cn")


def _akshare_src() -> DataSource:
    from quant.data.sources.akshare_cn_src import AksharedCNSource

    return AksharedCNSource(hist_fn=_akshare_hist_fn(()))


def _spliced_src(tmp: Path) -> DataSource:
    from quant.data.sources.akshare_cn_src import AksharedCNSource
    from quant.data.sources.cn_stock_src import CNStockSource
    from quant.data.sources.spliced_cn_src import SplicedCnSource

    root = tmp / "cn_spliced"
    (root / "daily" / "price").mkdir(parents=True, exist_ok=True)
    return SplicedCnSource(
        jq=CNStockSource(root=root), ak=AksharedCNSource(hist_fn=_akshare_hist_fn(()))
    )


def _npz_src(tmp: Path) -> DataSource:
    from quant.data.sources.npz_matrix_src import NpzMatrixSource

    root = tmp / "npz_bare"
    _write_npz_market(root, ["2024-01-02"])
    return NpzMatrixSource(root)


# --- 每个适配器一根「喂这些日期,拿 bars 回来」的管子(全程无网络) --------------------


def _f_cn_stock(dates: Sequence[str], tmp: Path) -> pd.DataFrame:
    from quant.data.sources.cn_stock_src import CNStockSource

    _write_jqdata_parquet(tmp / "cn", "000001", dates)
    return CNStockSource(root=tmp / "cn").fetch_bars(Symbol.parse("cn.stock.000001"), _START, _END)


def _f_akshare_cn(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from quant.data.sources.akshare_cn_src import AksharedCNSource

    return AksharedCNSource(hist_fn=_akshare_hist_fn(dates)).fetch_bars(
        Symbol.parse("cn.stock.000001"), _START, _END
    )


def _f_npz_matrix(dates: Sequence[str], tmp: Path) -> pd.DataFrame:
    from quant.data.sources.npz_matrix_src import NpzMatrixSource

    root = tmp / "npz"
    _write_npz_market(root, dates)
    return NpzMatrixSource(root).fetch_bars(Symbol.parse("us.stock.AAA"), _START, _END)


def _f_yfinance(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from quant.data.sources.yfinance_src import YFinanceSource

    n = len(dates)
    payload = pd.DataFrame(
        {
            "Open": [1.0] * n,
            "High": [2.0] * n,
            "Low": [0.5] * n,
            "Close": [1.5] * n,
            "Volume": [_VOL] * n,
        },
        index=pd.DatetimeIndex(pd.to_datetime(list(dates)), name="Date"),
    )
    with patch("yfinance.download", return_value=payload):
        return YFinanceSource().fetch_bars(Symbol.parse("us.stock.AAPL"), _START, _END)


def _f_ib(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from types import SimpleNamespace

    from quant.data.sources.ib_source import IBSource

    raw = [
        SimpleNamespace(
            ts_event=int(pd.Timestamp(d, tz="UTC").value),
            ts_init=int(pd.Timestamp(d, tz="UTC").value),  # 适配器读 ts_init(bar 收盘,qs-3jxz)
            open=1.0,
            high=2.0,
            low=0.5,
            close=1.5,
            volume=_VOL,
        )
        for d in dates
    ]
    return IBSource(fetch_fn=lambda **_kw: raw, min_request_interval=0.0).fetch_bars(
        Symbol.parse("us.stock.AAPL"), _START, _END
    )


def _f_yahoo_chart(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from quant.data.sources.yahoo_chart_src import YahooChartSource

    payload = _yahoo_payload([_secs(f"{d} 14:30") for d in dates])
    with patch(
        "quant.data.sources.yahoo_chart_src.requests.get", return_value=_json_response(payload)
    ):
        return YahooChartSource().fetch_bars(Symbol.parse("us.stock.AAPL"), _START, _END)


def _f_ccxt(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from unittest.mock import MagicMock

    from quant.data.sources.ccxt_src import CCXTSource

    rows = [
        [int(pd.Timestamp(d, tz="UTC").value // 1_000_000), 1.0, 2.0, 0.5, 1.5, _VOL] for d in dates
    ]
    with patch("ccxt.binance") as ex_cls:
        ex = MagicMock()
        ex.fetch_ohlcv.side_effect = [rows, []]  # 适配器分页到空批为止
        ex_cls.return_value = ex
        return CCXTSource(exchange="binance").fetch_bars(
            Symbol.parse("crypto.spot.BTC/USDT"), _START, _END
        )


def _f_openbb(dates: Sequence[str], _tmp: Path) -> pd.DataFrame:
    from quant.data.openbb.source import OpenBBSource

    n = len(dates)
    frame = pd.DataFrame(
        {
            "date": list(dates),
            "open": [1.0] * n,
            "high": [2.0] * n,
            "low": [0.5] * n,
            "close": [1.5] * n,
            "volume": [_VOL] * n,
        }
    )
    return OpenBBSource(fetch_fn=lambda **_kw: frame).fetch_bars(
        Symbol.parse("us.stock.AAPL"), _START, _END
    )


_FIXTURES: dict[str, Callable[[Sequence[str], Path], pd.DataFrame]] = {
    "cn_stock": _f_cn_stock,
    "akshare_cn": _f_akshare_cn,
    "npz_matrix": _f_npz_matrix,
    "yfinance": _f_yfinance,
    "ib": _f_ib,
    "yahoo_chart": _f_yahoo_chart,
    "ccxt": _f_ccxt,
    "openbb": _f_openbb,
}
