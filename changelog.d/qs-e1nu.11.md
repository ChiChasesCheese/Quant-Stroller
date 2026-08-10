## 2026-08-09 · cli.py 从神接口拆成加载器 + 每包 commands.py::register(qs-e1nu.11,#668)

- **变更**:`quant/cli.py` 从 **2085 行 / 38 条顶层入口 / 51 个 `quant.*` 模块扇出 / 全历史
  47 个 commit 改过它(其中最近 400 个 commit 里 16 次)**,缩到一个 93 行的加载器,它
  **不知道任何一条命令的名字**。命令搬进
  各自包的 `commands.py::register(cli)`(data / backtest / execution / experiment /
  factortiming / papertrack / reports / review / scheduler / scout 十个包),形状照抄
  `quant.web.app` 的 `include_router`:`COMMAND_MODULES` 一包一行,没有扫盘、没有 entry
  point、没有导入顺序玄学。九域解耦审计的结论是「耦合不在依赖图里,在神接口」——没人错误
  import `cli.py`,问题是**每个包长新功能都得回来改它**。这条边现在断了。
- **变更**:`quant/reports.py` → `quant/reports/__init__.py`(`git mv`,内容一字未动),为了给
  `reports/commands.py` 腾位置。**落位由「契约」和「约定」共同决定,说清哪条管哪段**:契约
  真的排除了一个选项——`factor-report` 要够到 `experiment.capacity` 与 `reports.ensemble_lab`,
  两者都 import `quant.risk`,所以放 `quant.risk` 会闭出 `.importlinter` acyclic-siblings 禁止
  的环(实测 **8 kept / 1 broken**);但契约并没有唯一确定 `quant.reports`——另建一个薄包
  (如 `quant.clishell`)也是 **9 kept / 0 broken**。真正把命令按到 `reports` 的是**「命令住在
  拥有它的包里」这条约定**,不是 lint 规则。同理 `replay-decisions` / `shadow-diff` 落
  `papertrack`,`parse_date` / `load_us_stock_panels` 落 `quant.data.commands`(三个消费方
  experiment / papertrack / reports 都已经依赖 data)。鉴于 git 把这次移动认成
  **100% 纯 rename、0 行内容改动**,保留它是明显正确的;这里改的只是措辞。
  `uv run lint-imports` 前后同为 **9 kept / 0 broken**,`.importlinter` 文件本身一字未动
  (`git diff 5708c07e..HEAD -- .importlinter` 为空),shrink-only 棘轮完好。
- **新增**:`tests/cli/golden/cli_help.txt` —— 全 44 屏 `--help` 金样(root + 36 命令 + 2 组 +
  5 条子命令),固定终端宽度与 `info_name` 链渲染,digest 二次上锁。**搬运本身没有一次
  regold**:金样先立、后搬码,搬完逐字节不变——这就是「纯搬运」唯一诚实的定义。
  唯一一次 regold **不是搬运引入的**:开着这个分支期间 #666(qs-e1nu.31)合进 main,改写了
  `macro` / `macro-ingest` 两条 `--root` 的 help 文本(相对路径改为锚仓根),这是真实的用户
  可见变更,金样必须跟上。**「仍是纯搬运」是核出来的不是声称的**:把 main **自己的**
  post-#666 `cli.py` 当独立模块、用金样自己的 walker 渲染 → sha256
  `7a61342fc3e9bd51db…`,与本分支(加载器 + 各包 `commands.py`)渲染出来的**逐字节相同**;
  金样 diff 也只有 **7 insertions / 2 deletions**,全在那两条 help 上,44 屏 / 38 顶层入口不变。
- **新增**:两条验收探针,各带阳性对照。`tests/cli/test_cli_is_a_loader.py` 用 AST 断言加载器
  **不说任何命令名、不定义任何命令、不 import 任何 `quant` 模块**(精确 token 比对,不是子串
  ——子串会把 `show_default` 报成 `show`),并真的从包侧注册一条玩具命令跑通;
  `tests/cli/test_cli_import_is_cheap.py` 在**干净子进程**里断言 `import quant.cli` 不再拉
  duckdb / macro 源,`quant.*` 只剩 `quant` 与 `quant.cli` 两个。六次变异注入(改 help 文案 /
  删一条注册 / 在加载器里写命令名 / 在加载器里定义命令 / 加载器顶层 import 数据面 /
  改成 eager 注册)**全部被抓红**;复审又加了第七条(docsgov 退回只扫 `cli.py`),也红。
