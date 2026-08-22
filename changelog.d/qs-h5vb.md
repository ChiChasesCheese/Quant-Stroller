## 2026-08-21 · 因子 id 成为 catalog 与 ledger 的共同主键(qs-h5vb,#TBD)

- **新增**:`run_experiment(..., factor_ids=[...])` —— 这次实验由哪些 catalog 因子构成,
  原样落进 ledger 行(原生 parquet list 列;老行在 `union_by_name` 下读 NULL,已验证可往返)。
  穿四层:`run_experiment → precompute_experiment → PrecomputedExperiment.factor_ids →
  finish_experiment → ledger_row`。起因:`join_ledger_status` 早就存在且线上实时 join,
  但 ledger 按实验家族命名(`aj_pv_mom_norm`)、catalog 按机制命名(`accel+cci`),
  **136 个 family 与 6454 个 catalog 键只交 9 个** —— 缺的不是接线,是共同主键。(#TBD)
- **新增**:`catalog.join_ledger_status` 先按 `factor_ids` 展开匹配,再回落到 family/id 拼写
  (含 `vault_` 前缀)。建在**同一个** pool 与同一个 `n_runs` 基底上,所以候选池注入规则
  (qs-e1nu.23)与 UNDECLARED 语义是继承的,不是重写的 —— 39 个既有 catalog 测试是证人。
  第三个切片抓到真 bug:`explode` 给每个子行保留源行标签,一个 run 声明两个 id 就产生两行
  同标签,`idxmax/.loc` 回两行、`float()` 炸;`reset_index` 后每个 (run, factor) 行各有地址。(#TBD)
- **新增**:三个活生产者接通 —— `gate_vault_factor`(它一直知道 id,早就写进 StrategyMeta,
  只是没递给 ledger;`screen_pool` 经 `**experiment_kwargs` 免费继承)、`run_queue`
  (`alpha.name` 即 `spec.name` 即 catalog id;`content_id()` 是实验哈希,刻意不用)。
  其余 `run_experiment` 调用方(promotion/search/commands)闸的是策略,没有单一因子可命名,
  留空即诚实,不是遗漏。(#TBD)
- **新增**:`ledger.backfill_factor_ids(root)` —— 一次性迁移。58 个 `vault_*` 历史行的 id
  由生产者编码在 `exp_id`(`<prefix>_<market>_<recipe id>`,screen.py:162),去两个 token
  即得,是**恢复**不是猜测;其余 401 个策略行留空。不覆盖生产者已写的 stamp、幂等、
  每次改写走 `record()` 的原子 `os.replace` 并保留 `ledger_scope`。`pd.NA`(真实遗留形态,
  `record()` 种的 fixture 从不产生)按缺失处理。(#TBD)
- **实测(如实)**:在真实 snapshot 副本上干跑,58/459 行盖章,catalog 非 untested 数
  **270 → 270**。**+0 是陈述不是隐藏**:48 个能解析到 catalog 的 id 早已被 `vault_` 前缀回落
  匹配到了。迁移的价值是把主键变成显式数据,而不是 join 必须一直记得的命名约定。
  另:「2271 全 untested」的观察是 **没装 `--extra alphas`** 的环境假象(ta/tsfresh/alpha101/191
  未枚举)+ 快照本就不持久化判决;装上后基线即 270/1753。(#TBD)
