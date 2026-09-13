# 危机转折 / 脆弱性状态变量 · 文献勘察

> **目的**：为一个 **市场级（非横截面）** 的 "fragility / crisis-turn" 状态变量挑选候选信号。
> 输出驱动 **总敞口与现金比例**，并希望跨 US / JP / EU / HK / CN / crypto 成立。
> 本文不是书单，是**可实现规格**。配套机读清单：`research/crisis/candidate_signals.json`。
>
> 纪律：本文所有数字均来自一手文献原文；**无法核实的一律写 `unverified`**，不编造。
> REJECT 是交付物 —— 下面有大量"著名但不成立"的条目，那是本文最有价值的部分。

调查日期：2026-08-02。

---

## 0. 执行摘要 —— 证据到底支持什么

### 0.1 一句话结论

**几乎没有任何"危机预警"信号能在「可交易频率 × 真实成本 × 真实 OOS」三条同时成立。**
文献里效应量足够大的那些（信贷缺口、低波动 Minsky、GSY run-up）**全是年频、领先期 1–5 年、
且只在 5–20 个真正独立的事件上验证过**；而频率够高、能直接驱动敞口的那些（VIX 期限结构、
SKEW、put/call、广度背离）**要么是同步指标，要么符号是反的，要么根本没有证据**。

这不是悲观，是**设计约束**：它决定了这个状态变量应该长成什么样（见 0.4）。

### 0.2 真正站得住的三条

| 结论 | 依据 | 强度 |
| --- | --- | --- |
| **异常低的波动率**（相对自身趋势）**领先**银行危机，且有真 OOS | Danielsson-Valenzuela-Zer, RFS 2018：60 国 / 200+ 年 / **262 次银行危机**，AUROC **77%** [73%,80%]，OOS pseudo-R² **18.0%/21.4%** | 本文最强的一条 |
| **急剧 run-up 不预测低均值收益，但强烈预测崩盘概率**；且 run-up 的**属性**（加速度、波动率变化、发行、年龄倾斜）能区分"会崩"与"继续涨" | Greenwood-Shleifer-You, JFE 2019：US 40 次 run-up / 21 次崩；国际 107 次 / 53 次崩 | 强，但见 0.3 的致命注脚 |
| **信贷扩张预测危机** | Schularick-Taylor 2012 AUROC 72%（由 DVZ 转引核实）；Greenwood-Hanson-Shleifer-Sorensen 2022 | 强（年频） |

### 0.3 著名但**没有**站住的

- **一年内择时泡沫顶部：文献自己说做不到。** GSY 原文："At a horizon of one-year, it is
  virtually impossible to generate outperformance"；崩盘的 21 个 US 案例里，**价格在信号发出后
  平均还要再涨 6 个月、再涨 30%** 才见顶（国际样本 4.1 个月 / +38%）。**任何声称能抓顶的做法，
  举证责任在它。**
- **波动率择时（Moreira-Muir）在真 OOS 下不成立。** MM 2017 报 α 4.86%/年、appraisal 0.33、
  买入持有 Sharpe +25%；Cederburg-O'Doherty-Wang-Yan (JFE 2020) 用 **103 个策略**证明
  spanning 回归的 α **不可实时实现**，合理的 OOS 版本 certainty-equivalent 与 Sharpe **低于**
  未管理组合，根因是 spanning 回归的**结构不稳定**。Barroso-Detzel (JFE 2021) 另证其
  **过不了交易成本**。（DeMiguel-Martin-Utrera-Uppal, JF 2024 提出的是一个**不同的**
  conditional multifactor 组合才能净成本存活 —— 不是为 MM 平反。）
- **CBOE SKEW 指数没有可用的崩盘预测力。** 见 §6。高 SKEW 读数与后续崩盘之间的关系在
  已发表证据里是混杂的，且有记录在案的重大假信号。
- **VIX 期限结构倒挂不是预警，是"买点"。** 已发表证据方向是：倒挂（backwardation）与
  **随后 S&P500 收益正相关**。把它当减仓信号会做反。
- **绝大多数股权溢价预测变量在 OOS 下已经死了。** Goyal-Welch-Zafirov (RFS 2024)：复查
  2008 年后 26 篇论文的 29 个新变量 + 原始 17 个，**超过三分之一连样本内显著性都没了**，
  剩下的**一半 OOS 表现差**，只有少数几个内外都还行。
- **ML 早期预警系统在真预测下打不过 logit，而 logit 也不够好。** Bluwstein et al. 自己的
  DeLong 检验：递归 OOS 下**所有模型差异在 5% 水平都不显著**；Beutel-List-von Schweinitz
  更直接发现 logit 完胜。详见 §7。
- **BIS credit-to-GDP gap 的实时记录是负面的**：2023Q1（SVB 倒闭的那个季度）美国读数 **−7.62**，
  即"全清"；而它 2018–2025 唯一的正读数是疫情 GDP 塌陷造成的机械假象。见 §7.6。
- **本仓自己已经否掉的：** 发行/IPO 吸血、边缘标利好不涨、搜索热度饱和、单名情绪择时、
  横截面新闻弹性聚合 —— 见 `research/top_detection_milestone.md`（PR #399，票 qs-tpx/tp0..tp3）。

### 0.4 因此这个状态变量应该长成什么样

1. **它是慢变量，不是择时器。** 有证据的东西领先期以**年**计。正确用法是设定
   **基准敞口的中枢**（例如 60% ↔ 100%），不是喊顶。
2. **表达要用凸性，不要用线性减仓。** 本仓上一轮已经量化过这个坑：run-up/发行类信号排序的是
   **尾部**（Q5 前向 126d 收益 5% 分位 −34.94% vs Q3 −2.92%），而**中位数不变**；按比例缩敞口
   等于每天用中位数收益买一份只在尾部兑付的保险，**按 Sharpe 算是结构性亏损**。
3. **对照基准是 VRP overlay，不是裸 book。** 本仓账本里 VRP overlay 全 PASS
   (`e2e_vrp_mh_ewma` Sharpe 1.00)；而 MA200 / 波动率目标能降回撤 20–55% 是**机械的**
   （由价格路径本身算出，天然覆盖回撤日，lift 2.45 / 7.30）。外生信号要过的是这条线。
4. **必须先确认目标顶落在 OOS 半区。** `purged_embargo_split` 的测试折按设计只铺序列后半段，
   US 面板 2004→2026 的 OOS 只有 2015→2026，**2008 GFC 从未被评分**。做危机研究前先查这个，
   否则跑的是一个不含目标事件的实验。
