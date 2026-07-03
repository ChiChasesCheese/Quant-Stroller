# CN alpha-zoo 集成 —— 本项目第一个过闸门的宽 breadth sleeve

`research/alpha_zoo_cn_full_e2e.py`(v4,purged)。301 个公开因子(Alpha101+GTJA191 via ta_cn MIT,
`quant.alpha.library` 统一 tag + `systematic` 42)→ rolling-ridge 因果集成(5 日 horizon 对齐目标,
**embargo=4 purge 未实现目标**)→ 可交易 long-only book(`MarketStructure` enforce:无做空/涨跌停/T+1),
超额基准 = 等权全场。Universe:hs300+zz500 全历史成员(2006 名,生存者无偏,PIT 掩码),2005–2026。

## 结果(n_trials=40 诚实计)

| | Sharpe | CAGR | MaxDD | skew | DSR | 显著? |
|---|--:|--:|--:|--:|---|---|
| LS 学术(诊断,A 股不可做空) | +3.10 | +37% | −21% | +0.5 | ok | ✓ |
| Long-only 绝对 | +0.87 | +23% | −49% | −0.5 | fail | β 主导 |
| **Long-only 超额 @10bps** | **+2.15** | +14.5% | **−16.3%** | **+2.3** | **ok** | **✓** |
| **Long-only 超额 @20bps(现实)** | **+1.04** | +6.9% | −40% | +2.0 | **ok** | **✓** |
| Long-only 超额 @30bps | −0.00 | — | — | — | fail | ✗(成本墙) |

rank-IC:1d 0.068 / **5d 0.079(IR 0.73)** / 21d 0.063 —— 信号在周频尺度最强,与 holding 匹配。

## 可解释性(mean|beta| top)

**K线实体反转族**:KMID2(实体/振幅)、wq101_alpha_101(同族)、GTJA 173/153/161/144/071 ——
经济含义 = **A 股散户日内过度反应的次周回归**,文献已记录、机制清楚,不是黑箱。

## 多市场对照(为什么是 CN)

同一管线在 US top-300:IC 0.009、全频率 REJECT。**CN IC 是 US 的 6-8 倍** —— 价量 zoo 的
edge 只存在于散户驱动市场;美股大盘该信号已被套利干净。

## 诚实边界(未 claim 的)

- **成本即命门**:20bps 存活、30bps 死。CN 机构全成本(佣金+印花+冲击)≈15–25bps → 现实净 Sharpe ≈1–2 区间,不是 2.15。
- 双重泄漏排查:embargo purge 前后结果几乎不变(3.17→3.10),但只有 purged 版作数;特征/ridge 全截断不变测试钉死。
- 未跑 PBO/CPCV 全 battery、未分子样本看衰减(2017 后 A 股散户 alpha 公认变弱)、未过 NautilusEngine e2e 闸。
- n_trials=40 覆盖本轮全部设计选择,但跨轮累计试验更多——按 scoreboard 纪律,复现要重新计数。

## 下一步(BACKLOG)

①子样本衰减检验(2017 前/后)②CPCV/PBO 全 battery ③LightGBM 非线性对照 ④当 breadth sleeve
进 Pod book 与 TSMOM/FX value 拼(真正的多策略结构)⑤NautilusEngine e2e 闸。

## ⚠️ 终判(v5 子样本衰减检验):不可部署

**@20bps 超额分段:pre-2017 Sharpe +2.27 / 2017+ Sharpe −0.38。** 年度表 2019 起持续为负
(−5/−13/−13/−13%)。全样本 2.15 是黄金年代与死亡年代的平均——DSR 只测"曾经有 edge",测不出
"还活着吗",**子样本检验是必须的最后一道闸**。机制解释:2017 后量化私募规模爆发,A 股中大盘
价量反转 alpha 被机构套利干净(与公开行业事实一致)。

**判决:REJECT for deployment。** 本轮的真正产出是①一台全量验证机器(292 因子库+因果集成+
purge+成本+结构约束+衰减检验,全部可复现)②一张诚实的地图:价量 zoo 的 alpha 在哪、何时死。
**仍可能活着的方向**(新一轮课题):zz1000/微盘(机构化更浅)、日内高频、PIT 基本面(PEAD 是
既有 lead)、另类数据。

## zz1000 接棒(2014-2026,全在"现代年代")

