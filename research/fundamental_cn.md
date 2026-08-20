# A股基本面因子源:归档、因子分析、e2e(qs-v6mg / qs-2ry9)

**一句话**:73 个基本面因子已进 catalog(填补「2271 个因子全是价量」的空白),与价量块正交性
实测成立(跨组 |ρ| 0.038 vs 组内 0.097);但**它自己跑不出可部署的 sleeve** —— 即使按最宽松的
合成计价(charge=1,DSR 门槛 benchmark_SR 仅 0.134),45bps 下 Sharpe 只有 +0.08,REJECT。

---

## 1. 来源:不是手写的,是 JKP 官方体系

复核 `JunyuanDing/A-Share-Neural-Alpha-Long-Short` 的 manifest 时查清:

- purpose 字段写着 **"Codex implementation manifest"** —— AI 辅助实现的说明书
- 因子集 = **JKP 官方 153 个选 133**(Jensen, Kelly & Pedersen, JF 2023, doi:10.1111/jofi.13249)
- **124/133 标 `official_formula_port`**;133/133 都有 `official_source_anchor`
  (精确到 `ReplicationCrisis/GlobalFactors/accounting_chars.sas: helper ALIq`)+ 原始论文引用
- 五级 source hierarchy:官方 Python repo → factor_details.xlsx → JF 论文 → 官方 SAS/R →
  原始论文(且规定「不得静默用原始论文替换官方公式」)

**他自己写的是 A 股字段映射**,政策相当严:proxy 需明确批准 + 并排差异文档;
缺失不许填 0 冒充已实现;重述只从自身发布时点起生效;金融业在 rank/label/训练前排除。

**我们的归档策略**:公式是文献事实,不 vendor 任何第三方无 LICENSE 的文件;
A 股实现由我们自己写(`quant.alpha.fundamental_cn*`),attribution 指向 JKP 官方公开源。

## 2. 归档:73 因子 / 9 个会计维度 / catalog 第十个源

`quant.alpha.fundamental_cn` + `fundamental_cn_specs`,已接进 `catalog.build_entries()`,
origin = `fundamental_cn`,family 按 cluster 分(**不是一个大桶** —— 同一 family 会让未来每次
基本面实验继承整块的 trial 历史,就是 tabat_cn 从 154 累到 2310 的那个效应)。

| cluster | n | cluster | n |
| --- | ---: | --- | ---: |
| Value | 13 | LowLeverage | 7 |
| Quality | 10 | DebtIssuance | 7 |
| Profitability | 9 | Accruals | 6 |
| Investment | 9 | Size | 4 |
| ProfitGrowth | 7 | | |

**设计要点**:`CnFundamentalPanels` 一次性吃掉全部 PIT 复杂度(pubDate asof、累计转单季、
TTM min_periods=4、陈旧 550 天剔除),73 个因子体因此退化成一行比值。PIT 是唯一能悄悄毁掉
研究的环节,所以它只存在于一个有测试的地方,而不是散在 73 个因子里。

12 个测试各钉一种真实错法:用未发布的数字 / 把累计当单季 / 三季度冒充 TTM /
跨缺口做差 / 死公司永远沿用最后一份报表 / 重述改写历史。

## 3. 因子分析(fornax,真实 jqdata,181 月 x 4933 codes)

**73/73 全部算出,0 skipped**,覆盖率多数 >99%。|t|>2 的 27/73,|t|>3 的 16。

最强的十个:

| factor | cluster | IC | t |
| --- | --- | ---: | ---: |
| inv_gr_sale | Accruals | −0.0182 | **−5.74** |
| ar_gr_sale | Accruals | −0.0187 | **−5.54** |
| ebit_ev | Value | +0.0359 | **+5.39** |
| ocf_me | Value | +0.0262 | +5.35 |
| ni_me | Value | +0.0405 | +5.22 |
| nwc_me | Value | +0.0237 | +5.21 |
| ebit_me | Value | +0.0404 | +4.97 |
| ni_gr1 | ProfitGrowth | +0.0268 | +4.33 |
| ocf_ni | Quality | +0.0115 | +4.14 |
| sale_me | Value | +0.0414 | +4.01 |

按 cluster 的 |t| 中位:**Value 3.94** / Profitability 2.00 / ProfitGrowth 1.94 /
Accruals 1.90 / Size 1.85 / Quality 0.85 / Investment 0.62 / LowLeverage 0.58 /
DebtIssuance 0.53。

**新增构造直接占前两位**:`inv_gr_sale` / `ar_gr_sale`(存货、应收增速减去营收增速 ——
压货与虚增收入的经典检测)。Accruals 维度因此从原型的 |t| 中位 1.01 提到 1.90。
这不是调参调出来的,是补上了正确的构造。

**正交性(归档的真正理由)**:跨组(基本面 × 价量)|ρ| 中位 **0.038**,p95 0.214;
基本面组内 0.097。有效独立数:|ρ|≥0.5 归一族时 73 个因子 → **37 族**。

## 4. e2e:REJECT(qs-2ry9)

设计在跑之前写死在票上,事后未改:全量 73 因子不做 IC 预筛(预筛是 selection,会把价码搬进
特征选择)、等权、grid=1、三档成本、不做个股空头(qs-e0dc)。

**charge = 1**(aggregation,73 特征);对照:按 selection 计则为 73。
n=181 月时 DSR 门槛:charge=1 → benchmark_SR **0.134**;charge=73 → 0.623。

| 合成方式 | Sharpe @45bps | 超额 SR | dsr_prob |
| --- | ---: | ---: | ---: |
| 不定向(第一版,**是我的 bug**) | −0.16 | — | — |
| 定向等权(PIT expanding IC 符号) | −0.04 | −0.24 | 0.37 |
| **IC 加权**(同一 PIT IC,用幅度) | **+0.08** | +0.05 | 0.54 |

**全部 fail。** 连 charge=1 时那个极低的 0.134 门槛都够不着。

**一个必须记录的自查**:第一版合成器直接把 rank 平均了,**没有对齐因子方向**。
这个块混着经济符号相反的因子(ebit_ev IC +0.036 vs inv_gr_sale −0.018),等权平均让它们
互相抵消,谁的符号占多数谁决定整本书的方向 —— 得到负 Sharpe。那是**坏的合成器,不是
关于因子的证据**。定向后 +0.12 Sharpe,IC 加权再 +0.12。两步都用 PIT expanding IC
(因果、无超参),所以 charge 仍是 1。

## 5. 结论与用法

1. **归档值得**:正交性成立,这批因子是我们 catalog 里唯一能提供 Value/Accruals/Quality
   暴露的东西。用途在**组合构建**(风险模型的暴露维度、其他 sleeve 的中性化、与价量因子
   联合建模的输入),不在自己单独跑 sleeve。
2. **不要指望它单独出 sleeve**:73 因子 9 维度全覆盖 + 最宽松计价,Sharpe 仍 ≈ 0。
   这是 qs-ijga 那条铁律的第三次验证 —— **记账修正不造 alpha**。
3. **Value 是唯一强族**(|t| 中位 3.94,最好 5.39),但挑它做策略是 selection,要付 charge;
   本报告只把它作为事实记录,不据此构造策略。
4. **下一步若要继续**:该往「基本面 × 价量交互」而不是「更多基本面因子」走 ——
   单维度已铺满 9 个会计 cluster,边际因子的 |t| 已经掉到 0.5 附近。