5. **有效样本量 ≈ 事件数，不是月份数。** 2008 是**一个**全球事件，不是 20 个国家的 20 个独立
   观测。任何用 t 统计量 / AUROC 汇报的跨国结果都要按事件聚类打折（GSY 自己按日历年聚类
   标准误；Bonferroni 后 **US 样本 11 个特征里只有 acceleration 一个**能过 10% 门槛）。
   整个发达经济体 EWS 文献跑在 **19–49 个事件**上，扣掉全球聚集后有效独立数是**个位数**。
6. **不要用 AUROC 汇报，要用 precision / F1。** 在 2–4% 基础率下 AUROC 是排序统计量、
   与基础率无关，会系统性掩盖近零的精确率。文献内部的铁证：du Plessis-Fritsche 真 OOS 下
   **AUC 0.765 与 F1 0.139 并存**；Bluwstein 最优操作点算出的精确率约 **27%**
   （现实基础率下 ~12%）。**我们的闸门要报 precision。**

---

## 1. Strand 1 —— 泡沫检测

### 1.1 Greenwood, Shleifer & You, "Bubbles for Fama" (JFE 2019)

- **URL**: <https://www.sciencedirect.com/science/article/abs/pii/S0304405X1830254X> ·
  NBER w23191 <https://www.nber.org/papers/w23191> ·
  作者版 PDF <https://shleifer.scholars.harvard.edu/publications/bubbles-fama>
- **JFE 131(1), 2019, 20–43.** 样本：US 行业 1926–2014；国际 sector 1985–2014。

**估计量（可直接实现）**

- 单位 = 行业。US 用 **Fama-French 49 行业**（取前 48，剔除 "Other"），**要求行业内 ≥10 家公司**，
  市值加权，月频，CRSP share code 10/11，SIC 来自 Compustat（缺则 CRSP）。
- **Run-up 定义**：过去 **24 个月**，**raw 收益与净市场收益同时 ≥ +100%**。
  （双重条件是为了排除"熊市里跌得少"的行业。）
- **Crash 定义**：自首次识别 run-up 起，**未来 24 个月内出现 ≥40% 的绝对回撤**。
- **特征**（预测哪些 run-up 会崩）：
  - `Volatility`：个股波动率在**全体股票横截面**里的百分位，行业内市值加权。用**水平**与
    **1 年变化 Δ**。
  - `Turnover`：成交量/流通股，同样百分位化后市值加权（Nasdaq 因双重计数**除以 2**）。
  - `Age`：自首次出现在 Compustat 或 CRSP（取更早者）起的年数，百分位化后市值加权。
  - `Age tilt` = **等权行业收益 − 按年龄加权的行业收益**（捕捉"涨的是不是更年轻的公司"）。
  - `Issuance` = 过去一年**拆分调整后股本增加 ≥5% 的公司占比**（含 IPO）。
  - `Book-to-market`、`Sales growth`（百分位化）、`CAPE`（Shiller 网站；国际用 GFD）。
  - **`Acceleration` = R(t−24→t) − R(t−24→t−12)**（两年收益减去前一年收益，度量价格路径凸性）。
    这是 GSY 自创的变量，也是**唯一在 US 样本过 Bonferroni 的**。

**报告效应量（原文数字）**

| 量 | US | 国际 |
| --- | --- | --- |
| run-up 事件数 | **40**（1928 起） | **107**（31 国，1987-10 → 2012-12） |
| 其中崩盘 | **21** | **53** |
| 无条件 2 年崩盘概率 | **14%**（1970 后 **11%**） | **24%** |
| 净市场 +50% 门槛下崩盘概率 | **20%** | **36%** |
| 净市场 +100% 门槛下 | **53%** | **50%** |
| +150% 门槛 | 引言称升至 **80%**；该门槛下 US 有 **15** 个事件 | 51 个事件 |
| +150% 门槛后 12m/24m raw 收益 | **−10% / −13%**（净市场 −9%/−10%；超额 −17%/−28%，1 年在 10% 水平显著） | **−15% / −17%**（超额 −18%/−23%，10% 水平显著） |
| 崩盘组：识别 → 峰值的时滞 | 平均 **6 个月**，其间**再涨 30%** | 平均 **4.1 个月**，再涨 **38%** |
| 崩盘组 2 年内平均最大回撤 | unverified（US 表 1） | **−65%** |
| 非崩盘组 2 年内平均最大回撤 | unverified | **−22%** |

**统计显著性（诚实版）**

- 特征差异的联合 F 检验：US **4.91**，国际 **5.29** —— 联合可拒绝"崩与不崩事前无差别"。
- **Bonferroni（k=11，10% 水平需 t≈2.75）：US 样本只有 `Acceleration` 通过。** 国际样本因
  事件更多，`volatility`、`acceleration`、`CAPE`、`book-to-market` 通过。
- **Benjamini-Hochberg FDR 10%**：US 崩盘判别接纳 **3 个**（Acceleration、Age tilt、ΔVolatility）；
  国际接纳 **6 个**（Volatility、Acceleration、CAPE、B/M、Age tilt、Firm Age）。
- **Turnover 完全无用**：run-up 里普遍高（0.68 vs 无条件 0.55），但**崩与不崩一样高**。
- **Sales growth（基本面代理）无区分力**（US）。

**交易层面（这是我们真正关心的）**

- 策略 = 识别到 run-up 就把该行业换成**无风险资产**（换成大盘效果更差，因为行业 run-up 通常
  发生在大盘也在涨的时候）。
- **1 年horizon：几乎不可能产生超额**（原文原话 "virtually impossible"）。
- 2 年 horizon：条件在 volatility / age / acceleration 上，**超额 ≥10%**（2 年累计）。
- 4 年 horizon：US 仅价格条件下 alpha +12%。
- **国际样本的仅价格条件策略：1/2/4 年 alpha = +3% / −1% / −30%** ←—— **4 年是大幅负的**。
  这条必须写进结论：国际（= 真正的 OOS）里，长 horizon 的"躲泡沫"是**亏钱**的。
- **作者自认的 look-ahead**：卖出阈值是用**全样本均值**定的，"this introduces some look-ahead
  bias into our portfolio results"。

**失败模式 / 批评**

