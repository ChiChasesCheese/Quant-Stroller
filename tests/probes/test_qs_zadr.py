"""CLI 违反了 `reports.py` 自己写下的契约:数字必须产在 reports 里(qs-zadr)。

`reports.py` 开篇就是这条契约:「Streamlit、CLI 和 web 后端都是 **THIN rendering shells**;
它们显示的每个数字/序列都在这里产生」。web 层遵守了,CLI 没有。

`factor_report`(约 137 行)把 F1/F3/F4/F5 那条线**整条重写**了一遍 —— 自己建 `FactorModel`、
自己 `factor_neutralize`、自己 `attribute_pnl`、自己算 capacity 与 decay —— 而
`reports.factor_lab` 就是为这件事存在的。只有 `--ensemble` 分支在末尾回头调了
`reports.ensemble_lab`。

**qs-e1nu.11 只搬了它的位置,没有碰这个主张**:`factor_report` 从 `cli.py` 搬到
`quant/reports/commands.py`,`reports.py` 变成 `reports/__init__.py`。路径随之更新——
不更新的话 `_names_called_by` 会因为「函数不在那个文件里」而抛断言,探针照样红,
但红的原因错了,而这正是本文件下面警告过的 qs-ge8a 失效模式。分叉本身一行未动。

于是「这个数字从哪来」有两个答案(web 一个、CLI 一个),而两份实现已经分叉。

探针用 AST 读**同一个函数**调用了哪些名字。这样做而不是跑一遍 CLI,是因为跑它需要
`.baseline_cache`:那样探针会在没有缓存的机器上因为**别的原因**变红,而一条会因错误原因
变红的探针,和一条量错东西的探针一样坏(qs-ge8a 的教训)。

阳性对照因此格外干净:**同一个函数、同一套提取逻辑**,`ensemble_lab` 找得到、
`factor_lab` 找不到 —— 提取器没问题,缺的是那次委托。
"""

from __future__ import annotations

import ast
from pathlib import Path

# 命令自 qs-e1nu.11 起住在拥有它的包里,不再住在 cli.py。
_FACTOR_REPORT = Path("src/quant/reports/commands.py")
_CONTRACT = Path("src/quant/reports/__init__.py")


def _names_called_by(func_name: str, *, path: Path = _FACTOR_REPORT) -> set[str]:
    """`func_name` 函数体里出现的所有被调用名(含 `mod.attr` 的 attr 部分)。"""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == func_name:
            called: set[str] = set()
            for sub in ast.walk(node):
                if isinstance(sub, ast.Call):
                    fn = sub.func
                    if isinstance(fn, ast.Name):
                        called.add(fn.id)
                    elif isinstance(fn, ast.Attribute):
                        called.add(fn.attr)
                elif isinstance(sub, ast.ImportFrom):  # `from quant.reports import ensemble_lab`
                    called.update(a.name for a in sub.names)
            return called
    raise AssertionError(f"{func_name} not found in {path}")


def test_the_cli_factor_report_gets_its_numbers_from_reports() -> None:
    """核心契约:CLI 是薄壳 —— 它显示的数字必须产在 `reports` 里。"""
    assert "factor_lab" in _names_called_by("factor_report")


def test_the_same_function_does_delegate_for_ensemble_positive_control() -> None:
    """阳性对照:同一个函数、同一套提取逻辑,`ensemble_lab` **找得到**。

    这一条同时证明两件事:提取器工作正常(不是「什么都找不到」),以及这个 CLI 命令
    **有能力**委托 —— 所以上面那条红是「没委托」,不是「委托不了」。
    """
    assert "ensemble_lab" in _names_called_by("factor_report")


def test_the_web_layer_does_honour_the_contract_positive_control() -> None:
    """第二个阳性对照:契约不是空文 —— web 层确实按它办。

    没有这一条,「CLI 违约」可能只是因为这条契约根本没人遵守,那这张票就该是
    「删掉那段 docstring」而不是「把 110 行搬回去」。
    """
    web = " ".join(p.read_text(encoding="utf-8") for p in Path("src/quant/web").rglob("*.py"))

    assert "factor_lab" in web


def test_the_declared_contract_still_says_so_positive_control() -> None:
    """第三个阳性对照:钉住契约原文。

    契约若被人悄悄删掉,这条会先红 —— 免得「CLI 违约」这个主张在契约已经不存在之后
    还挂在那里假装成立。
    """
    contract = _CONTRACT.read_text(encoding="utf-8")[:1200]

    assert "THIN" in contract and "every number" in contract


def test_the_delegation_survived_the_cli_split_positive_control() -> None:
    """qs-e1nu.11 把命令从 cli.py 拆进各自的包 —— 这条钉住修复**跟着函数搬了家**。

    修复最初写在 `src/quant/cli.py` 里;合并回 main 时那个文件已被掏空成加载器,
    实现搬到了 `reports/commands.py`,而内联分叉**原封不动跟着搬了过去**。
    一次跟着重构走丢的修复,和从没修过没有区别。
    """
    assert not Path("src/quant/cli.py").read_text(encoding="utf-8").count("market_exposures")
    assert "factor_lab" in _FACTOR_REPORT.read_text(encoding="utf-8")
