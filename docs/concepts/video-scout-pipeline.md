# Scout 洞见管线:从公开内容到可执行研究

> 一句话:Scout 是「不用人盯着,就能持续吐出新研究选题」的自动化前哨——它读
> arXiv 论文、扫 GitHub 仓库活跃度,现在还听量化博主/机构的视频——把里面
> **可操作的具体细节**过滤出来,自动分档、经 triage 漏斗落成 beads 票(旧 `research/backlog/*.md` 已退役),并且
> **票据级标注来源是 Scout 挖的,不是人聊出来的**。

## 为什么需要这页

「公开的论文/仓库我们读过了」不等于「公开的一切我们都覆盖了」——顶尖机构的技术讲座、
从业者的经验分享,大量只在视频里说,不发论文、不开源。2026-07 这一轮给 Scout 加了
第三条源(视频)和第四条源(抖音,可行性已验证),同时把「洞见 → backlog」这条自动
落账通道从「只服务视频」推广成「服务全部 Scout 子源」——这页记录这条管线长什么样、
数字有多少、以及**你在任何一个模块 backlog 里看到一条票,怎么一眼分辨它是 Scout
自动挖的还是人工/session 讨论加的**。

## 三条(未来四条)子源,一套管线

Scout 不是单一工具,是同一套「洞见分档 + backlog 落账」基础设施接的多个采集前端:

| 子源 | 采什么 | 状态 |
|---|---|---|
| arXiv q-fin | 最新预印本(动量/波动率/组合等分类) | 生产中,`quant scout` |
| GitHub | 活跃的量化相关仓库 | 生产中,`quant scout` |
| **视频(YouTube)** | 频道/搜索元数据 + 字幕全文 | **本轮新增**,`quant scout-video` |
| 抖音 | 财经量化博主内容(ASR 转写) | 可行性已验证(Evil0ctal API + FunASR),未生产化 |

四条源共用同一套下游:**六档 tier 分档**(`quant.scout.insights` 的
`data_axis`/`capacity_niche`/`structure_window`/`who_knows_what`/`execution`/
`formula_space`,方法论见模块 docstring)、**同一个洞见存储**(按日 JSON,web 端点
统一展示)、**同一个 backlog 落账通道**(下面细讲)。新加一条源只是新写一个采集
前端,分档/归档/落账全部复用。

## 视频源:采集 → 分档 → 蒸馏 → 落地,四步

```
① 采集(自动,quant.scout.video)
   yt-dlp 拉频道/搜索元数据(不下载媒体)+ 字幕全文(双通道抗限流:
   youtube-transcript-api 优先,被云 IP 限流时自动退到 yt-dlp 字幕轨直拉)
        ▼
② 粗筛分档(自动,insights.video_digest)
   标题+简介按六档 tier 启发式分类,和 arXiv/GitHub 洞见同库同页
        ▼
③ 蒸馏(agent 的活,不可自动)
   读转录全文,提炼可操作细节:公式/参数/数据源/流程/踩坑
        ▼
④ 落地路由(三选一)
   a. 能直接测 → 开 experiment,判决进 ledger/scoreboard
   b. 缺数据/缺框架特性 → 建 beads 票(带 module: label,见下)
   c. 纯认知 → 洞见库或 docs 知识页(就是这页)
```

关键分工:②只看元数据,**永远只是粗筛**,标题党和真干货在这一步分不开;
真正的价值判断在③,必须有人(或 agent)读转录全文。完整实现细节、频道级
调研文档、抖音可行性报告见代码库 `research/video_scout/README.md`。

## 2026-07-14 演进:想法漏斗(triage funnel)—— ③④ 从「agent 手动」变成「确定性轨道 + agent 判断」

上面 ③蒸馏 ④落地一直是「agent 的活,不可自动」——不可复现、reject 掉的想法不留痕、
容易重复建票、`file_ticket` 优先级恒硬编码。[ADR-0005](../adr/0005-scout-idea-funnel-event-log-agent-triage.md)
把这段固化成一条管线(模块 `quant.scout.triage`),复用
[ADR-0004](../adr/0004-experiment-ledger-event-log-not-rdbms.md) 的「不可变事件日志 vs 派生投影」原则:

```
scout 源 → raw idea 事件日志 → agent 复审(triage) → accept: bd 票(带优先级)
                                                    → reject/hold: 归档留痕
```

- **raw idea 事件日志(写模型)**:跨源规范成 `RawIdea`,`idea_id = content-hash(源+自然键)`
  → **幂等 harvest**(同一篇论文重抓 = 同 id = 跳过),一 idea 一不可变文件
  `research/ideas/raw/<idea_id>.json`。六档 `insights` 的 per-day RMW 写竞争由 qs-6go
  另修:`research/insights/items/<insight_id>.json` write-once,`load_insights` 兼容 legacy 日文件。
- **triage 判决日志(写模型)**:一 idea 一不可变 `Verdict`;**reject 也留痕**(看过、说不、
  为什么)——审计 + 防重复复审。
- **triage-queue(派生投影/读模型)**:raw 减 verdicts 的集合差 = 还没复审的想法。
- **投影出口**:`accept` → bd 票(**优先级由 agent 判定,不是硬编码**;`idea_id` 作
  `--external-ref` 回溯);`reject`/`hold` → 只留归档。

**seam:Python 给动词,agent 给判断。** 三个 CLI 是确定性可测的轨道——
`quant scout-harvest`(抓取→raw 日志)、`quant triage-queue`(列未复审)、
`quant triage-apply`(判决→bd/reject);中间「按 rubric 打分、定优先级、accept/reject」
由(定时)agent 做。六档关键词启发式降级为 `RawIdea.bucket` 的 hint,不再是决策。

