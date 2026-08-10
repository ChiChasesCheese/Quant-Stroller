## 2026-08-10 · 线性回归斜率:因子/策略缝 + 8 市场 x 4 频率电池(REJECT,#670)

- **新增**:`quant.alpha.linreg_slope`(滚动 OLS 斜率 + R² 拟合优度,`Factor` 缝上的
  `LinregSlope` / `LinregR2`)与 `quant.strategy.linreg_slope.LinregSlopeStrategy`
  (斜率为正持多、可选做空、可选 R² 门)。斜率用**定权 FIR 卷积**算而不是
  `Σxy − n·x̄·ȳ`,后者要在两个 ~1e8 的量之间相减去还原一个 ~1e5 的量;R² 由
  `b²·Sxx/Syy` 得到,零方差窗返回 NaN 而不是 `inf` 或伪造的 1.0。
- **新增**:`research/linreg_slope_e2e.py` —— 预注册的 **8 资产类桶 x 4 bar 频率**
  (1h/1d/1w/1mo)矩阵,每格过 `run_experiment` 四闸(purged CV / 截断因果 /
  累计 DSR / conservative 成本),外加多空 vs 多空仓分支、R² 门开关、窗口 sweep
  (含 PBO)与 gross-vs-net 成本拆分。结论诚实 REJECT,讲解页
  `docs/ideas/linear-regression-slope.md`,收据 `research/logs/linreg_slope_matrix.json`(#670)。
- **修复**:`sweep` / `sweep_and_pbo` 收到 canonical `LedgerRoot` 会在 `_record_plateau` 崩
  (`LedgerRoot / str`)——在整个网格算完之后才炸。`ledger_root` 类型在
  `quant.experiment.search` / `quant.experiment.harness` / `quant.experiment.gates` 三处统一放宽为
  `LedgerRoot | Path | str`,补回归测试(#670)。
- **变更**:`YahooChartSource` 增加 `crypto.spot` 支持与 `yahoo_code()` 代码翻译
  (`BTC/USDT` → `BTC-USD`;稳定币计价按 USD 计价孪生服务,趋势研究可用、基差/
  资金费研究**不可**用,见函数 docstring)。该 adapter 仍**不是**任何市场的注册默认源。
