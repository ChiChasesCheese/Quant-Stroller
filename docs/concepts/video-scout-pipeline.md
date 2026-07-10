# Scout 洞见管线:从公开内容到可执行研究

> 一句话:Scout 是「不用人盯着,就能持续吐出新研究选题」的自动化前哨——它读
> arXiv 论文、扫 GitHub 仓库活跃度,现在还听量化博主/机构的视频——把里面
> **可操作的具体细节**过滤出来,自动分档、自动落进对应模块的 backlog,并且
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
   b. 缺数据/缺框架特性 → 落对应模块 backlog(见下)
   c. 纯认知 → 洞见库或 docs 知识页(就是这页)
```

关键分工:②只看元数据,**永远只是粗筛**,标题党和真干货在这一步分不开;
真正的价值判断在③,必须有人(或 agent)读转录全文。完整实现细节、频道级
调研文档、抖音可行性报告见代码库 `research/video_scout/README.md`。

## Backlog 落账:票据级来源标注

`quant.scout.backlog.append_backlog_entry` 是洞见变成待办的唯一入口——蒸馏出
「这事值得做但现在做不了(缺数据/缺特性)」时,幂等追加一行到对应模块的
`research/backlog/<module>.md`,固定写进「## Scout 洞见线索」小节。**每一条自动
追加的正文里都带 `Scout 自动挖掘` 这个标注**,和同一份文件里人工/session 讨论
临时加的条目在格式上就能区分——不需要先看小节标题、也不需要去查是谁加的,
条目本身自带来源:

```
- [ ] **市场 yaml schema 校验 + resolved-config 落盘 diff**
      (Scout 自动挖掘 · 2026-07-10,来源 `research/video_scout/layers/architecture-layer.md`):
      market_config() 无 schema 强校验……
```

这个通道对全部四条子源(现在的视频、未来的抖音,以及理论上也能挂到 arXiv/GitHub
洞见上)通用——一个模块的 backlog 文件不会因为混进多个来源就分不清「这条线索
是自动挖出来的还是人聊出来的」。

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
- 代码:`src/quant/scout/`(video/douyin/insights/backlog 四个模块)
