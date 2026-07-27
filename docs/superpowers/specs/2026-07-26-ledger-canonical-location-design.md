# Ledger 持久化:主账移出 worktree,git 里只留派生镜像

_2026-07-26. Status: DESIGN → IMPLEMENTING. 票 `qs-ldg`(本 spec 落地),ADR-0009。
延伸 ADR-0004(ledger = 不可变事件日志,不迁 RDBMS)——**写模型一字不改**,改的是**位置**与**类型**。_

## Why(问题不是"存储格式",是"位置 + 类型")

有人问:ledger 是不是该进数据库?不同 worktree / session 会打架、git 会混乱。

**ADR-0004 已经论证过不迁 RDBMS,理由依然成立**:不可变 parquet-per-run + 原子 `os.replace`
= 白得的**无锁并行写**(fornax/本地/多 worktree 各写各的,读者永不见半写文件);358 行全扫是
微秒级;借用的 fornax 不能跑常驻服务。换单个可变库会把这些属性全丢。

但提问者的痛点是**真的**,而且 ADR-0004 没覆盖。2026-07-24/26 那轮批量跑批就是活证据:

| 现象 | 证据 |
| --- | --- |
| 结果散落 | 一轮 197 次过闸,canonical `research/ledger` 只收到 49 条;104 条留在 fornax `bscratch/` |
| **结果丢失** | zz1000 那 33 条写在 `research/logs/`(gitignored scratch),**被 CI runner 的 `git clean` 清光** |
| git 混乱 | **358 个 parquet 提交进代码仓** |

### 🔴 这是正确性问题,不是运维便利

`ledger.family_history` → `_cumulative_trials` 用 ledger 历史算**诚实累计 DSR 计费**。ledger 一碎:

> 同 family 的先前试验对未来 run **不可见** → **DSR 静默少记**

这正是 `qs-ctdi` 那类灾难(静默少记多重检验),只是这次从**存储拓扑**的洞钻进来。我们在类型上
把它堵死过一次(`HonestTrials` 只能由 `charge_batch` 铸),却在 `ledger_root: Path` 这个**自由参数**
上敞着——**219 个调用点**,写成 `LED` / `LEDGER` / `Path("research/ledger")` / `Path(d)` 都有。

### 缺失的领域概念

词汇表里只有「ledger」,但现实里有两种东西共用同一个格式、同一个 `Path` 类型:

- **主账(canonical ledger)**:唯一 SoT + **累计计费基底**,判决数字的归宿
- **沙盒账(scratch ledger)**:一次性跑批的临时目录,可丢弃

类型上无法区分 → run 会静默落在主账之外。**这个 spec 的核心就是把这个区分变成可说、可查、可强制的。**

## 约束(必须同时满足)

1. **写模型不变**:不可变 parquet-per-run + 原子 rename + `union_by_name` 读。无锁并行写是最值钱的
   属性,不能为任何便利牺牲(ADR-0004)。
2. **云端只读消费者不能断**:`web/routers/scoreboard.py`、`factor_catalog.py`、docs 站构建在**云端/CI**
   跑,那里没有 `~/`,只有 git 仓。它们现在读 `research/ledger`。
3. **不引入常驻服务**:fornax 是借用的,不装 DB server(ADR-0003/0004 铁律)。
4. **不新增重依赖**:ArcticDB(BSL,为十亿行设计)对 2.2 MB 的账本是 6~9 个数量级的过度;
   我们**已经**处在它证明的那个形态里(对象存储上的不可变 parquet),只是放错了地方。

## 设计:SoT 在仓外,git 里只留派生镜像

**照抄仓库自己已经验证过的同构方案**——beads:`dolt` 是 SoT,`research/backlog/tickets.jsonl` 是
**git 镜像**(给没有 bd 的云端构建读),`scripts/refresh_ticket_mirror.sh` 刷新。ledger 完全同构:

```
写模型(SoT,仓外)              派生投影(git 内,只读)
~/.quant/ledger/*.parquet   ──►  research/ledger_snapshot.parquet
  不可变 · 无锁并行写 · 原子      单文件 union;云端 web/docs 读它
  $QUANT_LEDGER 可覆盖            scripts/refresh_ledger_mirror.sh 刷新
```

