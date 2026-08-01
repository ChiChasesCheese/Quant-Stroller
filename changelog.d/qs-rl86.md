## 2026-08-01 · 未提升的计费从静默变成红灯(qs-rl86,#619)

- **新增**:`quant.experiment.ledger.unpromoted_charges()` + CLI `quant check-ledger-charges` ——
  扫描 scratch/pod ledger,报出 canonical **从未见过**的行,退出码 1。
- **为什么不是「让计费自动落 canonical」**:`promote_scratch` 的显式性是**刻意**的
  (`family_history` 文档明写「绝不隐式」),而且 scratch 读取时已经会合并 canonical ——
  少收费的洞是**单向**的。坏的不是这个设计,是**漏做它不产生任何信号**:pod H 的 45 次搜索
  只活在 pod 私有 ledger 里,后来者读到 `prior=0`,拿到一个建立在过低闸上的正常 PASS。
  收费太多是吵闹的(什么都过不了,你会去查),收费太少是静默的 —— 所以修法是把遗漏变成
  CI 抓得到的东西,而不是推翻一个可审计的决定。
- **实测**:在 fornax(pod 真正执行的机器)上 shadow 运行,立刻抓到第二个真实案例 ——
  `podC_relief_rotation` **12 行未提升**(family `relief_gated_rotation`)。核查后
  (Sharpe +0.733~+0.789、全 REJECT、无爆仓行)提升入账,该 family 累计试验 0 → **120**,
  闸门基准从 ~0.17 抬到 **0.824**(n_obs≈2500),最好的一行 0.789 **仍然 REJECT**。
- **作用域说明**(写进 CLI docstring):它只看得见**运行所在机器**上的 ledger。pod 在 fornax
  执行,所以那里才是它发挥作用的地方;云端 CI 只看得到已提交的部分。
