"""一队研究脚本引用着 2026-07-11 就已退役的读盘路径,再也跑不起来(qs-q3dn)。

committed bars 基线 `market_data/us/stock` 在 2026-07-11 退役,改为 gitignored 的
`.baseline_cache`(由 `quant.data.provision` 填充)。但那两行读盘循环被**逐字节手抄**进了
二十几个脚本:

    bars = CsvBarStore(root='market_data')
    names = sorted(p.name for p in Path('market_data/us/stock').iterdir() if p.is_dir())

路径一搬,它们当天全部 `FileNotFoundError` —— 本地和 fornax 都是。后果不是"少了几个脚本",
而是**它们再也无法重跑以复现自己那条 ledger 行**:一条不能被重跑的判决,和一条没有判决的
研究没有区别。

重复一个常量只是麻烦;重复一个**取数循环**是让一队脚本一起腐烂。单一取数入口
`quant.data.provision.baseline_close_panel()` 已经存在(`provision=False` 可纯离线读缓存),
迁移是机械替换。

探针是静态的,而且**必须**是静态的:真去跑那 31 个脚本要 fornax 数据和几十分钟,
那样的探针没人会跑,而没人跑的闸等于没有闸。

**判据在修复过程中收紧过一次。** 最初它查的是「文件里出现 `market_data/us/stock` 这个
字符串」,于是**解释这次迁移的注释本身会让它永远红** —— 已迁移的脚本仍然要提到旧路径才
说得清自己改了什么。判据因此改为查**可执行的读盘模式**(`Path("market_data/us/stock")`
或 `CsvBarStore(root="market_data")`)。这是同一类错误的又一次实例:
**判据量的必须是行为,不是措辞。**

**已修复(2026-08-02)**:34 处活读盘全部改为经 `resolve_baseline_root()` / 单一取数入口。
名单来源的等价性是**先验证再替换**的 —— 退役目录里的 90 个名字与
`config/baseline_universe.yaml` 逐字一致,而 7 个硬编码 15/20 名宇宙的脚本**保留了自己的
子集**(`_baseline_subset`,缺名大声失败),因为把它们换成整个 90 名基线会静默改变
这些实验测的是什么。
"""

from __future__ import annotations

import re
from pathlib import Path

_RETIRED = "market_data/us/stock"
_RESEARCH = Path("research")

#: **可执行的**退役读盘模式。查字符串会把「解释迁移的注释」也算成欠债,那样这道闸
#: 永远不可能变绿 —— 一道不可能变绿的闸不是闸,是墙。
_LIVE_READ = re.compile(
    r"""Path\(\s*["']market_data/us/stock["']\s*\)"""
    r"""|CsvBarStore\(\s*root\s*=\s*["']market_data["']\s*\)"""
)


def _scripts_reading_the_retired_path(root: Path = _RESEARCH) -> list[str]:
    hits: list[str] = []
    for p in sorted(root.rglob("*.py")):
        try:
            if _LIVE_READ.search(p.read_text(encoding="utf-8")):
                hits.append(str(p))
        except OSError:
            continue
    return hits


def test_no_research_script_reads_the_retired_baseline_path() -> None:
    """核心契约:每条 ledger 行背后的脚本都必须还能重跑。"""
    stale = _scripts_reading_the_retired_path()

    assert not stale, f"{len(stale)} 个脚本仍引用已退役的 {_RETIRED}"


def test_the_path_really_is_gone_positive_control() -> None:
    """阳性对照:那个目录**确实**不在了 —— 否则上面那条只是风格洁癖,不是缺陷。"""
    assert not Path(_RETIRED).exists()


def test_the_single_read_entry_exists_positive_control() -> None:
    """第二个阳性对照:替代入口**已经**存在且可离线用 —— 所以这是迁移欠账,不是能力缺口。

    若这条红了,该修的是数据层而不是那 31 个脚本,这张票的形状也就完全不同了。
    """
    from quant.data.provision import baseline_close_panel

    assert callable(baseline_close_panel)


def test_some_scripts_already_migrated_positive_control() -> None:
    """第三个阳性对照:迁移路线**已经走通过** —— 至少有脚本改完了。

    这同时证明上面那条检测不是「凡 research 脚本必中」:它区分得开已迁移和未迁移的。
    """
    migrated = [
        p
        for p in _RESEARCH.rglob("*.py")
        if "baseline_close_panel" in p.read_text(encoding="utf-8", errors="ignore")
        and _RETIRED not in p.read_text(encoding="utf-8", errors="ignore")
    ]

    assert migrated


def test_the_tightened_criterion_still_fires_positive_control(tmp_path: Path) -> None:
    """收紧判据之后**必须**证明它还有力气 —— 否则「全绿」可能只是判据变瞎了。

    这条正是判据从「字符串出现」改成「可执行读盘」时该补的那一条:给它一个真正的
    退役读盘,它要报出来;给它一段只是提到旧路径的注释,它不能报。
    """
    (tmp_path / "live.py").write_text(
        'from pathlib import Path\nnames = Path("market_data/us/stock").iterdir()\n',
        encoding="utf-8",
    )
    (tmp_path / "comment_only.py").write_text(
        "# 曾经读 market_data/us/stock,已迁移到 baseline_close_panel()\n", encoding="utf-8"
    )

    hits = _scripts_reading_the_retired_path(tmp_path)

    assert [Path(h).name for h in hits] == ["live.py"]
