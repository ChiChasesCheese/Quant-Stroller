# sdcards — 碎片时间知识卡片管线（当前 system design，未来可迁移）

独立于 quant stack 的个人学习工具子项目。核心立场：**不自研卡片系统，只写胶水**。
卡片的单一事实源（SoT）是本目录下的 markdown 文件（git 管理、可 diff、可 LLM 批量生成），
复习引擎是 Anki（FSRS 调度、手机端成熟），Obsidian 是编辑/浏览层。

## 一、开源工具调研结论（2026-08）

### Obsidian ↔ Anki 同步（三条路线，选 Yanki）

| 工具 | 定位 | 判断 |
| --- | --- | --- |
| [Yanki](https://github.com/kitschpatrol/yanki-obsidian) | vault 文件夹 → Anki 牌组同步；**纯 markdown 无特殊语法**；文件夹层级自动映射牌组；命名空间隔离不碰既有卡 | **选它**。活跃维护，一张卡 = 一个 md 文件，天然适合 LLM 生成 + git review |
| [obsidian-spaced-repetition](https://github.com/st3v3nmw/obsidian-spaced-repetition) | Obsidian 内置复习（支持 FSRS），不出 Anki | 备选。手机复习体验不如 AnkiDroid/AnkiMobile，统计弱 |
| Obsidian_to_Anki | 老牌正则语法插件 | 维护停滞，语法侵入 markdown，不选 |

### 复习引擎：Anki + FSRS

- [FSRS](https://github.com/open-spaced-repetition/fsrs4anki) 自 Anki 23.10 起是默认调度算法，基于 7 亿真实复习记录训练；开启后定期点 Optimize 用自己的复习史拟合参数。
- 碎片时间入口 = AnkiDroid / AnkiMobile，经 AnkiWeb 同步。桌面 Anki + [AnkiConnect](https://git.sr.ht/~foosoft/anki-connect) 只在同步/批处理时打开。

### LLM 制卡

| 工具 | 用途 |
| --- | --- |
| [anki-llm](https://github.com/raine/anki-llm) | CLI/TUI：批量改写既有卡（导出 CSV/YAML → LLM 处理 → 回导）、生成候选卡、查重。支持 OpenAI/Gemini/Ollama/任意兼容端点，走 AnkiConnect。**用于第 4 阶段的卡片体检**（改写 leech 卡） |
| Claude Code / 任意 LLM | **主力制卡方式**：按 `outline/*.yaml` 提纲 + `prompts/outline-to-cards.md` 模板，直接生成 Yanki 格式 md 文件，git diff 里人工 review 后合入 |

生成走文件而不是直连 AnkiConnect 的原因：卡片质量必须人审，git diff 是最顺手的 review 界面；
且 md 文件是 SoT，直写 Anki 会造成双源。

### 现成卡片素材

- [system-design-primer](https://github.com/donnemartin/system-design-primer)（CC BY 4.0）自带三个 .apkg 卡组（System Design / Exercises / OO Design）。**不要直接导入 apkg**——二进制死胡同，无法进 markdown 管线迭代。正确用法：把 primer 正文当作提纲的骨架素材，LLM 重新生成 md 卡，出处写回 `source` 字段。
- [ByteByteGo system-design-101](https://github.com/ByteByteGoHq/system-design-101)：图解适合做卡片正面配图（注意其 license 允许范围，个人学习使用没问题，不要再分发）。
- DDIA 2e（2026-02 出版）：现代内容的主提纲来源——存算分离、对象存储、Raft/线性一致性、CDC/Iceberg、幂等/outbox/saga、SLO。**书内容不进 repo**（版权），只有自己写的卡进。

### 内容聚合（第 3 阶段才做，防跑偏）

「海量爬虫 + 知识点聚合」是个陷阱：维护成本高、产出的是囤积不是记忆。降级为：

- 订阅源 = [awesome-scalability](https://github.com/binhnguyennus/awesome-scalability) 里挑 15–20 个公司工程博客的 RSS；
- 收藏层用 [Karakeep](https://github.com/karakeep-app/karakeep)（自托管、AI 自动打标签、全文存档）或更轻的 [Readeck](https://readeck.org/)；
- 每周一次 LLM digest：读本周收藏 → 按 `outline` 的知识点归类 → 对每篇提议 0–3 张卡（多数文章值 0 张）→ 人审合入。
- 不写通用爬虫。一篇文章的验收标准是「它改了提纲或产出了卡」，否则等于没读。

## 二、架构

```
outline/*.yaml (知识点提纲, 按域一个文件)
    │  LLM (prompts/outline-to-cards.md)
    ▼
vault/<domain>/<topic>/*.md   ← SoT：一卡一文件，Yanki 格式 + frontmatter
    │  git diff 人审合入
    │  Obsidian 打开 learning/sdcards/ 作 vault（编辑、双链、检索）
    │  Yanki 插件：文件夹 → 牌组
    ▼
Anki 桌面 (FSRS) ──AnkiWeb──▶ AnkiDroid/AnkiMobile（碎片时间复习）
    │
    └─ 反馈回路：每 2 周导出 leech/低留存卡 (anki-llm 或 AnkiConnect)
       → LLM 改写/拆分 → 更新 md → 重新同步
```

关键不变量：

1. **md 文件是唯一事实源**。Anki 里只存复习状态（间隔、历史），不在 Anki 里改卡面。
2. **每张卡带出处**（`source:` frontmatter）。没有出处的主张不做成卡。
3. **卡是最小主张，不是笔记摘要**。一卡一个可判定的问题；长笔记放 `vault/<domain>/notes/`，卡从中提取。
4. **域即文件夹即牌组**。迁移到新领域（quant、fintech 清结算）= 加一个 `outline/<domain>.yaml` + 一个 `vault/<domain>/` 文件夹，管线零改动。

## 三、卡片格式（Yanki 兼容）

一张卡一个文件，文件名即卡片标题。Basic 卡：正面 = 一级内容，`---` 分隔，背面在后。

```markdown
---
tags: [sd/consistency]
source: https://jepsen.io/consistency
outline: system-design.consistency.linearizability
---

线性一致性 (linearizability) 和可串行化 (serializability) 分别约束什么？各属于哪个领域？

---

- **线性一致性**：单对象、实时性约束——写完成后任何读必须看到它。分布式共识/复制的性质。
- **可串行化**：多对象、事务隔离级别——并发事务结果等价于某个串行顺序，不要求实时。
- 两者正交；同时满足 = strict serializability。
```

Cloze 卡用 Anki 原生 `{{c1::...}}` 语法。`outline:` 字段回链提纲节点，供后续统计覆盖率。

## 四、分阶段计划

| 阶段 | 内容 | 验收 |
| --- | --- | --- |
| P1 引导（第 1–2 周） | 装 Yanki + AnkiConnect + FSRS；跑 `scripts/scaffold_vault.py` 建目录；用 prompt 模板从 `outline/system-design.yaml` 生成第一批 ~150 张卡（primer 骨架 + 现代补丁），人审合入 | 手机上每天能刷；FSRS 开启 |
| P2 深读伴生（第 3–10 周） | DDIA 2e 每章读完 → 当天按模板出 10–20 张卡；提纲随读随改 | 每章有卡；周复习负担 < 20min/天 |
| P3 聚合（可选） | Karakeep/Readeck + 周 digest 流程 | 每周 digest 产出 ≤ 5 张卡且全部有出处 |
| P4 反馈回路 | anki-llm 双周体检：leech 卡改写、拆分、删除 | leech 率下降 |
| P∞ 迁移 | `outline/fintech-payments.yaml`（清结算/对账/幂等/账本——你的 Braintree 资产）等新域 | 新域上线不改任何脚本 |

提醒（承接上一轮讨论）：卡片管广度记忆，**不解决 senior 面试挂人的真正原因**（需求澄清、取舍论证）。
P2 起每周仍应有真人 mock；卡片是 mock 之间的碎片时间填充，不是替代。

## 五、本目录结构

```
learning/sdcards/
├── README.md                      # 本文件（设计文档）
├── outline/
│   └── system-design.yaml         # SD 知识点提纲 v1（primer 骨架 + 2026 现代补丁）
├── prompts/
│   └── outline-to-cards.md        # LLM 制卡 prompt 模板
├── scripts/
│   └── scaffold_vault.py          # 提纲 → vault 目录骨架（stdlib+yaml，uv run 可跑）
└── vault/                         # Obsidian vault 根（卡片 SoT）
    └── system-design/
        └── consistency/
            └── linearizability-vs-serializability.md   # 示例卡
```