- **代价如实披露:import 便宜了,dispatch 变贵了**。省的那一侧很大且是真的——本机干净子进程
  实测 `import quant.cli` **202** 个模块 vs 旧 `cli.py` **1089**,少 **887** 个(绝对值随装了
  什么依赖漂移,**delta 才是稳定量**,所以测试里的断言写成比值而不是绝对数)。受益方是**只
  import 不 dispatch** 的进程:web、以及一堆为了拿 `cli` 对象建 `CliRunner` 的测试。
  但**真跑一条命令变贵了约 2.4 倍**:`quant --help` 从 1090 模块 / 0.42s 变成 1904 模块 /
  1.00s(best of 3,干净子进程;`quant symbols` 同量级)。根因是结构性的,不是疏忽:
  `_register_all()` 在 click 第一次发问时就 import 全部十个包,而重的**不是 `commands.py`
  自己,是父包的 `__init__.py`**——单独 `import quant.papertrack` 就 1721 个模块、
  `quant.reports` 1690、`quant.experiment` 1677,而各自的 `commands.py` 只再加约 28 个。
  AC2 禁止加载器知道哪个包拥有哪个命令名,所以注册只能全有或全无。
- **新增**:`test_every_commands_module_is_listed` —— 把注册表的反方向也焊死。原来只有正向
  (`COMMAND_MODULES` 里每一条都必须真注册)。反向缺口是**静默**的:某个包长出
  `commands.py` 却忘了加那一行,命令就直接死掉(`get_command` 返回 `None`、`--help` 不列),
  而 `docsgov.refs.cli_commands_from_ast` 用 `rglob("commands.py")` 找命令、**不与
  `COMMAND_MODULES` 对账**,于是它会把这条根本没注册的命令算成已注册,docs 里写
  `` `quant some-dead-cmd` `` 还能过闸。实测该场景下加载器的十条断言 + 金样 **16 passed
  全绿**,docsgov 报 45 个名字(正常 44)而 CLI `get_command` 返回 `None`。今天磁盘集合与
  `COMMAND_MODULES` 集合相等(10 == 10),所以这是**守卫缺口而非活 bug**;新测试负责让它
  保持相等,并带一条指向假包树的阳性对照证明这个扫描真会红。
- **修复(第三处「代码搬了、闸没跟上」,复审也没抓到)**:`.github/workflows/frontend.yml` 的
  触发路径里写着 `src/quant/reports.py`——本 PR 把它 rename 成了 `reports/__init__.py`,于是
  这条过滤器**匹配不到任何文件**,前端「OpenAPI → TS 类型契约无漂移」那道闸从此对
  `quant.reports` 的改动静默失效(web 层有 5 处 `from quant.reports import ...`,它的返回
  形状直接进 OpenAPI schema)。最有力的证据就是这个 PR 自己:合完 main 后它**确实改了**
  `src/quant/reports/__init__.py`,而 frontend job 不会被触发。改成 `src/quant/reports/**`。
- **修复**:两处「代码搬了、闸没跟上」。`quant.docsgov.refs.cli_commands_from_ast` 只读
  `src/quant/cli.py`,搬完只剩 1 个名字,docs 里每一处 `quant <cmd>` 反引号都会被判成
  「不是注册的子命令」——**不修的话闸会大声变红**(不是绿着什么都不守;真正「绿着什么都不
  守」的是上一条那个反方向的缺口)。现在扫加载器 + 每个包的 `commands.py`,44 个名字;
  `tests/probes/test_qs_zadr.py` 的路径同样更新,否则它会因为「函数不在那个文件里」抛断言
  而**红得理由不对**(它自己的 docstring 警告过的 qs-ge8a 失效模式),主张一行未动、仍 XFAIL。
