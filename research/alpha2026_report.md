# 2026 Alpha 全市场扫描 · 分阶段报告

## 阶段一 · 覆盖概览

- 已入账实验:**59** 条,覆盖 **56** 个因子族,市场 —
- 通过双闸门(PASS):**0** 条;其中净 Sharpe ≥ 0.5 的**可部署 lead**:**0** 条

## 阶段二 · 各族最优判决(记分板)

> 每族取 max-Sharpe 那次,附判决与被拦闸门。自上而下读即多重检验现实:试了多少族、多少过闸。

| family | sharpe | verdict | blocked_by | n_runs |
|---|---|---|---|---|
| a26_frog_in_pan_discrete_info | +0.54 | REJECT | deflated_sharpe | 1 |
| a26_momentum_12_1 | +0.51 | REJECT | deflated_sharpe | 1 |
| a26_up_day_consistency | +0.49 | REJECT | deflated_sharpe | 1 |
| a26_trend_pullback_200ma | +0.47 | REJECT | deflated_sharpe | 1 |
| a26_near_high_st_momentum | +0.46 | REJECT | deflated_sharpe | 1 |
| a26_residual_momentum_12_1 | +0.44 | REJECT | deflated_sharpe | 1 |
| a26_vol_adjusted_momentum | +0.42 | REJECT | deflated_sharpe | 1 |
| a26_kyle_lambda_impact_premium | +0.36 | REJECT | deflated_sharpe | 1 |
| a26_drif_daily_seq_21d | +0.34 | REJECT | deflated_sharpe | 1 |
| a26_overnight_return_persistence | +0.33 | REJECT | deflated_sharpe | 1 |
| a26_turn_of_month_long | +0.31 | REJECT | deflated_sharpe | 1 |
| a26_ma_distance_timing | +0.31 | REJECT | deflated_sharpe | 1 |
| a26_volume_volatility_short | +0.31 | REJECT | deflated_sharpe | 1 |
| a26_reversal_to_momentum_kernel | +0.31 | REJECT | deflated_sharpe | 1 |
| a26_tsmom_inverse_vol | +0.30 | REJECT | deflated_sharpe | 1 |
| a26_amihud_illiquidity_21d | +0.28 | REJECT | deflated_sharpe | 1 |
| a26_min_crash_rebound | +0.28 | REJECT | deflated_sharpe | 1 |
| a26_range_vol_of_vol_short | +0.27 | REJECT | deflated_sharpe | 1 |
| a26_reversal_purged_month_momentum | +0.26 | REJECT | deflated_sharpe | 1 |
| a26_cta_multiscale_macd | +0.23 | REJECT | deflated_sharpe | 1 |
| a26_ivol_low_minus_high | +0.23 | REJECT | deflated_sharpe | 1 |
| a26_downward_pressure_fade | +0.22 | REJECT | deflated_sharpe | 1 |
| a26_multi_ma_reversion_ratio | +0.22 | REJECT | deflated_sharpe | 1 |
| a26_tuesday_double_down_reversal | +0.21 | REJECT | deflated_sharpe | 1 |
| a26_atr12_low_range | +0.20 | REJECT | deflated_sharpe | 1 |
| a26_gap_frequency_lottery | +0.17 | REJECT | deflated_sharpe | 1 |
| a26_neg_volume_return_corr6 | +0.17 | REJECT | deflated_sharpe | 1 |
| a26_abnormal_volume_premium | +0.16 | REJECT | deflated_sharpe | 1 |
| a26_idio_tail_frequency | +0.16 | REJECT | deflated_sharpe | 1 |
| a26_neg_realized_skew_cs | +0.15 | REJECT | deflated_sharpe | 1 |
| a26_signed_flow_obv20 | +0.15 | REJECT | deflated_sharpe | 1 |
| a26_bab_low_beta | +0.15 | REJECT | deflated_sharpe | 1 |
| a26_gain_loss_asymmetry_ratio | +0.15 | REJECT | deflated_sharpe | 1 |
| a26_overnight_gap_reversal | +0.14 | REJECT | deflated_sharpe | 1 |
| a26_betting_against_bad_beta | +0.14 | REJECT | deflated_sharpe | 1 |
| a26_intraday_component_reversal | +0.13 | REJECT | deflated_sharpe | 1 |
| a26_volume_macd_fade | +0.13 | REJECT | deflated_sharpe | 1 |
| a26_good_minus_bad_ivol | +0.13 | REJECT | deflated_sharpe | 1 |
| a26_salience_weighted_reversal | +0.11 | REJECT | deflated_sharpe | 1 |
| a26_ma24_deviation_reversal | +0.11 | REJECT | deflated_sharpe | 1 |
| a26_trend_tstat_quality | +0.10 | REJECT | deflated_sharpe | 1 |
| a26_price_volume_cord_fade | +0.10 | REJECT | deflated_sharpe | 1 |
| a26_sector_same_month_rotation | +0.09 | REJECT | deflated_sharpe | 1 |
| a26_short_term_reversal_21d | +0.08 | REJECT | deflated_sharpe | 1 |
| a26_corr_regime_momentum_switch | +0.05 | REJECT | deflated_sharpe | 1 |
| a26_same_month_seasonal_echo | +0.02 | REJECT | deflated_sharpe | 1 |
| a26_network_peer_momentum | +0.00 | REJECT | deflated_sharpe | 1 |
| a26_quarter_end_boundary_premium | +0.00 | REJECT | deflated_sharpe | 1 |
| a26_market_corr_beta_dispersion_timing | +0.00 | REJECT | deflated_sharpe | 1 |
| a26_skew_dispersion_market_timing | +0.00 | REJECT | deflated_sharpe | 1 |
| vault_qlib_expr | +0.00 | REJECT | deflated_sharpe | 4 |
| a26_alphamemo_signed_volume_response | -0.00 | REJECT | deflated_sharpe | 1 |
| a26_rsi6_reversal | -0.01 | REJECT | deflated_sharpe | 1 |
| a26_signed_efficiency_ratio | -0.03 | REJECT | deflated_sharpe | 1 |
| a26_price_acceleration | -0.03 | REJECT | deflated_sharpe | 1 |
| a26_vol_conditioned_bab | -0.04 | REJECT | deflated_sharpe | 1 |

## 阶段三 · 可部署 lead

**本轮无 lead。** 所有过闸信号净 Sharpe 均 < 0.5,或被 Deflated Sharpe/成本/结构闸拦下 —— 框架在说真话,不是失败。

---
_本报告由 `quant.experiment.report.staged_alpha_report` 从账本确定性生成;重跑即刷新。_
