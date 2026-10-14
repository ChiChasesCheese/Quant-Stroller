# 策略家族图谱

本仓库早期 50+ 次实验跑过的主要策略家族(ledger 现已 500+ 行、百余 family,以 `research/ledger_snapshot.parquet` 为准;2026-10 增补见第 11 节),每个给:**机制(含数学)→ 谁在另一边亏钱 → 实测判决 → 拥挤/陷阱**。

下面每个家族标了**拥挤度**(本仓库做过多少次)和**结论**。注意:标记的是"除非有突破性新机制否则别再做"。

---

## 1. 配对交易 / 协整(Pairs Trading / Cointegration)注意:极度拥挤(~30 次)

**机制**:找两个**长期一起走**的资产(如 KO/PEP、SPY/IWM、EUR/GBP),它们的价差(spread)短期偏离后会回归。做多被低估的、做空被高估的,赌价差收敛。市场中性(对冲掉大盘 beta)。

**数学**:
- **协整(Engle-Granger)**:回归 $y_t = \alpha + \beta x_t + \epsilon_t$,若残差 $\epsilon_t$ 平稳(ADF 检验拒绝单位根),则 $(y,x)$ 协整,$\epsilon_t$ 就是均值回归的 spread。
- **Johansen 检验**:多资产协整,找协整向量。
- **交易信号**:把 spread 标准化成 z-score $z_t = (\epsilon_t - \mu)/\sigma$;$z > +2$ 做空价差,$z < -2$ 做多,$|z|<0.5$ 平仓。

**谁在另一边亏**:对冲基金套利者已经把大部分价差套没了 → 这是个极度拥挤的交易。剩下的边际很薄,且**协整关系会断裂**(公司基本面变化、行业冲击)。

**我们的判决**:做过 ~30 次。单看某些 pair 的 OOS Sharpe 漂亮(1.0-1.8),但**全是单 pair 精选 + 不稳定**。本仓库结论:**除非有突破性机制,别再做。** 典型陷阱见下方"EUR/CHF 黑名单"。

**陷阱**:① 协整是历史的,样本外会断;② 单 pair 精选 = 选择偏差;③ **EUR/CHF 2011-2015** 被 SNB 硬顶在 1.20,任何均值回归在这段会显出虚假完美回归 —— 黑名单。

---

## 2. 时序动量(Time-Series Momentum, TSMOM)注意:拥挤(~16 次)

**机制**:一个资产**过去涨,未来倾向继续涨**(反之亦然)。看单个资产自己的历史(区别于横截面动量的"比较一堆资产")。

**数学**:经典 **12-1 月动量**:信号 = $\text{sign}\big(\sum_{i=2}^{12} r_{t-i}\big)$(过去 12 个月、跳过最近 1 个月的累计收益的符号)。**vol-scaled**:仓位 $\propto 1/\sigma_t$(波动率倒数加权,让每个资产贡献等风险)。

**谁在另一边亏**:行为金融解释 —— 投资者对新信息**反应不足**(慢慢消化),趋势因此延续。CTA/管理期货基金大量做这个 → 拥挤。

**我们的判决**:做过 ~16 次。在**2022 加息熊市**表现亮眼(SPX TSMOM 2022 +7% vs SPX -19%),这是 TSMOM 的招牌 regime。但全样本 OOS Sharpe 平庸,且和现有趋势书高度相关。**别再做 TSMOM 变体除非证明与现有书去相关。**

**陷阱**:① 在低波动震荡市被反复打脸(whipsaw);② 单标的精选(NVDA TSMOM Sharpe 1.3 是事后赢家偏差)。

---

## 3. 月末效应 / 日历季节性(Turn-of-Month)注意:拥挤(~11 次)

**机制**:股票在**月末最后几天 + 月初头几天**收益系统性偏高(养老金月度申购、薪资入市、窗口粉饰)。规则:只在每月最后 1 天到月初第 3 天持有 SPY,其余空仓。

**谁在另一边亏**:这是个**流量异象**(机构月度现金流的可预测时点),不是有人主动亏钱 → 容易被套利,边际薄。

**我们的判决**:做过 ~11 次,几乎都只能当 **diversifier**(corr < 0.4 但 standalone Sharpe ≈ 0.3-0.8)。收紧验收后:**纯低相关 + Sharpe≈0 不再接受。别再做。**

---

## 4. 横截面反转(Cross-Sectional Reversal, xs/cs-reversal)

**机制**:短周期(几天)内,**相对涨太多的回落、跌太多的反弹**。买过去 5 日"残差收益"最低的,卖最高的。残差 = 个股收益减去篮子均值(剔除共同市场因子)。

