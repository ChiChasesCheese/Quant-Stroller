## 2026-08-24 · 学习器接缝上移 + CPCV 首次有真实调用方 + uniqueness 权重(#711)

- **变更(接缝上移)**:监督学习器接缝 `fit_predict(spec, xtr, ytr, xte, names)` 从
  `quant.macroflow.model`(私有)上移到 **`quant.model.learners`**(公共);macroflow 留 re-export。
  理由:qs-5acp 截面版要同一批学习器,私有副本 = 第二套实现。深化两处:新增 **`pcr` / `pls`**
  两个 kind(k/n 病的对症药——28 特征 / 283 独立观测的噪声地板 R²≈0.10,降维是唯一直接减 k 的手段);
  所有 kind 接受 **`sample_weight`**(ridge 加权正规方程、PCR/PLS 加权分量回归、LightGBM `weight=`、
  MLP 加权 MSE),权重归一到均值 1 使均匀权重逐位等于无权重拟合。
- **新增** `quant.model.weights.uniqueness_weights(index, horizon)`:de Prado 平均唯一度。h 日前瞻标签
  在日频行上每个被 ~h 行共享,等权拟合把有效样本量高估 ~h 倍;权重 = 标签存活期内 1/并发数 的均值,
  非重叠为 1、完全重叠 ≈1/h、边缘更高。在营业日日历上计数(不是行位置),按 h 抽稀的行拿回权重 1。
- **新增** `quant.experiment.cpcv_learn.cpcv_predict`:**`combinatorial_purged_split` /
  `reconstruct_cpcv_paths` 在 `src/` 里的第一个真实调用方**(此前只被导出、无人调用)。一次调用在
  每个 C(N,k) purged/embargo split 上拟合学习器,拼回 C(N−1,k−1) 条完整 OOS 路径,IC/R² 成为
  跨路径分布而非单一数字;`cpcv_pbo_from_predictions` 把各学习器的 sign(pred)×fwd 喂给既有
  `cpcv_pbo` 得到跨模型 PBO。放在 `experiment` 而非 `model`(评估机器;import-linter 允许
  experiment→model,9 条契约全 KEPT)。
- **变更**:`quant macroflow train` 默认 **`--protocol cpcv`**(含 uniqueness 权重、路径分布、PBO);
  `--protocol yearly` 保留作与已发布快照的对照。metrics 新增 `n_paths / ic_path_min / ic_path_max /
  ic_path_std / ic_paths_positive` 与 `pbo`,报告与 CLI 同步显示。
- **修复**:MLP 早停在 holdout 权重质量为零时会把 val loss 卡在 0、首个 epoch 即"最优"、20 轮后停在
  初始状态(用零权重排除某段样本时必现);现无 holdout 质量则训满预算。
- **判据先写死**:ML 框架"够不够用"用三件主流缺件实测——降维(PCR k=2 把 R² 从 −0.307 拉到 −0.064,
  消掉 80% 过拟合但 IC 未转正)、非重叠训练(IC −0.059→+0.012,说明旧负值部分是重叠标签的方法学噪声)、
  5 种子集成(无改善)——**三件均不改判决**,瓶颈是数据不是机器;本轮只做"把已付出的能力接上"。
