# 晨报 2026-07-11 · 视频情报管线通宵轮

一句话:**视频 scout 从零到全链路生产系统**——15 个顶尖频道 4139 条视频入表、221 条转录(640 万字符)落库、五个层面(数据/回测/执行/算法/架构)蒸馏文档 + 25 条 backlog 落账、抖音采集模块实测打通、incubation 第三闸落地;全量 1489 测试绿,PR #186 CI 全绿。

---

## 一、Feature list(本轮全部交付,均有测试)

| # | Feature | 位置 | 测试 |
|---|---|---|---|
| 1 | 视频源采集:频道列表/搜索(yt-dlp flat,元数据 only) | `quant.scout.video` | ✅ seam 注入,零网络 |
| 2 | **转录双通道抗限流链**:youtube-transcript-api → yt-dlp json3 直拉(云 IP 被封时仍通,实测) | `video_transcript(channels=)` | ✅ |
| 3 | **VideoCatalog 表化归档**:catalog.csv 主表(video_id 点查/按频道过滤)+ transcripts/ 全文归档 | `quant.scout.video_store` | ✅ |
| 4 | **断点续采 harvester**:逐条 checkpoint,被限流停批、下轮自动续 | `harvest_transcripts` + CLI `--harvest` | ✅ |
| 5 | cookies/proxy 逃生阀(`QUANT_YT_COOKIES`/`QUANT_YT_PROXY` 直通 yt-dlp) | `_ytdlp_env_opts` | ✅ |
| 6 | **抖音源**:Evil0ctal-style API client(签名/cookie 交给 API 层)+ ASR 双 seam(默认 FunASR) | `quant.scout.douyin` | ✅ + douyin.wtf 实测拉到真实视频元数据 |
| 7 | 六档 tier 自动分档扩到视频(origin=auto:video) | `insights.video_digest` | ✅ |
| 8 | **Scout→backlog 幂等落账通道** | `quant.scout.backlog.append_backlog_entry` | ✅ |
| 9 | **ledger/scoreboard 市场分段**:market 一等维度,(stack, market, sharpe) 分块,判决不跨市场外推 | `ledger.infer_market` + `scoreboard()` | ✅ |
| 10 | **Incubation 第三闸**(Davey):真实日历时间闸,`deployable = confirmed AND incubation` | `experiment.incubation` + `promote(incubation_returns=)` | ✅ |
| 11 | CLI:`quant scout-video --channel/--query/--transcript/--sync/--harvest/--status` | `cli.py` | ✅ live |

## 二、采集与洞见(数字全部真实可复查)

**前后对比:**

| 指标 | 昨天 | 今晨 |
|---|---|---|
| 视频内容源 | 0(仅 arXiv/GitHub) | **15 频道 / 4139 条元数据**(catalog.csv 可点查) |
| 转录全文 | 0 | **221 条 / 640 万字符**(持续累积中,断点续采) |
| 视频洞见(tier1/2) | 0 | **77 条**入 `research/insights/2026-07-10.json` |
| 视频源 backlog 线索 | 0 | **~30 条**(首批 7 + 五层蒸馏 25,幂等去重)分布于 data/experiment/deployment/risk/strategy-research |
| 频道调研文档 | 0 | 5 份种子频道 + **5 份分层蒸馏**(layers/)+ 抖音可行性 + 顶尖频道分级 TODO |

**五层蒸馏最重要发现**(全文见 `layers/*.md`):