- 事件不独立：1990s .com 在 US 被拆成 4 个 FF 行业；2007–08 大宗商品在多国同时触发。GSY 自己
  按日历年（国际按国家-年）聚类标准误，并在附录给按 episode 聚类的 t。
- 40 个事件 × 11 个特征 = 典型的低自由度多重比较。作者自己上了 Bonferroni + FDR，**这是本文
  少见的诚实处理**，但结果就是 US 只剩 1 个特征。
- **这是行业级（横截面）信号，不是市场级状态变量。** 要变成市场级需要额外一步聚合
  （例如"有多少个行业同时处于 run-up 且 acceleration 高"），**那一步没有文献背书，是我们自己的
  设计选择，必须单独过闸**。

**领先 vs 同步**：**领先**，但领先的是"崩盘概率"不是"崩盘时点"；时点上系统性**早 4–6 个月**。

---

### 1.2 PSY / GSADF 右尾单位根爆炸性检验（Phillips-Shi-Yu）

- 原文：Phillips, Wu & Yu (2011, IER, "PWY"/SADF)；Phillips, Shi & Yu (2015a,b, IER, "PSY"/GSADF)。
- 综述（本节公式来源）：Skrobotov, *Testing for explosive bubbles: a review*, arXiv:2207.08249,
  <https://arxiv.org/abs/2207.08249>

**估计量（完整可实现）**

设 $y_t$ = 对数价格（或价格/股息比）。基础回归为带常数项的 ADF：
$$\Delta y_t = \mu + \delta y_{t-1} + \sum_{j=1}^{k}\phi_j \Delta y_{t-j} + \varepsilon_t$$
在子样本 $t=\lfloor \tau_1 T\rfloor+1,\dots,\lfloor \tau_2 T\rfloor$ 上估计，取 $\delta$ 的 t 值记为
$ADF_{\tau_1}^{\tau_2}$。**右尾**检验：$H_0:\delta=0$（单位根） vs $H_1:\delta>0$（mildly explosive）。

- **SADF**（PWY，固定起点）：$\sup_{\tau_2\in[\tau_0,1]} ADF_0^{\tau_2}$
- **GSADF**（PSY，起点终点都浮动）：
  $$\mathrm{GSADF}(\tau_0)=\sup_{\tau_2\in[\tau_0,1],\ \tau_1\in[0,\tau_2-\tau_0]} ADF_{\tau_1}^{\tau_2}$$
- **日期标定 BSADF**（这是实盘用的那个）：
  $$\mathrm{BSADF}_{\tau_2}(\tau_0)=\sup_{\tau_1\in[0,\tau_2-\tau_0]} ADF_{\tau_1}^{\tau_2}$$
  起点 $\hat\tau_e=\inf\{\tau_2: \mathrm{BSADF}_{\tau_2}>scv_T^\beta(\tau_2)\}$；
  终点 $\hat\tau_c=\inf_{\tau_2\ge \hat\tau_e+\delta\log T/T}\{\tau_2: \mathrm{BSADF}_{\tau_2}<scv_T^\beta(\tau_2)\}$。
  多泡沫时从第一个泡沫的崩溃点重复该过程。
- 关键超参：最小窗 $\tau_0$（PSY 给出按样本长度的经验公式与临界值表）、滞后阶 $k$。
- **注意**：Phillips & Shi (2018) 指出 GSADF **也会检出危机期**（崩盘时的爆炸性下行）——
  即它对"上行泡沫"和"下行崩溃"都会报警，**符号需要自己配**。

**数据需求**：只需要价格序列（对数）。若做"价格 vs 基本面"版本则需要股息/盈利。
**全部免费、长历史、跨市场可用** —— 这是它最大的优点。

**证据强度 / 批评**

- **时变波动率导致严重 over-size**：Harvey et al. (2016) 证明在波动率单次/双次断点、趋势性
  波动率这些**最自然的情形**下，SADF **badly oversized**，会在某个子期**伪拒绝**无泡沫原假设。
  修正：wild bootstrap（Harvey et al. 2016；Phillips & Shi 2020 的 composite bootstrap 同时处理
  序贯检验的多重性）。**不做 bootstrap 的 GSADF 实现在我们这里应视为无效。**
- Sollis (2016)：drift 参数存在断点时同样伪拒绝。
- 实时序贯监测**不控制 size**（Astill et al. 2018 与 PSY 均有此问题）。
- **它检测的是"存在爆炸性"，不是"何时崩"。** 与 LPPLS 同病。
- 2026 新工作：Sarkar & Wells, *Is There an AI Bubble? Robust Date-Stamping for Periods of
  Exuberance*, arXiv:2604.12062 <https://arxiv.org/abs/2604.12062> —— 提出
  **SV-ADF**（stochastic-volatility-robust ADF），针对持续时变波动率给出 origination/collapse
  各自的临界值，声称"更稳定的警报、在波动率尖峰附近更少的瞬时假阳性"。Monte Carlo 显示
  相对 PWY 有 power 增益。**结论层面**：在 AI 相关股票上发现"普遍 exuberance，但时点/强度/
  持续期高度异质"。这印证了我们的判断 —— 它是**状态刻画**工具，不是择时器。

**验证过多少次独立危机**：这类检验通常在 4–6 个著名 episode 上做 in-sample date-stamping
（1929、1987、1997 亚洲、2000 .com、2008、2020）。**没有任何一篇给出可交易的、事前的、
带成本的 OOS 绩效。**

**领先 vs 同步**：**检测 exuberance 起点是领先的；检测崩盘是同步的。**

---

### 1.3 LPPLS（Sornette 对数周期幂律奇点）

- Johansen, Ledoit & Sornette (2000)；ETH Financial Crisis Observatory（2008 起，日扫 25,000+ 资产）。
- 综述/新版：*Identifying and Quantifying Financial Bubbles with the Hyped LPPL Model*,
  arXiv:2510.10878 <https://arxiv.org/html/2510.10878v1>
- 早期预警版：Zhang, Sornette et al., *Early Warning Signals of Financial Crises with Multi-Scale
  Quantile Regressions of LPPLS*, PLOS ONE 2016,
  <https://journals.plos.org/plosone/article?id=10.1371/journal.pone.0165819>（16 个历史泡沫）
- 方法学审计：Petrillo, *Verification and Validation of Log-Periodic Power Law Models*,
  arXiv:2106.05116 <https://arxiv.org/abs/2106.05116>

