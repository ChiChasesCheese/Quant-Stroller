# 顶尖量化视频内容源 · 分级采集 TODO(2026-07-10 调研)

基于 20+ 轮 web 核实的采集清单;handle 尽量以搜索直接命中的 `youtube.com/@...` 为准,
⚠️ 标记为高置信未逐字核实(附 channel ID 兜底)。价值层面:数据/算法/执行/回测/架构。
采集状态列由 catalog(`data/catalog.csv`)为准,本表是**选源依据**。

## P0 必采(10 个,均可 yt-dlp 直采)

| 名称 | handle/URL | 内容定位 | 体量 | 价值层面 | catalog key |
|---|---|---|---|---|---|
| Jane Street | `@janestreet` | Tech Talks:OCaml/ML infra/交易系统真技术讲座 | 数百条 | 架构/算法/执行 | janestreet |
| Citadel Securities | `@citadelsecurities` | 做市商视角:市场结构、量化研究岗、访谈 | 数十条 | 执行/架构 | citadel_securities |
| Two Sigma | `channel/UCOylzLjxDbZHFzDbHJiJhgw` | 真·研究讲座(深度学习序列建模等) | 100+ | 算法/数据 | two_sigma |
| Cornell CFEM | `channel/UCc5EkCmdbJSiP-x6GYY6FYQ` | 每月买方在职 quant seminar | 百余条 | 算法/数据/回测 | cornell_cfem |
| QuantMinds TV | `/c/quantmindstv` | 全球最大量化会议官方:定价/组合/ML/流动性 | 数百条 | 算法/回测/执行 | quantminds |
| Quantopian(遗产) | `@Quantopianvideos` | Lecture Series 55 讲 + QuantCon 2016-18 正片 | 300+ | 回测/算法 | quantopian |
| Flirting with Models | `@flirtingwithmodels` | Hoffstein 访谈买方系统化基金经理 | 200+ | 算法/回测 | flirting_with_models |
| Chat With Traders | `@chatwithtraders` ⚠️ | 职业交易员/propshop 访谈,执行细节贴地 | 300+ | 执行/算法 | chat_with_traders |
| Top Traders Unplugged | `@TopTradersUnplugged` | CTA/趋势/系统化宏观访谈,周更 | 500+ | 算法(overlay 密集) | top_traders_unplugged |
| Hudson & Thames | `channel/UC8hI87gt0dmTAIEupEcsckA` | mlfinlab 作者方:López de Prado 系方法论实现 | 数十条 | 回测/算法 | hudson_thames |

理由:全部满足「机构级内容 + 可直采 + 与 propshop 三条线(横截面/日内/加密)至少一条强相关」。
Jane Street/Two Sigma/Citadel Sec 是唯三持续输出技术内容的顶级机构官方频道;
Quantopian + Hudson & Thames 是回测方法论(本仓差异化)的最强公开档案。

## P1 值得采(择机)

| 名称 | handle/URL | 定位 | 价值层面 |
|---|---|---|---|
| Optiver | `@optiverglobal` (+US/APAC 频道) | 期权做市教育/80T 风格 | 执行 |
| SIG | `@LifeatSusquehanna` | 招聘为主,Doug Costa 期权/VIX 讲座值得 | 执行 |
| D. E. Shaw | `channel/UCTapQuEwzIFwGNAphDrWjew` | 品牌/少量研究访谈 | 架构 |
| HRT | `channel/UCb4v3wdXNeIB_7bR7EzElvQ` | 官方薄;干货在外部访谈(Odd Lots 等)单条捞 | 架构/执行 |
| IMC / Flow Traders | `@imctrading6385` / `channel/UCNTZXoCdlvtrKQd8Ci8Kz8Q` | 做市文化+少量技术 | 执行 |
| Battle of the Quants | `channel/UCTd2R0Kt6drha23XZ5q6zuQ` | 买方量化+AI 圆桌 | 算法/数据 |
| CQF Institute | `/user/CQFInstitute` | Wilmott 生态视频面 + Quant Insights 会议 | 算法/回测 |
| MIT 18.S096 | playlist `PLCpgggEg1JgpcPolVem1QHNCiaVQW2yYE` | MIT×Morgan Stanley 金融数学 26 讲 | 算法 |
| Dimitri Bianco | `channel/UCLHvJ1KNGE1s-A3ODiSgplw` | 在职风控 quant,职业面居多 | 算法 |
| Coding Jesus | `@CodingJesus` ⚠️ | 前 prop:C++/低延迟/打假 | 架构/执行 |
| Better System Trader | `@BetterSystemTrader` ⚠️ | 系统化交易者访谈 | 回测/算法 |
| QuantConnect | `@Quantconnect` | LEAN 教程+社区直播 | 回测/架构 |

## P2 存档/观察

- **Bloomberg Quant (BBQ) Seminar**:无公开 YT 档案(注册墙),人工盯梢,不进主管线。
- **SIAM FM / Bachelier / WBS**:学术定价向,视频档案零散或没有。
- **QuantNet/Wilmott/EliteTrader**:论坛当索引用;Wilmott 视频面已并入 CQF Institute。
- **Ernie Chan / Robot Wealth**:无固定频道/博客>视频;第三方整理 playlist 择机。
- **中文圈(重要现状)**:机构级中文量化视频**基本不存在公开频道**——九坤/幻方/明汯只有
  PDF/文字转载(如幻方梁键 2021 讲座);B站可采的是平台系教育号(BigQuant 6.3 万粉、
  聚宽/米筐官方号,A 股数据/回测层有用);**抖音种子建议从 B站 UP 主跨平台账号反查**,
  原生搜索干货密度低。

## 采集操作备注

1. 机构频道需滤掉招聘/文化类(标题黑名单:`office|intern|career|day in the life|culture`);
   Jane Street 直接采 Tech Talks playlist `PLCiAikFFaMJoWyXnJ2BWpse5HuiYibNYs` 免过滤。
2. ⚠️ handle 404 时用附带的 channel ID(`youtube.com/channel/<ID>` 等价)。
3. 不可 yt-dlp 的高价值源(BBQ、Cornell VOD 补档、BotQ 官网页)单列人工任务。
