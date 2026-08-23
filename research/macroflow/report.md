# macroflow run `local_cpu_20260823`

Generated 2026-08-23T11:14:03.516818+00:00 · sample 2003-01-02 → 2026-08-21 (5947 trading days) · horizon 21d · models ridge, lightgbm, mlp · **n_trials = 21**

Protocol: yearly-block rolling OOS, expanding train window (≥ 8y), purge = horizon, features standardized on train only. Metrics are OOS-only. Standing prior: macro state predicts *volatility*, not return.

## OOS metrics (model x target)

| model | target | n | years | R² OOS | IC | IC non-overlap | hit | yrs IC>0 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| ridge | spx | 3659 | 15 | -0.307 | -0.009 | -0.059 | +0.542 | +0.60 |
| ridge | em_vs_us | 3659 | 15 | -0.835 | -0.086 | -0.109 | +0.482 | +0.67 |
| ridge | btc_vs_spx | 3659 | 15 | -15.525 | +0.107 | +0.105 | +0.539 | +0.60 |
| ridge | ust10y_chg | 3659 | 15 | -1.161 | -0.083 | -0.104 | +0.463 | +0.60 |
| ridge | dxy | 3659 | 15 | -3.041 | -0.111 | -0.110 | +0.474 | +0.47 |
| ridge | credit | 3659 | 15 | -1.337 | +0.034 | +0.030 | +0.509 | +0.80 |
| ridge | spx_fwd_rv | 3659 | 15 | -0.610 | +0.412 | +0.395 | +0.992 | +1.00 |
| lightgbm | spx | 3659 | 15 | -0.240 | -0.072 | -0.041 | +0.539 | +0.53 |
| lightgbm | em_vs_us | 3659 | 15 | -0.145 | -0.039 | -0.062 | +0.527 | +0.40 |
| lightgbm | btc_vs_spx | 3659 | 15 | -1.135 | -0.017 | +0.030 | +0.509 | +0.53 |
| lightgbm | ust10y_chg | 3659 | 15 | -0.277 | -0.109 | -0.123 | +0.450 | +0.47 |
| lightgbm | dxy | 3659 | 15 | -0.329 | -0.085 | -0.074 | +0.475 | +0.53 |
| lightgbm | credit | 3659 | 15 | -0.517 | -0.024 | -0.000 | +0.463 | +0.60 |
| lightgbm | spx_fwd_rv | 3659 | 15 | -0.081 | +0.282 | +0.297 | +1.000 | +0.87 |
| mlp | spx | 3659 | 15 | -0.523 | -0.146 | -0.137 | +0.626 | +0.33 |
| mlp | em_vs_us | 3659 | 15 | -0.251 | -0.155 | -0.127 | +0.460 | +0.47 |
| mlp | btc_vs_spx | 3659 | 15 | -0.530 | -0.001 | -0.032 | +0.518 | +0.47 |
| mlp | ust10y_chg | 3659 | 15 | -0.018 | -0.058 | -0.120 | +0.482 | +0.40 |
| mlp | dxy | 3659 | 15 | -0.188 | -0.153 | -0.191 | +0.479 | +0.33 |
| mlp | credit | 3659 | 15 | -0.059 | -0.055 | -0.029 | +0.506 | +0.47 |
| mlp | spx_fwd_rv | 3659 | 15 | -1.483 | +0.255 | +0.293 | +1.000 | +0.80 |

## Reading the table

- A return target (spx / em_vs_us / btc_vs_spx / dxy / credit / ust10y_chg) with R² OOS ≤ 0 and IC non-overlap inside ±0.05 is the null: liquidity flows add no return-side edge beyond what price already carries.
- `spx_fwd_rv` is the control: the macro-volatility law is expected to show R² OOS well above 0 for every model; if it does not, the pipeline is broken, not the thesis.
- `yrs IC>0` below ~0.6 means a single regime carries the headline IC — treat as noise.

## Top features by OOS importance

