## 2026-08-10 · 线性回归斜率:因子/策略缝 + 两个变体 x 8 市场 x 4 频率电池(全 REJECT,#670)

- **新增**:`quant.alpha.linreg_slope`(滚动 OLS 斜率 + R² 拟合优度,`Factor` 缝上的
  `LinregSlope` / `LinregR2`)与 `quant.strategy.linreg_slope.LinregSlopeStrategy`
  (斜率为正持多、可选做空、可选 R² 门)。斜率用**定权 FIR 卷积**算而不是
  `Σxy − n·x̄·ȳ`,后者要在两个 ~1e8 的量之间相减去还原一个 ~1e5 的量;R² 由
  `b²·Sxx/Syy` 得到,零方差窗返回 NaN 而不是 `inf` 或伪造的 1.0。
- **新增**:`research/linreg_slope_e2e.py` —— 预注册的 **8 资产类桶 x 4 bar 频率**
  (1h/1d/1w/1mo)矩阵,每格过 `run_experiment` 四闸(purged CV / 截断因果 /
  累计 DSR / conservative 成本),外加多空 vs 多空仓分支、R² 门开关、窗口 sweep
  (含 PBO)与 gross-vs-net 成本拆分。结论诚实 REJECT,讲解页
  `docs/ideas/linear-regression-slope.md`,收据 `research/logs/linreg_slope_matrix_sign_yahoo.json`(#670)。
- **修复**:`sweep` / `sweep_and_pbo` 收到 canonical `LedgerRoot` 会在 `_record_plateau` 崩
  (`LedgerRoot / str`)——在整个网格算完之后才炸。`ledger_root` 类型在
  `quant.experiment.search` / `quant.experiment.harness` / `quant.experiment.gates` 三处统一放宽为
  `LedgerRoot | Path | str`,补回归测试(#670)。
- **变更**:`YahooChartSource` 增加 `crypto.spot` 支持与 `yahoo_code()` 代码翻译
  (`BTC/USDT` → `BTC-USD`;稳定币计价按 USD 计价孪生服务,趋势研究可用、基差/
  资金费研究**不可**用,见函数 docstring)。该 adapter 仍**不是**任何市场的注册默认源。
- **新增**:`slope_breakout_state` 与 `LinregSlopeStrategy(confirm="breakout")` —— 原帖真正
  描述的规则(斜率翻转只挂 `HH`/`LL` 单,价格突破才进场;反向突破平多反手空)。挂单
  **触发即失效**:留着陈旧的对侧水平会让状态每根 bar 来回翻(实测 1000 根噪声上 165 次状态
  变化 vs 斜率符号本身只有 42 次,即"确认"反而制造出比它要过滤的规则更多的换手)(#670)。
- **变更**:电池加 `--variant sign|breakout` / `--source raw|yahoo` / `--asof`。窗口端点固定在
  `ASOF` 而不是墙上时钟(重跑 = 同一实验,缓存热了零网络);`--source raw` 走 fornax SOT 并在
  离主机时打印 `scripts/fornax` 命令而不是抛栈;**两个数据源的 bar 缓存分开**——共用会让
  `--source raw` 把已缓存的 Yahoo bar 当 raw 用(实测确认)(#670)。
- **变更**:买入持有基准改为只在**评分用的 OOS 窗口**上量,并同时报基准 maxDD。全样本口径
  会给策略放水(US 大盘 ETF 日线基准 0.64 → 0.86)(#670)。
- **变更**:`yahoo_code()` 现在也翻译 `fx.spot`(`EURUSD` → `EURUSD=X`),于是同一个规范
  Symbol 在 `RawSource` 和 Yahoo 两边都能用,研究脚本不必维护两张 ticker 表(#670)。
