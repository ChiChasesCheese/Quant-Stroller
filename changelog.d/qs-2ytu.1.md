## 2026-10-12 · podI2 限售解禁回避筛 v2:500 只可部署篮子 REJECT(qs-2ytu.1,#729)

- **研究判决**:`cn_lockup_supply` 在整手可行的 500 只 zz1000 篮子上,超额(筛后 − 不筛)
  Sharpe **0.86 @86 trials**,DSR P=0.35(门槛 1.706)→ **REJECT**,死因 R1;2× 成本 0.668、
  配对执行超额 e2e −0.04%/年(向量 +0.20%)。剂量反应 −0.84 仍单调:机制在,可部署形态死。
  详见 [限售解禁](ideas/cn-lockup-expiry.md) 末节与 `research/pods/podI2_lockup_v2/results_zz1000.json`(#729)。
- **变更**:`quant.experiment.ledger.LEGACY_UNCHARGED_PODS` 临时登记 `podI2_lockup_v2`
  —— 不是历史欠账,而是 fleet pod 的 trial 行在 fornax scratch ledger 等 PM 在 merge train
  里提升;提升的同一提交里移除该条目(#729)。