**估计量**：拟合 $\ln p(t) = A + B(t_c-t)^m + C(t_c-t)^m\cos(\omega\ln(t_c-t)-\phi)$，
7 个参数（3 线性 + 4 非线性），关键输出是**临界时间 $t_c$**。

**批评（这条我认为足以让它排在很后面）**

- **Feigenbaum 批评**：LPPL 拟合在**远离**转折点的区间同样拟合得很好 —— 即"拟合优度"不构成
  泡沫证据。
- **Sloppiness**：该函数族对参数极不敏感（sloppy），$t_c$ 的不确定性极大
  （arXiv:1006.2010, *Prediction accuracy and sloppiness of log-periodic functions*）。
- **假阳性争议有具体数字**：有人声称 1950-01-03 → 2008-11-21 的 S&P500 上 LPPL 识别的 5 个泡沫
  "都先于著名崩盘"；反驳指出**若用「12 周内跌 >15%」这一崩盘定义，该期间共有 12 次崩盘，
  而那 5 个里只有 2 个（1987-08-25、1998-07-17）命中**，另外三个"著名崩盘"（1994、1997、1999）
  根本不满足崩盘标准。
- **LPPLS 自认只能预测泡沫的"终结"，不能预测"崩盘"** —— 泡沫可能以平台或缓慢衰减结束。
  对我们这种要驱动敞口的用途，这个区别是致命的。
- FCO 每日扫描 25,000 资产 ⇒ **多重比较规模巨大**，且**没有公开的、预先登记的、带成本的
  实时绩效台账**。

**判定**：**不建。** 除非有人拿出预注册的实时台账。7 参数非线性拟合 + sloppy 参数 +
无 OOS 台账 = 本仓文化下的直接 REJECT。

---

## 4. Strand 4 —— 波动率状态与"自满"

### 4.1 ★ Danielsson, Valenzuela & Zer, "Learning from History: Volatility and Financial Crises" (RFS 2018)

**这是本次勘察里证据质量最高的一条。**

- RFS 31(7), 2774–2805, <https://academic.oup.com/rfs/article-abstract/31/7/2774/4982249>
- 免费工作论文全文（本节数字来源）：Fed FEDS 2016-093,
  <https://www.federalreserve.gov/econresdata/feds/2016/files/2016093pap.pdf>

**估计量（完整可实现）**

1. 年度波动率 $\sigma_t$ = **前 12 个月 winsorized 实际（real）月收益的标准差 × √12**。
   年份 t 用 **t−1 年 7 月 → t 年 6 月**的月收益（因为只知道危机发生在哪一年，不知道哪个月）。
2. 用 **单边（one-sided / 递归）HP 滤波**分解 $\sigma_t = \tau_t(\lambda) + \delta_t(\lambda)$，
   **$\lambda = 5000$**。单边是关键：作者明确说双边 HP 会用到决策时不可得的信息，
   而他们做的是预测回归，所以**逐年递归重估、只保留末值作为该年的趋势**。
   （稳健性：$\lambda=100,1000,10000$ 结论定性不变。）
3. 拆成两个通道：
   $$\delta^{high}_t=\max(\sigma_t-\tau_t,\,0),\qquad \delta^{low}_t=|\min(\sigma_t-\tau_t,\,0)|$$
   （低波动取绝对值，便于解释系数符号。）
4. 解释变量用 **t−1 到 t−L 的后向移动平均**（Reinhart-Rogoff 式），**基准 L = 5 年**。
5. Panel logit：$C_{i,t}=\beta_1\bar C+\beta_2\bar\delta^{high}+\beta_3\bar\delta^{low}+\beta_4\bar X+\nu_t+\eta_i$，
   固定效应用**十年 × 地区**粒度（国家-年固定效应会因危机稀有而不可识别），
   标准误在**国家与年份双向聚类**。

**样本与事件数**：Reinhart-Rogoff (2009) 银行危机库，70 国 1800–2010；有足够长波动率历史的
**60 国**为最终截面。**共观测到 262 次银行危机**，与波动率数据合并后 **3700 个国家-年**。

**效应量**

- **波动率的水平 $\sigma$ 本身不显著**（加入控制变量后消失）——这条本身就很重要。
- $\delta^{low}$ 与 $\delta^{high}$ 在无控制变量时都显著为正；**加入控制变量后只有 $\delta^{low}$ 存活**。
- **低于趋势 1% 的波动率 → 银行危机概率 +1.12%**（高波动通道为 +0.96%）。
- 滞后长度：**L 最长到 11 年仍有正向经济显著性，L=5 年时边际效应达到最大**。
- 低波动**之后跟着信贷堆积**（用 Basel credit-to-GDP gap 作为风险承担代理）——
  这是 Minsky 机制的直接证据链。

**OOS 证据（强）**

- **AUROC = 77%**，95% CI **[73%, 80%]**。作为标尺：Schularick-Taylor (2012) 的信贷繁荣
  AUROC 是 **72%**（DVZ 转引）。
- 真 OOS：递归扩展窗（训练到 $T_{train}$，预测 $t+1$，逐年滚动），算 Estrella pseudo-R²。
  **$T_{train}=1960$ 时 18.0%，1980 时 21.4%**，且"a range of $T_{train}$ 全为正"。

**失败模式 / 我们必须警惕的**

- **年频。** 对驱动日频敞口来说，它只能做**中枢**，不能做扳机。
- **目标是"银行危机"（Reinhart-Rogoff 定义），不是"股票熊市"。** 两者相关但不同；把它直接当
  股票回撤预测器是**外推**，需要我们自己重新验一遍（这恰好是可做的实验）。
- 262 次危机跨 60 国，但**跨国高度聚集**（1930s、1980s LatAm、1997 亚洲、2008）——
  有效独立事件数远小于 262，作者用双向聚类部分处理，但**不能完全解决**。
- 控制变量里 debt-to-GDP 的符号是**负的**（作者用爱尔兰/冰岛 vs 希腊/葡萄牙来解释）——
  这提示模型对控制变量集合敏感。
- **与我们已有的波动率目标工具符号相反。** 波动率目标在**高波动**时减仓；DVZ 说**低波动**才是
  脆弱性。两者不是替代关系，是**不同时间尺度上的两件事**，同时用时必须显式建模，
  否则会互相抵消。

**领先 vs 同步**：**领先**，领先期由 L 决定（基准 5 年，最长 11 年仍有效）。
这是本文里领先期最明确、最长的一条。

### 4.2 波动率择时（Moreira-Muir）及其证伪 —— 我们要的是批评

