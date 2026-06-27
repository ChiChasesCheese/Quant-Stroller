# Quant 框架手册

> 一个从零开始的量化交易研究框架。**不懂交易、不懂金融、不懂代码也没关系** —— 这套文档会从最基础讲起,一路带你到能独立开发并严格验证一个交易策略。它同时也是给 AI agent 的参考手册。

## 这是什么?(30 秒版)

这是一套**研究交易策略**的工具。一个"策略"就是一条规则,比如"买过去半年涨得最多的股票"。本框架帮你:

1. **拿到干净的市场数据**(股票每天的价格)
2. **把你的规则写成代码**
3. **用历史数据严格检验**这条规则到底赚不赚钱 —— 而且**专门防止自己骗自己**(这是量化里最难的部分)

最后给你一个诚实的判决:**这个策略是真有本事,还是只是运气/数据错误造成的幻觉。**

## 我该从哪开始?

按你的身份选起点 👇

| 你是… | 从这里开始 |
|---|---|
| 🧒 **完全不懂交易/金融** | [交易 101:从零理解](concepts/trading-101.md) —— 用大白话解释什么是策略、信号、回测、Sharpe |
| 🛠️ **会写代码,想快速上手** | [快速开始](getting-started.md) —— 5 分钟跑通第一个命令 |
| 🏗️ **想理解系统怎么搭的** | [架构与数据流](concepts/architecture-and-data-flow.md) —— 数据从哪来、流到哪去、四大扩展点 |
| 🔬 **想知道为什么回测会骗人** | [为什么回测会撒谎](concepts/why-backtests-lie.md) —— 幸存者偏差、前瞻、多重检验、腐坏数据 |
| 🎓 **想从零到能当 quant intern** | 见下方[「成为 quant intern 的阅读路径」](#成为-quant-intern-的阅读路径) |
| 🤖 **你是个 AI agent** | [给 Agent 的参考](for-agents.md) —— 纪律、强制闸门、怎么不踩坑 |
| ❓ **看到看不懂的词** | [术语表](reference/glossary.md) —— 每个名词都有大白话解释 |

## 成为 quant intern 的阅读路径

按这个顺序读完,你就具备一个 associate quant dev intern 的核心知识(每页密度都不低,慢慢啃):

1. [交易 101](concepts/trading-101.md) —— 策略/信号/回测/Sharpe 的大白话地基
2. [指标(公式+怎么读)](reference/metrics.md) —— Sharpe/Sortino/Calmar/MaxDD/Deflated Sharpe/IC/换手 的公式与直觉
3. [为什么回测会撒谎](concepts/why-backtests-lie.md) —— 四大陷阱(幸存者/前瞻/多重检验/腐坏数据),quant 真正的难点
4. [验证方法论](reference/validation-methodology.md) —— walk-forward / purged CV / 成本稳健 / regime / 接受标准
5. [策略家族图谱](reference/strategy-families.md) —— 50+ 实验提炼的策略地图(机制+数学+谁在另一边亏+实测判决)
6. [架构与数据流](concepts/architecture-and-data-flow.md) + [跑一个实验](guides/run-an-experiment.md) —— 系统怎么搭、怎么动手
7. [策略思路库](ideas/index.md) —— 每个具体思路的从零讲解(随研究增长)

## 文档地图

```
docs/
├── index.md                          ← 你在这里
├── getting-started.md                快速开始:装环境、跑第一个命令
│
├── concepts/                         「概念」—— 理解为什么这么设计
│   ├── trading-101.md                零基础:策略/信号/回测/Sharpe 是什么
│   ├── architecture-and-data-flow.md 系统怎么搭的、数据怎么流
│   └── why-backtests-lie.md          回测的四大陷阱 + 我们怎么防
│
├── guides/                           「指南」—— 手把手做一件事
│   └── run-an-experiment.md          用 run_experiment 跑一个策略实验
│
├── reference/                        「参考」—— 查 API 和术语
│   └── glossary.md                   术语表(大白话)
│
└── for-agents.md                     给 AI agent 的操作手册
```

## 核心理念(整套框架的灵魂)

> **大多数"看起来能赚钱"的策略,其实是数据偏差或自我欺骗造成的幻觉。**

所以本框架的重点不是"找到赚钱策略",而是**严格地不骗自己**。每个策略都必须穿过一个强制关卡(`run_experiment`),自动检查:数据干不干净、有没有偷看未来、Sharpe 经不经得起统计检验。详见 [为什么回测会撒谎](concepts/why-backtests-lie.md)。

---

*这套文档参考了主流开源框架(FastAPI / Django / React)的组织方式:landing → 入门 → 概念 → 指南 → 参考。每页都尽量自洽,看不懂的词点进[术语表](reference/glossary.md)。*
