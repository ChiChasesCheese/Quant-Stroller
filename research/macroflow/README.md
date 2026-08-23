# macroflow — 全球流动性 / 资金流的 ML 可预测性体检(2026-08-23)

设计:`docs/superpowers/specs/2026-08-23-macroflow-global-liquidity-ml-design.md`。
判决摘要在本目录 `report.md`(由 `quant macroflow report` 生成);数字快照 `latest.json`(本地 CPU 跑)
与 `fornax_gpu_metrics.json`(fornax 4×RTX 3090 复跑)。

## 问题

「能不能用机器学习预测全球资金的流向与异动?」把央行资产负债表、四国货币量、融资利率、
跨市场波动与信用、链上稳定币、衍生品持仓、预测市场揉成一个日频面板,预测 21 个交易日后
的「钱去了哪儿」。

## 做法(预注册,跑前写死)

- **特征 40 个**,全部是变化率或滚动 z,不用水平值(水平值会让模型靠日历"预测")。
  分七组:liquidity / money / funding / rates_credit_vol / dollar / crypto / prediction。
- **目标 7 个**,前瞻 21 日:`spx`、`em_vs_us`(EEM−SPX)、`btc_vs_spx`、`ust10y_chg`、
  `dxy`、`credit`(HYG−LQD),外加 **`spx_fwd_rv`(前瞻实现波动)作为对照**。
- **模型 3 个**:ridge(闭式)、LightGBM(深度≤3)、2×64 MLP(早停)。
- **协议**:年块滚动 OOS,训练窗逐年扩展且 ≥8 年,purge = horizon(21 行),特征标准化只用
  训练段统计量。**honest n_trials = 3 × 7 = 21**。
- **PIT**:每个序列按 catalog 的 `pub_lag_bdays` 对齐(月频 M2 = 20 个工作日,不是 1 个)。

## 结果

样本 2003-01-02 → 2026-08-21(5947 天),15 个 OOS 年。

**收益侧全灭。** 六个可交易收益目标 + 债券收益率变化,三个模型的 OOS R² **全为负**,
IC(非重叠)全部落在 ±0.11 内,逐年 IC>0 的比例多在 0.4~0.6(掷硬币)。

**闸门判决 12/12 REJECT**(`research/macroflow_gate_e2e.py`,family `macroflow_ml_timing`,
n_trials=21),而且**没有一条 ML 择时腿打得过自己的买入持有对照**:

| 腿 | SPX | EEM | BTC |
|---|---|---|---|
| buy_hold(对照) | +0.73 | +0.34 | +0.59 |
| ridge | +0.58 | +0.16 | +0.01 |
| lightgbm | +0.52 | +0.09 | −0.04 |
| mlp | +0.38 | −0.04 | +0.02 |

**唯一活着的是非可交易对照 `spx_fwd_rv`**:ridge IC +0.395、逐年 100% 为正;lightgbm +0.296/87%;
mlp +0.303/80%。这是**第四次独立复现**「宏观状态 = 跨市场*波动率*定律,不是收益择时信号」
(前三次见 `research/macro_indicators.md`、VRP 系列、CN VRP overlay),区别在于这次用的是一整根
**全新的流动性数据轴**(Fed 净流动性、四国 M2、SOFR−IORB、稳定币、预测市场),而不是原来的
VIX/曲线/信用三件套 —— 换了证据源,结论不动。

**跨硬件稳健性**:fornax 4×RTX 3090 复跑,ridge/LightGBM 逐位一致,MLP 因 CUDA 非确定性差 ≤0.01。

## 一个不作数的观察

ridge 在 `btc_vs_spx` 上 IC +0.107 / 非重叠 +0.105,方向一致;但 R² −15.5(预测幅度完全失控)、
逐年只有 60% 为正,且过闸后 Sharpe +0.01(买入持有 +0.59)。按预注册判据这是噪声,记在这里
只为防止将来有人重新"发现"它。

## 沉淀下来的资产(即便判决是 REJECT)

- 32 个免费无 key 的宏观序列进 `market_data/macro`,契约 `config/data_contracts/macro_flow.yaml`;
- `macro_pit_panel(lags=)` 按列发布滞后 —— 修掉了月频宏观按日频滞后对齐的隐性前视;
- `/reports/macroflow` 监测页,60 秒轮询;
- 两个真 bug:Yahoo `^TNX` 量纲(0.47 vs 4.7 写进过 UST 尾部)、LightGBM×torch 的 OpenMP 死锁。

## 复现

```bash
uv run quant macroflow refresh          # 补数(幂等)
uv run quant macroflow train            # 滚动 OOS + 发布快照
uv run quant macroflow report           # → research/macroflow/report.md
uv run python research/macroflow_gate_e2e.py   # → ledger 判决
```