信号活着且后移:IC 5d 0.077 / **21d 0.0898(IR 0.86)**。LO 超额 @10bps Sharpe 1.26(MaxDD −10.6%)
但 **@20bps 仅 0.17 → 微盘真实成本下不可部署**;2021-24 年度连负(衰减波及微盘,更晚更缓)。
**IC 期限结构指向月频持有**(h=21 砍 4 倍换手)—— 预注册变体,n_trials 累进至 45。

## ✅ zz1000 月频(h=21,IC 结构预注册)—— 存活的 lead

IC@21d 0.0898(IR 0.86)指向月频;换手砍 4 倍后**翻过成本墙**:超额 @20bps **Sharpe +0.92**
(MaxDD −10.5%,PSR 1.00,显著,n_trials=45)、**@30bps 仍 +0.61**。年度全在现代年代:2022 +12%、
2025 +9%,仅 2021/2024 小负 —— **微盘上无中大盘的衰减模式**。同一可解释族(K线实体反转)。
**诚实边界**:DSR 差在样本仅 8.5y(MinTRL 视角);微盘容量有限;未过 NautilusEngine e2e;
微盘 20bps 假设仅适于小资金。**定位:小资金 CN 微盘月频 breadth sleeve(lead),下一步 = e2e 闸 +
容量估算 + 与 TSMOM/FX value 拼 Pod book。**

## 终版三腿 book(`research/final_book_e2e.py`)

zz1000 月频 zoo + TSMOM + FX value,ρ ∈ {−0.11, 0.10, −0.15}(真分散),月频限额+relock 后
Sharpe +0.72 / MaxDD −6.6% / div 1.09,2021 +24%、2022 +7%。**判决 REJECT——联合样本仅 77 个月
(cn sleeve 2017 起 + 24m burn-in)撑不起 n_trials=50 显著性;是样本长度判决,非无 edge。**
随 cn sleeve 前向累积、样本变长可复检。另:日频调的 Pod 止损(5%/7.5%)会把月频书跑空,
月频要配 15%/30% + relock=12(已在脚本示范)。

## 百万级实操变体(`research/zz1000_practical_e2e.py`)

top10%(~100 只,1 万/只 @100 万)**优于**回测的 top20%:超额 @10bps **Sharpe 1.39 / CAGR +9.5% /
MaxDD −9% / 显著**(@20bps 1.09);绝对 @10bps CAGR **+14.4%**(MaxDD −34%,2018 −15% 最深,
2019/2020/2025 = +36/+35/+48%)。信号头部更强,集中提效。**百万级画像:绝对 ~14%/年 + 扛 −35% 回撤,
alpha 贡献 = 长期跑赢等权微盘 9.5%/年。** 待办仅剩:e2e 闸 + 纸面对账。

## ✅ 抽样 e2e 闸(`research/zz1000_sampled_e2e.py`)

top-ADV 三持仓(001309/002317/300182)月频信号过 NautilusEngine 真实撮合(cn.stock instrument
映射为此新增,8 测试绿):8.5 年重放权益 vs 向量化 20bps 假设差 **−0.7%~−1.7% 总量(≈0.1-0.2%/年)**
—— 成本/成交假设被执行引擎确认。**sleeve 状态:研究闸 ✓ + 执行闸(抽样)✓ = confirmed。**
剩余上真钱事项仅:纸面对账 3-6 个月(reconcile)。

## 30% 问题的实测答案(frac=0.05 + 杠杆变体)

- frac=0.05:ABS 14.6%——集中平台期,头部信号已榨干。
- **1.5x 融资(6%/年):CAGR ~11%、MaxDD −49%;2.0x:~10%、−60%、2018 −37%**(含跑分前空仓年
  稀释,真实略高但方向不变)。**波动拖累(lev²σ²/2)+利息 > 线性收益增益——杠杆在 σ≈20% 的流上
  是负优化。** 30% 唯一合法路径 = 攒不相关 sleeve 抬书 Sharpe 后再适度杠杆,无捷径。

## PEAD 第四腿检验(fundamental() bug 修复后)

standalone:LEVEL 超额 +0.35 @20bps(REJECT,<0.5 门槛)。但 **ρ(PEAD, zoo) = −0.11,50/50 拼合
Sharpe +1.04 vs zoo 单独 +0.92** —— 弱而负相关的腿照样抬书(+0.12),基本定律的活演示。按纪律
#1,PEAD 需真事件窗实现(公告后 60d)先过 0.5 净门槛才正式入书;拼合证据已记。
