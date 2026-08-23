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
- **新增(前端转向)**:判决出来后 `/reports/macroflow` 重排为「现状在前、模型在后」——
  新增 `quant.macroflow.state` 与 `/api/reports/macroflow/state`:14 个 gauge 分四组
  (流动性水位/货币存量/融资条件/市场压力),每个带**三年滚动百分位**与「宽松/收紧」方向
  (由 `up_is_easier` 声明,TGA 上升=收紧、VIX 下降=宽松),外加**已实现流向**表
  (EM vs 美国 / 信用 vs 久期 / 加密 vs 股票 / 股票 vs 美元的 1/3/12 个月相对收益)。
  相对收益不是流向的代理,它就是边际资金已做出的选择、按价格结算。模型矩阵降到页尾
  并挂判决横幅。**这一节不预测,只描述。**(#709)
- **新增(死因分析)**:回答「为什么打不赢 SPX」——(a) 样本内就没信号:28 特征拟合 283 个
  独立观测的噪声地板 R²≈0.099,ridge 实测 +0.127,而对照 `spx_fwd_rv` +0.412;
  (b) Fundamental Law 反解要 IR 0.58 需持续 IC 0.169,而 283 观测下 IC 的 2σ 上界仅 0.12
  ——需求高于可测上界;(c) Goyal-Welch/Campbell-Thompson/组合预测/长视野/波动率缩放
  五条文献修法全试,长视野 R²_GW 转正但 IC 全程为负(是校准不是排序);(d) 唯一未排除的
  维度是 **breadth 不是特征数**——6 资产迷你截面 rank-IC +0.118、等风险多空 0.39,
  仍在门槛下,扩到 fornax 面板才有余量(票 qs-5acp)。详见 `research/macroflow/README.md`(#709)
- **修复**:`flow_state` 的变化窗口按**工作日**而非**打印次数**——月频 M2 上按 252 个打印
  回看等于回看 21 年,曾渲染出「美国 M2 252 日 +16,642」(基数 23,155);修后 +799.9 = +3.5% yoy(#709)
