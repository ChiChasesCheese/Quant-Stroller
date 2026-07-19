# Beads(bd)backlog 编排实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把全部开放票(P0-P2,52 张)迁入 beads(bd),beads 成为开放票唯一事实来源;markdown 降级叙事档案;scout 洞见落点改 bd;纪律与 docs 同步改写。

**Architecture:** 三库边界——beads 管开放状态/认领/依赖,ledger 管判决数字,backlog md 管叙事(spec §2)。同步:本地 Dolt 嵌入库为权威,跨机走 `bd dolt push/pull`(`refs/dolt/data`),committed `issues.jsonl` 为审计镜像。唯一代码改动 = `quant.scout.backlog` 新增 `file_ticket`(bd 优先,bd 缺席回落 legacy md 通道)。

**Tech Stack:** beads v1.1.0+(brew),Python 3.11(仅 scout adapter),pytest(零网络零真 bd:runner 注入)。

**Spec:** `docs/superpowers/specs/2026-07-13-beads-backlog-orchestration-design.md`

## Global Constraints

- `bd init` 必须带 `--skip-agents`(AGENTS.md 是跨工具 bootstrap 指针,不许覆写)。
- P3/冻结票不迁(spec §3);研究票判决数字事实来源仍是 ledger。
- 测试零网络、零真 bd 二进制(runner 注入 + `shutil.which` monkeypatch)。
- mypy strict / ruff / 全量 pytest / `mkdocs build --strict` 全绿后才可合并。
- 本计划 md 文件自身的 `- [ ]` 是执行进度勾选,不是任务票(不违反"禁止 md TODO"新纪律——那条只约束 backlog 票据)。
- bd 具体 flag 拼写以 `bd <cmd> --help` 实测为准;下文命令按官方 README 书写,**字段映射表(spec §3)是规范,flag 拼写不是**——实测不同则用实测拼写并在 PR 描述记一行。

---

### Task 1: 安装 beads 并初始化仓库

**Files:**
- Modify: `.gitignore`(追加 bd 本地库路径)
- Create: `.beads/`(bd init 生成;哪些文件 commit 以 init 实际输出为准——Dolt 库目录 gitignore,配置/导出物 commit)

**Interfaces:**
- Produces: 可用的 `bd` CLI + 已初始化的 `.beads/`;后续所有 Task 依赖。

- [ ] **Step 1: 安装**

```bash
brew install beads && bd --version
```
Expected: 版本号 ≥ 1.1.0。brew 无此包则用官方脚本:`curl -fsSL https://raw.githubusercontent.com/gastownhall/beads/main/scripts/install.sh | bash`。

- [ ] **Step 2: 初始化(在 worktree 仓库根)**

```bash
bd init --skip-agents && git status --short
```
Expected: 生成 `.beads/`;`git status` 显示新文件。检查 AGENTS.md **未被改动**(`git diff AGENTS.md` 为空)。

- [ ] **Step 3: 划分 commit/ignore 边界**

`git status` 逐项判断:Dolt 数据目录(`.beads/embeddeddolt/` 或类似)→ `.gitignore`;`bd init` 生成的小配置文件 → commit。运行 `bd create "bd 冒烟票" -p 2 && bd list` 确认读写正常,然后 `bd close <id> "冒烟通过"`。

- [ ] **Step 4: Commit**

```bash
git add .gitignore .beads/ && git commit -m "chore(beads): bd init --skip-agents + ignore 边界"
```

### Task 2: 迁移 P0(5 张)+ 依赖边

**Files:**
- 无代码;写入 bd 库。内容来源:`research/backlog/PRIORITIES.md` P0 表 + 各模块文件对应条目。

**Interfaces:**
- Produces: 5 张 P0 票,ID 记入迁移对照表(Task 6 的 PRIORITIES 指针页要引用)。

- [ ] **Step 1: 逐张创建(AC/数据依赖/md 锚点进 description)**

