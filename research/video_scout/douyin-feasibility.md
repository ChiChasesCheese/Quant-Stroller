# 抖音视频 → 文本转写:开源工具链可行性调研(2026-07-10)

**结论先行:可行,且推荐「下载器 + 本地 ASR」双层架构。** 抖音视频绝大多数没有可直接下载的字幕轨,必须走 ASR;中文 ASR 首选 FunASR/Paraformer 而非 whisper。主要风险不在 ASR(稳定、便宜),而在抖音的反爬层(a_bogus 签名 + cookie),该层「经常坏、社区修得快」,需按「每周检查上游更新」的运维预期来设计。

## 1. yt-dlp:支持但脆弱,不建议作为主通道

yt-dlp 内置 Douyin 提取器(与 TikTok 共用 [`tiktok.py`](https://github.com/yt-dlp/yt-dlp/blob/master/yt_dlp/extractor/tiktok.py) 中的 `DouyinIE`),2026 年仍在发布周期内([2026.07.04](https://github.com/yt-dlp/yt-dlp/releases/tag/2026.07.04))。但实测问题常年不断:**必须提供新鲜 cookie(至少 `s_v_web_id`,不必登录)**,否则 JSON 解析直接失败([#12669](https://github.com/yt-dlp/yt-dlp/issues/12669)、[#9557](https://github.com/yt-dlp/yt-dlp/issues/9557))。yt-dlp 对抖音只覆盖单视频/用户页的基本抽取,不做签名算法的持续对抗,适合当备用通道,不适合当采集主力。

## 2. 专用开源项目盘点(2026 年谁还活着)

| 项目 | 状态 | 能力 | 备注 |
|---|---|---|---|
| [Evil0ctal/Douyin_TikTok_Download_API](https://github.com/Evil0ctal/Douyin_TikTok_Download_API) | **活跃**(1100+ commits,V4.1.2 后 main 持续修) | FastAPI 服务化;单视频解析、用户发布列表、无水印直链;内置 a_bogus/msToken 本地生成 | **首选**。Docker 镜像开箱即用,接口形态最适合做 pipeline 的采集层 |
| [JoeanAmier/TikTokDownloader (DouK-Downloader)](https://github.com/JoeanAmier/TikTokDownloader) | 半活跃(V5.7),但**官方声明「加密参数算法已过期、为合规不再维护,需自备参数生成代码」** | 账号发布/喜欢/收藏批量采集、评论、搜索、热榜 | 功能面最全,但签名层要自己接(常见做法是接 Evil0ctal 或 f2 的算法),开箱不可用 |
| [Johnserf-Seed/f2](https://github.com/Johnserf-Seed/f2) | 活跃(0.0.1.x 持续迭代) | 库形态,抖音/TikTok/Twitter 多平台,含 a_bogus 实现(`f2/apps/douyin/utils.py`) | 适合以 Python 库方式嵌入,文档一般 |

共同反爬要点:① 请求签名 `a_bogus` + `msToken`(字节定期改版,坏了要等上游更新);② 需要浏览器 cookie(过期需手动/半自动刷新——这是[最大的日常运维项](https://roundproxies.com/blog/douyin_tiktok_download_api/));③ 频率限制——idea-scouting 场景(每天几十个视频)远低于风控阈值。

## 3. 字幕可得性:基本没有,ASR 是必经之路

抖音创作者几乎不上传字幕轨;平台内部自动字幕(aweme detail JSON 的 `cla_info/caption_infos` 字段)只对部分视频存在、无公开稳定接口,商业工具(如 [Apify 的 Douyin transcript actor](https://apify.com/zen-studio/douyin-transcripts-scraper)、BibiGPT)实际都是「下载音频 + 跑 ASR」。**结论:按 100% ASR 设计,`cla_info` 命中算白捡。**

中文 ASR 选型(均开源、本地可跑):

- **FunASR / Paraformer-large(阿里,首选)**:中文实测 CER ~10% vs whisper-large-v3 的 ~20%([FunASR benchmark](https://www.funasr.com/en/blog/funasr-vs-whisper-benchmark.html)、[官方 discussion](https://github.com/modelscope/FunASR/discussions/2947));AISHELL 测试集 CER 1.95%。非自回归架构,**GPU ~120x 实时,CPU ONNX RTF≈0.04(~25x 实时)**——1 分钟视频 CPU 上 ~2.4 秒转完,不需要 GPU。**金融词汇**:`paraformer-large-contextual` 支持热词定制,把「降准/北向资金/可转债/量化私募」等词表喂进去可显著提升专有名词召回。
- **faster-whisper large-v3(备选)**:多语种通吃、生态熟,但中文 CER 约为 Paraformer 两倍,且爱产生幻觉句;仅当需要中英混杂/多语种时用。

## 4. 法律/ToS 与稳定性(简述)

- 抖音 ToS 明确禁止爬取;上述项目均带免责声明。内部研究用途、低频、不再分发原视频内容,属业界灰色但常见的做法;**不要**分发下载的视频/音频,只留转写文本与摘要。
- 从美国 IP 访问 douyin.com 目前可行(与 Binance 不同,无地域封锁),但需自备国内可用的 cookie。
- 稳定性预期:签名算法每年断 2–4 次,每次社区 1–2 周内修复;pipeline 必须设计为「采集失败可跳过、可回补」。

## 5. 推荐架构与工作量

```
候选账号列表(财经博主 white-list)
  → Evil0ctal API(Docker 常驻):用户发布列表 → 增量新视频 → 无水印直链
  → ffmpeg -vn 抽 16kHz wav
  → FunASR Paraformer-large-contextual(+金融热词表,CPU 即可)
  → 转写文本 + 视频 desc/标题 → 复用 YouTube 路线的 insight triage(video_digest → 蒸馏 → post_insight/backlog)
```

- **工作量估计**:采集层(Docker + cookie 管理 + 增量去重)~1–2 天;ASR 层(FunASR 封装 + 热词)~0.5–1 天;triage 复用现有 YouTube 管线 ~0.5 天。**合计 2–4 人日。**
- **vs YouTube 路线的脆弱度**:YouTube 有官方字幕、yt-dlp 一等公民支持,基本零维护;抖音路线多出「签名算法 + cookie 保鲜」两个断点,预期每月 ~1 次人工干预。建议把抖音源做成 `quant scout` 式的 graceful-degrade(采集失败返回空列表并报警),不要让它阻塞主流程。

**Sources:** [yt-dlp releases](https://github.com/yt-dlp/yt-dlp/releases/tag/2026.07.04) · [yt-dlp #12669](https://github.com/yt-dlp/yt-dlp/issues/12669) · [Evil0ctal/Douyin_TikTok_Download_API](https://github.com/Evil0ctal/Douyin_TikTok_Download_API) · [运维实践指南](https://roundproxies.com/blog/douyin_tiktok_download_api/) · [JoeanAmier/TikTokDownloader](https://github.com/JoeanAmier/TikTokDownloader) · [Johnserf-Seed/f2](https://github.com/Johnserf-Seed/f2) · [FunASR](https://github.com/modelscope/FunASR) · [FunASR vs Whisper benchmark](https://www.funasr.com/en/blog/funasr-vs-whisper-benchmark.html) · [FunASR discussion #2947](https://github.com/modelscope/FunASR/discussions/2947) · [Apify Douyin transcripts](https://apify.com/zen-studio/douyin-transcripts-scraper)
