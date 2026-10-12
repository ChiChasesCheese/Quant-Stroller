"""另外三个仓沿用同一个相对根 footgun:换 cwd = 换仓(qs-z040)。

qs-e1nu.31 在 `MacroStore` 上修掉的形状是两件事叠在一起:

1. **相对 `root` 按进程 cwd 解析** —— 从仓根以外跑批,`MacroStore(root="market_data/macro")`
   解析到 `<那个目录>/market_data/macro`,是一个**空仓**;随后取数腿发现空,就去联网重取,
   于是每一条 Sharpe 都被「你从哪个目录敲的命令」决定;
2. **`__init__` 无条件 mkdir** —— 一个只是「问一句有没有」的读调用方,会在别人的目录里
   建出一棵空树。

同一个形状原封不动地还在另外三个仓里(#666 复审实测)。本文件门的是**仓自己的地址语义**,
不是某一条取数腿:

| 仓 | 危险在哪 |
|---|---|
| `FactorReturnStore` | 因子收益 —— 归因/中性化的分母 |
| `SentimentStore` | 情绪序列 |
| `CsvBarStore` | **bar 仓,判决路径上**。`CLAUDE.md` 明写 `load_bars(..., store=CsvBarStore())` 是离线基线的标准用法,换仓拿到的不是「没有数据」而是「另一份数据」 |

**为什么钉「解析到哪」而不是钉「取了几次网」**:后者要为三个仓各造一条 vendor 缝的桩,
而三条腿的桩形状各不相同 —— 那样探针量的就变成了三条取数腿,而缺陷在仓层。仓层是共因:
修它一处,三条腿一起好。取数腿的零联网证据由 qs-e1nu.31 的探针继续守着。

`_no_network` 仍然在:本文件全程不该有任何一次真 connect,把「零联网」从承诺变成可观测事实。
"""

from __future__ import annotations

import os
import socket
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from quant.config import PROJECT_ROOT
from quant.data.factors.store import FactorReturnStore
from quant.data.sentiment.store import SentimentStore
from quant.data.storage.csv_store import CsvBarStore

if TYPE_CHECKING:  # pragma: no cover - 仅用于类型
    from collections.abc import Iterator

#: 三个仓各自的「唯一有人真的写下来的那个相对 root」。
_RELATIVE_ROOTS: tuple[tuple[str, type, str], ...] = (
    ("FactorReturnStore", FactorReturnStore, "market_data/factors"),
    ("SentimentStore", SentimentStore, "market_data/sentiment"),
    ("CsvBarStore", CsvBarStore, "market_data"),
)


class _NetworkReachedError(RuntimeError):
    """探针里任何一次真出网都必须炸,而不是安静地慢一下。"""


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*args: object, **kwargs: object) -> None:
        raise _NetworkReachedError(f"探针试图真出网:{args!r}")

    monkeypatch.setattr(socket.socket, "connect", _boom)
    monkeypatch.setattr(socket, "create_connection", _boom)


@contextmanager
def _cwd(path: Path) -> Iterator[None]:
    prev = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(prev)


@pytest.mark.parametrize(
    ("name", "cls", "rel"), _RELATIVE_ROOTS, ids=[r[0] for r in _RELATIVE_ROOTS]
)
def test_a_relative_store_root_is_anchored_to_the_repo(
    name: str, cls: type, rel: str, tmp_path: Path
) -> None:
    """核心契约:相对 root 锚在仓根,**换 cwd 不换仓**。

    「你从哪个目录敲的命令」不是数据的地址的一部分。
    """
    with _cwd(tmp_path):
        assert Path(cls(root=rel).root) == PROJECT_ROOT / rel  # type: ignore[call-arg]


@pytest.mark.parametrize(
    ("name", "cls", "rel"), _RELATIVE_ROOTS, ids=[r[0] for r in _RELATIVE_ROOTS]
)
def test_constructing_a_store_touches_no_filesystem(
    name: str, cls: type, rel: str, tmp_path: Path
) -> None:
    """第二半:**问一句有没有**不该在别人的目录里留下一棵空树。

    读调用方(web 列数据集、离线探测)构造一个仓只是为了问它有没有东西;`__init__` 里的
    无条件 mkdir 把那次提问变成了一次写。
    """
    scratch = tmp_path / "scratch"

    cls(root=scratch)  # type: ignore[call-arg]

    assert not scratch.exists(), f"{name} 构造时就建了目录:{scratch}"


@pytest.mark.parametrize(
    ("name", "cls", "rel"), _RELATIVE_ROOTS, ids=[r[0] for r in _RELATIVE_ROOTS]
)
def test_an_absolute_root_is_left_alone_positive_control(
    name: str, cls: type, rel: str, tmp_path: Path
) -> None:
    """阳性对照一:绝对路径照旧 —— 夹具/scratch 仓(`tmp_path`)必须一字不变地被尊重。

    这条同时证明上面那条不是「把所有 root 都改写成仓根」那种粗暴修法。
    """
    with _cwd(tmp_path):
        assert Path(cls(root=tmp_path / "abs").root) == tmp_path / "abs"  # type: ignore[call-arg]


def test_the_cwd_really_does_differ_positive_control(tmp_path: Path) -> None:
    """阳性对照二:这个夹具**真的**换掉了 cwd。

    没有这一条,上面三组可能只是「碰巧 cwd 就是仓根」而永远答对 —— 那正是 qs-ge8a
    「从来没有能力答错」的镜像。
    """
    with _cwd(tmp_path):
        assert Path.cwd().resolve() != PROJECT_ROOT.resolve()
        assert Path("market_data").resolve() != (PROJECT_ROOT / "market_data").resolve()