**数学**:残差 $\tilde r_{i,t} = r_{i,t} - \bar r_t$;信号 = 过去 5 日 $-\sum \tilde r_{i,t}$ 排序;买负残差最大的 top-K。Lehmann 1990 / Lo-MacKinlay 1990。

**谁在另一边亏**:流动性提供者赚的 —— 做市商对冲库存造成短期价格冲击,反转捕捉这个回补。**衰减极快**(天级),对成本敏感。

**我们的判决**:在**连贯的科技股篮子**上 OOS Sharpe 能到 1.0-1.13(本仓库少数过线的之一,见 PR #56)。但需要 universe 有共同因子结构;在 sector-mixed 或 FX 上失败(残差被 sector beta / carry 主导)。(注:ledger 里 family `xs_reversal` 过 `run_experiment` 的两行均 **REJECT**(Sharpe 0.63 / 0.27,DSR 未过);上面 1.0-1.13 是 PR #56 时期未经 DSR 计费的数字。)

---

## 5. OU 均值回归(Ornstein-Uhlenbeck)

**机制**:把价差建模成**连续时间均值回归过程** $dX_t = \theta(\mu - X_t)dt + \sigma dW_t$,$\theta$ 是回归速度。比简单 z-score 更精确地估"多快回归、回归到哪"。

**判决**:OOS Sharpe 0.5-0.67,本质仍是 pairs 的精细版,同样拥挤。

---

## 6. 波动率管理 / 波动率择时(Vol-Managed, Moreira-Muir)已 REJECT

**机制**:**高波动时减仓、低波动时加仓**($w_t \propto 1/\sigma_t^2$)。Moreira-Muir 2017 声称能提升 Sharpe。

**我们的判决**:**REJECT(PR #28/#45)。** 实测 OOS 优势**全来自降低 MaxDD,Sharpe 没动**;而且 2008/2022 反而更差(高波动时已经减仓,错过反弹),与多头书相关 0.75+。**别再做。** 这是个经典"看起来改善实则没有"的陷阱。

---

## 7. 方差风险溢价(Variance Risk Premium, VRP)有效(降险 overlay,非 alpha)

**机制**:**隐含波动率系统性高于已实现波动率**(投资者为下行保险 overpay)。信号 = VIX² − 已实现方差;wedge 大时做多股票(你在收保险费)。Bollerslev-Tauchen-Zhou。

**我们的判决**:VRP>0 ≈ 买入持有 Sharpe(0.82 vs 0.81),但 MaxDD −24% vs −34%、2022 −11% vs −18%。**edge 是降回撤,不是提收益。** 过 DSR/截断闸门。VRP 期限结构版(VRP>0 ∧ VIX3M/VIX>1) Sharpe 0.86,MaxDD −24% vs −45%(砍半)。多窗已实现波动率混合版 Sharpe 1.00(最优变体)。**结论:有效的降险 overlay,不是收益引擎;单独做择时不部署。**(注:按 overlay stack 对裸买入持有基准重判后,ledger `vrp_timing` / `vrp_multihorizon_realvol` 各行均 **REJECT**(`overlay_net_gain` / DSR 未过)——降回撤属实,但过不了 overlay 净增益闸。)

---

## 8. Bollinger 均值回归(BB-Reversion)已落地

**机制**:价格触下轨(均线 − k×σ)买入、**回到中轨**或满 `max_hold` 退出,赌回归中轨。配 200 日均线 regime 滤波(Connors-Alvarez:只在上升趋势里抄底)。已在 main(PR #1,REJECT×1 后随策略 zoo 迁 `research/strategies/bb_reversion.py`,见 qs-6yyk.14),走 `NautilusEngine` 或经 `strategy_signal_fn` 进 `run_experiment`。

---

## 9. 横截面股票因子三剑客(本会话 fan-out)干净数据上全 REJECT

在**去偏差 PIT + 复权 + 稳健清洗**数据上正式跑过 `run_experiment`,全因 **Deflated Sharpe 不显著**被拒(数据/泄漏闸门都过):

- **[Betting-Against-Beta](../ideas/betting-against-beta.md)**:买低 beta 卖高 beta。Sharpe 0.65,危机 alpha 故事被证伪。
- **[残差动量](../ideas/residual-momentum.md)**:剔除市场 beta 的特质动量。Sharpe 0.76,主要是裹糖衣的 beta。
- **[52 周高点](../ideas/high52w.md)**:买接近年内高点的票。Sharpe 0.45,动量换皮。

**教训**:这三个的真 edge 活在小盘 + 高不确定性票上,大盘流动股上早被套利。

---

## 10. FX carry(已试 · REJECT)

**机制**:**做多高息货币、做空低息货币**,赚利差(carry)。premium harvest,危机里典型"压路机前捡钢镚"。数据瑕疵:本仓库多用 realized-carry 代理(缺干净利率表)。注意:必剔 EUR/CHF 2011-2015 SNB 带 + 所有盯住货币(CNY/HKD)。

**判决**:已入 ledger / scoreboard,**REJECT**(弱且尾部崩)。**不是待做 P0**——不要再当开放选题推销。G10 FX value 同样已在长样本上证伪,见 [G10 FX value](../ideas/fx-value.md)。

---

## 11. 2026-10 alpha fleet 增补(qs-2ytu)

| 方向(ledger family) | 判决 | 要点 / 出处 |
|---|---|---|
| [CN 股指期货基差](../ideas/cn-index-futures-basis.md)(`cn_index_futures_basis`) | **confirmed — 仅可部署书口径** | 研究闸 PASS(#734);纯期货口径 execution E2 未过、confirmed 撤回;IC 手数 + 510500 残差的可部署书重过执行闸 PASS(#741,qs-2ytu.12) |
| [跨资产深历史趋势](../ideas/cross-asset-trend.md)(`multiasset_tsmom`,exp `deep_macro_trend_mop2012`) | research PASS,**NOT confirmed** | podY #742 按实现 bar 率(280/年)重判:SR 0.571、DSR p 0.9606 @k=6;**2× 成本 FAIL**(p 0.912) |
| [养老金月末再平衡](../ideas/pension-rebalancing.md)(`pension_rebal`,新 family) | **REJECT(刀刃)** | #743:OOS 净 Sharpe 0.5495 < 预注册 0.559;harness 闸本身 PASS(p 0.974 @k=2),ledger 行显示 PASS 但按预注册判拒 |
| [CN 商品期限结构 carry 2006+](../ideas/cn-futures-carry.md)(`cn_fut_carry`) | **REJECT** | #737:OOS 0.81、DSR p 0.81 @k=15、最差 fold < 0 |
| [预测 ST 剔除过滤](../ideas/cn-predicted-st-filter.md)(`cn_zz1000_futures_hedge`) | **REJECT** | #731:ΔSharpe ≈ 0、overlay 闸 FAIL、预测精度 0.45 |
| [解禁回避 v2](../ideas/cn-lockup-expiry.md)(`cn_lockup_supply`) | **REJECT** | #729:500 只篮子超额 Sharpe 0.86 @86 trials,DSR P=0.35 |
| [最低佣金不交易带](../ideas/zz1000-index-futures-hedge.md)(`cn_zz1000_futures_hedge`) | **REJECT** | #732:B25 D1 未过,一手残单吃掉 min-fee 节省 |

---

## 一句话总览

| 家族 | 机制一句话 | 拥挤 | 结论 |
|---|---|---|---|
| Pairs/Cointegration | 价差均值回归 | 注意:| 别再做 |
| TSMOM | 自己过去涨→继续涨 | 注意:| 别再做变体 |
| Turn-of-month | 月末月初收益高 | 注意:| 别再做 |
| xs/cs-reversal | 短期超涨回落 | — | 连贯篮子上可行 |
| OU reversion | 价差精细均值回归 | 注意:| 仍是 pairs |
| Vol-managed | 高波动减仓 | | REJECT |
| VRP | 收波动保险费 | | REJECT(需期权) |
| BB-reversion | 触轨回归 | — | 已落地 |
| BAB/残差动量/52wh | 横截面股票因子 | — | 干净数据全拒 |
| FX value / FX carry | 汇率均值回归 / 高息买低息卖 | — | 均已 REJECT(value 为短窗 artifact) |
| CN 股指期货基差 | 吃 IC 贴水 roll-down | — | confirmed(仅可部署书:IC + 510500) |
| 养老金再平衡 / CN 商品 carry / ST 过滤 / 解禁 v2 / 最低佣金带 | 2026-10 fleet | — | 均 REJECT(见第 11 节) |

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [0 · 研究总览](../quant/index.md) · [能力速查](capabilities.md) |
| 下游 | [跑一个实验](../guides/run-an-experiment.md) · [API reference](api.md) |
| 同域 | [实验框架](experiment-framework.md) · [策略家族图谱](strategy-families.md) |
| concepts | [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [验证方法论](validation-methodology.md) · [公开 alpha 库](public-alpha-libraries.md)
- **源码:** ledger + scoreboard;勿与 ideas 页数字冲突时以 ledger 为准
