## 2026-08-03 · 危机拐点因子:独立使用 REJECT,叠加趋势规则跨 34 市场 PASS(qs-crisis,#633)

- **新增**:`quant.alpha.crisis` —— 市场级危机/泡沫拐点状态层。13 条事前冻结的轴
  (complacency / acceleration / fragility / concentration / valuation_spread / term_spread /
  leverage / consensus / ipo_supply / credit_stress + oversold / dd_maturity / nonus_lead),
  统一 `(dates,) -> [0,1]` 契约,直接喂 `quant.strategy.top_overlay.TopOverlay`;
  配 `forensics`(pain_lift / lead_times / event_profile,以**危机事件**为采样单位)与
  `exposure`(逐事件回撤 + MA200/波动率目标/near-high 三个笨基线)。
- **新增**:`research/crisis/` 端到端判定 —— 34 市场 238 次 ≥20% 回撤事件。
  **单独驱动现金比例 REJECT**(0/34 市场跑赢 MA200);**叠加在趋势规则之上研究闸 PASS**
  (增量 +2.89pp 逐事件回撤削减,131 好 / 9 差,33/34 市场为正,按年聚类 p<0.0001)。
  机理:能预测 ≠ 能保护 —— 这些轴中位领先顶部 200–260 个交易日,但在崩盘开始时就关闭。
  细节见 `research/crisis/REPORT.md`,方法与事前声明见 `METHODOLOGY.md`,
  文献佐证见 `LITERATURE.md`。
- **变更**:三处量测口径,均会实质改变这类研究的结论 ——
  (1) `pain_lift` 默认改用「最差收益日」而非「水下最深日」,后者奖励迟到的指标;
  (2) 评分窗口从所有轴暖机完毕才开始,否则比的是暖机长度(1926 起点的全样本最大回撤
  完全由 1929 决定,而 1929 落在任何慢变量的暖机区里);
  (3) 回撤逐事件报而非报单一最大值。
- **新增**:免费长历史数据入 lake(未提交数据文件)—— Ken French 279 parquet(1926-07→2026-05)、
  34 市场指数面板、AAII 情绪 1987+、FINRA 融资余额 1997+、Fed Z.1 1945+、
  Ritter IPO 1960+、Shiller CAPE 1871+、CBOE SKEW 1990+。抓取脚本在 `research/crisis/fetch_*.py`。
- **已知问题(待单开票)**:`quant.data.macro.sources.cboe_volume_src` 供的 `PCR_TOTAL` /
  `CBOE_OPT_VOL` 读的是 CBOE 一个 2019-10-04 起就冻结的 CSV,静默失效约七年且无告警。
- **新增(第二轮)**:补齐 FRED 利率/信用/货币数据后,**费雪 T2 利率倒挂已获判定** ——
  对**衰退**是好指标(实测 8/8 NBER 峰值前倒挂,领先 5–24 个月),但对**股市顶部**
  只覆盖 13 次危机里的 **23%**(1966 三口径全倒挂却无衰退=假阳性;1962 熊市任何口径
  都无倒挂)。视频里「准确率 80%」对衰退成立,搬到股市顶部是搬错了场地。
  含一处测量修正:初版短端用 TB3MS 会漏掉 1957/1960 两次倒挂,已改用 GS1。反而**信用利差走阔**是最佳
  领先轴(13/13 顶前触发,中位领先 224 天)。
- **新增(第二轮)**:凸性表达检验 **REJECT** —— 该状态**不加深左尾**(63 天前向 p05
  gap 为 **+1.75%**,正的),曲率只是在调减仓水平而非形状。附带修掉一个让该检验
  **无法被提问**的 bug:二元闩锁对任何曲率不变(`0^k=0, 1^k=1`),故新增分级闩锁
  (`latched_state(graded=True)`)与 `cash_ratio(curvature=)`。
- **新增(第二轮)**:执行闸 `book_e2e` 已跑(25 只美股等权 book,$0.5M,
  `BookNautilusEngine`)—— **保真度 PASS**(闩锁额外执行缺口仅 −29bps/年)。
- **边界(必须同时引用两个口径)**:逐事件(危机窗口内)回撤削减为正且跨 34 市场复现;
  但**全期风险调整为负**(相对 ma200 单独 CAGR −2.79%、Sharpe −0.06、MaxDD 深 1.3pp),
  因为闩锁在恢复期仍减仓、自己制造回撤。⇒ 它是**危机窗口回撤削减器**,不是长期 Sharpe
  提升器;按双闸标准**仍不是 confirmed**。
