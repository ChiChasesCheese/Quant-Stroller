## 2026-08-23 · macroflow:全球流动性/资金流数据轴 + 轻量 ML 可预测性体检(#709)

- **新增**:`quant.data.macro` 上长出**全球流动性轴**——32 个免费无 key 序列进 catalog
  (Fed 资产负债表 WALCL/TGA/RRP/储备、美欧中日 M1-M2、ECB/BoJ 资产、SOFR/EFFR/IORB/SONIA/ECB DFR、
  HY/IG OAS、MOVE、稳定币总市值、OKX 合约 OI/成交、Polymarket 下次 FOMC 降息概率拼接序列)。
  新 `MacroSource`:DBnomics(ECB BSI / IMF IFS)、Eastmoney(中国 M0/M1/M2 全史 2008→)、
  DefiLlama、OKX rubik、Polymarket;`FredCsvMacroSource` 接进默认复合链。契约
  `config/data_contracts/macro_flow.yaml`。此前这根轴在仓内**完全为零**。
- **变更(PIT 契约)**:`MacroSeries` 新增 `freq` / `pub_lag_bdays` / `group` / `country`;
  `macro_pit_panel(lags=)` 支持**按列发布滞后**,`MacroProvider` 默认从 catalog 读。月频 M2
  此前与日频利率同用 1 个工作日滞后 = 隐性前视,现按各自发布节奏(M2 20 bd、NBS 25 bd 等)对齐。
- **新增**:`quant.macroflow` —— 40 个因果特征(净流动性、全球 M2 折美元、SOFR−IORB、
  信用/波动 z、稳定币与 OI 变化、预测市场)、7 个前瞻目标、ridge/LightGBM/小 MLP 三模型
  统一 `fit_predict` 缝、滚动年块 OOS(purge=horizon)、CLI `quant macroflow refresh|train|report`、
  web `/reports/macroflow` 监测页(60 秒轮询)。
- **判决(REJECT 是交付物)**:21 组(3 模型 × 7 目标)滚动 OOS,2003→2026,15 个 OOS 年 ——
  七个收益类目标 R² 全负、IC 非重叠全在 ±0.11 内;闸门 e2e(`research/macroflow_gate_e2e.py`,
  family `macroflow_ml_timing`,n_trials=21)**12/12 REJECT 且每条腿都跑输自己的买入持有**
  (SPX 0.58/0.52/0.38 vs BH 0.73)。唯一稳的是非可交易对照 `spx_fwd_rv`(IC +0.29~+0.40,
  80~100% 年份同号)——**第四次独立复现「宏观 = 跨市场波动率定律,不是收益择时信号」**,
  这次用的是一整根全新的流动性数据轴。细节见 `research/macroflow/report.md`(#709)。
- **修复**:Yahoo `^TNX`/`^IRX` 现在直接打印百分数(4.72),旧的 ×10 换算(`yahoo_scale=0.1`)
  在 EODHD 订阅到期后把 0.47 写进了 UST10Y/30Y/3M 的 2026-07 尾部;scale 改 1.0、污染行清除、
  尾部重拉。
- **修复**:macOS 上 LightGBM 与 torch 各带一份 libomp,同进程内 LightGBM fit 之后再 fit MLP
  会死锁(整轮训练 >10 分钟无输出,而单独一次 MLP fit 只要 0.08 秒);CPU 路径固定
  `torch.set_num_threads(1)`,复现测试 `tests/macro/test_macroflow_openmp.py` 从 120 秒超时转为 3.9 秒通过。
