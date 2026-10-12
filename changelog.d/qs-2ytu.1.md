## 2026-10-12 · podI2 限售解禁回避筛 v2:500 只可部署篮子 REJECT(qs-2ytu.1,#729)

- **研究判决**:`cn_lockup_supply` 在整手可行的 500 只 zz1000 篮子上,超额(筛后 − 不筛)
  Sharpe **0.86 @86 trials**,DSR P=0.35(门槛 1.706)→ **REJECT**,死因 R1;2× 成本 0.668、
  配对执行超额 e2e −0.04%/年(向量 +0.20%)。剂量反应 −0.84 仍单调:机制在,可部署形态死。
  详见 [限售解禁](ideas/cn-lockup-expiry.md) 末节与 `research/pods/podI2_lockup_v2/results_zz1000.json`(#729)。
- **变更**:PM 在 merge train 里把 podI2 的 8 行(4 行 `cn_lockup_supply` @n_trials=86、
  4 行 `cn_ew_bench` 基准)提升进 canonical ledger 并刷新 mirror;`LEGACY_UNCHARGED_PODS`
  因此移除 `podI_lockup_supply`,`_MISSING_FROM_MIRROR` 清掉两条 `cn_lockup_supply` 与全部
  6 条 `cn_ew_bench` 欠账(该检查按 family 粒度判)(#729)。
