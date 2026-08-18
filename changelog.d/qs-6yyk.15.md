## 2026-08-17 · 组合优化器 zoo 迁出 src → research/portfolio_lab (qs-6yyk.15, #691)

- **变更**:审计发现 `black_litterman.py`/`kelly.py`/`dynamic_trading.py`/`timing_luck.py`/
  `risk/robust.py` 以及 `portfolio/construction.py` 里的 `risk_budget`/`hierarchical_risk_parity`/
  `minimum_variance`/`maximum_diversification`/`bounded_max_sharpe`/`rolling_alpha_blend`/
  `expectancy_weight`(合计约 1,100 行)0 src 调用方(仅 `quant.portfolio.__init__` 再导出),
  已 `git mv` 到 `research/portfolio_lab/`。`quant.portfolio`/`quant.risk` 只留仍有真实调用方的
  `vol_target`/`risk_parity`/`allocate`/`erc_weights`(及其内部依赖 `erc_from_cov`)/
  `optimize_portfolio`/`mean_variance`/`turnover_blend`/`cap_weights` 等。两个引用旧路径的
  research 脚本(`timing_luck_e2e.py`、`cn_fut_carry_round2.py`)已改为从
  `research.portfolio_lab.timing_luck` 导入。#691