- **ridge|spx**: fed_assets_chg_63 0.09, netliq_chg_63 0.09, m2_cn_chg_252 0.08, gm2_chg_252 0.06, ecb_assets_chg_63 0.06, btc_mom_63 0.05
- **ridge|em_vs_us**: gm2_accel 0.11, term_spread 0.08, credit_z 0.07, m1m2_cn_gap 0.06, gm2_chg_63 0.05, vvix_vix 0.05
- **ridge|btc_vs_spx**: reserves_chg_63 0.14, tga_chg_21 0.08, dxy_z 0.07, btc_mom_63 0.06, netliq_chg_63 0.06, fed_assets_chg_63 0.06
- **ridge|ust10y_chg**: netliq_chg_63 0.17, fed_assets_chg_63 0.14, credit_chg_21 0.07, gm2_accel 0.06, ecb_assets_chg_63 0.06, ust10y_chg_21 0.04
- **ridge|dxy**: btc_mom_63 0.11, vix_z 0.07, ust10y_chg_21 0.06, move_z 0.06, vvix_vix 0.05, netliq_chg_63 0.05
- **ridge|credit**: gm2_chg_63 0.11, fed_assets_chg_63 0.10, gm2_chg_252 0.08, gm2_accel 0.07, netliq_chg_63 0.05, credit_chg_21 0.05
- **ridge|spx_fwd_rv**: vix_z 0.10, vvix_vix 0.10, fed_assets_chg_63 0.10, netliq_chg_63 0.08, netliq_chg_21 0.07, reserves_chg_63 0.05
- **lightgbm|spx**: gm2_chg_252 0.16, m2_us_chg_252 0.09, ecb_assets_chg_63 0.07, dxy_z 0.06, vvix_vix 0.06, m1_us_chg_63 0.06
- **lightgbm|em_vs_us**: gm2_chg_252 0.11, term_spread 0.09, gm2_accel 0.08, boj_assets_chg_63 0.08, credit_z 0.07, vvix_vix 0.06
- **lightgbm|btc_vs_spx**: m1m2_cn_gap 0.11, reserves_chg_63 0.10, m2_cn_chg_252 0.09, boj_assets_chg_63 0.09, netliq_chg_63 0.06, dxy_z 0.05
- **lightgbm|ust10y_chg**: boj_assets_chg_63 0.16, m2_us_chg_252 0.09, ecb_assets_chg_63 0.07, vvix_vix 0.06, term_spread 0.05, dxy_z 0.04
- **lightgbm|dxy**: gm2_chg_252 0.12, m1_us_chg_63 0.07, boj_assets_chg_63 0.07, term_spread 0.07, vvix_vix 0.06, m2_us_chg_252 0.06
- **lightgbm|credit**: vvix_vix 0.14, netliq_chg_21 0.13, reserves_chg_63 0.11, m2_us_chg_252 0.07, credit_chg_21 0.06, term_spread 0.05
- **lightgbm|spx_fwd_rv**: vvix_vix 0.38, reserves_chg_63 0.09, vix_z 0.09, netliq_z 0.06, netliq_chg_21 0.06, boj_assets_chg_63 0.03
- **mlp|spx**: m2_cn_chg_252 0.09, ecb_assets_chg_63 0.06, gm2_chg_252 0.06, term_spread_chg_21 0.05, fed_assets_chg_63 0.05, credit_chg_21 0.04
- **mlp|em_vs_us**: gm2_accel 0.09, m2_cn_chg_252 0.09, term_spread_chg_21 0.07, credit_z 0.06, term_spread 0.06, gm2_chg_252 0.05
- **mlp|btc_vs_spx**: fed_assets_chg_63 0.07, tga_chg_21 0.06, ust10y_chg_21 0.06, credit_chg_21 0.05, credit_z 0.05, m2_us_chg_252 0.05
- **mlp|ust10y_chg**: fed_assets_chg_63 0.06, vix_z 0.06, m1_us_chg_63 0.06, m2_us_chg_252 0.06, rrp_chg_21 0.05, m2_cn_chg_252 0.05
- **mlp|dxy**: fed_assets_chg_63 0.07, ecb_assets_chg_63 0.06, m1_us_chg_63 0.06, term_spread_chg_21 0.05, btc_mom_63 0.05, m2_us_chg_252 0.05
- **mlp|credit**: m2_cn_chg_252 0.06, term_spread_chg_21 0.05, fed_assets_chg_63 0.05, credit_z 0.05, vix_z 0.05, credit_chg_21 0.05
- **mlp|spx_fwd_rv**: vvix_vix 0.07, vix_z 0.06, m2_cn_chg_252 0.06, reserves_chg_63 0.06, move_z 0.05, m1_us_chg_63 0.05

## Latest snapshot

As of 2026-08-21:

| model|target | predicted 21d outcome |
|---|---:|
| ridge|spx | -0.0033 |
| ridge|em_vs_us | -0.0106 |
| ridge|btc_vs_spx | -0.0330 |
| ridge|ust10y_chg | +0.0897 |
| ridge|dxy | +0.0012 |
| ridge|credit | +0.0013 |
| ridge|spx_fwd_rv | +0.1420 |
| lightgbm|spx | +0.0013 |
| lightgbm|em_vs_us | -0.0037 |
| lightgbm|btc_vs_spx | -0.0083 |
| lightgbm|ust10y_chg | +0.0125 |
| lightgbm|dxy | +0.0012 |
| lightgbm|credit | +0.0008 |
| lightgbm|spx_fwd_rv | +0.1310 |
| mlp|spx | +0.0123 |
| mlp|em_vs_us | -0.0038 |
| mlp|btc_vs_spx | +0.0779 |
| mlp|ust10y_chg | +0.0233 |
| mlp|dxy | +0.0018 |
| mlp|credit | +0.0027 |
| mlp|spx_fwd_rv | +0.1247 |

Features used (28): netliq_chg_21, netliq_chg_63, netliq_z, reserves_chg_63, tga_chg_21, rrp_chg_21, fed_assets_chg_63, ecb_assets_chg_63, boj_assets_chg_63, gm2_chg_63, gm2_chg_252, gm2_accel, m2_us_chg_252, m1_us_chg_63, m2_cn_chg_252, m1m2_cn_gap, term_spread, term_spread_chg_21, ust10y_chg_21, move_z, vix_z, vvix_vix, vix_term, credit_chg_21, credit_z, dxy_chg_21, dxy_z, btc_mom_63
