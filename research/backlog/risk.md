# 风险层 Backlog(F1–F5:度量/防自欺/对冲 sizing)

> 索引:[research/backlog/README.md](README.md) · 对应代码:`src/quant/risk/` · 对应测试:
> `tests/test_risk*.py` · `pytest -k risk` 或 `pytest tests/ -k "risk or factor_model or attribute"`

### 🛡️ 模块 · 风险层 F1–F5(度量/防自欺/对冲 sizing——非 alpha 源)

> 定位(2026-07-07 学习轮,全文见 `docs/diary/2026-07-07.md`):F1–F5 是本仓库 PRD 的 feature 记号(方法论=教科书 Barra/APT/Grinold-Kahn,"Citadel"是二手资料代称)。**纪律:度量最大化(因子集越全 specific 越纯);中性化只针对不被补偿且可廉价对冲的暴露(beta→股指期货 hedge_cols);"本身即论点"的暴露(微盘 size)显式保留+sizing+衰减监控,不中性化——中性化不产生 alpha 只提纯**(idio 轴三连全 REJECT 已定案,见部署线)。当前 F1 五风格横截面 R² 中位数仅 **2.5%**(2026-07-07 实测;回归无市场截距→普涨日深负 R²)。两个 R² 别混:**模型横截面 R² 越高越好**(尺子越全),**book 对因子回归的 R²(factor share)才是要压到 ≈0 的**——模型尺子越全,"零因子暴露"的声明才越可信。

- [ ] **F1 暴露扩充:size + 市场截距 + 行业哑变量(P0-infra,2026-07-07 新增)** —— 当前五风格(momentum/short_reversal/volatility/beta/liquidity)**恰好没有 size**——对微盘主力 book 是主暴露未度量;无市场截距使普涨普跌日的共同水平全进 specific。落地:①size=ln 流通市值(CN `CnPanel.valuation` 现成;US 90 名基线用静态 shares 表,标注非 PIT);②市场截距(全 1 暴露列);③行业哑变量(CN 申万一级 `industry_pit.parquet` fornax 现成——与下方"fornax 全量利用 P1 行业中性化"同一素材;US 90 名静态 GICS 映射表 committed)。`style_exposures` 默认签名向后兼容(默认仍五风格)。验收:逐日横截面 R² 中位数 2.5% → ≥15%,普涨日深负 R² 消失;新老 factor-report 对照数字进 PR。
  > 核查(2026-07-08):`style_exposures`(`src/quant/risk/exposures.py:34`)确认仍只产 5 风格——momentum/short_reversal/volatility/beta,以及 `volume` 给定时的 liquidity;函数签名里没有 size、没有市场截距列。同文件已有 `sector_dummies`(79 行,`{ticker: sector} -> one-hot panel`),但它是独立 building block,**未接入** `style_exposures` 的默认输出,也未被 `factor-report` CLI 调用——`src/quant/cli.py` 的 `factor_report()` 仍是 `style_exposures(close, volume=volume)` 裸调用(无 sector/size/intercept)。`git log` 里 `e1513e4`(本条目诞生的那次提交)之后没有任何后续提交碰 `src/quant/risk/exposures.py`。**条目仍完全开放,未做,保留。**
  > 核查(2026-07-09):**市场截距子项已实现并验真**——`style_exposures(..., market_intercept=True)`(`src/quant/risk/exposures.py:34`,默认 False 向后兼容,新老输出逐 key 字节相同,`tests/test_risk_exposures.py` 覆盖)新增全 1 `"market"` 暴露列,不参与 z-score(常数行 std=0 会除零)。`research/f1_market_intercept_e2e.py` 在 committed US 90 名基线(2010→2026)上实测:逐日横截面 R² 中位数 **3.98% → 22.81%**(独立复算的基线数字与本条目登记的 2.5% 量级一致,差异来自窗口/币种细节);普涨/普跌日(|横截面均值收益| 前 10% 分位,n=413)R² 中位数 **−139.64% → 41.71%**,深负 R² 消失。验收标准两项(≥15%、深负 R² 消失)均已达成——仅靠市场截距一项即已跨过 ticket 定的 15% 门槛。**size 与行业哑变量子项仍完全开放,阻塞于缺数据**:本仓库对 US 没有 committed shares-outstanding 或 GICS/sector 映射表(`grep -rln "GICS\|shares_outstanding\|market_cap" src/quant market_data` US 侧零命中;`FundamentalProvider.mcap` 仅 CN 经 fornax jqdata 可用)——不得伪造/占位数据,留待 US 静态 shares/GICS 表就位后再做。

- [ ] **zz1000 微盘 sleeve 的 size 归因体检(防自欺,依赖上条)** —— 用扩充后 F1 对 sleeve 权重跑 `attribute_pnl`:超额里 size 的 factor_share 是多少?若 size 占大头 → 坐实"AQR 式 size 溢价收割"定性(与 2026-07-04 "regime 依赖方向性微盘多头"窗口诊断互补),衰减监控对象=size 溢价本身而非选股技能。结论进 research-log。
  > 核查(2026-07-08):`attribute_pnl`(`src/quant/risk/attribution.py:54`)本身存在且签名匹配(`weights, returns, model, *, factor_returns=None -> PnlAttribution`,`.summary()` 含 `factor_share`),可以直接跑。但本条明确依赖上条(size 暴露先要存在于 `FactorModel` 里才能归因),上条未做 ⇒ **此条仍阻塞,未做,保留**。

- [ ] **P7 predicted-vs-realized 风险回检(轻量)** —— 滚动对比 `FactorModel.risk(w)` 事前波动 vs 实现波动(比值应≈1;系统性偏离=模型失准/因子缺失信号,也是 F5 的触发器)。加进 factor-report CLI 一节即可。
  > 核查(2026-07-08):`FactorModel.risk`(`src/quant/risk/factor_model.py:163`,`risk(self, weights, date=None) -> float`,ex-ante `sqrt(w'(BFB'+D)w)`)存在且签名与描述一致。但仓内(`src/quant/risk/`、`src/quant/cli.py`、`src/quant/reports/`)grep 不到任何 predicted-vs-realized 滚动对比逻辑或 CLI 输出段——`factor-report` 目前只报 PnL 归因 + deployability(turnover/capacity/decay)+ F5 瞬态因子,没有这一节。**未做,保留。**

- [ ] **dashboard 因子实验室小改(P2)** —— ①协方差热图默认改画相关系数(对角=1 可读,cov 可 toggle;实测最强对 volatility↔beta −0.30);②归因 tab 加"中性化 on/off"对照(off 时 factor 线才动起来,教学演示中性化在做什么)。
  > 核查(2026-07-08):`frontend/src/reports/factor-lab/FactorLabPage.tsx` 的因子实验室页(`factor-report` 的 Web 对应页)热图卡片标题仍是「因子协方差 F」,直接 `<Heatmap labels={data.factor_cov.labels} matrix={data.factor_cov.matrix} />`——没有相关系数默认视图,也没有 cov/corr toggle;归因区只有「累计 PnL 归因」+「每因子累计 PnL」两张图,没有"中性化 on/off"切换。**两个子项均未做,保留。**