一次解决三件事:worktree 不再各持一份(同机共享一个仓外目录)· git 不再装 358 个数据文件
(变成 1 个派生快照)· `git clean` 再也清不掉主账(它不在仓里)。

### 1. `LedgerRoot`:把「哪本账」变成类型

```python
@final
@dataclass(frozen=True, slots=True)
class LedgerRoot:
    path: Path
    scope: Literal["canonical", "scratch"]

    @classmethod
    def canonical(cls) -> LedgerRoot: ...   # $QUANT_LEDGER,默认 ~/.quant/ledger
    @classmethod
    def scratch(cls, path) -> LedgerRoot: ...  # 显式一次性
```

- **默认即主账**:`run_experiment(ledger_root=...)` 仍收 `Path | LedgerRoot`(兼容 219 个调用点),
  裸 `Path` 按 **scratch** 处理并**记录到行里**——从此「我写到哪本账」在数据里可查,不再靠约定。
- `record()` 往行里盖 `ledger_scope`。

### 2. 永不宽松(never-lenient):沙盒**读主账**,但不**写**主账

诚实计费的唯一铁律是「**绝不宽松**」(`_cumulative_trials` 已有此原则)。两个碎裂方向分别堵:

| 碎裂 | 后果 | 处理 |
| --- | --- | --- |
| 沙盒 run **看不到**主账历史 | 该 run 自己少记 | `family_history(scratch_root)` **同时读主账**,取 never-lenient 合并 → 沙盒跑批也付全额历史罚 |
| 沙盒 run 的搜索**主账不知道** | 未来 run 少记 | 沙盒行带 `ledger_scope="scratch"`;`promote_scratch(src, dst)` 显式把沙盒行**复制**进主账(不可变文件 → 复制天然安全,无 merge) |

**默认严格**:沙盒不会让任何人变宽松;要让沙盒的搜索计入未来,必须显式 promote(一个动作,可审计)。

### 3. 迁移(一次性,可回滚)

`scripts/migrate_ledger.py`:
1. 把 `research/ledger/*.parquet`(358 个)**复制**进 `~/.quant/ledger/`(不删原文件——可回滚)
2. 生成 `research/ledger_snapshot.parquet`(union 快照)
3. `research/ledger/` 加进 `.gitignore`,`git rm --cached` 让它离开索引(**文件留在盘上**)

### 4. 跨机 / 耐久层(seam,先不接外部服务)

本地 ↔ fornax 一致靠**同步不可变文件**——因为文件不可变且内容定名,`rsync` 永不冲突、无需 merge。
`scripts/sync_ledger.sh`(rsync 双向)先满足需求;**对象存储(R2/S3)是同一个 seam 的后续 adapter**
(零 egress、天然匹配"对象存储上的不可变 parquet"这个业界形态),不在本期范围。
**不选 Dolt**:它是可变表 + merge 语义,对 beads 的可变票据状态是对的工具;append-only 不可变
日志不需要 merge,套上去反而丢掉无锁并行写。

## 验收

1. `LedgerRoot.canonical()` 解析 `$QUANT_LEDGER` → 默认 `~/.quant/ledger`;裸 `Path` 视为 scratch 并
   在行里标记 —— 有测试。
2. **never-lenient 跨账读**:沙盒 root 的 `family_history` 计入主账先前试验(测试:主账有 N 次
   同 family 历史 → 沙盒 run 的累计计费 ≥ N,不因换 root 而变宽松)。
3. `promote_scratch` 把沙盒行并入主账,幂等(同 exp_id 不重复计)。
4. 迁移脚本:358 个文件进主账 + 生成 git 快照 + `research/ledger` 离开 git 索引(文件不删)。
5. **云端消费者不断**:`load_ledger` 同时接受「目录(glob parquet)」和「单文件快照」;web
   scoreboard/factor_catalog 走 seam,快照存在时读快照。
6. 全仓 `pytest` + `ruff` + `mypy` 绿;`docsgov` 绿;CONTEXT.md 加词条;ADR-0009 记决策。

## 不做(明确划界)

- 不迁 RDBMS / SQLite / ArcticDB(ADR-0004 + 上文约束 4)
- 不把 scoreboard 物化成 mart(YAGNI,ADR-0004 已判;等三个 dashboard 都在重复 glob 上千文件再说)
- 本期不接 R2/S3(留 seam)
