# Alpha 工厂 · 43 族穷举机制扫描报告(2026-07-07)

## 阶段一 · 覆盖概览

- 已入账实验:**381** 条,覆盖 **174** 个因子族,市场 ['cn.stock', 'crypto.spot', 'fx.spot', 'us.stock']
- 通过双闸门(PASS):**0** 条;其中净 Sharpe ≥ 0.5 的**可部署 lead**:**0** 条

## 阶段二 · 各族最优判决(记分板)

> 每族取 max-Sharpe 那次,附判决与被拦闸门。自上而下读即多重检验现实:试了多少族、多少过闸。

> `cum_trials` = 该方向累计多重检验计数(诚实的 N);`dsr_prob` = Deflated Sharpe 通过概率。

| family | market | sharpe | verdict | blocked_by | cum_trials | dsr_prob |
|---|---|---|---|---|---|---|
| a26_signed_flow_obv20 | crypto.spot | +0.69 | REJECT | deflated_sharpe | 133 | 0.21 |
| vault_overnight | cn.stock | +0.56 | REJECT | deflated_sharpe | 217 | 0.12 |
| a26_frog_in_pan_discrete_info | cn.stock | +0.54 | REJECT | deflated_sharpe | 133 | 0.14 |
| vault_upside_vol | us.stock | +0.54 | REJECT | deflated_sharpe | 2710 | 0.03 |
| vault_turnover_cv | cn.stock | +0.52 | REJECT | deflated_sharpe | 2260 | 0.03 |
| a26_momentum_12_1 | cn.stock | +0.51 | REJECT | deflated_sharpe | 133 | 0.13 |
| a26_up_day_consistency | cn.stock | +0.49 | REJECT | deflated_sharpe | 133 | 0.11 |
| a26_amihud_illiquidity_21d | crypto.spot | +0.48 | REJECT | deflated_sharpe | 133 | 0.05 |
| a26_tsmom_inverse_vol | crypto.spot | +0.46 | REJECT | deflated_sharpe | 133 | 0.05 |
| a26_covol_good_bad_timing_crypto | crypto.spot | +0.46 | REJECT | deflated_sharpe | 133 | 0.06 |
| a26_residual_momentum_12_1 | cn.stock | +0.44 | REJECT | deflated_sharpe | 133 | 0.09 |
| a26_vol_adjusted_momentum | cn.stock | +0.42 | REJECT | deflated_sharpe | 133 | 0.08 |
| vault_min_crash | us.stock | +0.42 | REJECT | deflated_sharpe | 1897 | 0.02 |
| vault_tail_freq | us.stock | +0.41 | REJECT | deflated_sharpe | 1355 | 0.01 |
| vault_residual_mom | cn.stock | +0.39 | REJECT | deflated_sharpe | 2260 | 0.01 |
| a26_crypto_range_illiq | crypto.spot | +0.39 | REJECT | deflated_sharpe | 133 | 0.03 |
| vault_low_range | cn.stock | +0.38 | REJECT | deflated_sharpe | 1085 | 0.02 |
| a26_min_crash_rebound | us.stock | +0.38 | REJECT | deflated_sharpe | 133 | 0.06 |
| vault_min_crash_rebound | us.stock | +0.38 | REJECT | deflated_sharpe | 271 | 0.04 |
| vault_parkinson_vol | cn.stock | +0.37 | REJECT | deflated_sharpe | 1355 | 0.01 |
| vault_vol_of_range | cn.stock | +0.37 | REJECT | deflated_sharpe | 1085 | 0.01 |
| vault_momentum+overnight | cn.stock | +0.37 | REJECT | deflated_sharpe | 217 | 0.04 |
| vault_kyle_lambda_impact_premium | cn.stock | +0.36 | REJECT | deflated_sharpe | 271 | 0.03 |
| vault_trend_tstat_quality | cn.stock | +0.36 | REJECT | deflated_sharpe | 271 | 0.03 |
| vault_idio_vol | cn.stock | +0.35 | REJECT | deflated_sharpe | 1626 | 0.01 |
| a26_drif_daily_seq_21d | cn.stock | +0.34 | REJECT | deflated_sharpe | 133 | 0.05 |
| vault_cta_multiscale_macd | cn.stock | +0.34 | REJECT | deflated_sharpe | 217 | 0.04 |
| vault_vol_of_vol | cn.stock | +0.33 | REJECT | deflated_sharpe | 2439 | 0.01 |
| vault_up_days | cn.stock | +0.33 | REJECT | deflated_sharpe | 3163 | 0.01 |
| vault_size_dv | cn.stock | +0.33 | REJECT | deflated_sharpe | 813 | 0.01 |

_(共 174 个因子族,上表为 Sharpe 前 30)_
## 阶段三 · 可部署 lead

**本轮无 lead。** 所有过闸信号净 Sharpe 均 < 0.5,或被 Deflated Sharpe/成本/结构闸拦下 —— 框架在说真话,不是失败。

---
_本报告由 `quant.experiment.report.staged_alpha_report` 从账本确定性生成;重跑即刷新。_
