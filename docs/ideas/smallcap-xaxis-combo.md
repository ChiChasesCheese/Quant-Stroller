# 小盘双轴 combo(低风险 × SUE-PEAD:真去相关也补不过闸)

> 小盘研究弧线的收口。[低风险簇 combo](smallcap-lowrisk-combo.md) 发现簇内 5 个 sleeve 是**同一根轴**(ρ≈0.9),喊出"缺一个价格外的正交证据";[小盘正交证据](smallcap-orthogonal-evidence.md) 找到了它——SUE-PEAD(盈余惊喜)在小盘上被救活、且与价量簇真正交。这一铲把这两根轴拼起来,问最后一个问题:**两根真正独立的小盘轴组合,能不能靠"去相关红利"把每一根都差一口气的 DSR 补过 0.95?**

## 一句话

**不能——但这次的败因和 [#240](smallcap-lowrisk-combo.md) 完全不同。** #240 是"假广度"(5 个 sleeve 其实一根轴)。这一次去相关是**真的**(两轴月度相关 ρ = **−0.05**,几乎独立),√广度的前提第一次真的成立;可组合**还是 REJECT**——因为**两根轴强弱太悬殊**(高 52 周动量 gross Sharpe +0.79 vs SUE-PEAD +0.30),把一根强腿和一根弱腿拼在一起是**稀释**不是**放大**,净 Sharpe 落在两者之间(0.67~0.76),连**孤立 DSR@1(0.91~0.94)都够不到 0.95**——不是被多重检验惩罚压下去的,是原始 Sharpe 本身就不够。**美股侧仍然没有可部署的诚实 lead。**

## 背后的知识点(从零讲)

- **√广度红利(breadth),以及它的前提**:N 个**互相独立**、各有小 edge 的信号等权拼起来,组合信噪比大约按 √N 涨。#240 证明"名义 N 个 ≠ N 根独立轴"——那 5 个 sleeve 相关 0.9,有效 N≈1,红利归零。这一铲的两根轴相关 −0.05,**有效 N 是真的 2**,红利**理论上该出现**。
- **但 √广度不是免费的:它放大的是"等强度"信号**。把两根**同样强**的独立轴拼起来,才有干净的 √2≈1.41 倍提升;把一根 0.79 的强腿和一根 0.30 的弱腿拼起来,弱腿贡献的更多是**它自己的噪声**,结果是"强腿被拖下来、弱腿被扶上去",净效果是**加权平均**而非"1+1"。独立是必要条件,**等强是隐形的第二个前提**。
- **逆波动率(风险平价)的老陷阱**:给波动小的轴更大权重。这里波动最小的恰是**市场中性、但更弱**的 SUE-PEAD 腿,于是风险平价把钱堆给弱腿——和 [#240 把钱堆进冗余低波三胞胎](smallcap-lowrisk-combo.md) 是同一类反效果。
- **累计 DSR(去膨胀 Sharpe)**:过闸不只看 Sharpe,还要**惩罚为找到它试了多少次**。见 [多重检验为什么危险](../concepts/multiple-testing.md)。本铲诚实累计 = **36 次**(见下)。**孤立 DSR@1** 是"只算这一个组合、零搜索惩罚"的天花板——把它一起报出来,搜索惩罚就不是暗箱旋钮。

## 为什么可能有效?为什么最后没效?

**可能有效的故事(第一次前提成立)**:低风险价量簇(高 52 周/低波)讲"锚定 + 彩票偏好",是**价格里**的机制;SUE-PEAD 讲"财报惊喜的反应不足",是**价格外**的慢信息机制。两个经济故事真的独立(月度相关 −0.05),所以拼起来该有真广度——这正是 [#240 喊缺、#242 找到](smallcap-orthogonal-evidence.md) 的第二根轴。

**为什么没效(实测)**:前提成立了,红利却太小。① **强弱悬殊**:高 52 周腿 gross Sharpe +0.79,SUE-PEAD 腿只有 +0.30,拼起来净 Sharpe 0.67~0.76,是稀释后的加权平均,不是 √2 放大。② **孤立天花板本身就不够**:两个组合的 DSR@1 是 0.913(逆波动)/ 0.942(等权),**零搜索惩罚下都没到 0.95**——说明卡住它的不是多重检验,是原始 Sharpe 撑不起来。③ **诚实累计惩罚再补一刀**:36 次搜索下累计 DSR 掉到 0.42~0.52。④ **逆波动率又帮倒忙**:预注册的逆波动组合 0.67 反输给等权对照 0.76,因为它把权重堆给了更弱的 SUE 腿。

## 怎么把它变成一个信号?(严格因果、预注册)

一次成型,**不扫两轴权重挑最高 DSR、不挑窗口、不为过线放宽成本**(继续微调权重凑过 DSR = 多重检验作弊,need new evidence not tuning)。固定步骤:

1. **相关诊断**:算两轴**月度收益**相关。事前判据:|ρ| < 0.5 → 有广度潜力,继续;|ρ| > 0.7 → 单一轴、组合无用。**实测 ρ = −0.05 → 去相关成立。**
2. **一个预注册组合 = 逆波动率(风险平价)**:按两轴滞后 126 日波动配权,月频再平衡。经济动机 = 两个独立机制**等风险贡献**。对照 = 朴素等权(½/½),仅供参考。**只报预注册的逆波动判决,不掉头追等权。**

两根轴:低风险代表 = `smallcap_high52w`(52 周高点长多,#238/#240 的簇最强单腿),正交腿 = `smallcap_sue_pead_h21`(SUE 五分位美元中性 L/S,#242 那本)。全部过 [四闸](../concepts/why-backtests-lie.md)(`run_experiment`, market="us.stock"),**US conservative 成本(小盘点差贵,绝不放宽)**,stack=book。capacity(F4)只作上界(propshop,$0.5M 装得下小盘 ADV)。代码 `quant.alpha.combo`(`inverse_vol_weights`/`combine_sleeves`/`sleeve_corr`,全 `shift(1)` 因果)+ 脚本 `research/smallcap_xaxis_combo_e2e.py`。

**n_trials — 诚实累计 = 36**(整条小盘弧线的全部搜索,刻意保守):26(#238 8-sleeve battery)+ 4(#240 簇内 combo 轮)+ 3(#242 SUE-PEAD battery)+ 3(本轮:相关诊断 + 等权对照 + 逆波动组合)。两个组合 family 都按 36 计,让去膨胀 Sharpe 被产生这两根轴的**整个项目搜索**惩罚。

## 我们实测的结果

小盘 universe **10,574 名 × 4,126 日(2010-02 → 2026-06)**。

**Step 1 — 两轴月度收益相关**:

| ρ | lowrisk(high52w) | suepead(SUE h21) |
|---|---|---|
| **lowrisk** | 1.00 | **−0.05** |
| **suepead** | **−0.05** | 1.00 |

诊断:|ρ| = 0.05 < 0.5 → **DE-CORRELATED,√广度前提第一次真成立**(对照 #240 的 ρ≈0.9)。单腿 gross Sharpe:high52w **+0.79**、SUE-PEAD **+0.30**(强弱悬殊——隐形的第二个前提不成立)。

**Step 2 — 两个组合的判决**(US conservative 成本,stack=book,累计 n_trials = 36):

| 组合 | 配权 | 净 Sharpe | CAGR | MaxDD | 累计 DSR(N=36) | 孤立 DSR@1 | 年换手 | 与大盘相关 | 判决 |
|---|---|---|---|---|---|---|---|---|---|
| `smallcap_xaxis_combo_ew` | 朴素等权(对照) | **0.76** | 5.6% | −21.2% | 0.517 | 0.942 | 4.88 | 0.75 | REJECT |
| `smallcap_xaxis_combo` | **逆波动率(预注册)** | 0.67 | 3.6% | −15.2% | **0.415** | 0.913 | 5.23 | 0.51 | REJECT |

判决数字以 ledger 为准(canonical 在 `$QUANT_LEDGER`,ADR-0009;仓库镜像 `research/ledger_snapshot.parquet` 的 `smallcap_xaxis_combo*` 行);唯一失败闸门都是 `deflated_sharpe`(`data_quality`/`truncation`/`trade_mode` 全过)。

**读这张表的四件事:**

1. **没过 0.95——连孤立天花板都没到。** 预注册的逆波动组合累计 DSR **0.415**,孤立 DSR@1 也只有 **0.913**;等权对照孤立 0.942 更高但**一样 < 0.95**。**关键:失败不是被 36 次搜索惩罚压下去的**——零惩罚的孤立天花板本身就够不到,说明原始净 Sharpe(0.67~0.76)撑不起认证。
2. **去相关这次是真的,但红利太小。** ρ = −0.05(对照 #240 的 0.9)是本项目第一次拿到真正交的两根小盘轴。等权组合净 Sharpe 0.76 确实比最强单腿(high52w #238 净 +0.66)高了一点——**√广度红利真的出现了,只是量太小**,因为两腿强弱悬殊(0.79 vs 0.30),拼起来是稀释后的加权平均而非 √2 放大。
3. **逆波动率再次帮倒忙。** 预注册的逆波动 0.67 < 等权 0.76,因为风险平价把权重堆给了波动更小、但更弱的 SUE-PEAD 腿。**我们不会掉头去追等权的 0.942**——那是被明令禁止的多重检验作弊,而且 0.942 一样没过 0.95。
4. **它也不是市场中性的。** 组合与等权小盘相关 0.51(逆波动)/ 0.75(等权)——继承了 high52w 长多的 beta。想当"可部署 alpha"还得先扣掉这层 beta,净 alpha 只会更小。

## 结论:真正交也补不过——美股侧仍无可部署 lead

这一铲是整条美股小盘弧线([#238 复检](us-smallcap-universe.md) → [#240 簇内 combo](smallcap-lowrisk-combo.md) → [#242 正交证据](smallcap-orthogonal-evidence.md) → 本铲双轴 combo)的**诚实收口**。它排除了最后一个乐观假设:"只要找到真正交的第二根轴,组合就能把差一口气的单腿补过闸。" 实测是:**找到了真正交的轴(ρ=−0.05),组合还是没过**——因为 √广度只放大**等强**的独立信号,而这两根小盘轴强弱太悬殊(0.79 vs 0.30),拼起来是稀释;而且孤立天花板(0.91~0.94)本身就 < 0.95,原始 edge 就是不够。**这不是失败,是本项目核心命题的又一次兑现**:诚实的四闸 + 累计多重检验下,美股小盘这几根轴——无论单打还是双轴组合——都还差一口气,美股侧**尚无可部署的 lead**。

下一步的方向因此不是"再拼一根轴",而是要么**找一根同样强(Sharpe≈0.7+)且正交的新证据**(等强才有干净的 √2),要么承认美股小盘这一支的 edge 上限就在认证线下,把资源转向已 confirmed 的 [zz1000 微盘 sleeve](../reference/strategy-families.md) 等 A 股方向。(2026-10 注:那只 sleeve 后来不再算 confirmed —— 下修为 regime 依赖的 size 赌注,研究闸重跑 OOS 0.27 REJECT,见 [zz1000 期指对冲](zz1000-index-futures-hedge.md);A 股侧现行 confirmed 的是 [IC 基差 roll-down 可部署书](cn-index-futures-basis.md)。)

## 有什么坑?

- **"独立"是 √广度的必要条件,不是充分条件**:还要"等强"。把强腿和弱腿拼起来是加权平均(稀释),不是 √2 放大。**先看两腿单独 Sharpe 差多少,再谈组合。**
- **孤立 DSR 好看 ≠ 能过闸**:等权孤立 0.942 很诱人,但它 < 0.95(本身就不够),且诚实计入 36 次搜索后跌到 0.517。**孤立数字是天花板,不是判决;而且这次连天花板都没到线。**
- **逆波动率的隐藏假设**:"低波 = 该重仓"。当低波腿恰是**更弱**的那根,风险平价把你锁死在弱腿上——见上表 3,和 [#240](smallcap-lowrisk-combo.md) 同类陷阱。

## 延伸

- 这条弧线:[美股小盘 universe](us-smallcap-universe.md)(单腿转正、差一口气)→ [小盘低风险簇 combo](smallcap-lowrisk-combo.md)(假广度、ρ≈0.9)→ [小盘正交证据](smallcap-orthogonal-evidence.md)(SUE-PEAD 真正交、本铲的第二根轴)→ 本铲(真正交也补不过)。
- 概念:[多重检验为什么危险](../concepts/multiple-testing.md)(DSR / 累计 n_trials)、[为什么回测会撒谎](../concepts/why-backtests-lie.md)(√广度 / 成本墙 / beta 打包)、[策略家族图谱](../reference/strategy-families.md)。
- 收据:`research/smallcap_xaxis_combo_e2e.py`、`research/smallcap_xaxis_combo_results.json`;ledger `smallcap_xaxis_combo` / `smallcap_xaxis_combo_ew`;可复用构件 `quant.alpha.combo`。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [想法库总览](index.md) · [catalog 总览](../catalog/index.md) |
| 下游 | [研究总账](../research-log.md) · [跑一个实验](../guides/run-an-experiment.md) |
| 同域 | [策略家族图谱](../reference/strategy-families.md) · [playbook](../playbook.md) |
| ADR / concepts | [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [给 AI Agent](../for-agents.md) · 模板 [`_template.md`](_template.md)
- **证据:** 页内 ledger / `research/` 笔记链接;闸门见 [`experiment/gates.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/gates.py)