```bash
bd create "CN 商品期货 carry 二轮(9999 前推/OI 远月斜率/tranche 化,禁参数扫描凑闸)" -p 0 \
  -d "验收: DSR≥0.95 且 OOS Sharpe≥0.5 net。数据: fornax cn_futures(crossasset 已接)。三条预注册路径见叙事档案。
叙事档案: research/backlog/strategy-research.md 「CN 商品期货 carry 二轮」
family: cn_commodity_carry(ledger cnfut*)" \
  --label module:strategy-research --label type:research --label family:cn_commodity_carry
```
其余 4 张同构(IF/IC 期指对冲腿、契约 timezone、video-insights 膨胀 bug、CN PEAD 硬化),标题/验收/锚点逐字从 PRIORITIES.md P0 表抄录;工程票用 `--label type:eng`、不带 family。

- [ ] **Step 2: PEAD 票标记已认领**

```bash
bd update <pead-id> --claim && bd update <pead-id> --assignee "PR#187"
```
(`--claim` 与 `--assignee` 组合以 `bd update --help` 实测为准;目标状态 = in_progress + assignee 可见 PR#187。)

- [ ] **Step 3: 验证 ready 语义**

```bash
bd ready --json
```
Expected: 恰好 4 张 P0(PEAD 因 claimed 不在);字段含 priority/labels。

- [ ] **Step 4: 导出镜像并 commit**

```bash
bd list --json > /dev/null && git add .beads/ && git commit -m "chore(beads): 迁移 P0 五张 + PEAD claim→PR#187"
```
(JSONL 导出物若由 bd 自动维护则直接 add;否则用 `bd --help` 查导出命令,Task 7 统一处理。)

### Task 3: 迁移 P1(10 张)

**Files:** 同 Task 2,内容来源 PRIORITIES.md P1 节。

- [ ] **Step 1:** 10 张逐条 `bd create -p 1`,label 按票面模块;「基线篮子扩容」迁入即 claim→`PR#204`。industry_pit 与 is_st 合为一张(票面本就同条)。
- [ ] **Step 2:** `bd ready --json | grep -c '"priority": 1'`(或等价 jq)Expected: 9(扩篮子 claimed 除外)。
- [ ] **Step 3:** Commit:`git add .beads/ && git commit -m "chore(beads): 迁移 P1 十张"`。

### Task 4: 迁移 P2(约 37 张)+ 依赖边

**Files:** 同 Task 2,内容来源 PRIORITIES.md P2 节 + 各模块文件原条目(AC 细节)。

- [ ] **Step 1:** 按模块批量 `bd create -p 2`;条件票(label concurrency、data-lab 三 follow-up 等)在 description 首行写明触发条件。
- [ ] **Step 2: 依赖边显式化**

```bash
bd dep add <慢快分层-id> <R2-intraday-id>        # 慢快分层 blocked by R2
bd dep add <宽截面复跑-id> <扩篮子-id>            # 若相关票存在
bd dep add <maker-taker-id> <limit-order路径-id>  # 票面写明的 gated 关系逐条建
```
Expected: `bd ready` 不再列出被阻塞票;`bd show <慢快分层-id>` 显示 blocker。

- [ ] **Step 3:** 总量核对:`bd list --json` 计数 ≈ 52(±合并票口径差,与迁移对照表一致即可);commit。

### Task 5: scout 洞见落点改 bd(TDD,唯一代码改动)

**Files:**
- Modify: `src/quant/scout/backlog.py`
- Test: `tests/scout/test_scout_backlog_ticket.py`(新)

**Interfaces:**
- Consumes: 既有 `append_backlog_entry(module, *, title, body, source, date, root=None) -> Path`(保留,作 fallback)。
- Produces: `file_ticket(module, *, title, body, source, date, runner=None, root=None) -> str`——bd 可用时建票返回 ticket id;不可用时回落 `append_backlog_entry` 返回 `str(path)`。`runner: Callable[[list[str]], str]` 注入 bd 调用。

- [ ] **Step 1: 写失败测试**

```python
"""tests/scout/test_scout_backlog_ticket.py"""
from pathlib import Path

import pytest

from quant.scout.backlog import file_ticket


def test_files_ticket_via_bd_runner() -> None:
    calls: list[list[str]] = []

    def runner(args: list[str]) -> str:
        calls.append(args)
        if args[0] == "list":
            return "[]"  # 无同名票
        return "bd-a1b2"  # create 返回 id

    tid = file_ticket(
        "data", title="X 数据轴", body="机制一句话", source="arXiv:1", date="2026-07-13", runner=runner
    )
    assert tid == "bd-a1b2"
    create = next(c for c in calls if c[0] == "create")
    assert "X 数据轴" in create[1]
    assert "--label" in create and "module:data" in create
    assert any("research/backlog/data.md" in a for a in create)  # 叙事锚点进 description


def test_idempotent_by_title() -> None:
    def runner(args: list[str]) -> str:
        if args[0] == "list":
            return '[{"title": "X 数据轴", "id": "bd-old1"}]'
        raise AssertionError("已存在同名票时不得 create")

    tid = file_ticket(
        "data", title="X 数据轴", body="b", source="s", date="2026-07-13", runner=runner
    )
    assert tid == "bd-old1"


def test_falls_back_to_markdown_without_bd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("quant.scout.backlog.shutil.which", lambda _: None)
    out = file_ticket(
        "data", title="Y 轴", body="b", source="s", date="2026-07-13", root=tmp_path
    )
    text = (tmp_path / "data.md").read_text()
    assert "Y 轴" in text and "bd 不可用" in text
    assert out == str(tmp_path / "data.md")


def test_unknown_module_rejected() -> None:
    with pytest.raises(ValueError):
        file_ticket("nope", title="t", body="b", source="s", date="2026-07-13", runner=lambda a: "[]")
```

- [ ] **Step 2:** `uv run pytest tests/scout/test_scout_backlog_ticket.py -v` Expected: FAIL(`ImportError: file_ticket`)。

- [ ] **Step 3: 最小实现(追加到 backlog.py)**

```python
import json
import shutil
import subprocess
from collections.abc import Callable

Runner = Callable[[list[str]], str]


def _bd_runner(args: list[str]) -> str:
    proc = subprocess.run(["bd", *args], capture_output=True, text=True, check=True)
    return proc.stdout.strip()


def file_ticket(
    module: str,
    *,
    title: str,
    body: str,
    source: str,
    date: str,
    runner: Runner | None = None,
    root: Path | None = None,
) -> str:
    """Scout 洞见 → beads ticket(bd 缺席时回落 legacy markdown 通道,绝不丢线索)。"""
    if module not in BACKLOG_MODULES:
        raise ValueError(f"unknown backlog module {module!r}; expected one of {BACKLOG_MODULES}")
    if runner is None:
        if shutil.which("bd") is None:
            path = append_backlog_entry(
                module,
                title=title,
                body=f"{body}(bd 不可用,经 legacy md 通道落账,待迁)",
                source=source,
                date=date,
                root=root,
            )
            return str(path)
        runner = _bd_runner
    existing = json.loads(runner(["list", "--json"]) or "[]")
    for row in existing:
        if row.get("title") == title:
            return str(row.get("id", ""))
    desc = (
        f"{body}\n\n来源: {source}({_ORIGIN_TAG} · {date})\n"
        f"叙事档案: research/backlog/{module}.md"
    )
    return runner(
        [
            "create",
            title,
            "-p",
            "2",
            "-d",
            desc,
            "--label",
            f"module:{module}",
            "--label",
            "type:research",
        ]
    )
```

- [ ] **Step 4:** `uv run pytest tests/scout/test_scout_backlog_ticket.py -v` Expected: 4 PASS。既有套件回归:`uv run pytest tests/scout/test_scout_video.py -q`。
- [ ] **Step 5:** `uv run mypy src/quant/scout/backlog.py && uv run ruff check src/quant/scout tests/scout/test_scout_backlog_ticket.py && uv run ruff format src/quant/scout/backlog.py tests/scout/test_scout_backlog_ticket.py`
- [ ] **Step 6:** Commit:`git add src/quant/scout/backlog.py tests/scout/test_scout_backlog_ticket.py && git commit -m "feat(scout): 洞见落点 file_ticket → beads(bd 缺席回落 md,幂等按标题)"`

### Task 6: docs 与纪律改写

**Files:**
- Modify: `CLAUDE.md`(Commands 加 bd 段;多 session 协作纪律段改写)
- Modify: `CONTEXT.md`(ticket/claim/ready 三词,格式循既有条目)
- Modify: `research/BACKLOG.md`、`research/backlog/README.md`(三库边界表 + 新接活流程)
- Modify: `research/backlog/PRIORITIES.md`(退役为指针:开放票看 `bd ready`,正文改为 2026-07-13 迁移基线快照 + 迁移对照表)
- Modify: 9 个 `research/backlog/*.md` 模块文件顶部加横幅一行:「开放票已迁 beads(2026-07-13);本文件此后只存叙事/判决,禁增 `- [ ]`」
- Modify: `docs/concepts/domain-model.md`(核心对象地图补一句 beads 位置)、`docs/work-in-flight.md`(约定段)
- 检查: `mkdocs_hooks/live_research.py` 的 PRIORITIES 标题改「迁移基线快照(2026-07-13)」

- [ ] **Step 1:** 按上列逐文件编辑;CLAUDE.md 的 bd 五条纪律逐字用 spec §5 文本。
- [ ] **Step 2:** `uv run --extra docs mkdocs build --strict` Expected: 绿。
- [ ] **Step 3:** Commit:`git commit -m "docs(beads): 纪律五条 + 三库边界 + PRIORITIES 退役为迁移基线快照"`

### Task 7: 同步链路验证 + 首批 dogfood 票

**Files:** 无;bd 库 + 远端 ref。

- [ ] **Step 1: 镜像导出**:`bd --help` 查导出命令(官方 `.beads/issues.jsonl` 为导出物);确保最新后 `git add .beads/issues.jsonl && git commit -m "chore(beads): issues.jsonl 审计镜像"`。
- [ ] **Step 2: 权威通道**:`bd dolt push` Expected: 成功;`git ls-remote origin 'refs/dolt/*'` 可见 `refs/dolt/data`。
- [ ] **Step 3: 首批 dogfood 票(把 spec 的两个未知数变成票)**

```bash
bd create "fornax 装 bd + dolt pull 往返实测" -p 1 --label module:data --label type:eng \
  -d "验收: fornax 上 bd list 与本地一致(spec §8.3)。铁律: 只装用户空间(~/workspace/zc),不碰系统。"
bd create "云 session 实测 refs/dolt/data 推拉可达性" -p 1 --label module:data --label type:eng \
  -d "验收: 判决(可达/被代理拦)记回本票并 close;若被拦启用 spec §4 降级路径(云读 issues.jsonl 镜像)。"
bd create "beads-ui 选型试用(npx beads-ui start)" -p 2 --label module:web --label type:eng \
  -d "验收: 本地 kanban 可视 52 张票;记录是否满足监工需求,不满足再评 bd-board/beads-web。"
```

- [ ] **Step 4:** `bd ready` 确认新票就位;commit 镜像。

### Task 8: 全量验证 + PR + 合并

- [ ] **Step 1:** `uv run pytest`(全量)+ `uv run mypy src` + `uv run ruff check .` Expected: 全绿。
- [ ] **Step 2:** `git push -u origin <branch>`;`gh pr create` 标题 `feat(backlog): beads(bd) 开放票编排——迁移 52 张 + scout 落点 + 纪律改写`,正文引用 spec/plan 路径 + 验收清单逐条勾。
- [ ] **Step 3:** CI 全绿后 squash+merge(混合 PR,循 2026-07-10 合并纪律;合并前 `git fetch` 查 main 无同功能实现)。
- [ ] **Step 4:** 合并后在 bd 里 close 迁移票自身?——迁移不立自票,PR 即记录;`bd dolt push` 最终一次。

## Self-Review 记录

- Spec 覆盖:§2 三库边界→Task 6;§3 映射→Task 2-4;§4 同步→Task 1/7;§5 纪律→Task 6;§6 迁移→Task 2-4;§7 docs→Task 6;§8 验收 1-3→Task 2/7,4→dogfood 票,5→Task 5,6→Task 6/8;§9 out-of-scope 未越界。
- 无 TBD;bd flag 拼写不确定性已在 Global Constraints 显式授权按 `--help` 实测微调。
- 类型一致:`file_ticket` 签名在 Task 5 测试与实现一致;`Runner` 别名单一定义。
