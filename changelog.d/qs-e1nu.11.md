## 2026-08-09 · cli.py 从神接口拆成加载器 + 每包 commands.py::register(qs-e1nu.11,#668)

- **变更**:`quant/cli.py` 从 **2085 行 / 38 条顶层入口 / 51 个 `quant.*` 模块扇出 / 近 400
  commit 里被改 47 次**,缩到一个 88 行的加载器,它**不知道任何一条命令的名字**。命令搬进
  各自包的 `commands.py::register(cli)`(data / backtest / execution / experiment /
  factortiming / papertrack / reports / review / scheduler / scout 十个包),形状照抄
  `quant.web.app` 的 `include_router`:`COMMAND_MODULES` 一包一行,没有扫盘、没有 entry
  point、没有导入顺序玄学。九域解耦审计的结论是「耦合不在依赖图里,在神接口」——没人错误
  import `cli.py`,问题是**每个包长新功能都得回来改它**。这条边现在断了。
- **变更**:`quant/reports.py` → `quant/reports/__init__.py`(`git mv`,内容一字未动),为了给
  `reports/commands.py` 腾位置。**落位不是品味问题是约束**:`factor-report` 要够到
  `experiment.capacity` 与 `reports.ensemble_lab`,两者都 import `quant.risk`,所以放
  `quant.risk` 会闭出一个 `.importlinter` acyclic-siblings 契约禁止的环;同理
  `replay-decisions` / `shadow-diff` 落 `papertrack`,`parse_date` / `load_us_stock_panels`
  落 `quant.data.commands`(三个消费方 experiment / papertrack / reports 都已经依赖 data)。
  `uv run lint-imports` 前后同为 **9 kept / 0 broken**。
- **新增**:`tests/cli/golden/cli_help.txt` —— 全 44 屏 `--help` 金样(root + 36 命令 + 2 组 +
  5 条子命令),固定终端宽度与 `info_name` 链渲染,digest 二次上锁。**整场重构没有一次
  regold**:金样先立、后搬码,搬完逐字节不变——这就是「纯搬运」唯一诚实的定义。
- **新增**:两条验收探针,各带阳性对照。`tests/cli/test_cli_is_a_loader.py` 用 AST 断言加载器
  **不说任何命令名、不定义任何命令、不 import 任何 `quant` 模块**(精确 token 比对,不是子串
  ——子串会把 `show_default` 报成 `show`),并真的从包侧注册一条玩具命令跑通;
  `tests/cli/test_cli_import_is_cheap.py` 在**干净子进程**里断言 `import quant.cli` 不再拉
  duckdb / macro 源。实测 **1055 → 168 个模块**,`quant.*` 只剩 `quant` 与 `quant.cli` 两个。
  六次变异注入(改 help 文案 / 删一条注册 / 在加载器里写命令名 / 在加载器里定义命令 /
  加载器顶层 import 数据面 / 改成 eager 注册)**全部被抓红**。
- **修复**:两处「代码搬了、闸没跟上」。`quant.docsgov.refs.cli_commands_from_ast` 只读
  `src/quant/cli.py`,搬完只剩 1 个名字,docs 里每一处 `quant <cmd>` 反引号都会被判成
  「不是注册的子命令」——现在扫加载器 + 每个包的 `commands.py`,44 个名字;
  `tests/probes/test_qs_zadr.py` 的路径同样更新,否则它会因为「函数不在那个文件里」抛断言
  而**红得理由不对**(它自己的 docstring 警告过的 qs-ge8a 失效模式),主张一行未动、仍 XFAIL。
- **刻意没做**:`factor-report` 与 `reports.factor_lab` 的「同数据两把尺」(`market_exposures`
  vs `style_exposures`)未收敛,`ExposureSpec` 与 web 侧 20 处 cast 未动——那是行为改动,
  混进这个纯搬运 PR 会让复审无法区分搬了什么和改了什么。已切出 **qs-e1nu.37**。
  `cli.py:266` 的过期 `--ledger research/ledger` 默认值与 `cli.py:827` 的错 help 文本
  **逐字节原样搬走**:它们属于 qs-e1nu.9,在这里顺手修会夺走那张票的红探针。
