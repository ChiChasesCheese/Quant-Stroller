# video_scout — 视频内容 → 可执行研究的管线

Scout 的第三条源(前两条:arXiv / GitHub,见 `quant.scout`)。视频是量化从业者
经验分享的主要载体——教学频道讲方法论、从业者频道讲实务边界,这些不发论文、
不开源,只在视频里说。本目录是「采集 → 分档 → 蒸馏 → 落地」四步管线的归档区。

## 管线四步(谁自动、谁是 agent 的活)

```
① 采集(自动,quant.scout.video)
   quant scout-video --channel @QuantPy --json      # 频道全量列表,元数据 only
   quant scout-video --query "walk forward" --json  # 关键词搜索
   quant scout-video --transcript VIDEO_ID          # 单视频字幕全文
        │  data/<channel>.json(全量列表归档,本目录)
        ▼
② 粗筛分档(自动,insights.video_digest)
   标题+简介按六档 tier 启发式分类(data_axis/capacity_niche/structure_window/
   who_knows_what/execution/formula_space),origin=auto:video,
   与 arXiv/GitHub 洞见同一存储(research/insights/YYYY-MM-DD.json)、同一 web 页展示。
        ▼
   ①+② 合成一个 cron 友好单入口(视频版的 quant insights):
   quant video-insights            # 刷新目录里所有已知频道 → upsert 新视频 → 元数据分档归档,幂等
   quant video-insights --channel quantpy=@QuantPy   # 只采子集/加新频道
   ↑ 单频道被限流(ScoutNetworkError)记进 blocked 并跳过,其余照采(优雅降级)。
     频道清单默认从 catalog 自身派生(按 channel_id 重采),扩频道=--sync 收录一次即自动带上。
     一个定时 Routine(每天一次)只调这一个命令就能保持视频源和 arXiv/GitHub 同步。
        ▼
③ 蒸馏(agent 的活,不可自动)
   读转录全文,提炼「可操作的具体细节」:公式/参数/数据源/流程/踩坑。
   产出 = 本目录的 <channel>.md 调研文档 + post_insight(origin=curated)。
        ▼
④ 落地路由(三个出口,按蒸馏结论走一个)
   a. 能直接测 → 开 experiment:family 名 + market= + run_experiment 全闸门
      → ledger 归档(scoreboard 按 stack×market 分段可见)
   b. 缺数据/缺框架特性 → append_backlog_entry(quant.scout.backlog):
      幂等追加到 research/backlog/<module>.md 的「## Scout 洞见线索」小节,
      每条正文都带「Scout 自动挖掘」票据级标注——同一份 backlog 里人工/session
      讨论加的票不带这个标注,一眼可辨这条不是聊出来的,是机器挖出来的
   c. 纯认知(方法论/常识修正)→ post_insight 或 docs/ 知识页(doc-knowledge 轮)
```

关键分工:**②的自动分档只看元数据,永远只是粗筛**;真正的价值判断在③,
必须读转录全文——标题党和干货在元数据层不可分。

「Scout 洞见线索」这个小节名不专属视频——arXiv/GitHub/抖音走同一条
`append_backlog_entry` 通道,都落同一小节、同一标注,backlog 读者不用分辨
洞见具体来自哪个 scout 子源,只需要知道「这是 Scout 挖的,不是人工/session
临时讨论加的」。

## 本目录文件

| 文件 | 内容 |
|---|---|
| `data/<channel>.json` | 频道全量视频元数据归档(video_id/title/url/views/duration) |
| `<channel>.md` | 每频道调研文档:类别盘点、精选深读、对本仓的可用点(tier 归类 + 落地路由) |
| `douyin-feasibility.md` | 抖音源可行性调研(结论:可行,Evil0ctal API + FunASR,2-4 人日) |

种子五频道(2026-07-10 采集,共 1702 条):

| 频道 | 视频数 | 定位 |
|---|---|---|
| QuantPy(9 万订阅) | 92 | Python×量化金融教学 + 从业者访谈 |
| QuantInsti(3.9 万) | 478 | 量化教育机构(EPAT),课程+直播+方法论 |
| Patrick Boyle(102 万) | 463 | 对冲基金创始合伙人,市场结构/衍生品/时评 |
| Algovibes(12.8 万) | 310 | Python 实操:回测/组合优化/交易所 API/加密 |
| Kevin Davey(2.39 万) | 359 | 冠军期货交易者,walk-forward/多市场系统开发 |

## 运维注意

- 采集依赖 optional `[video]` extra(`uv sync --extra video`):yt-dlp(元数据,
  绝不下载媒体)+ youtube-transcript-api(字幕)。受限沙箱需 allowlist `www.youtube.com`。
- 转录抓取要节流(≥10s/次),云 IP 被 YouTube 限流时 `ScoutNetworkError` 会带明确提示;
  单频道深读控制在 ~6 个转录以内。
- 频道列表 JSON 直接归档进本目录(git-friendly 文本);转录全文**不**归档
  (量大、可随取),只留蒸馏产物。
