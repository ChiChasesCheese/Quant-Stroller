"""成本档被当成不同的试验混进离散度,把 DSR 门槛抬到没人能过(qs-pg3r)。

这张票的头条是「项目唯一的独立 alpha PASS 是零成本回测」:`overnight_etf_truecost_e2e`
逐成本档完美单调 —— c0(0 bps)Sharpe **+1.167**(ledger 里那行旗舰 PASS)、aggressive
+1.042、**central(2.8 bps,us.stock 实测默认档)-0.002**、c5 -1.171、c10 -3.486。
盈亏平衡成本恰好落在 central 上。

派生出的**结构性**缺陷才是本探针要钉的那个:同一个策略跑五个成本档,产生五行 Sharpe
跨度极大的 ledger 行,而 `_realized_dispersion` 把这个跨度当成**抽样噪声**吃进去。
但成本档之间的差异是**确定性**的 —— 它不是"这条方向有多不稳",而是"我们假设了多少手续费"。

后果可量化:真实 family 的 `sr_std` 因此是 **1.9125**,`expected_max_sharpe(150, 1.91)`
把门槛抬到约 **5.7**,任何策略都不可能过。计费闸的立意是"别太宽松",这里却变成了
**因为记录得更完整而受罚**,方向反了。

修法只有两种,都不许调阈值:成本档进 family 身份(不同档 = 不同 family),
或离散度只在同一成本档内估。**不能为了救结果放宽** —— 这条按「成本档是不同的东西」修。

探针用合成 ledger,不读 fornax 上那份真实账本:主张是关于**机制**的,不是关于某几行数据的。

**已修复(2026-08-02)**:`cost_scenario` 随判决落进 ledger 行(此前它只是个参数,
根本没记下来 —— 离散度连区分成本档的信息都没有),`_realized_dispersion` 改为**分档估计**。

**绝不放松是构造出来的**:跨档取 `max` 而不是 `min` 或合并值,所以没人能靠**多加一档**
买到更低的门槛;而 `gates.py` 仍然把整体压在解析零假设上(`max(analytic_null, realized)`),
分档估计因此永远不会把门槛压到「完全没有历史」之下。

**fixture 也修过一次**:它原本是「一个构造 x 五个档」,每档只有一行,而实现刻意在
每档 <3 行时回落到合并值(不发明一个更小的数)。真实 family 是 **14 行**跨 5 档 ——
fixture 改成「三个构造 x 五个档」才是它要代表的东西。**探针必须像它所主张的那个世界。**
"""

from __future__ import annotations

from pathlib import Path

from quant.experiment.ledger import family_history, record

_FAMILY = "probe_qs_pg3r_cost_tiers"

#: 真实的 overnight_etf_truecost_e2e 逐档结果 —— 完美单调,盈亏平衡在 central。
_COST_TIERS = {"c0": 1.167, "aggressive": 1.042, "central": -0.002, "c5": -1.171, "c10": -3.486}


#: 三个真正不同的构造在同一档上的**微小**离散度 —— 真实 family 的形状是「几个构造 x 几个
#: 成本档」,不是「一个构造 x 五个档」。票里记的是 **14 行**,所以每档确实有多行。
_VARIANT_OFFSET = (0.0, 0.08, -0.06)


def _ledger_with_one_strategy_at_five_cost_tiers(root: Path) -> None:
    """三个构造 x 五个成本假设 = 15 行 —— 真实 family 的形状。

    每一档内部只有构造之间的**抽样**差异(±0.08),而档与档之间是**确定性**的成本差
    (+1.167 -> -3.486)。离散度该量的是前者。
    """
    for tier, sharpe in _COST_TIERS.items():
        for i, off in enumerate(_VARIANT_OFFSET):
            record(
                {
                    "exp_id": f"probe_pg3r_{tier}_{i}",
                    "family": _FAMILY,
                    "verdict": "PASS" if sharpe + off > 0.3 else "REJECT",
                    "sharpe": sharpe + off,
                    "n_trials": 1,
                    "cost_scenario": tier,
                },
                root=root,
            )


def _ledger_with_five_genuine_variants(root: Path) -> None:
    """对照:五个**真正不同的构造**,都在同一个成本档上 —— 这才是该被计费的搜索。"""
    for i, sharpe in enumerate([0.31, 0.22, 0.40, 0.18, 0.27]):
        record(
            {
                "exp_id": f"probe_pg3r_variant_{i}",
                "family": f"{_FAMILY}_variants",
                "verdict": "REJECT",
                "sharpe": sharpe,
                "n_trials": 1,
                "cost_scenario": "central",
            },
            root=root,
        )


def test_cost_tiers_do_not_inflate_the_family_dispersion(tmp_path: Path) -> None:
    """核心契约:离散度衡量的是「同一个问题的多次尝试差多少」,不是「我们假设了多少成本」。

    阈值 0.5 不是调出来的:五个**真正不同的构造**在同一成本档上的实测离散度约 0.08
    (见下面的对照),而成本档带来的是 1.9 量级。0.5 落在两者中间,区分得开,
    也不会因为某一档数值微调就翻面。
    """
    _ledger_with_one_strategy_at_five_cost_tiers(tmp_path)

    _trials, sr_std = family_history(tmp_path, _FAMILY)

    assert sr_std is not None and sr_std < 0.5


def test_the_cost_tier_spread_really_is_huge_positive_control(tmp_path: Path) -> None:
    """阳性对照:那个跨度**确实**大到能吃掉这道闸 —— 不是我把阈值设小了。

    把同一批行合并起来算(修复前的做法)得到 1.5+,与真实 family 记录到的 1.9125 同量级;
    分档估计得到的是构造之间那点抽样差异。**同一批数据,两个答案差一个数量级** ——
    这就是「口径没落盘」的代价。
    """
    _ledger_with_one_strategy_at_five_cost_tiers(tmp_path)
    import numpy as np
    import pandas as pd

    from quant.experiment.ledger import load_ledger

    pooled = float(pd.to_numeric(load_ledger(tmp_path)["sharpe"], errors="coerce").dropna().std())

    assert pooled > 1.5 and np.isfinite(pooled)


def test_genuine_variants_give_a_sane_dispersion_positive_control(tmp_path: Path) -> None:
    """第二个阳性对照:离散度机制本身没坏 —— 该被计费的搜索给出的是正常量级。

    没有这一条,上面那条红可能只是「离散度总是很大」,探针就在量别的东西(qs-ge8a 的教训)。
    """
    _ledger_with_five_genuine_variants(tmp_path)

    _trials, sr_std = family_history(tmp_path, f"{_FAMILY}_variants")

    assert sr_std is not None and sr_std < 0.5


def test_the_inflated_bar_is_unclearable_positive_control(tmp_path: Path) -> None:
    """第三个阳性对照:把后果说完 —— 抬高后的门槛不是"更严",是**没人能过**。

    这条把「计费闸的立意是别太宽松」和「实际结果是因为记录得更完整而受罚」摆在一起,
    是这张票不能靠调阈值糊弄过去的理由。
    """
    import pandas as pd

    from quant.experiment.gates import expected_max_sharpe
    from quant.experiment.ledger import load_ledger

    _ledger_with_one_strategy_at_five_cost_tiers(tmp_path)
    pooled = float(pd.to_numeric(load_ledger(tmp_path)["sharpe"], errors="coerce").dropna().std())

    bar = expected_max_sharpe(150, pooled)

    assert bar > 4.0  # 年化 Sharpe 4+ ——— 没有任何真实策略在这条线之上
