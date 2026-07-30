## 2026-07-29 · 研究判决终于写进 canonical ledger + 补上缺失的基线取数入口 (qs-z9pd,qs-q3dn,#607)

- **修复**:ADR-0009 把 ledger 搬出了 git 工作树,理由写得很清楚 —— 累计多重检验计费
  (`family_history`)就是从那份历史推出来的,**账本碎片化 = 静默少收费**。但迁移只改了库,
  **没改调用点**:81 个 `research/*.py` 仍硬编码 `LEDGER = Path("research/ledger")`,于是每次研究
  运行又把判决写回 per-worktree 的 gitignored 目录,把 ADR 治好的病重新种回去 —— 判决随 worktree
  被删而消失(本仓一度积压 ~142 个 worktree),worktree A 的判决对 worktree B 不可见(跨 worktree
  少收费),于是 canonical 那 384 行其实是**旧快照**:它既没有 `oos_n_bars` 也几乎没有 `ts_n_obs`,
  而这两列是后来才加的,即近期研究一行都没落进 SoT。全部改为 `LedgerRoot.canonical()`
  (`os.environ` 兜底的 smoke 账本作为显式沙箱保留),并加 CI 守卫
  `tests/experiment/test_research_writes_canonical_ledger.py` 防回退。

- **新增**:`quant.data.provision.baseline_close_panel(*, provision=True)` —— 读 bars 基线的
  **单一入口**。committed 基线 `market_data/us/stock` 于 2026-07-11 退役,而 **24 个脚本手抄了
  逐字节相同的两行读盘循环**,路径一搬就集体 `FileNotFoundError`(已实测 fornax 上该目录同样不
  存在),它们再也无法重跑以复现自己的 ledger 行。主线上的两个脚本已切换,其余 23 个列在
  qs-q3dn。**重复一个常量是麻烦,重复一个取数循环是一队脚本一起腐烂。**
