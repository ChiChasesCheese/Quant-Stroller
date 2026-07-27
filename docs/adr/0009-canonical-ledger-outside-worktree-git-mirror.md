# 主账 ledger 住在 worktree 之外,git 里只留派生快照

2026-07-26。延伸 [ADR-0004](0004-experiment-ledger-event-log-not-rdbms.md)(ledger = 不可变事件
日志,不迁 RDBMS)——**写模型一字不改**,改的是**位置**与**类型**。票 `qs-ldg`,spec
`docs/superpowers/specs/2026-07-26-ledger-canonical-location-design.md`。

## 决策

1. **主账(canonical ledger)住在 git worktree 之外**:`$QUANT_LEDGER`,默认 `~/.quant/ledger`。
   一台机器一份,所有 worktree / session 共享;`git clean` 清不掉。
2. **git 里只留派生的单文件快照** `research/ledger_snapshot.parquet`,供**云端只读消费者**
   (web console scoreboard / factor-catalog、docs 站构建——那里没有 `~/`)读取。
   `scripts/refresh_ledger_mirror.py` 刷新。
3. **`LedgerRoot` 类型化「哪本账」**:`canonical()` / `scratch(path)`;裸 `Path` 一律**当 scratch**
   (保守方向)。每行盖 `ledger_scope`。
4. **永不宽松(never-lenient)**:沙盒账的 `family_history` **同时读主账**,所以换个 root 永远
   买不到更便宜的多重检验计费;反向(沙盒搜索计入未来)必须显式 `promote_scratch`。

## 为什么(不是"存储格式"问题)

有人问:ledger 是不是该进数据库?不同 worktree/session 打架、git 混乱。ADR-0004 已论证不迁
RDBMS 且理由仍成立(不可变 parquet-per-run + 原子 rename = 白得的**无锁并行写**;374 行全扫
微秒级;借用的 fornax 不能跑常驻服务)。**但那些痛点是真的,ADR-0004 没覆盖**。

2026-07-24/26 那轮批量跑批是活证据:一轮 197 次过闸,主账只收到 49 条;104 条留在 fornax
`bscratch/`;zz1000 那 33 条写在 `research/logs/`(gitignored scratch)**被 CI runner 的
`git clean` 清光**;而 374 个 parquet 提交在代码仓里。

**决定性的是:这是正确性问题。** `family_history` → `_cumulative_trials` 用 ledger 历史算
**诚实累计 DSR 计费**。ledger 一碎,同 family 的先前试验对未来 run 不可见 → **DSR 静默少记**
——正是 `qs-ctdi` 那类灾难,只不过这次从**存储拓扑**的洞钻进来,不是代码的洞。我们在类型上把它
堵死过一次(`HonestTrials` 只能由 `charge_batch` 铸),却在 `ledger_root: Path` 这个**自由参数**
上敞着(219 个调用点,写法五花八门)。

## 形态取自仓库自己已验证的先例

beads:`dolt` 是 SoT,`research/backlog/tickets.jsonl` 是**给云端构建读的 git 镜像**,
`scripts/refresh_ticket_mirror.sh` 刷新。ledger 完全同构:**仓外 SoT + 仓内派生镜像**。
这也正是 ADR-0004 引用 Man Group ArcticDB 时指出的业界形态(对象存储上的不可变 parquet +
派生视图)——我们**本来就在这个形态里**,只是放错了地方。

## 为什么不是……

- **RDBMS / SQLite / 单可变库**:ADR-0004 已否——会请回写竞争,丢掉无锁并行写。
- **ArcticDB**:为十亿~万亿行设计,我们是 374 行 / 45 KB,差 6~9 个数量级;引入它会**替换写
  模型**换一个依赖,而 backlog 里没有一张性能票。它证明的是**形态**,不是要抄的实现。
- **Dolt**(虽已在 beads 用):可变表 + merge 语义,对可变票据状态是对的工具;append-only
  不可变日志**不需要 merge**,套上去反而丢掉无锁并行写。
- **继续留在 git**:就是 git 混乱和 `git clean` 事故的来源。

## 后果 / 权衡

- **失去**:`git log` 不再直接追溯每行判决的历史(快照是聚合的)。可接受——判决的可追溯性来自
  不可变 `exp_id` 文件本身 + provenance 字段,不是 git 历史。
- **多一步**:发布前要跑 `refresh_ledger_mirror.py`(与 beads 镜像同一约定)。
- **测试必须 hermetic**:never-lenient 跨账读意味着测试会读到开发者真实主账 → `tests/conftest.py`
  加 autouse fixture 把 `$QUANT_LEDGER` 指向 tmp。**这本身是修 bug**:能读开发者家目录的测试套件
  无论如何都是错的。
- **迁移可回滚**:`scripts/migrate_ledger.py` 只**复制**(原文件留盘)+ `git rm --cached`(不删盘)。

## 后续(seam 已留,不在本期)

跨机耐久层:文件不可变且内容定名 → `rsync` 永不冲突、无需 merge。对象存储(R2/S3,零 egress)
是同一 seam 的后续 adapter。
