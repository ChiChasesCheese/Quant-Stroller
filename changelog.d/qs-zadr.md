## 2026-08-02 · CLI 回归薄壳:factor_report 委托给 reports.factor_lab(qs-zadr,#629)

- **修复**:`cli.factor_report` 内联重写的约 110 行 F1/F3/F4/F5 换成一次
  `factor_lab(close, …, exposures=…)` 调用 + 纯渲染,兑现 `reports.py` 开篇写下的契约
  (「CLI 是 THIN rendering shell,它显示的每个数字都在这里产生」)。
- **修的方向与评审说的相反**:评审说 CLI「重实现了同一个风险模型」——不准确。CLI 用的是
  `market_exposures("us.stock", …)`,带真实市值 + 行业(#202 的能力),而 `factor_lab` 用
  style-only 的 `style_exposures`。**CLI 那份更全**,直接让它去调 `factor_lab` 会是**降级**。
  所以 `factor_lab` 新增可注入的 `exposures` 参数:CLI 把更丰富的尺子传过去,
  **web 层默认行为一字未改**。
- **教训**:「消除重复」不等于「删掉其中一份」—— 先要问清楚两份是不是同一件事。