**Moreira & Muir, "Volatility-Managed Portfolios" (JF 2017, 72(4), 1611–1644)**
<https://onlinelibrary.wiley.com/doi/abs/10.1111/jofi.12513> · NBER w22208
<https://www.nber.org/papers/w22208>

- 估计量：$f^\sigma_{t+1}=\frac{c}{\hat\sigma^2_t}f_{t+1}$，$\hat\sigma^2_t$ = 上月**日收益实现方差**，
  $c$ 为常数（作者说 $c$ 不影响 Sharpe）。检验：$f^\sigma_{t+1}=\alpha+\beta f_{t+1}+\epsilon$。
- 报告效应量（市场组合，1926–2015）：**年化 α = 4.86%**，**appraisal ratio = 0.33**，
  **买入持有 Sharpe 提升约 25%**，β 仅 0.6。累计：1926 投 1 美元 → 约 **$20,000** vs
  买入持有约 **$4,000**。动量因子 α = 12.5（appraisal 0.875）。
- 作者自称过成本：1bp (Fleming et al. 2003) / 10bps (Frazzini et al. 2015) / 再加 4bps
  （用 Frazzini 的成本-VIX 回归斜率，VIX 从 20→40 即 98 分位）——结论"survives"。

**证伪 1：Cederburg, O'Doherty, Wang & Yan, "On the performance of volatility-managed
portfolios" (JFE 138(1), 2020, 95–117)**
<https://www.sciencedirect.com/science/article/abs/pii/S0304405X2030132X> ·
SSRN <https://papers.ssrn.com/sol3/papers.cfm?abstract_id=3357038>

- **103 个股票策略**。直接对比下，vol-managed **不系统性跑赢**未管理版本。
- spanning 回归里 α 显著为正，但**这些回归隐含的交易策略实时不可实现**；
  合理的 OOS 版本**certainty-equivalent 收益与 Sharpe 均低于**原始未管理组合。
- **根因：spanning 回归的结构不稳定（structural instability）。**

**证伪 2：Barroso & Detzel (JFE 2021)** —— vol-managed **不能存活交易成本**。
（由 DeMiguel et al. 2024 转引；原文数字 unverified。）

**非平反：DeMiguel, Martin-Utrera & Uppal, "A Multifactor Perspective on Volatility-Managed
Portfolios" (JF 79(6), 2024, 3859–3891)**
<https://onlinelibrary.wiley.com/doi/full/10.1111/jofi.13395> ·
免费 PDF <https://lbsresearch.london.edu/id/eprint/3716/1/>
—— 他们提出的是一个**不同的** conditional multifactor 组合，声称 OOS 且净成本仍跑赢；
他们**接受** Cederburg 的 OOS 结论与 Barroso-Detzel 的成本结论。**不要把它读成"MM 被平反"。**

**对我们的含义**：波动率择时**作为一个独立 alpha 已经死了**。但它作为**机械降险工具**依然有效
（本仓账本：波动率目标 ΔMaxDD +29.9%），这两件事必须分开说。我们要的是**外生信息**能否
超过这个机械基线 —— 上一轮三个注意力信号都没过。

### 4.3 波动率压缩 / vol-of-vol / Minsky

- Minsky 的形式化 = DVZ §5.2 的 low-vol → credit build-up 链条（见 4.1），**这是唯一有大样本
  跨国证据的 Minsky 检验**。
- vol-of-vol（VVIX）作为预测变量：**本轮未能核实**（web search 预算耗尽）。标记为
  `unverified`，若要用需单独补文献。
- 注意区分三个不同的东西，实现时不要混：
  1. **波动率水平高** → 机械降险有效（本仓已验），但**不是危机预警**（DVZ：水平不显著）。
  2. **波动率相对自身趋势异常低且持续多年** → 危机领先指标（DVZ，AUROC 77%）。
  3. **波动率快速上升** → 同步指标，无预警价值。

---

## 6. Strand 6 —— 期权隐含崩盘风险

### 6.1 VRP（方差风险溢价）—— 本仓的现任基准

- Bollerslev, Tauchen & Zhou, "Expected Stock Returns and Variance Risk Premia" (RFS 22(11), 2009,
  4463–4492) <https://academic.oup.com/rfs/article-abstract/22/11/4463/1565787> ·
  免费 Fed 版 <https://www.federalreserve.gov/pubs/feds/2007/200711/200711pap.pdf>
- 估计量：$VRP_t = IV_t^2 - RV_t^2$（model-free 隐含方差 − 高频实现方差）。
- 效应量：**季度重叠收益回归 R² = 4.27%**（post-1990 样本）。高 VRP 预测高未来收益。
  在季度 horizon 上**压过** P/E、default spread、CAY。
- **关键前提（原文强调）**：必须用 **model-free** 隐含波动率（非 Black-Scholes）**且**用
  **日内高频**数据算实现方差；用日频数据算会退化。
- 符号方向：**高 VRP = 未来收益高**，所以它是**加仓**信号，不是危机预警。
  作为"降险 overlay"用时，是**低 VRP → 减仓**。
- **本仓状态：已 PASS。** `e2e_vrp_mh_ewma` Sharpe 1.00，是账本里唯一全 PASS 的 overlay。
  **因此 VRP 是任何新危机信号的对照基准，不是候选。**

### 6.2 CBOE SKEW 指数 / 风险中性偏度

- 已发表证据**混杂**：有研究报告 put 波动率偏度对**短期**市场崩盘有预测力；也有研究报告
  负 SKEW 对经济衰退与市场下行有最长 1 年的预测力
  （Bevilacqua et al., "Skew index: descriptive analysis, predictive power and short-term forecast",
  *North American Journal of Economics and Finance*,
  <https://www.sciencedirect.com/science/article/abs/pii/S1062940820302370>）。
- 但有**记录在案的重大假信号**：SKEW 在 6 月 28 日触及 170（历史高位）时，美股波动率实际很低、
  指数继续走高，只在 7 月底有一次两日小幅回落 —— **创纪录的 SKEW 没有预测到任何崩盘**。
  （具体年份在来源中未标明，标记 `unverified`。）
- **机制上的根本问题**：SKEW 度量的是**风险中性**尾部概率 = 真实概率 × 风险厌恶。
  Rubinstein (1994) 的 "crash-o-phobia" 说的正是 1987 后 skew 结构性抬升 —— 它主要反映
  **保险价格**，不是**事件概率**。把它当概率预测器在理论上就站不住。
