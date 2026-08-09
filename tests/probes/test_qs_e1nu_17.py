"""三份 npz 契约声明 `pit: true`,而它们的宇宙是「当前在市快照 + 向前回填」(qs-e1nu.17)。

`config/data_contracts/_TEMPLATE.yaml:28` 把 `pit` 定义为「point-in-time correct (no
lookahead)」。`global_equity.yaml` / `crypto_prices.yaml` / `fx_rates.yaml` 三份都声明
`pit: true`,而 `notes` 里对宇宙怎么来的只字未提。这三份读的是同一批 fornax npz 矩阵
(`pairs.txt` + `timestamps.npy` + (names x dates) 矩阵),也就是 qs-5kkj 实测过的那一批:
2026-08-02 在 `~/dataset/stock_data/us`(51 687 ticker x 16 778 日,1962→2026),在有 ≥250
观测的 46 657 只里末次观测年份只有 6 个取值且全部 ≥2021 —— 64 年零退市。名单本身是回填的
今日在市快照,**在宇宙构造这一维就是前视**,所以 `pit: true` 按模板自己的定义就是假的。

而 `quant.data.crossasset` 的 `global_equity_panel` / `fx_panel` / `crypto_panel` 绕开
`NpzMatrixSource` 读同一批 npz,docstring 零警示(后两个根本没有 docstring)。一个人可以
完整走过这条路 —— 读契约(`pit: true`)、调 loader(无警示)—— 而从头到尾没被告知任何事。
「读者到此看到什么」是这个缺陷剩余价值最高的裸露点。

**范围纪律,本探针最重要的一条。** 只有 `stock_data/us` 被实测过。`fx_data` 是货币对宇宙、
`crypto_data` 是交易对宇宙,都**不是**股票退市宇宙,谁也没量过它们。对它们诚实的说法是
「同款 currently-listed-snapshot 构造,**未实测**」;把 ENRN / 51 687 那批 us 专属证据抄进
它们的说明里,是用一次修复制造**一条新的假事实**,而且是更难发现的那种 —— 它长得像刚被
核实过。`test_the_unmeasured_dirs_do_not_borrow_the_us_measurement` 守的就是这一侧。翻成
`pit: false` 记录的是**「PIT 这个主张没有证据」**,不是「偏差已被量化」。

**为什么不新增 schema 字段**(本票 AC 的第三问,裁决:不加)。`Contract` 是一个固定字段
列表,`from_dict` 按硬编码 `known` 集**过滤**未知键 —— 只在 YAML 里写 `survivorship_free:`
而不同时改 `contract.py` / `_TEMPLATE.yaml` / `to_dict` / `warehouse_report`,读回来什么都
没有,**而 YAML 里看着有**(比不写更坏)。加上 `pit` 全仓只有两个消费方
(`cli.py:1471` 打印 yes/no、`warehouse_report.py:269` 拷进报告),**零闸依赖它** —— 一个零
闸消费者的新字段不值那四处改动。所以走轻量:把假的布尔翻正,真事实写进 `notes`。
`test_an_unknown_contract_field_is_silently_dropped_schema_ruling` 把「静默丢弃」这个事实
钉在仓里,免得下一个人重新发现一遍。

**探针钉的是规格文本,不是数据。** 数据在借用服务器 fornax 上,CI 摸不到(qs-5kkj 同款
约束)——「去问那 51 687 行」不是能留在仓里的判据,「仓库里的规格还在不在说那句没有证据的
话」才是。守卫是**双向**的:既要求真警示在(`warns_about_the_universe`),也禁止越界主张
回来(`borrows_us_evidence`)—— 因为沉默的 docstring 和骗人的 docstring 对读者是同一件事。

阳性对照用**语义标签**(「检测器会响吗」「闸能变绿吗」「会不会无差别开火」)而不是序号:
序号把**位置**这个事实抄进散文,任何一次插入或重排都会静默地把它变成假话。
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from quant.data import crossasset
from quant.data.contract import load_catalog

_CROSSASSET = Path(crossasset.__file__)

#: 读同一批 fornax npz 矩阵的三份契约。
_NPZ_CONTRACTS = ("crypto.prices", "fx.rates", "global.equity")
#: 绕开 `NpzMatrixSource` 读同一批 npz 的第二读者。
_NPZ_LOADERS = ("crypto_panel", "fx_panel", "global_equity_panel")
#: 唯一被实测过的目录是 `stock_data/us`,它只在 global.equity / global_equity_panel 名下。
#: 其余四份文本只许说「同款构造,未实测」。
_MEASURED = frozenset({"global.equity", "global_equity_panel"})
#: 真 PIT 的对照组:PIT 指数成分(含退市名)、按 filing date 归档的 EDGAR、ALFRED vintage。
#: 它们必须**保持** `pit: true` —— 没有这一条,「三份 npz 是 False」也可能只是因为探针
#: 对所有契约无差别开火,那样修好的不是诚实性,是把 `pit` 这个字段整体废掉。
_GENUINELY_PIT = ("cn.index_components", "us.edgar_fundamentals", "macro.vintage")

#: 「名单是回填的今日在市快照」的说法。**双语** —— 契约的 `notes` 是英文,而 `crossasset`
#: 的 docstring 是中文;一个只认英文的检测器会要求把中文模块改写成英文,那是探针在规定散文
#: 用哪种语言,不是在量读者被告知了什么。
_SNAPSHOT = re.compile(r"currently[\s-]*listed[\s-]*snapshot|在市快照", re.IGNORECASE)
#: 幸存者偏差。刻意**不**要求否定句 —— 一个需要读者辨认否定词才不误读的警告不该这么写。
_BIAS = re.compile(r"survivor(?:ship)?[\s-]*bias|幸存者偏差", re.IGNORECASE)
#: 去处:读者要能查到那份实测,否则只是一句无从核实的形容词。
_POINTER = re.compile(r"NpzMatrixSource|qs-5kkj", re.IGNORECASE)
#: us 专属证据 —— qs-5kkj 2026-08-02 只在 `stock_data/us` 上量出来的东西。
_US_EVIDENCE = re.compile(
    r"\bENRN\b|\bLEH\b|\bWCOM\b|\bSIVB\b|51[\s,_]?687|16[\s,_]?778|46[\s,_]?657"
)
#: 「这一处没量过」的自认。
_UNMEASURED = re.compile(r"not\s+(?:yet\s+)?(?:been\s+)?measured|unmeasured|未实测", re.IGNORECASE)


def warns_about_the_universe(text: str) -> bool:
    """这段文字有没有告诉读者:名单是回填的今日在市快照,而且给了一个能查到实测的去处。

    三样都要。只说 `survivorship bias` 不说构造,读者不知道该怀疑什么;说了构造不给去处,
    读者查不到 qs-5kkj 那份实测,只能选择相信 —— 而本票修的正是「读者被要求相信」。
    """
    return bool(_SNAPSHOT.search(text) and _BIAS.search(text) and _POINTER.search(text))


def borrows_us_evidence(text: str) -> bool:
    """把 `stock_data/us` 的实测证据搬进一份没量过的数据集的说明里。"""
    return bool(_US_EVIDENCE.search(text))


def admits_it_is_unmeasured(text: str) -> bool:
    """有没有承认「这一处没量过」—— 未实测和已实测干净,对读者是完全不同的两件事。"""
    return bool(_UNMEASURED.search(text))


def docstrings_of(source: str, names: tuple[str, ...]) -> dict[str, str]:
    """`source` 里这些函数的 docstring(没有 docstring → 空串)。

    用 AST 读**仓库里的源码**,不是 `fn.__doc__`:后者在 `python -OO` 下是 None,一道会因为
    解释器参数而变绿的闸不是闸。只认 docstring 不认 `#` 注释 —— docstring 是**规格**
    (`help()` 里读者看得到),注释只是旁白。
    """
    out = dict.fromkeys(names, "")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.FunctionDef) and node.name in out:
            out[node.name] = ast.get_docstring(node) or ""
    return out


def loader_docstrings() -> dict[str, str]:
    return docstrings_of(_CROSSASSET.read_text(encoding="utf-8"), _NPZ_LOADERS)


def spec_texts() -> dict[str, str]:
    """读者可能读到的六份规格文本:三份契约的 `notes` + 三个 loader 的 docstring。"""
    catalog = load_catalog()
    return {cid: catalog[cid].notes for cid in _NPZ_CONTRACTS} | loader_docstrings()


@pytest.mark.xfail(strict=True, reason="qs-e1nu.17 未修:三份 npz 契约仍声明 pit: true")
def test_the_npz_contracts_do_not_declare_themselves_point_in_time() -> None:
    """核心契约:`pit` 按 `_TEMPLATE.yaml:28` 的定义 = 无前视,而回填的今日在市名单有前视。

    逐条比字典而不是 `all(...)`:失败信息要直接说出**是哪几份**还在声明 true。
    """
    catalog = load_catalog()

    assert {cid: catalog[cid].pit for cid in _NPZ_CONTRACTS} == dict.fromkeys(_NPZ_CONTRACTS, False)


@pytest.mark.xfail(strict=True, reason="qs-e1nu.17 未修:三份契约的 notes 对宇宙构造只字未提")
def test_the_npz_contracts_notes_tell_the_reader_how_the_universe_was_built() -> None:
    """反向的一半:布尔翻正只是不再骗人,`notes` 才是读者知道该怀疑什么的地方。

    `_TEMPLATE.yaml:35` 要求 notes 写「the typical way to MISUSE this dataset」—— 对这三份
    而言,典型误用就是拿它跑横截面并**相信一个正结果**。只把 `pit` 改成 false 而 notes 仍旧
    沉默,读者看到的是一个没有解释的布尔,下一个人完全可能好心把它改回来。
    """
    notes = {cid: warns_about_the_universe(text) for cid, text in spec_texts().items()}

    assert {k: v for k, v in notes.items() if k in _NPZ_CONTRACTS} == dict.fromkeys(
        _NPZ_CONTRACTS, True
    )


@pytest.mark.xfail(strict=True, reason="qs-e1nu.17 未修:crossasset 三个 loader docstring 零警示")
def test_the_crossasset_loaders_warn_their_own_readers() -> None:
    """第二读者:`crossasset` 三个 loader 绕开 `NpzMatrixSource` 读同一批 npz。

    qs-5kkj 修的是 adapter 那条路,走这条路的人读到的还是零警示 —— `fx_panel` / `crypto_panel`
    甚至完全没有 docstring。这正是 qs-5kkj 自己的 `_NOTES` 白名单注释要求的:「任何新的 npz
    面板消费方都要加进来」。
    """
    docs = {name: warns_about_the_universe(text) for name, text in loader_docstrings().items()}

    assert docs == dict.fromkeys(_NPZ_LOADERS, True)


@pytest.mark.xfail(strict=True, reason="qs-e1nu.17 未修:六份文本都没承认 fx/crypto 未实测")
def test_the_unmeasured_dirs_do_not_borrow_the_us_measurement() -> None:
    """范围纪律:只有 `stock_data/us` 被量过,别处只许说「同款构造,未实测」。

    两侧都验。**不许冒领**:把 ENRN / 51 687 抄进 fx/crypto 的说明,是用一次修复制造一条新
    的假事实。**必须自认**:六份文本都要说出自己哪一部分没量过 —— `global.equity` 的 11 个
    非美目录同样没量过,它拿着 us 的实测不等于拿着自己的。
    """
    texts = spec_texts()

    borrowed = {k: borrows_us_evidence(v) for k, v in texts.items() if k not in _MEASURED}
    silent = {k: not admits_it_is_unmeasured(v) for k, v in texts.items()}

    assert borrowed == dict.fromkeys(borrowed, False)
    assert silent == dict.fromkeys(silent, False)


def test_the_probe_does_not_fire_on_genuinely_pit_datasets_positive_control() -> None:
    """阳性对照(**会不会无差别开火**):真 PIT 的契约必须保持 `pit: true`。

    PIT 指数成分(含退市名)、按 filing date 归档的 EDGAR、ALFRED vintage —— 这三份的 `pit`
    是**对的**。没有这条对照,「三份 npz 变成 False」也可能是因为有人把 `pit` 这个字段整体
    废掉了,而那不是诚实,是把仪表拆了。
    """
    catalog = load_catalog()

    assert {cid: catalog[cid].pit for cid in _GENUINELY_PIT} == dict.fromkeys(_GENUINELY_PIT, True)


def test_the_warning_check_answers_both_directions_positive_control() -> None:
    """阳性对照(**检测器会响吗 / 闸能变绿吗**)。

    只验「响」那一侧的话,一个恒假的检测器看起来和一道真闸一模一样;只验「绿」那一侧的话,
    唯一能满足它的做法可能是把话删干净 —— 而那正好销毁本次修复的全部价值。
    """
    honest = (
        "The ticker list is the vendor's currently-listed snapshot back-filled through history, so "
        "this universe is survivor-biased; see NpzMatrixSource for the measurement (qs-5kkj)."
    )

    # 中文那一侧同样要验:契约的 notes 是英文、crossasset 的 docstring 是中文,双语分支若只有
    # 一半被验过,另一半就是没人量过的死代码 —— 而它守的恰好是本票要改的那三个 docstring。
    honest_zh = (
        "宇宙是当前在市快照 + 向前回填,退市的名字不在矩阵里(幸存者偏差),"
        "完整实测见 NpzMatrixSource。"
    )

    assert warns_about_the_universe(honest)
    assert warns_about_the_universe(honest_zh)
    assert not warns_about_the_universe("")  # 根本没有 docstring
    assert not warns_about_the_universe("price panel complete; carry is NOT here.")  # 沉默
    assert not warns_about_the_universe(
        "stock_data/<country> npz -> (date x ticker) close。"
    )  # 沉默
    assert not warns_about_the_universe("survivorship bias applies.")  # 有词,没说构造也没去处
    # 说了构造、说了偏差,但读者无从核实 —— 一句要求被相信的形容词
    assert not warns_about_the_universe("a currently-listed snapshot; survivorship bias is severe.")
    assert not warns_about_the_universe("当前在市快照,幸存者偏差严重。")


def test_the_scope_guard_separates_measured_from_assumed_positive_control() -> None:
    """阳性对照(**范围纪律那条闸真的能响吗**)。

    冒领版有 us 专属证据、且不承认未实测;诚实版指向 us 的实测**作为构造的旁证**,同时明说
    自己这一处没量过。检测器必须分得开这两者 —— 否则「没有冒领」只是因为它从不响。
    """
    borrowed = (
        "currently-listed snapshot, survivor-biased — measured 2026-08-02: 51 687 pairs, ENRN "
        "absent (NpzMatrixSource)."
    )
    honest = (
        "same currently-listed-snapshot construction as stock_data/us (survivor-biased there, "
        "NpzMatrixSource / qs-5kkj); this dir has not been measured."
    )

    assert borrows_us_evidence(borrowed)
    assert not admits_it_is_unmeasured(borrowed)
    assert not borrows_us_evidence(honest)
    assert admits_it_is_unmeasured(honest)
    assert warns_about_the_universe(honest)  # 诚实版仍然过得了「真警示在吗」那道闸


def test_the_docstring_reader_ignores_comments_positive_control() -> None:
    """阳性对照(**量的是 docstring 不是注释**)。

    一句写在 `#` 后面的警告不会出现在 `help()` 里,读者到此仍然看不到 —— 两者严重度不同,
    分开量才看得出该修哪一处。
    """
    comment_only = (
        "def fx_panel():\n"
        "    # currently-listed snapshot, survivor-biased — see NpzMatrixSource\n"
        "    pass\n"
    )
    real = (
        "def fx_panel():\n"
        '    """currently-listed snapshot, survivor-biased — see NpzMatrixSource."""\n'
    )

    assert docstrings_of(comment_only, ("fx_panel",)) == {"fx_panel": ""}
    assert warns_about_the_universe(docstrings_of(real, ("fx_panel",))["fx_panel"])


def test_an_unknown_contract_field_is_silently_dropped_schema_ruling(tmp_path: Path) -> None:
    """裁决记录(本票 AC 第三问):**不**新增 `survivorship_free` 字段,因为半场新增会静默失败。

    `Contract.from_dict` 按硬编码 `known` 集过滤未知键。只在 YAML 里加字段而不同时改
    `contract.py` / `_TEMPLATE.yaml` / `to_dict` / `warehouse_report`,读回来什么都没有,
    **而 YAML 里看着有** —— 一个比不写更坏的结局。这条把那个行为钉成可执行事实。

    同时验 `pit` 这个字段**确实被读进来了**:否则上面「三份都是 False」也可能只是因为
    `from_dict` 根本没在解析它。
    """
    (tmp_path / "fake.yaml").write_text(
        "id: fake.npz\nsource: crossasset\nstage: raw\npath: x/{c}.npz\ngrain: n x date\n"
        "schema:\n  date: datetime\n  close: float\npit: true\nsurvivorship_free: false\n",
        encoding="utf-8",
    )

    c = load_catalog(tmp_path)["fake.npz"]

    assert c.pit is True  # 字段确实被解析
    assert not hasattr(c, "survivorship_free")  # 未知键静默丢弃
    assert "survivorship_free" not in c.to_dict()