- **合并 main 时解掉一个语义冲突**:#662(qs-e1nu.23)在 `cli.py` 的 `scoreboard_cmd` 里把
  `load_ledger(Path(ledger))` 改成了 `load_ledger(..., tolerate_unreadable=True)`,而本 PR
  把整个函数搬到了 `experiment/commands.py`。git 给的「取删除」能解掉文本、却会**静默回退**
  #662 的行为(`quant scoreboard` 重新会被一个坏文件打死)。正确解法是把那个关键字连同它的
  理由注释一起**移植到 `experiment/commands.py:113`**。两边都没有测试能抓住错误解法(main
  的两条 CLI 级 scoreboard 测试喂的都是可读 ledger),所以补了
  `test_scoreboard_degrades_past_an_unreadable_file` + 阳性对照:移植前实测红
  (`assert 1 == 0`,`InvalidInputException: No magic bytes found at end of file`),移植后绿。
- **同一个陷阱的第二次(#666)**:`main` 随后又走一步,#666(qs-e1nu.31)改了 `cli.py` 里
  `macro` / `macro-ingest` 的 `--root` help。同样地,「取删除」会**静默丢掉**这两条用户可见
  说明,所以照样移植到 `data/commands.py`(两条都保住「相对路径锚仓根」,`macro-ingest` 那条
  额外保住「它是**写**路径,`--root scratch` 会往仓里写且不被 gitignore」)。**这一次金样
  应当变**,验证方式见上。**结论**:`cli.py` 从「每个包长功能都得回来改它」变成加载器之后,
  它仍会因为**别的 PR 改命令**而与本分支冲突——但冲突的解法从此永远是
  「移植到命令的新家」,而不是二选一。
- **核过但不是缺口**:`config/docsgov-impact.json` 里 `src/quant/cli.py → getting-started /
  capabilities` 那条映射,在 cli.py 变成加载器后确实几乎不再被命令改动触发——但本 PR 已经在
  `a03fa409` 补了 `src/quant/*/commands.py` 的同款规则(**保留**旧规则而非替换:加载器变了
  ——比如 `COMMAND_MODULES` 多一行=多一族命令——也确实该看文档)。实测该规则用
  `fnmatch`(其 `*` **跨** `/`),十个 `commands.py` 全部命中,连假想的嵌套
  `src/quant/data/macro/commands.py` 也命中。**所以这不是第四个实例,无需改动。**
- **刻意没做**:`factor-report` 与 `reports.factor_lab` 的「同数据两把尺」(`market_exposures`
  vs `style_exposures`)未收敛,`ExposureSpec` 与 web 侧 20 处 cast 未动——那是行为改动,
  混进这个纯搬运 PR 会让复审无法区分搬了什么和改了什么。已切出 **qs-e1nu.37**。
  `cli.py:266` 的过期 `--ledger research/ledger` 默认值与 `cli.py:827` 的错 help 文本
  **逐字节原样搬走**:它们属于 qs-e1nu.9,在这里顺手修会夺走那张票的红探针。
- **残留(已知、未修,不假装修了)**:
  1. **dispatch 的 2.4x / 1904 vs 1090 模块是设计固有的**(见上)。优化路径清楚但需要另一张票:
     每包一份轻量 `COMMAND_NAMES` 索引(轻到不 import 包本体就能读),让 `get_command` 只
     import 命中的那一个包而不是十个。它有自己的验收标准,不该混进这次纯搬运。
  2. **新包仍需改 `cli.py` 一行**(已在 `test_cli_is_a_loader.py` 的标题与首段写准)。这是
     「显式注册」换来「参与者一屏可读」的定价,不是遗漏。
  3. **`tests/review/test_review_module.py` 用 `glob` 而非 `rglob`**,子包能逃逸:复审实测建
     `src/quant/review/_mutantpkg/__init__.py`(import adapter + click)后仍 **4 passed 存活**。
     `quant.review` 今天是扁平的,且 glob-only 是**从旧的两条测试继承**来的、不是本 PR 引入,
     所以低危;但新测试 docstring 里「包内没有任何别的模块 import 它」这句的作用域确实被
     `glob` 限窄了。
  4. **加载器里按模块路径(而非命令名)做 per-package 特判**不会被十条断言抓住,只有
     `MAX_LOADER_LINES=150` 兜底。属于设计取舍。