- **判定：不建为主信号。** 可作为"保险贵不贵"的成本侧输入（与 VRP 同族），不作为预警。

### 6.3 VIX 期限结构

- **方向与直觉相反**：已发表证据是**倒挂（backwardation）与随后 S&P500 收益正相关**
  （2010–2017 实证）；陡峭上行的曲线才对应"当下的自满"。
  Johnson, "Equity Risk Premia and the VIX Term Structure"
  <https://bauer.uh.edu/departments/finance/documents/seminars/Johnson_020712.pdf>
  报告 VIX 期限结构在 3/6/12 个月 horizon 上相对既有预测变量有增量预测力，
  p 值分别为 **0.1% / 0.0% / 0.6%**。
- **对我们的含义**：VIX 倒挂是**恐慌/投降的同步指标**，把它当减仓扳机会系统性做反 ——
  这与本仓上一轮 crypto funding 信号"符号是反的"是同一类死因。
- 数据：VIX / VIX3M / VIX6M 免费日频（CBOE），1990/2001 起。**易实现，但方向要配对**。

### 6.4 Bollerslev & Todorov, "Tails, Fears and Risk Premia" (JF 66(6), 2011, 2165–2211)

<https://onlinelibrary.wiley.com/doi/abs/10.1111/j.1540-6261.2011.01695.x> ·
免费 <https://www2.nber.org/conferences/2010/APf10/Bollerslev_Todorov.pdf>

- 构造 **Investor Fears index**：用极值理论近似 + 高频日内数据估**物理测度**下的跳跃尾部，
  用短期限深度 OTM 期权估**风险中性**尾部，两者之差即"恐惧"补偿。
  左尾指数可**仅从期权数据**导出（看深度 OTM put 随到期临近的衰减率）。
- 效应量：**罕见事件贡献的股权风险溢价中位数 = 5.2%，约占总预期超额收益的三分之二**。
- **失败模式**：需要**日内高频 + 深度 OTM 短期限期权链**。对我们而言，
  US 期权数据是已知缺口（见仓库 memory：`project_research_campaign_2026_07`），
  crypto 有 Deribit 链可用（`qs-cob4` 已接入）。
- **领先 vs 同步**：**同步偏多** —— 它度量的是当下的恐惧定价，不是未来的崩盘概率。
  作为**溢价水平**（卖方差是否划算）有用，作为**预警**证据不足。

---

## 7. Strand 7 —— 机器学习 / 早期预警系统（EWS）

**本节结论：不要用 ML EWS 驱动股票敞口。** 不是因为这些论文造假 —— 相反，其中几篇非常诚实 ——
而是因为**四条轴同时错配**：horizon（1–3 年、年/季频）、target（银行危机起点，不是股票回撤）、
event count（约 49 次可用危机，且高度聚集，有效独立数可能只有个位数）、
precision（按论文自己最好的操作点算，**约四分之三的警报是错的**）。

### 7.1 政策系谱与其 AUC

