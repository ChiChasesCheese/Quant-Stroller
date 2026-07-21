# 里程碑 (Milestone)

> **里程碑**记录框架演进中一次**成规模的研究/工程冲刺**的完整复盘——不是单条判决（那进[研究总账](../research-log.md)），也不是单个能力条目（那进[更新日志](../changelog.md)），而是把一次跨越多批次的运行里所有**发现、实验、架构设计与改进、经验教训**汇成一篇，供未来的 agent 与人类回看"我们是怎么走到这一步的、踩了哪些坑、沉淀了什么"。

每篇里程碑自成闭环，包含：

- **概览** —— 这次冲刺做了什么、结论一句话。
- **研究发现** —— 死亡地图新增了哪些格、有没有 lead。
- **实验清单** —— 跑了哪些 pod/探针，各自的诚实判决。
- **架构设计与改进** —— 为支撑这次运行做了哪些工程沉淀（可复用资产）。
- **经验教训** —— 研究纪律、工程编排、协作流程三层的坑与解。

## 目录

| 日期 | 里程碑 | 一句话 |
| --- | --- | --- |
| 2026-07-21 | [v0.4 闸门补全 · 构建缺陷自曝 · 评审浪潮](2026-07-21-v0.4-gate-stack-and-review-wave.md) | 六件闸门工具落地即实战,抓出**我们自己的构建缺陷**(美元中性≠beta中性,负 Sharpe 全来自未对冲做空 beta);判决撤回重审后仍全 REJECT 但理由更正;36 个 Cursor PR 逐个守门评审(6 个真 bug);架构约束机器化(import-linter/AST 图/反自注册契约) |
| 2026-07-20 | [逃顶线全程:从小红书梗到诚实 REJECT](2026-07-20-taotop-honest-reject.md) | 一条热帖当天走完 spec→3 管道→评测台→四市场全 REJECT;架构 TODO 六项收官(#368–#373);phantom 闸学会分真崩盘与假台阶(#402) |
| 2026-07-19 | [v0.3 周度总结(全部工作+差距)](2026-07-19-v0.3-week-review.md) | warehouse + 对账 + Alpha-Fleet 收口;能力面与 HF×AI 差距对照 |
| 2026-07-19 | [EODHD 全档位 Data Warehouse + 治理/监控](2026-07-19-eodhd-data-warehouse.md) | 从「12/65 缺口图」到可回放数据仓库:全档位归档(65 所+bulk/fund/news)在 fornax 长跑 + cron 健康监控 + 动态监控页;crossmodal 情绪轴 e2e 全 REJECT;6 PR 全自主合 |
| 2026-07-18 | [Alpha-Fleet 全功率 fan-out](2026-07-18-alpha-fleet.md) | 3 批 8 次 pod-run 全 REJECT（F 预告漂移是 near-miss）；沉淀隔离部署幂等 fleet harness + OpenBB 数据源解锁 |

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [首页](../index.md) · [更新日志](../changelog.md) |
| 下游 | [v0.3 周度](2026-07-19-v0.3-week-review.md) · [EODHD warehouse](2026-07-19-eodhd-data-warehouse.md) |
| 同域 | [Alpha-Fleet](2026-07-18-alpha-fleet.md) · [研究总账](../research-log.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [数据仓库状态](../deep/data-warehouse.md) · [在飞工作](../work-in-flight.md)