**定时(agent 级):** 每日一条 scheduled cloud agent routine 跑
`harvest → triage-queue → 逐条按 rubric 复审 → triage-apply`,rubric 接本仓真实上下文
(scoreboard 饱和度 / `bd list` 去重 / <$0.5M 小容量+正交证据论点)。首次运行实测:
30 条 harvested、agent 判出 accept 4 / reject 21(理由 grounded,甚至抓到「已被别的
session 认领」的饱和方向)。

**工程落点(G2.3 / qs-1yp.5):** 确定性默认法官是 `quant.scout.rubric.score_idea`;
批处理入口 `quant triage-run`(qs-6yyk.5 起不再有 Prefect flow 包装,CLI 直调
`run_triage_agent`)。actor 稳定为 `scout-triage:<reviewer>`。
LLM/cloud agent 仍可走同一 `apply_verdict` 缝替换 `judge`。

### 源可用性:cron vs 交互式(尤其 GitHub)

| 源 | cron 云会话 | 依据 |
|---|---|---|
| arXiv | 直连可达 | export.arxiv.org 不被拦 |
| GitHub | 注意:cron 空,**靠交互式 MCP 桥接** | 云端 egress 代理 403 掉 api.github.com 全站搜索(真实 PAT 也 403);唯一跨仓路径是 GitHub MCP `search_repositories`(走 Anthropic 服务器绕过容器代理),但 auth 常在 headless cron 失败。可靠入口 = 交互式/已鉴权会话(claude.ai)跑同一桥接、在 cron 之间给 `research/ideas` 补给。routine 每次会主动尝试桥接、失败则 arXiv-only 并如实报告 |
| x.com / 小红书 | 非 discovery 源 | `scout-post` 是「给 URL 抽一条」,没有搜索端点,喂不进无人值守漏斗 |

GitHub 桥接的具体实践:交互式会话里 `ToolSearch` 载入 `search_repositories` → 4-6 条精准
quant 查询(topic/stars/pushed 过滤,跳过 awesome-list 与 SDK)→ 写 `{"items":[...]}` →
`quant scout-harvest --github-json <file>`。注意:多数 GitHub 仓库是框架/回测器/SDK,
triage 会正确地 reject 成「工具而非可测 alpha」——GitHub 侦察产出的**票天然稀少**。

## Curated 洞见建票:next_action → beads

curated 洞见现在携带 `next_action`、`module`、`ticket_id` 三个字段。agent/人工蒸馏
时用 `post_insight(..., next_action=..., module=...)` 写入 `research/insights/items/`;
web「Scout 洞见」页**只读**展示这些字段(含已建好的 `ticket_id`)。

(注:web 控制台的「建票」按钮 / `POST /api/reports/insights/ticket` 端点由 #296(qs-frb)
加入,2026-07-18 即被 #313 审计跟进退役。)**建票的唯一入口是上面的 ADR-0005 triage 漏斗**:`triage-apply` /
`triage-run` → `quant.scout.triage.apply_verdict` → bd 票(带 `--external-ref` + write-once
verdict 记录)。`quant.scout.backlog.file_ticket` 仍是按标题幂等建 beads 票的辅助函数
(label 含 `origin:scout` + `module:<名>`),**bd 缺席时硬失败**(`BeadsUnavailableError`)
——`research/backlog/*.md` 叙事通道已于 2026-07-18 退役。云/cron 环境必须装 bd。此通道对
视频/抖音/arXiv/GitHub 等子源通用。

## 这一轮的真实数字(2026-07-10/11)

不是宣传,是可复查的产出:

| 指标 | 数字 |
|---|---|
| 顶尖机构/教育频道 | 15 个(Jane Street、Two Sigma、Citadel Securities、Quantopian 遗产、
Hudson & Thames、Flirting with Models、Chat With Traders、Top Traders Unplugged、
Cornell CFEM、QuantMinds + 种子五频道) |
| 视频元数据(committed) | 4139 条 |
| 转录全文(committed) | 300+ 条,数百万字符 |
| 六档 tier 自动洞见 | 77 条 tier1/2 入洞见库 |
| Backlog 落账线索 | 约 30 条,分布在 data/experiment/deployment/risk/strategy-research 五个模块 |
| 抖音可行性 | 验证可行(Evil0ctal API + FunASR/Paraformer,约 2–4 人日落地) |

五个分层(数据/回测/执行/算法/架构)视角的完整蒸馏文档见代码库
`research/video_scout/layers/`;当轮全景总结见
`research/video_scout/MORNING-REPORT-2026-07-11.md`。

## 相关

- [领域模型:两条分层轴](domain-model.md)——backlog 落账时挂到哪个 stack/layer,读这页先对齐术语
- [多重检验](multiple-testing.md)——Scout 挖出的 family 候选进 `run_experiment` 后要过的门槛
- 代码:`src/quant/scout/`(video/douyin/insights/backlog,以及漏斗的 triage/rubric/agent 等模块)

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [0 · 研究总览](../quant/index.md) · [playbook](../playbook.md) |
| 下游 | [研究总账](../research-log.md) · [深入理解](../deep/index.md) |
| 同域 | [策略家族图谱](../reference/strategy-families.md) · [想法库](../ideas/index.md) |
| 验证 | [为什么回测会撒谎](why-backtests-lie.md) · [多重检验](multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [能力速查](../reference/capabilities.md) · [给 AI Agent](../for-agents.md)
- **源码:** 页内模块路径均在 `src/quant/`;先 `rg` 再写文档
- **注:** Scout 管线
