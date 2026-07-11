# Intake / 分级 / PRD / 架构设计 —— 详细指引

## 票据质量:一张"agent 可解"的票长什么样

业界 auto-resolver(OpenHands resolver、Copilot coding agent)的共同结论:**解决率主要
由票据质量决定,不是 agent 能力**。对 Copilot coding agent 真实 PR 的实证研究
(arXiv 2512.21426,仅凭 issue 特征预测合并与否 AUC 72%)量化了各要素的合并率增益:

| 票据特征 | 合并率影响 |
|---|---|
| 窄而自包含的 scope(单一聚焦改动) | **+16.4%(最大单因子)** |
| 可执行的步骤拆解 | +7.6% |
| 文件/组件指针("动 `src/quant/experiment/ledger.py`") | +6.4% |
| 建议的解法方向 | +6.1% |
| 冗长正文 | **−9%**(短而清楚的票更容易合并) |
| 依赖外部 API / 环境配置 | −6.9% / −9.4%(负信号:先解掉依赖或留给人) |

合格票据六要素:

1. **问题陈述**:现状哪里不对/缺什么,一段话。
2. **验收标准**(最重要):可机器判定的完成定义 —— 本仓惯例如
   "OOS Sharpe ≥ 0.5 net"、"scoreboard 出新列 cum_trials"、"gate 行为变化有 before/after 对照"。
3. **位置指针**:对应 `src/quant/<module>` / 数据文件 / 相关测试(backlog 模块文件顶部
   已标注,票据内再精确到函数级更好)。
4. **背景链接**:相关 spec / docs / 前人 PR / REJECTED 记录(防止重蹈覆辙)。
5. **约束**:数据瓶颈、propshop 资金约束(<$0.5M,capacity 只报不淘汰)、市场结构
   (A股 T+1/涨跌停/no-short)。
6. **非目标**:明确不做什么 —— 这是 scope-creep 评审(diff-vs-design)的锚点。

**票不合格怎么办**:先花 5 分钟把缺的要素补写进 backlog 条目(这本身就是有价值的 commit),
再开工。验收标准实在无法客观化的票(如"重构得更优雅"),降级为 S 票 + 在 PR 里用
before/after 数字自证(行数/圈复杂度/测试时长)。

## 分级判据(S/M/L)细则

- **S**:改动可预估 < ~100 行、单文件或紧邻几个文件、不改公共 API 签名、不动数据 schema。
  例:修 bug、补测试、文档票、给已有函数加参数。
- **M**:单模块内多文件、有行为变化、可能改内部 API。例:给 ledger 加一列并让 scoreboard
  消费、给某 source 加重试逻辑。
- **L**:满足任一 —— 跨 ≥2 个 `src/quant/<module>`、新 ABC 实现、新数据层/新市场、
  改动四大扩展点的签名、策略研究票。
- **拿不准就升一级**:L 的 PRD 成本 ≈ 20 分钟,方向错误的返工成本 ≈ 半天。
- **但仪式必须随不确定性缩放**(spec-driven dev 的头号翻车点,Fowler 团队实测:一个小 bug
  在 Kiro 里被膨胀成 16 条验收标准,评审 markdown 的负担取代了评审代码的负担)——
  一句话能描述 diff 的票,不许套 PRD 模板;S 票的"spec"就是那条失败测试本身。

## PRD 模板(`docs/superpowers/specs/YYYY-MM-DD-<name>-prd.md`)

先例:`2026-07-02-citadel-methodology-prd.md`。结构:

```markdown
# <名> PRD

## 问题与动机        # 现状缺口;链到 backlog 票据原文
## 用户与场景        # 本仓的"用户"= 未来 agent / 研究者 / web console 读者
## 验收标准          # 从票据继承并细化成可勾选清单;数字标准写死
## 非目标            # 明确不做什么(防 scope creep 的第一道闸)
## 数据与约束        # 数据可达性、propshop 约束、市场结构约束
## 分阶段交付        # 每阶段独立可合并(vertical slice);阶段 1 就要有端到端骨架
```

## 架构设计模板(`...-design.md`)

先例:`2026-06-28-nautilus-engine-design.md` 等 15 份。必答清单:

```markdown
# <名> 设计

## 接缝选择          # 动四大 ABC(DataSource/Factor/Strategy/BaseBroker)哪个?
                     # 还是既有 seam(BarStore/BacktestEngine/UniversePanel/MacroSource)?
                     # 新增 seam 需要论证为什么现有的不够
## 文件域清单        # 本票要碰的全部文件(防撞车 + 并行 fan-out 的前提)
## 数据流            # 输入→处理→落点;L0/L1/L2 分层纪律(layer discipline CI 会查)
## 配置外置          # market 规则(session/fee/calendar/交易约束)全走 config/markets/*.yaml
## 术语对齐          # family/stack 名对照 CONTEXT.md;一个方向一个 family 名
## 测试策略          # 哪些行为→哪些测试文件;模块内 pytest -k 过滤是什么
## 淘汰路径          # 如果这个能力将来要删,删哪些(先例:qlib_lab 的"removal = ..."一句话)
```

## PRD/design 即刻 commit 的理由

业界 spec-driven dev(plan approval、Kiro 式 spec-first)的异步版:agent 自主跑时用户
不在场,把 PRD/design 先推上分支 = 给用户一个"半路纠偏点"——用户看到 PR 前几个 commit
就能判断方向,不用等全部实现完。也给中断续跑留了确定性锚点。
