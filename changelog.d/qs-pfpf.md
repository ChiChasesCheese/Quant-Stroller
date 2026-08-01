## 2026-08-01 · pod 出了判决就必须追得到 ledger:静默漏计费的最后一种形态(qs-pfpf,#623)

- **新增**:`pod_verdicts_without_ledger()`,接进 `quant check-ledger-charges`(新增 `--pods`)。
  `unpromoted_charges`(qs-rl86)抓的是「scratch **目录**里有 canonical 没见过的行」;这条抓的是
  更彻底的一种 —— **压根没写过任何 ledger**。
- **根因比「有人忘了」更结构性**:老 pod 的 results JSON **根本没有 `family` 字段**
  (只有 `label` / `verdict_gates` / `headline_sharpe_5fold_oos`),而 pod 的 ledger 目录是
  gitignored 的(实体在 fornax)。**没有任何东西把 pod 的产出绑到一个 family 上**,所以计费漏了
  也无从发现。判据因此分两段:出了判决**必须声明 family**;声明了却零行 ⇒ FAIL。
- **只依赖已提交文件**,所以这是这一族闸里**唯一在云端 CI 也成立**的一道
  (pod ledger 在 fornax、CI 看不见,但 results JSON 是提交的)。
- **实测抓到 9 个 pod**(5 个未声明 family + 4 个声明了却零行)。存量进
  `LEGACY_UNCHARGED_PODS` 白名单,**只能变短**:已修好却留在名单里的条目会被自身报出来
  (与 `test_legacy_allowlist_only_shrinks` 同一纪律),新增 pod 则立刻红。
- **顺带修好一个陈旧**:这道闸暴露了 git 跟踪的 `research/ledger_snapshot.parquet` **落后 65 行**
  (384 vs 449)。云端 CI 和文档站记分板读的都是它 —— 已用 `scripts/refresh_ledger_mirror.py` 刷新。
