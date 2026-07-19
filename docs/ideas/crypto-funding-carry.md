# Crypto 永续 funding carry(资金费率套利)

## 一句话

加密"永续合约"每 8 小时在多头和空头之间结算一笔"资金费"——我们试了两种收这笔费的方法:横截面上做多资金费最低的币、做空最高的(funding carry);以及买现货同时做空等量永续、市场涨跌与我无关只收资金费(基差 cash-and-carry)。**两条路都被闸门拒了。**

## 背后的知识点(从零讲)

- **永续合约(perp)**:一种没有到期日的期货。普通期货靠"到期交割"强迫期货价格回到现货价;永续没有到期日,就改用**资金费率(funding rate)**来拴住价格:每 8 小时结算一次,若永续价高于现货(说明多头拥挤),多头付钱给空头;反之空头付给多头。费率随拥挤程度浮动。
- **年化的坑(这条数据线的核心工程事实)**:8 小时结算 = 一年约 1095 次,直觉上"费率×3×365"就是年化。但 Binance 会在行情剧烈时**把结算间隔切到 4h 甚至 2h**(我们实测 SOLUSDT 在 FTX 崩盘那三天里 8h→4h→2h 连切,费率顶在 −2% 的 clamp 上限)——所以数据必须带 `interval_hours` 列,年化按每笔自己的间隔算(`rate × 8760/interval_hours`),硬编码 3×365 会把 4h 制式的品种年化错一倍。
- **funding carry**:资金费持续为正 = 多头长期付费给空头,这本身就是一种"收益率"。横截面版:做空资金费最高(多头最拥挤)的币、做多最低/为负的,赌拥挤度回归。
- **cash-and-carry(基差套利)**:买 1 份现货 + 做空 1 份永续,币价涨跌两腿对消(delta 中性),剩下的收益 ≈ 收到的资金费。教科书上这是"无风险"套利,现实里要付两腿的交易成本、承受基差瞬间错位。
- **PIT(时点正确)**:资金费是**事后结算的已实现值**——funding_time 那一刻才知道。信号只能用"上一期已结算的 funding"(框架引擎自动把信号推后一根 bar,正好实现这一点)。

## 为什么它可能有效?谁在另一边亏钱?

另一边是**用杠杆追涨的散户多头**:牛市里他们愿意付出年化 30%+ 的资金费维持多头仓位(2020-21 常态),这是行为性的"急躁溢价"。收费方(空头/套利者)提供的是流动性与"耐心"。问题在于:这个故事**人尽皆知**——cash-and-carry 是加密市场最拥挤的"稳定收益"产品(FTX 暴雷前各种"理财"底层就是它),溢价被机构套利资金压得很薄;而横截面 funding carry 本质是**做空拥挤度**,它的暴露就是"崩盘时赚、疯牛时亏"的短波动型收益。

## 怎么把它变成一个信号?

数据:Binance Vision 公共 S3 的月度 fundingRate zip(2020-01→,30 个流动性头部 USDT 永续,18.8 万笔结算),现货/永续日线同源;对账源 Deribit。
① **funding carry**:取过去 {3,7,14} 天(预注册网格)的年化 funding 均值,做多最低 1/4、做空最高 1/4,周频调仓。② **basis carry**:对每个币构造"多现货+空永续"的合成净值(日收益 = 现货收益 − 永续收益 + 当日资金费),在合成资产上只做多 trailing funding 最高且为正的 1/4,周频。成本用实测 `cost_profile` crypto 档(basis 每次调仓动两腿,费率×2 = 单边 24bps)。

## 有什么坑?

- **年化制式混合**:见上,`interval_hours` 必须进契约 schema(`config/data_contracts/crypto_funding.yaml` 的 MISUSE 1)。
- **危机窗必须看**:funding carry 是做空拥挤,2022 全年(LUNA+FTX)全样本复现亏 −30%~−55%;有趣的是 2021-05 爆仓瀑布反而 +46%~+74%(崩盘时空头收费方是赢家)。它的死法不是崩盘,是**漫长的低费率熊市**。
- **场地基差**:历史数据是 Binance,我们的执行场地是 OKX(其历史接口实测返回空)——两家费率不同(Deribit 对账:平静月日累计差 ~1bp、压力月 ~6bp,相关 0.33-0.91),这是真实的 basis risk。
- **>1% 的费率是真的**:SOLUSDT 在 FTX 窗顶着 −2% clamp 连打 11 笔——别当异常值洗掉,它正是危机信号(仓库 singular 测试阈值因此设在 2%)。
- **样本一半在牛市**:purged walk-forward 的 OOS 是后半段(2023-04→),2020-21 的高费率黄金期都在训练段——OOS 判决天然更苛刻也更诚实。

## 我们实测的结果

2020-01→2026-06,30 个 USDT 永续(去掉 4 个有 >80% 单日行情的),`run_experiment` 完整闸门,market=crypto.spot(365 年化),成本实测中档:

| 实验 | OOS Sharpe | DSR | 危机窗(全样本因果复现) | 判决 |
|---|---|---|---|---|
| funding carry lb=3(`crypto_funding_carry_lb3`) | **+0.27** | 0.49 | 2021-05 **+57.6%**;2022 全年 **−29.9%** | **REJECT** |
| funding carry lb=7 | −0.12 | 0.20 | 2021-05 +46.0%;2022 −54.8% | **REJECT** |
| funding carry lb=14 | −0.05 | 0.14 | 2021-05 +74.0%;2022 −28.5% | **REJECT** |
| basis carry(`crypto_basis_carry`) | **−2.02** | 0.00 | 2021-05 +1.2%;2022 −10.1% | **REJECT** |

**诚实读法**:横截面 funding carry 最好的 lookback 也只有 0.27,过不了 DSR;它的正贡献集中在危机反弹段,常态下是负漂移。basis carry 的日胜率有 58%(资金费大多数日子确实在进账),但 2023 以后的费率水平(年化 ~5-10%)扣掉两腿 24bps×周频换手后是**稳定的负和**——2020-21 那种年化 30%+ 的费率窗(在样本内段)才养得活它。这是预注册假设的合格 REJECT:crypto 只是卫星,判决封存,除非出现新机制(如跨场地 funding 价差、或费率制式切换事件本身)再开新 family。收据:`research/crypto_funding_carry_e2e.py`、`research/crypto_basis_carry_e2e.py`、`research/crypto_funding_reconcile.py`(Deribit 对账),ledger `crypto_funding_carry_lb*` / `crypto_basis_carry`。

## 延伸

- 数据线:契约 `config/data_contracts/crypto_funding.yaml`;puller `scripts/funding_archive.py`(同一 S3 白送 OI + 多空比日度 metrics,尚未用作信号);warehouse 模型 `stg_crypto_funding` / `funding_daily`。
- 相关思路:[中国商品期货 carry](cn-futures-carry.md)(同为"收保险费"家族)、[数据管线 raw/bars/panel](../concepts/domain-model.md)。
- 参考:Koijen et al., *Carry* (2018);术语见[术语表](../reference/glossary.md)。

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [想法库总览](index.md) · [catalog 总览](../catalog/index.md) |
| 下游 | [研究总账](../research-log.md) · [跑一个实验](../guides/run-an-experiment.md) |
| 同域 | [策略家族图谱](../reference/strategy-families.md) · [playbook](../playbook.md) |
| ADR / concepts | [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [给 AI Agent](../for-agents.md) · 模板 [`_template.md`](_template.md)
- **证据:** 页内 ledger / `research/` 笔记链接;闸门见 [`experiment/gates.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/gates.py)
