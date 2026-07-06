# Alpha 工厂 · 全市场分阶段报告(自动生成器 + 网络种子)

## 阶段一 · 覆盖概览

- 已入账实验:**552** 条,覆盖 **211** 个因子族,市场 ['cn.stock', 'crypto.spot', 'fx.spot', 'us.stock']
- 通过双闸门(PASS):**0** 条;其中净 Sharpe ≥ 0.5 的**可部署 lead**:**0** 条

## 阶段二 · 各族最优判决(记分板)

> 每族取 max-Sharpe 那次,附判决与被拦闸门。自上而下读即多重检验现实:试了多少族、多少过闸。

> `cum_trials` = 该方向累计多重检验计数(诚实的 N);`dsr_prob` = Deflated Sharpe 通过概率。

| family | market | sharpe | verdict | blocked_by | cum_trials | dsr_prob |
|---|---|---|---|---|---|---|
| vault_skew | crypto.spot | +1.36 | REJECT | deflated_sharpe | 1005 | 0.79 |
| vault_near_high+amihud | crypto.spot | +1.02 | REJECT | deflated_sharpe | 343 | 0.48 |
| vault_signed_flow | crypto.spot | +0.98 | REJECT | deflated_sharpe | 1919 | 0.22 |
| vault_near_high+accel | crypto.spot | +0.97 | REJECT | deflated_sharpe | 560 | 0.34 |
| vault_near_high+skew | crypto.spot | +0.93 | REJECT | deflated_sharpe | 177 | 0.46 |
| vault_vol_shock+skew | crypto.spot | +0.89 | REJECT | deflated_sharpe | 177 | 0.40 |
| vault_vol_shock+signed_flow | crypto.spot | +0.81 | REJECT | deflated_sharpe | 394 | 0.21 |
| vault_amihud+accel | crypto.spot | +0.80 | REJECT | deflated_sharpe | 177 | 0.28 |
| vault_pv_corr+near_high | crypto.spot | +0.80 | REJECT | deflated_sharpe | 560 | 0.17 |
| vault_skew+signed_flow | crypto.spot | +0.80 | REJECT | deflated_sharpe | 177 | 0.28 |
| vault_momentum+skew | crypto.spot | +0.76 | REJECT | deflated_sharpe | 177 | 0.25 |
| vault_vol_shock | crypto.spot | +0.75 | REJECT | deflated_sharpe | 1367 | 0.08 |
| vault_momentum+amihud | crypto.spot | +0.75 | REJECT | deflated_sharpe | 343 | 0.16 |
| vault_vol_shock+accel | crypto.spot | +0.71 | REJECT | deflated_sharpe | 394 | 0.13 |
| a26_signed_flow_obv20 | crypto.spot | +0.69 | REJECT | deflated_sharpe | 133 | 0.21 |
| vault_signed_flow_obv20 | crypto.spot | +0.69 | REJECT | deflated_sharpe | 394 | 0.11 |
| vault_accel+signed_flow | crypto.spot | +0.67 | REJECT | deflated_sharpe | 560 | 0.08 |
| vault_momentum+pv_corr | crypto.spot | +0.67 | REJECT | deflated_sharpe | 343 | 0.11 |
| vault_vol_shock+near_high | crypto.spot | +0.65 | REJECT | deflated_sharpe | 394 | 0.09 |
| a26_turn_of_month_long | us.stock | +0.65 | REJECT | deflated_sharpe | 133 | 0.23 |
| vault_low_range+signed_flow | crypto.spot | +0.63 | REJECT | deflated_sharpe | 343 | 0.09 |
| vault_near_high | crypto.spot | +0.63 | REJECT | deflated_sharpe | 2149 | 0.03 |
| vault_momentum+signed_flow | crypto.spot | +0.62 | REJECT | deflated_sharpe | 560 | 0.06 |
| vault_amihud+signed_flow | crypto.spot | +0.62 | REJECT | deflated_sharpe | 343 | 0.07 |
| vault_momentum | crypto.spot | +0.60 | REJECT | deflated_sharpe | 1005 | 0.04 |
| vault_accel | crypto.spot | +0.59 | REJECT | deflated_sharpe | 1720 | 0.02 |
| vault_near_high+signed_flow | crypto.spot | +0.58 | REJECT | deflated_sharpe | 560 | 0.05 |
| a26_trend_pullback_200ma | us.stock | +0.58 | REJECT | deflated_sharpe | 133 | 0.18 |
| vault_reversal+overnight | fx.spot | +0.58 | REJECT | deflated_sharpe | 560 | 0.14 |
| vault_max_lottery+signed_flow | crypto.spot | +0.57 | REJECT | deflated_sharpe | 343 | 0.06 |

_(共 211 个因子族,上表为 Sharpe 前 30)_
## 阶段三 · 可部署 lead

**本轮无 lead。** 所有过闸信号净 Sharpe 均 < 0.5,或被 Deflated Sharpe/成本/结构闸拦下 —— 框架在说真话,不是失败。

---
_本报告由 `quant.experiment.report.staged_alpha_report` 从账本确定性生成;重跑即刷新。_
