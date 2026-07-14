# 组合构造 / book Backlog

> **⚠ 开放票已迁 beads(2026-07-13)**:接活用 `bd ready --json`,本文件此后只存叙事
> 档案/历史判决,**禁增 `- [ ]` 任务票**(纪律见 CLAUDE.md「Backlog 票据系统」)。

> 索引:[research/backlog/README.md](README.md) · 对应代码:`src/quant/portfolio/` +
> `src/quant/experiment/book.py` · 对应测试:`tests/test_portfolio*.py` `tests/test_book*.py` ·
> `pytest -k "portfolio or book or erc or risk_parity"`

- [x] **~~ERC 权重 + 跨资产风险平价 sleeve~~ → 全部已合 main((a) routine 直落,(b) PR #94,2026-07-04)**:**(a) main 已落地**——`portfolio.allocation.erc_from_cov/erc_weights`(CCD 循环坐标下降,PD 协方差保证收敛;逆波动/等权解析锚点 + 一般协方差等 RC 性质均有测试)+ `allocate(scheme="erc")` 接入 book 层(默认 rolling_sharpe 不变);`tests/test_erc_weights.py`。**(b) sleeve 评估已实现于 PR #94**:`research/risk_parity_sleeve_e2e.py` + note——SPY/TLT/GLD/DBC 月频 ERC,全样本 2006→2026 **Sharpe 0.64 / MaxDD −19.9%**(SPY 0.53 / −56.5%),corr(SPY)=0.52;危机实测 2008 **−2.3% vs −47.9%**、2020 回撤减半、**2022 弱点坐实(−12.6%,即全样本 MaxDD 段)**;闸门全 PASS(DSR 0.97 @ n_trials=1);DBC 已种入 committed 基线。(#94 与 main 的 (a) 曾并行撞车,合并前已裁剪掉重复的 allocation 部分,脚本用 main 的 ERC 复跑,数字与 note 逐位一致——两份 CCD ERC 收敛同解。)原任务:(a) ERC pod 权重对照 rolling-Sharpe;(b) 跨资产 beta 底仓,2022/2008/2020 三段 regime 必须实测,不强求 OOS Sharpe ≥ 0.5 但须给相关性 + 危机数字。概念页:`docs/concepts/risk-parity-and-all-weather.md`。
  > 核查(2026-07-08):代码属实——`erc_from_cov`/`erc_weights` 在 `src/quant/portfolio/allocation.py`(182/213 行,已导出于 `__init__.py`);`allocate(scheme="erc")` 同文件 258 行起,`rolling_sharpe`/`erc` 双 scheme 分支属实;`tests/test_erc_weights.py`、`research/risk_parity_sleeve_e2e.py`、`docs/concepts/risk-parity-and-all-weather.md` 均存在。`[x]` 条目原样保留。
- [x] **~~横截面出场管理(止损/止盈/移动止损)是不是缺失的机制?~~ → 已建 + 已证否(2026-07-07,fornax)**:质疑"我们只横截面选股买入、没设止损止盈,是不是很多票砸手里拖累 alpha"。**先补框架能力**:`quant.backtest.xs_exits.apply_exit_overlay`(把触发 stop/roi/trailing 的名字从触发 bar 起归零去现金、下次再平衡重入的权重变换;复用 `ExitPolicy`+`_roi_for`,sign-aware 多空;`exit_overlay_signal` 包成 SignalFn 插进 `run_experiment`,`market=` 结构强制在其后;close-to-close 是研究闸近似,真实盘中成交留 e2e 闸;7 个 TDD 行为)——hedge-fund book 该有的持仓级出场,补进框架方便未来工程化实盘。**再拿最强 lead(guidance-PEAD×动量)同一诚实闸门对照**(`research/xs_exit_overlay_probe.py`,hs300+zz500 @cost,n_trials=5 为出场搜索付费):**baseline(持有到再平衡)Sharpe 0.516 / MaxDD −0.53 / skew −0.15 是全场最好;每一档出场都更差**——stop −8% 砍到 0.21(紧止损把会均值回归的左尾锁死,skew 反恶化到 −0.23)、stop −15% 只砍灾难 0.458、+移动止损 0.193、roi+stop 0.389;**MaxDD 几乎没救**(最好 −0.49 vs −0.53,~4pp)。**裁决:止损不制造 alpha,在分散化的再平衡因子篮子上还破坏它**——① 单票暴跌已被宽度(几十上百只)稀释,不需要止损;② 真正压 PEAD 的回撤是**因子级/风格级**(2015/2017/2021 A股风格轮动整个 book 同跌),per-name 止损治不了相关性回撤。**"砸手里"直觉对单票集中 book 成立,对横截面分散 book 不成立。** 和 macro/52wh 归一类:出场/止损是**降险(而且这里连险都没降多少),不是 alpha**。框架能力保留(单票/事件策略、实盘风控限额、监管止损仍需要),但不作为横截面因子的默认。
  > 核查(2026-07-08):代码属实——`src/quant/backtest/xs_exits.py` 有 `apply_exit_overlay`(54 行)/`exit_overlay_signal`(141 行);`research/xs_exit_overlay_probe.py` 存在。`[x]` 条目原样保留。

---

## Scout 洞见线索

- [→bd] **增量持仓决策:“下一个该加什么” 的边际 Sharpe 分解(非从零最优化)**(Scout 自动挖掘 · 2026-07-11,来源 `https://www.youtube.com/watch?v=9DFG-Yts7NE (Algovibes)`):Algovibes 一条视频提出一个和经典组合优化不同的问题框架:不问“最优组合是什么”(假设从零开始配置),而问“给定我已持有的组合,加哪一个新资产历史上最能提升风险调整后表现”——静态历史分析,固定 lookback window + 固定测试权重(示例 10%),对候选资产池逐个算加入后的 delta Sharpe,再把 delta 分解成两个可解释来源:① 收益驱动(资产自身历史收益高)vs ② 分散化驱动(与现有组合相关性低)。作者示例(全球股票+债券+抗通胀+黄金底仓)里两个高分候选恰好各代表一端:silver 综合两者、XLK 纯收益驱动(与底仓高相关,没有分散化贡献)。方法局限作者自己点破:依赖 lookback 窗口、假设关系稳定、regime 切换下会失效——纯历史诊断,不是预测。对本仓的映射:pod/book 层现在决定要不要把一个新 confirmed family 并入 book 靠人工判断;这个 delta-Sharpe 分解(收益 vs 分散化拆开)可以是决策辅助工具——给 gate_book/allocate 层加一个候选 family 边际贡献报告(fixed test weight 扫一遍候选 family 列表,报告各自 delta Sharpe 及其收益/分散化拆分),用于回答新 confirmed 的某 family 该不该进 book、进多少。