- **数据层**:期权数据轴是五频道共同指向的最大缺口,动手顺序应倒转——先 Deribit 免费预演再决定 US 付费;「数据入口不稀缺、错误检测才稀缺」(全网无人有我们的 PIT 掩码/双源对账/audit 闸对应物,是真护城河)。
- **回测层**:我们的重采样闸门体系是视频宇宙的超集,真增量只有三个——滚动重估 walk-forward、trade 级 Monte Carlo 报告、参数高原指标;10 年视角最该投「PIT 决策账本」(唯二不随 agent 智力贬值的防线)。
- **执行层**:成本模型缺**每单最低费用**(微盘 sleeve 单笔千元级时 5 元/单 = 10-50bps,系统性低估);TCA 三价闭环(决策/到达/成交)是小资金唯一免费的执行研究数据源;危机成本压力档(点差 3-30× by macro_risk_state)。
- **算法层**:carry/期限结构族是「一铲多矿」(一次数据能力解锁 crypto funding/vol carry/CN 商品/FX 四个 family);event-time 研究能力(事件窗对齐/重叠去污)一次修好服务 expiry-day/指数事件/PEAD 三条已登记线索。
- **架构层**:Jane Street 转录直接背书我们的纯数据 yaml + CLI/JSON 幂等路线(他们亲测 DSL 是 "flaming disaster");10 年缺口全在「无人盯守下的安全」——引用完整性闸、告警必达、执行风控三查,全部已落 backlog。

## 三、前后对比:框架与回测

- **数值零漂移声明**:本轮所有框架改动(scout 全家族、ledger market 列、incubation 闸)均不触碰引擎数值路径;rebase 到最新 main 后全量 **1489 passed**(昨日 1453 + main 新增 + 本分支新增 33),`confirmed` 语义逐字节不变(incubation 是**新增维度** deployable,默认 False)。
- **Scoreboard 呈现前后**:before = 无市场维度混排;after = alpha/overlay/book 三层内再按 `fx.spot / crypto.spot / cn.stock / us.stock /(空=legacy 待查)`分块,一个 family 换市场重测就是新行。194 行存量:39 cn / 19 us 已显式,fx_/crypto_ 前缀 21 行自动回填,其余留空不瞎猜。
- **洞见→实测闭环的第一个真实案例**:Algovibes 指向的 overnight_session_split 候选,防重复核查发现**已被既有 family 覆盖**(`overnight_anom_ts_etf` 12 runs 中仅 0-cost cell PASS +1.17、5bps 全灭)——线索归零处理并注记 backlog,这正是管线该有的样子:**新眼睛 + 旧账本 = 不重复付学费**。

## 四、诚实边界(没有过度工程,也不吹)

1. **转录海量采集的现实节奏**:云 IP 下 yt-dlp json3 通道以 ~8-10s/条稳定工作,bot-check 是瞬态、断点续采自动恢复;**cookies/proxy 逃生阀已内置**,更快的路径是把 `scripts/video_harvest_batch.sh` 挂到 fornax(非数据中心 IP)。3918 条 pending 会随每轮 routine 前向累积——设计目标就是「慢但不丢」。
2. **抖音**:采集层(元数据/列表)已实测打通(douyin.wtf 真实视频解析 OK);**ASR 层(FunASR)未在本沙箱端到端实测**(模型 ~2GB,seam 可注入任意 transcribe),按 douyin-feasibility.md 在 fornax 落地预估 0.5-1 人日。公共实例不可依赖生产,自建 Docker 是正解。
3. **五层蒸馏的证据等级已逐条标注**:转录实读的标「已深读」带引文,标题级推断的标「标题级推断」——架构层 7 条 Jane Street 转录深读是本轮证据密度最高的部分。
4. 25 条 backlog 建议**未自动开工**:按仓规它们是选题,每条动工前仍要过「查在飞/查已拒/TDD」流程。

## 五、下一步优先级(建议,已在 backlog 可直接认领)

1. **P0 工程**(便宜且已被事故验证):ledger/vault/insights 引用完整性 CI 闸;routine 告警必达。
2. **P0 数据**:指数事件表(零成本,从 PIT csv diff 导出)→ 解锁 index_reconstitution family;Deribit 期权链免费预演。
3. **P0 成本**:每单最低费用进成本模型(直接影响唯一 confirmed 的 zz1000 微盘 sleeve 的真实性)。
4. **策略新 family**(数据今天就有):crypto_funding_carry(OKX funding 免费)、vol_carry_ts(VIX 族已 committed)。
5. **持续**:转录采集挂 fornax 例行;蒸馏轮消化 221→N 条转录,层文档标注的「待转录优先名单」逐个回填。
