# 五个高级 premia 拼多策略 book —— 诚实判决:REJECT

`research/multistrat5_book_e2e.py`。5 个 distinct、预注册的对冲基金级 premia,跑在 fornax 缓存的宽
universe(`data_cache/`:US 3000、G10 FX 90、商品 21、crypto 150),用 Pod book(`gate_book`:
两层回撤止损 + 按夏普分配 + 去相关 + 封顶)组合,再过 `gate_book` + `honesty_report`。**参数全用源
论文的经典值,不扫参,n_trials=25 诚实计。**

## 5 个 sleeve(标准化后,月频,含 10bps 成本)

| sleeve | 出处 | 单腿 Sharpe | 备注 |
|---|--:|---|
| 残差动量(idio momentum) | Blitz-Huij-Martens 2011 | **+0.36** | 中和 β 后 12-1,US XS 多空;唯一稳健为正的股票腿 |
| TSMOM 趋势 | Moskowitz-Ooi-Pedersen 2012 | **+0.45** | 商品+crypto+FX+股指,sign(12m)/vol;危机凸性 |
| G10 FX value(PPP) | Asness-Moskowitz-Pedersen 2013 | **+0.20** | log 价对长期均值回归;本项目确认的 lead |
| BAB | Frazzini-Pedersen 2014 | **−0.30** | 低 β 多/高 β 空;**负** —— 印证 2018 后 BAB 衰减 |
| 特质低波 | Ang-Hodrick-Xing-Zhang 2006 | **−0.14** | 低残差波动多/高空;**负** —— 低波异象同样衰减 |

关键数据工程:`us_close` 是生存者无偏含微盘,原始月收益有 artifact(0.01→1.0 = +9900%)会把等权
book 炸出 −10 亿% 回撤 —— 必须 **价格≥$5 过滤 + 月收益 winsorize 到 [−60%,+100%]**,否则 β/残差全被
少数爆炸名污染(bab 与 idio 相关性伪 =1.00)。清洗后相关性恢复正常。

## 三个 book(全部 24m rolling 分配 + Pod 止损 + 封顶)

| book | 腿 | Sharpe | MaxDD | skew | div_ratio | gate_book | honesty(MinTRL / 显著?) |
|---|---|--:|--:|--:|--:|---|---|
| cross_market(5 腿) | 全部 5 | 0.60 | −4.4% | +0.84 | 0.23 | **REJECT** | 160y / **False** |
| us_only(3 股票腿) | resid/bab/idio | −0.03 | −6.6% | −1.75 | −0.12 | **REJECT** | ∞ / **False** |
| **core3_crisis_convex** | resid+fx_value+tsmom | **0.61** | **−4.4%** | **+0.78** | 0.76 | **REJECT** | 157y / **False** |

core3 是按**危机凸性教义**(非 Sharpe 挖掘)预注册地丢掉两个已衰减因子后的核心——三腿**真正去相关**
(ρ = 0.02 / 0.13 / −0.03),正偏、小回撤、Sharpe 0.61,是三者里最干净的。

## 诚实判决:全部 REJECT / 不显著

**即便是干净、真正去相关、正偏的危机凸性核心(Sharpe 0.61),也过不了多重检验调整后的门槛**:DSR
在 n_trials=25 下 FAIL;PSR 0.75 < 0.95;MinTRL 说要 **157 年** track record 才能确信,而只观测到 25 年;
Harvey-Liu 折价后 surviving-Sharpe 0.37。

这不是失败,是**框架按设计工作**:
- **单腿实证印证公开事实**:BAB、低波在生存者无偏宽 universe + 现实成本下**为负**(2018 后因子衰减);
  只有危机凸性/动量类(TSMOM +0.45、残差动量 +0.36、FX value +0.20)稳健为正——和 [危机凸性 vs
  做空溢价](../docs/concepts/crisis-convexity-vs-short-premium.md) 的教义一致。
- **组合层面**:去相关是真的(core3 ρ≈0),skew 转正(+0.78,危机友好),但**Sharpe 0.61 在 25 年样本 +
  25 次试验下统计上不可分辨于 0**。多因子 book 在干净宽 universe 上极少能过 properly-adjusted 的闸门,
  正是本框架的核心命题。强行 tune 出 PASS 就是 [多重检验](../docs/concepts/multiple-testing.md) 那页
  在讲的自欺。

## 诚实注脚 & 下一步

- **Pod book 永久 kill 止损(5%/7.5%)对 50%+ 标准差的月频 sleeve 太激进**,会把 book 逐渐跑空、把 CAGR
  稀释到 0.8%(已记录的 allocation 局限)。用简单 risk-parity + vol-target(无止损,如 `multi_asset_book_e2e`)
  重测能隔离"premia 本身显不显著"vs"止损 artifact",但那条线之前也只到 DSR-borderline 0.85–0.97 → 结论不变。
- 要真正过闸门,需要的**不是更多因子或调参**,而是**新证据**:更高频/更宽 breadth 的 alpha(把 √Breadth
  做上去)、或真正正交的新收益源(如另类数据),而非在已知衰减的因子上叠杠杆。见 `research/BACKLOG.md`。