| 系统 | 样本 / 事件数 | 指标与 AUC | 目标 horizon |
| --- | --- | --- | --- |
| Kaminsky-Lizondo-Reinhart (1998) signals approach | — | 阈值按**样本内**最小化 noise-to-signal；具体 NTS/命中率 **unverified**（MPRA 版是无文字层扫描件） | **24 个月** |
| Drehmann & Juselius (IJF 2014, 免费 BIS WP 421 <https://www.bis.org/publ/work421.pdf>) | 26 经济体，季频 1980–2012Q2，**仅 19 次系统性危机** / ~2500 个季度观测 | **credit-to-GDP gap AUC 0.83–0.85**（−1..−16 季）；**DSR ~0.94**（最后 4 季）；房价 gap 0.70–0.80 但**不过稳定性标准** | −6 至 −20 季 |
| Aldasoro-Borio-Drehmann (BIS QR 2018) | 42 辖区 1980–2017，**30 次危机（共同样本 19 次）** | credit+property 组合 **NTS 降到 21% 以下，最低 11.8%** | 同上 |
| ECB d-SRI (Lang et al. 2018) | 欧元区+DK/SE/UK 1970–2016，**19 次国内系统性危机** | **AUROC 0.88**，但准实时**relative usefulness 仅 0.52** | **−12 至 −5 季** |

**权重可直接抄的 d-SRI**：银行信贷/GDP 变化 36%、经常账户 20%、住宅房价/收入变化 17%、
实际股价增速 17%、DSR 变化 5%、实际总信贷增速 5%。

> **Drehmann-Juselius 自己给出的标尺，对做交易的人是毁灭性的**：他们为"AUC 0.85 算高"辩护时
> 说 —— **S&P 500 检测"经济当前是否处于衰退中"的实时 AUC 是 0.86**（引 Jordà 2011）。
> 也就是说，这个区间的 AUC 是**同步指标**的判别力水平。

**持续性 = 近单位根**：credit-to-GDP gap 的 AR 系数和 **0.95**、DSR **0.97**、房价 gap **0.97**，
作者称其"statistically indistinguishable from unit-root dynamics"。对政策制定者这是特性；
对择时 overlay 这是**全部问题所在** —— 40 年美股回测里这种信号只会产生
**两三次状态切换**，那不是因子，是两三个自由裁量的赌注。

### 7.2 ML 浪潮 —— 以及它的自我否定

**Bluwstein, Buckmann, Joseph, Kapadia & Şimşek (BoE SWP 848 / ECB WP 2614 / JIE 2023)**
全文 <https://www.ecb.europa.eu/pub/pdf/scpwps/ecb.wp2614~6974517ac3.en.pdf> ·
**代码+数据免费** <https://github.com/bank-of-england/MachineLearningCrisisPrediction>

- 样本：JST v3，17 国 1870–2016，2499 国家-年，危机 dummy 为正的 90 个；剔除危机年+其后 4 年、
  两次世界大战、1933–39 与缺失后 → **1249 个观测、95 个正标签、对应 49 次不同危机**。年频，
  目标 = 危机前 1–2 年。
- 随机 5 折 CV（其头条）：extreme trees **0.870**、RF 0.855、SVM 0.832、NN 0.829、
  **logit 0.822**、决策树 0.759。80% 命中率下假警报率 18%（extreme trees）vs 31%（logit）。
- **作者明说这个设计是用未来预测过去**："this cross-validation procedure involves predicting
  crises of the past using data from the future"，理由是"危机数太少，跨模型比较统计功效不足"。
  **这本身就是"事件数不足以支撑正经预测评估"的自认。**
- **递归真 OOS（1946–2016）**：NN 0.833、extreme trees 0.813、SVM 0.808、RF 0.792、
  **logit 0.789**、决策树 0.788。两句关键原话：
  > "the test set is small and **all performance differences in all three periods are
  > insignificant at the 5% level** according to a DeLong test."
  > "Compared to the cross-validation results …, there are **substantially more false alarms**."

  **即：ML 打败 logit 的头条，在真预测下不成立。** 且 2004–2016 的漂亮数字由 GFC 一个聚集事件驱动。
- 变量层面唯一真正新的发现：**收益率曲线斜率（本国+全球）重要**，且在控制衰退后仍然重要；
  平坦/倒挂在**低名义利率 + 高信贷增速**时最危险。全球信贷增速在 ~3%/年以下良性、以上急剧咬人。
- 作者自认："the false positives **cluster around periods when other countries experience
  financial crises**."

**Fouliard, Howell & Rey, "Answering the Queen"** (NBER w28302 / 免费 BIS WP 926
<https://www.bis.org/publ/work926.pdf>)

- 方法：**在线学习 / 专家聚合**（EWA、fixed share、OGD、Ridge），~26 个"专家"。目标 =
  危机前 **12 个季度**（3 年）。样本 7 国 1985Q1–2019Q3。
- **只报告 7 国里的 4 国**：法 **0.98**、英 0.92、德 0.84、意 0.77。原文解释：
  "Spain and the United States do not experience any systemic crisis at the beginning of the
  sample" —— **这篇论文里没有美国结果**。对美股 overlay 而言这是决定性的。
- 法国那个 0.98 的 OOS 窗口（2001Q3–2019Q3）里**只包含一个**危机前段（2005Q1–2008Q1），
  且模型只从**一次**先前危机（1991Q2–1995Q1）学习。**0.98 是在一个事件上算出来的。**
- 作者自己的诚实警告：真 vintage 实时结果"noisier and more prone to false positive"，
  2014、2018 有虚假尖峰；且明说无法预测"a financial crisis caused by a pandemic shock
  unless it correlates with characteristics of past crises"。样本止于 2019Q3，**不含 COVID、不含 2023**。

**du Plessis & Fritsche (Journal of Forecasting 44(1), 2025, 3–40)** ——
**对我们最有用的一篇**。免费 WP <https://www.wiso.uni-hamburg.de/forschung/forschungslabor/working-papers/pdfs-wp/wp67.pdf>

真 OOS（13 个算法、JST 17 国 1870–2016、90 次危机）：

| 方法 | AUC [95% CI] | **F1** | Brier |
| --- | --- | --- | --- |
| Random forests | 0.765 [0.719, 0.811] | **0.139** | 0.072 |
| Gradient boosting | 0.754 [0.702, 0.807] | **0.142** | 0.069 |
| Probit | 0.732 [0.678, 0.787] | 0.073 | 0.840 |
| Baseline | 0.564 | 0.068 | 0.076 |

**这是 AUROC 批评最好的实证证明：AUC ≈ 0.78 与 F1 ≈ 0.14 并存。** 按国家单独建模时
AUC 塌到 **0.543–0.658**（接近抛硬币）。

**反方：Beutel, List & von Schweinitz, "Does machine learning help us predict banking crises?"**
(Journal of Financial Stability 45, 2019, 100693；代码
<https://github.com/gvschweinitz/BLS_19_Does-Machine-Learning-Help-Us-Predict-Banking-Crises>)
—— ML 样本内拟合极好，但**递归 OOS 下被普通 logit 打败**。
Bluwstein 自己的 DeLong 检验结果其实更接近 Beutel 而不是它自己的头条。

### 7.3 ★ 非 ML 的最强结果：Greenwood-Hanson-Shleifer-Sørensen, "Predictable Financial Crises" (JF 2022)

免费 WP <https://www.hbs.edu/ris/Publication%20Files/20-130_77e0879b-606a-4bbe-bd5a-1aa9dd77b6fe.pdf>

- 42 国 1950–2016，Baron-Verner-Xiong 危机年表。**方法极简、无 ML**：
  **"R-zone" = 3 年信贷增速处于最高五分位 且 同部门资产价格增速处于最高三分位。**

| 信号 | 1 年内危机概率 | 3 年内危机概率 |
| --- | --- | --- |
| Business R-zone | **13%** | **45%** |
| Household R-zone | **14%** | **37%** |
| 无条件 | **4%** | ~7% |

- **64% 的危机**在此前 3 年内出现过 household 或 business R-zone。
- 全球 R-zone 占比显著提升可预测性：美国 3 年概率 31%(2002) → **51%(2006)**；
  德国 2007 年在无本国 R-zone 的情况下仍达 37%（当时全球有 33%/36% 的国家处于
  business/household R-zone）。
- **稳健于**后向扩展窗分位切点（非全样本分位）**且**稳健于把样本截止在 GFC 之前。
- **但它也完美演示了交易层面的问题：美国从 2002 一直到 2006 都处于 household R-zone。**
  按它减仓 = 整个 2003–2007 牛市空仓。

### 7.4 事件数问题（量化版）

| 数据源 | 覆盖 | 事件数 |
| --- | --- | --- |
| Laeven & Valencia SBC Database II (IMF Econ Review 68(2), 2020) | 全球 1970–2017 | **151 次系统性银行危机** |
| L&V 更新 (IMF WP 2026/94, 1970–2025) | 全球 | 计数 **unverified**（IMF 服务器 403） |
| JST v3 | 17 国 1870–2016 | 2499 国家-年中 **90 个危机年** |
| JST v3 经标准 EWS 剔除后 | 1249 个观测 | **49 次不同危机、95 个正标签** |
| Drehmann-Juselius 平衡样本 | 26 国 1980–2012 | **19** |
| BIS 2018 共同样本 | 42 辖区 1980–2017 | **19**（全集 30） |
| ECB d-SRI | 欧元区+3 1970–2016 | **19** |

**整个发达经济体 EWS 文献跑在 19–49 个事件上。** 而且聚集（作者自认）：
Bluwstein "the majority of crises mostly occur in a single country or a small cluster of
countries"；GHS 说过热"naturally has a global component and is correlated across countries"
（2007 年 42 国里 33%/36% 同时处于 business/household R-zone）。
**扣掉聚集后，发达经济体系统性危机的有效独立样本量是个位数。**

### 7.5 AUROC 在 2–4% 基础率下的误导性

- 领域批评：Sarlin, *On policymakers' loss functions and the evaluation of early warning
  systems*, Economics Letters 119(1), 2013, 1–7 —— 选阈值的损失函数**必须**含无条件危机概率，
  AUROC 不含。ECB d-SRI 同时报 AUROC 0.88 与 **relative usefulness 0.52**，落差本身说明问题。
- **算一下 Bluwstein 自己最好的操作点**：基础率 95/1249 = **7.6%**（已因剔除危机年而比真实
  年化 2–4% 抬高约 2 倍）。在 80% 命中率 / 18% 假警报率下：
  $$\text{precision}=\frac{0.076\times0.80}{0.076\times0.80+0.924\times0.18}=\frac{0.061}{0.227}\approx \mathbf{27\%}$$
  **约四分之三的警报是错的** —— 而且这还是含前视污染的 CV 设定。在真实 3% 基础率下降到约 **12%**。

### 7.6 真实实时记录 —— 一个硬数字

**没有任何一篇给出发表日之后的伪 OOS 检验**（所有样本都止于 2016–2019）。
COVID 是外生的，两篇论文都事先声明不在射程内。

关键的可核实证据来自 BIS API（`Q.US.P.A.C`，美国 credit-to-GDP gap，GDP 百分点）：

| 季度 | 美国 credit-to-GDP gap |
| --- | --- |
| 2019Q4 | −5.80 |
| **2020Q2** | **+2.88** |
| 2021Q1 | +4.52 |
| 2022Q4 | −6.21 |
| **2023Q1** | **−7.62** ← SVB 于 2023-03-10 倒闭 |
| 2025Q4 | −11.54 |

**Basel III 逆周期缓冲的参考指标、整个政策系谱的旗舰 EWI，在 2008 年以来最大规模美国银行倒闭
发生的那个季度读数是 −7.6。** 而它在 2018–2025 唯一的正读数（2020Q2–2021Q3）是
**疫情导致 GDP 塌陷 + PPP 放贷推高分子的机械假象** —— 是被冲击**造出来的**信号，
发生在冲击**之后**几个月，不是之前。

> 诚实的实时记录：**一次在真实银行事件前的错误"全清"，加一次由它没能预见的事件所造成的伪警报。**

### 7.7 判定

**不建。** 理由按优先级：(1) **目标错**——预测的是银行危机起点，不是股票回撤（2000–02 与 2022
是无银行危机的大回撤；2023 是银行事件但标普 +26%）；(2) **horizon 错**——1–3 年、年/季频、
近单位根输入；(3) **precision 错**——最优操作点 ~27%，现实基础率下 ~12%，F1 ≈ 0.14；
(4) **事件太少**——美国 1950 年以来只有约 2 个相关事件，**在 2 个事件上算不出 Sharpe/DSR/PBO**；
(5) **零发表后记录**，且旗舰指标在 2023 给了错误全清。

**从这条线里唯一值得留下的**：
- **GHS R-zone 作为慢速风险预算倾斜**（两个免费输入：3 年信贷增速 + 3 年资产收益），
  条件概率提升真实（1 年 4%→13%，3 年 ~7%→~40%），且稳健于扩展窗切点与 GFC 前截断。
  用它调**尾部对冲预算 / 杠杆上限**——早 4 年的代价是 carry，不是整个股权溢价。**不用它定敞口比例。**
- **收益率曲线 × 信贷增速的交互**作为条件变量 —— Bluwstein 唯一真正新颖且在递归 OOS 下
  （微弱）存活的发现。

---

## 9. 免费数据清单（跨市场可得性）

| 数据 | 来源 | 频率 | 起点 | 免费 | 覆盖市场 | 备注 |
| --- | --- | --- | --- | --- | --- | --- |
| Fama-French 49 行业组合 | Ken French 数据库 | 日/月 | 1926-07 | ✅ | US only | GSY run-up 屏的直接输入 |
| Shiller CAPE + 月度价格/股息/盈利 | <http://www.econ.yale.edu/~shiller/data.htm> | 月 | 1871 | ✅ | US（国际 CAPE 需 GFD，**付费**） | GSY 的 CAPE 特征 |
| Goyal-Welch 预测变量集 | <https://sites.google.com/view/agoyal145> | 月/年 | 1871 | ✅ | US | **已更新到 2025**；2022 起 lty 来自 FRED、ltr/corpr 来自 Bloomberg |
| Jordà-Schularick-Taylor Macrohistory R.6 | <https://www.macrohistory.net/database/> | **年** | 1870 | ✅（CC BY-NC-SA，**禁商用转售**） | 18 个发达经济体 + 爱尔兰 | 48 个变量：信贷、股票/房产/债券收益、**系统性危机 dummy**。DVZ / Schularick-Taylor 类复现的地基 |
| 各国月度股票收益（算 DVZ 波动率） | JST（年） / 各市场自有 bars | 月 | 视市场 | ✅ | 全部 | 本仓 raw/bars 已覆盖 US/FX/crypto/CN |
| VIX / VIX3M / VIX6M / VVIX / SKEW / put-call | CBOE | 日 | 1990 / 2001 / … | ✅ | US only | 见 §6 的方向陷阱 |
| BIS credit-to-GDP gap | BIS statistics | 季 | 1961（视国家） | ✅ | ~44 国 | 见 Strand 2 的 HP 滤波批评 |
| Chicago Fed NFCI / StL Fed FSI | FRED | 周 | 1971 / 1993 | ✅ | US only | **修订问题见 Strand 3** |
| Baker-Wurgler 情绪指数 | Wurgler NYU 数据页 | 月 | 1965 | ✅ | US only | 更新状态见 Strand 8 |
| Baker-Bloom-Davis EPU | policyuncertainty.com | 日/月 | 1985 | ✅ | 多国 | 见 Strand 8 |

**跨市场可行性排序**（这是我们的硬约束之一）：
只有 **价格路径类**（GSADF、DVZ 低波动、GSY run-up 屏、广度）能在 US/JP/EU/HK/CN/crypto
**全部**市场上算。信贷/宏观类只覆盖发达经济体年频。期权类只有 US + crypto。
**因此跨市场那一版的状态变量必须以价格路径类为骨架。**

---
