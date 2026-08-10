## 2026-08-09 · EODHD 凭据泄漏的四条残余:异常链根治 + 第四模块设防 + 正则引号(qs-e1nu.18)

qs-wm55(#637)的 re-review 留下 N1-N4,四条都有最小复现,四条在 #637/#642 之后**全部仍活**
(本票开工时逐条复跑确认,不是照抄评审)。#637 关掉的是**顶层消息**;这四条是同一个泄漏面上
它没够到的部分。

- **N1[MED] 异常链**:`requests` 的传输失败不是一个异常,是**一串**。`HTTPAdapter.send` 在
  `except MaxRetryError as e:` **内部** `raise ConnectionError(e)` 且不带 `from` —— 于是带
  `api_token=<key>` 的 URL 住在 `__context__` 挂着的 urllib3 原件里,就地改顶层 `args` 永远够不到。
  新增 `quant.config.redact_exception_chain()`:走 `__cause__` **和** `__context__`(两者可指向
  不同异常,可达集是图不是链,带 id-set),逐个脱敏。接进 `data/provision.py` 与
  `sources/eodhd_eod_src.py` 两处。**这条泄的是活 key** —— 传输失败在 key 还有效时就会发生。
- **N1 的另一半,以及为什么不是 SecretStr**:裁决前先量。对真 requests+urllib3 失败(连一个关着的
  本地端口,适配器路径,`--tb=long`)实测,pytest 渲染里 key 出现 **12 次**;其中**只有 1 次**
  在异常消息里(`__context__` 那一跳 —— 顶层那次 #637 已经关掉),**11 次是帧实参**
  (urllib3 的 `url=`、requests 的 `params=`/`kwargs=`、以及 literal 的 HTTP 请求字节)。
  链式脱敏把 12 → 11。裸 `requests.get`(绕开所有适配器)是 13 → 加上报告 hook 后 0。
  **`SecretStr` 一次也关不掉**:`requests` 必须拿到明文
  才能鉴权,`params` 里注定是明文,URL 里注定内嵌它 —— SecretStr 关的是 `repr(settings())` /
  pydantic `ValidationError` 那条**另外**的向量(那正是 qs-08h7 note 给它的范围)。
  所以本票走链式脱敏,**不**顺手做 SecretStr;若 qs-08h7 将来要做,爆炸半径是 7 个读取点
  (`config.py:82`、`scheduler/flows/daily.py`、三个 EODHD 源、`provision.py`)+ 4 个测试 + 2 个
  research 脚本,仓内现有 `SecretStr` 用法为 0。
- **剩下那 11 次**由第二层关掉:`tests/conftest.py` 的 `pytest_runtest_makereport` wrapper 在
  **渲染出来的报告文本**上再脱敏一次。刻意只作用于 pytest —— CPython 自己的 traceback 打印器
  渲染源码行但**不**渲染帧实参,所以脚本里逃出去的异常没有这条向量,pytest(以及
  `--showlocals`、IDE 调试器)才有。只在文本真的变了时才改写,普通失败保留 pytest 的富对象
  (把每份报告拍平成字符串是整套失败诊断的实打实降级),并附一行说明,免得谁的测试主题本来就是
  token 值时对着被编辑过的 diff 猜。
  **据实说清覆盖面**:结构性根治是把凭据移出 query string(需要 vendor 支持 header 鉴权),
  这不在本仓可及范围内;本票关掉的是「凭据进入人会读到的文本」这条路,不是「凭据不在内存里」。
- **N2[LOW-MED] 第四个持凭据模块**:`macro/sources/eodhd_indicator_src.py:72` 的 `requests.get`
  (params 含 `api_token`)**没有 try**,传输异常原样带着 query string 逃逸。另外三个 EODHD 模块
  自 qs-wm55 起都设了防,这个漏了。现在包 try → 脱敏整链 → 抛 `MacroAccessError` 保住该模块
  「每个失败都点名 endpoint」的契约,`from exc` 保住(已脱敏的)传输细节。
- **N3[LOW] 正则的引号盲区**:值字符类 `[^&\s"'<>]+` 把引号排除掉,又只认 `=` 分隔 ⇒
  `eodhd_api_key='SECRET'`(**pydantic 真 repr 的形态**)与 JSON / dict 形态**一个字符都不匹配**,
  整条原样透出。改成五个捕获组(标识符 / 分隔符 / 开引号 / 值 / 闭引号),分隔符与引号原样保留
  ⇒ 脱敏后的行仍读得出它本来是 JSON 还是 repr。分隔符收紧成两形(见下面的 F2)。
  值段保持 `+` 而非 `*`:`eodhd_api_key=''` 因此**原样保留**,不会被打扮成 `'***'` ——
  「没配」和「配了是秘密」是两种诊断,只有后者值得藏。
- **N3 的另一半在测试里**:`tests/core/test_config.py::test_a_prefixed_identifier_is_covered` 的
  docstring 声称覆盖「config repr」,喂的却是 `Settings(EODHD_API_KEY=s3cr3t-live, …)`
  —— 大写 + 无引号,**真 repr 永远不会产出这个形态**。假信心:它承诺的那个形态,当时正好是
  唯一漏的那个。docstring 收窄成它真正测的东西(env dump),真 repr 形态改由探针从
  `repr(Settings(...))` **取材**断言,再也无法与 pydantic 的实际输出漂移。
- **N4[LOW] 记录性**:`requests.RequestException` 继承 `OSError`,而 `OSError` 用 **>=2 个位置参**
  构造时把前两个缓存进 `errno`/`strerror`,`__str__` 读的是**那两个属性**不是 `args` ⇒
  「改 args 来脱敏」这个惯用法**一声不响地什么都没做**。`requests` 今天恒用单个位置参构造,
  **没有活的泄漏路径**,所以不硬造一条:探针钉住机制本身,`redact_exception_chain` 顺带把
  `errno`/`strerror`/`filename`/`filename2`(为 str 时)一并重建。只重建这四个、不遍历所有字符串
  属性:vendor 异常的 `url`/`request` 是重试逻辑要用的,悄悄改写它会把一个泄密 bug 变成行为 bug。
  **复审点出的一处不对称,如实记录**:同一个函数**确实**把链上每个异常(包括 urllib3 / requests
  这些我们不拥有的)的 `args` 里的非 str 成员 `str()` 化了 —— 那和它拒绝改写 `url`/`request` 时
  援引的顾虑是同一类附带损伤。取舍理由:`args` 里塞异常对象正是 #637 第一版被绕过的方式(不改
  就漏),而 `url`/`request` 是 urllib3 重试逻辑**要读**的(改了就坏)。已扫过仓内的读取点:
  `src/` 里读 `.args` 的只有 `cli.py:1908`(读的是 `KeyError`,不在这条链上)与本函数自己,
  没有代码依赖 vendor 异常 `args` 的成员类型。风险记在这里而不是靠沉默。
- **探针**:`tests/probes/test_qs_e1nu_18.py`(ADR-0012),零网络。红版是独立的一个 commit:
  实跑 **12 failed / 4 passed** —— 每条缺陷主张都红过,每条阳性对照当时就绿。阳性对照钉住边界:
  401 顶层路径仍 0 次(**#637 不回归**)、indicator 的 403 仍点名 endpoint、无凭据的文本逐字保留、
  不含凭据的失败报告保留原对象不被拍平、以及「不脱敏时帧实参确实印得出来」(否则那条测试
  从来没有能力答错)。

### 修复轮:独立复审的 F1-F7(两个头牌机制在**默认开发环境**下都失效)

上面那一版的两条 HIGH 都不是「没做」,是「做了但在真实环境里不成立」。逐条都有修复前/修复后的
实测,不是照抄评审。

- **F1[HIGH] 漏脱敏 —— ANSI 转义把 token 切开**。pytest 对断言比较解释做**语法高亮**,转义码在
  *构造期*就烙进 `ExceptionChainRepr.lines`,`str(longrepr)` 原样带出来;`TerminalRepr.__str__`
  自建的 `TerminalWriter` 还会在*渲染期*再加一层,而它的 `hasmarkup` 来自
  `_pytest._io.terminalwriter.should_do_markup` —— **无视 `--color`**,只读
  `PY_COLORS`/`NO_COLOR`/`FORCE_COLOR`/`isatty`。于是分隔符组跨不过 `\x1b[39;49;00m`,key 逐字打印。
  修法:新增 `quant.config.redact_terminal_text()`,在**剥掉转义的投影**上匹配;只有确实命中凭据
  时才返回(无色的)脱敏文本,否则**原样返回**,普通失败的颜色一个字节不掉。
  **实测颜色矩阵**(11 条泄漏探针 —— 断言 diff / 帧实参 / 异常消息 / `__context__` /
  捕获日志 / 捕获 stdout / `--showlocals` / xfail reason / skip reason / 真 urllib3 —— 覆盖
  `--color=no|yes`、`PY_COLORS=1`、`FORCE_COLOR=1`、`PY_COLORS=1 --color=yes -vv` × 5 种 tb 风格,
  外加 `--showlocals` 与 `script -q` 真 pty):`origin/main` 每格 **2–43 次**(`--showlocals` 43、
  `--tb=long` 23);修复前的本分支 `--color=no` **2** 次 / 开色 **3** 次 / 真 pty **3** 次;
  修复后 **31 个格子全 0**,真 pty 那一格确认渲染里有 263 个转义(颜色确实是开的)。
- **F2[HIGH] 过脱敏 —— 加宽的分隔符把普通 traceback 改烂**。`['\"]?\s*[=:]\s*` 里的 `\s`
  **能匹配换行**、又接受裸 `:`,于是普通源码被静默改写:`api_key: str` → `api_key: ***`、
  `token = str(api_key)` → `token = ***`、`if not settings().eodhd_api_key:\n    raise RuntimeError(`
  → `…:\n    *** RuntimeError(`(**吞掉下一行第一个词**)。以 `origin/main` 的 `src/` + `tests/`
  (17 万行)为固定语料实测(python 扫,不用 grep —— bash grep 在本环境会静默截断):**113 行**
  只要出现在 traceback 里就被改写,而 main 的 `=`-only 正则只中 20 行。
  中招的里面就有死 key CI 金丝雀(qs-e1nu.15)自己的源码行 —— **最需要读懂的那次失败,被这个
  「保护」它的东西改烂了**。修法:分隔符收紧成两形 —— (a) **裸 `=`**(两侧不许空白):query
  string / env dump / pydantic repr 都是这个写法;(b) `=` 或 `:` 带**水平**空白,**且后面必须
  跟引号**(lookahead):映射形态(JSON / dict repr / `params=` 帧实参)。收紧后 **65 行**,
  比 main 多出来的 45 行**全部**是 `api_key="…"`(带引号的凭据赋值),正是 N3 要覆盖的形态,
  不是结构性损伤。
  **拿真金丝雀当判据**:把 `QUANT_BASELINE_STRICT=1` 跑出来的**那份真实报告**(561 行,
  生产代码已把 URL 脱成 `api_token=***`,所以整份不含凭据)喂给四个变体 ——
  main 的 `=`-only **0 行**、加宽版 **10 行**(含 `raise RuntimeError(` → `*** RuntimeError(`
  这条吞词)、复审建议版 **2 行**(`"api_token": self.api_key,` 中招)、**本版 0 行**。
  只有 0 行才意味着报告 hook **根本不触发**,金丝雀保住 pytest 原生的富对象、颜色和 `-ra` 摘要
  (实测该摘要正是 `ERROR … - quant.data.provision.BaselineAuthError: the vendor rejected the
  credential (HTTP 401) …`,而报告里一次凭据都没出现)。
  **偏离复审建议**:复审给的是 `((?:['\"]\s*:\s*)|=)`(引号必须在冒号**前**)。本轮改成引号必须在
  分隔符**后**,理由是同一张对照表跑下来更好:复审版仍会把 `"api_token": self.api_key` 和
  `"apiKey": api_key,`(仓内活代码)改写成 `***`,本版不会 —— 上面那份真金丝雀就是它俩的分水岭;
  本版还顺带覆盖了 `api_key = "SECRET"` 这种带空格写法(以及 `--showlocals` 的列对齐写法),
  复审版漏掉它。同一语料计数:复审版 72 行,本版 65 行。
  **刻意没做**的一步:再要求开闭引号配对(`(\3)` 反向引用)能再省几行 prose 误伤,但会让被截断的
  `'api_token': 'LIVE-KEY…`(缺闭引号)**漏掉** —— 与本模块「宁可过度脱敏」的既定取向相反,不做。
  **残留(与 main 一致,非本 PR 引入)**:`EODHDEODSource(api_key=api_key)` 这种关键字实参仍被写成
  `api_key=***`,main 的 `=`-only 正则同样如此。

  **同类残留,supervisor 复核时补记**:`:` 那一支要求分隔符**后**跟引号,所以**无引号的冒号写法**
  `api_token: LIVE-KEY-…` 不被脱敏。与 main 一致(main 的 `=`-only 正则同样漏它),复审建议的变体
  也漏它 —— 三个版本无一覆盖,**不是本 PR 的回归**。可达性低:仓内 adapter 走
  `params={"api_token": key}`(repr 自带引号)与 `?api_token=KEY`(`=` 形态),都不产生这个形状;
  能产生它的是有人手写 `logger.info("api_token: %s", key)` 这类日志。要覆盖它就得让 `:` 分支
  接受无引号值,而那会把 `Missing token: see docs` 这类散文也吃掉 —— 与本模块
  「宁可过度脱敏、但不许改烂无凭据源码」的取向冲突,故如实记录而不修。
  **本 PR 引入的那一类残留,如实记录**:分隔符容忍**水平空白**,所以任何「凭据命名的标识符 +
  空格 + `=` + 空格 + **带引号**的值」都会被脱敏,包括无辜的 `token      = 'none'` /
  `csrf_token = 'abc123'`。这不是疏忽,是这条分支存在的**理由**:`--showlocals` 就是把帧局部
  变量按列对齐印成这个样子,`api_token  = '<key>'` 正是这么进报告的。实测一份真的
  `--showlocals` 报告:原文 43 次 → 本版正则 **0** 次 → 复审建议的「引号在分隔符前」变体
  **1** 次,而当时**整套测试无一变红**。已补两条断言(`test_config.py` 的正则级 +
  探针文件里用 pytest 自己的渲染器跑 `showlocals=True` 的载体级,自带阳性对照),变体一进来
  五条一起红。以 `origin/main` 的 `src/`+`tests/` 为语料,这条空白分支的附带损伤是 **0 行**
  ——多出来的 45 行全部来自引号支持,与空白无关。
  **代价说全**:这类命中会让整份报告走进脱敏分支,于是连带付掉 F4(ii)(iii) 的账
  (拍平 + 掉颜色 + 首行缩进)。实测把五种模式的**无凭据**失败报告与 `origin/main` 逐字节对比:
  `--color=no/yes` × `--tb=long/short`、`-vv` **四种全部逐字节相同**;唯一不同的是
  `--showlocals` 且帧里有个叫 `token` 的局部变量装着带引号的字符串 —— 那份报告确实被拍平了。
- **修复轮复跑时自查发现之四:这个正则是二次的,而本 PR 刚把它的输入量放大了两个数量级。**
  标识符前缀 `[\w.\-]*` 让整条正则对**一段不间断的 `[\w.-]` 串**长度呈二次:每个起始位置都要
  把整段重走一遍找可以收尾的凭据词。实测(一段无分隔符、注定不匹配的串):1k 字符 14 ms、
  4k 221 ms、16k **3.7 s**、32k **14.4 s**;120k 时 **204 秒**。
  **这条二次不是本 PR 引入的** —— `origin/main` 的 `=`-only 版本逐点同速(32k 时 14.6 s)——
  但在 main 上它只跑在**异常消息**上(几十到几百字符)。本 PR 让 `tests/conftest.py` 把
  **整份渲染出来的报告**喂给它:实测真报告 30–75 KB,而捕获输出里一段 base64url blob 或一个长
  `repr` 正好就是那种不间断串。也就是说,**一份泄漏的报告可能把它本该保护的那次跑挂死**。
  修法:前缀改成有界的 `{0,64}?`。64 远超任何真实拼法(`EODHD_` / `self.` / `binance_`),
  而且这个界**改不了输出** —— 第 1 组是原样回写的,被挡在匹配之外的前缀照样作为周围文本留下来。
  实测:11 个必脱敏 + 9 个必逐字形态**零差异**,全仓爆炸半径仍是 65 行,颜色矩阵 28 格 + 真 pty
  3 格仍全 0;性能 120k 从 204 s → **233 ms**,32k 从 14.4 s → 63 ms,真报告不变(5 ms / 9 ms)。
  回归闸:`test_a_long_unbroken_token_does_not_take_the_run_down`(32k 字符,阈值 2 s ——
  实测 63 ms 的 **32 倍**、无界版 14.4 s 的 **1/7**,只区分「有界/二次」,不当 benchmark 用)。
- **F3[MED] reason 长得像凭据的 skip 会崩整个 run**。skip 的 `longrepr` 是三元组
  `(path, lineno, reason)`,拍平成 `str` 会打爆 pytest 自己的断言。实测**两个**断言点,比复审报的
  更严重:`-ra` 路径的 `_folded_skips`(本仓 addopts 默认带 `-ra`)是收尾时的未捕获 `AssertionError`;
  `-v`/`-vv` 路径的 `_get_raw_skip_reason` 是 **INTERNALERROR,整跑在 skip 那一刻中途夭折**,后面的
  失败一条都不再渲染。修法:三元组按三元组重建。探针把报告喂给 pytest **自己的** `_folded_skips`,
  断言的是 pytest 的要求而不只是我们的输出形状,并带一条阳性对照证明那个不变量确实是硬的。
- **F4(i) 已修**:拍平成 `str` 会让 `-ra` 摘要退化 —— `_get_line_with_reprcrash_message` 对
  `isinstance(longrepr, str)` 特判,把**整条 traceback** 当摘要按终端宽度截断。改成一个只带
  `__str__`/`toterminal`/`reprcrash` 的小壳。**证据来自 CI 上同一个 job 的前后两跑**
  (`baseline` workflow,死 key 金丝雀):
  修复前 `ERROR tests/cli/test_cli.py::test_experiment_end_to_end_on_baseline_data - root =
  PosixPath('/home/chenheng/.../.baseline_cache')`;
  修复后 `… - quant.data.provision.BaselineAuthError: the vendor rejected the credential
  (HTTP 401) while provisioning the bars baseline — the key is missing, expired or
  unentitled; rotate EODHD_API_KEY`。**刻意不带 `reprtraceback`** —— `_report_to_json`
  只在两个属性都在时才做结构化序列化,否则回落 `str(longrepr)`,而结构化的那份正是刚拍平掉的。
- **F4(ii)(iii) 残留,如实记录**:被脱敏的报告仍然会丢**首行缩进**(`TerminalRepr.__str__` 结尾
  `.strip()`,信息在取文本那一刻就没了)和**渲染期加的颜色**(F1 的代价:要匹配就得先剥转义)。
  两者都只发生在**确实带凭据**的那份报告上;不修的理由是替代方案要自建
  `_pytest._io.TerminalWriter` 渲染路径,拿私有 API 换一行缩进不划算,而 `str(longrepr)` 是
  pytest-xdist 自己都在用的那条稳定路径。
- **F5[LOW] docstring 过度声称 —— 选择「把遍历补上」而不是「把话说小」**。`__notes__`(PEP 678)
  与 `ExceptionGroup.exceptions` 都会被 `traceback` 渲染、都会漏。两者都补进遍历(各带一条探针)。
  唯独 group **自己的** message 补不上:它在构造时被缓存进一个**只读**属性,`derive()` 又原样复制
  —— 改 `args` 是静默无效的,和 N4 的 OSError 是同一个机制。探针把这条机制钉住,docstring 改成
  与之一致的说法(「everything `traceback` would print」+ 明确点名够不到的那一处),不再说
  「every exception reachable from it」。
- **F6[LOW] xfail reason 绕过 hook —— 已修**(复审列为残留)。xfail/xpass 的短摘要打的是
  `rep.wasxfail`,不经过 `longrepr`。既然这个 hook 对外宣称的是「报告级覆盖」,那就让它成立:
  `wasxfail` 也过一遍脱敏。
- **本轮自查发现,不在复审清单里:`report.sections`(捕获的 stdout/stderr/log)从来没被脱敏过。**
  这不是理论上的 —— `urllib3.connectionpool` 打的日志里就带着完整 query string,任何一条在 debug
  日志开着时失败的测试,都会在「Captured log call」里把 key 重新印一遍;`print` 出来的 URL 同理。
  三种捕获(stdout / stderr / log)实测都漏,现在一并脱敏。**仍然够不到的**:`--log-cli-level` 的
  实时日志走 logging handler 直接写终端,从不变成报告文本;`-s` 关掉捕获时同理。已写进 hook 的
  docstring。
- **修复轮复跑时自查发现之三:收集期的报告根本不经过这个 hook。** 一个测试模块在 **import**
  期炸掉产出的是 `CollectReport`,由 `pytest_make_collect_report` 造 —— `pytest_runtest_makereport`
  对它一次都不会被调。实测(import 期 `raise RuntimeError(f"… {带 key 的 URL}")`,**key 从环境
  变量取**——不让源码里的字面量把计数灌水,真 key 也正是这么来的):收集错误段
  `origin/main` **1** 次 → 接线后 **0** 次(`-ra` 摘要仍是
  `ERROR … - RuntimeError: import-time trans…`,`reprcrash` 保住了)。
  (更正:本轮第一版 commit message 写的是「2 → 0」,那是用一个把 key 写成源码字面量的探针量的,
  「2」里有 1 次是那行字面量本身、接线后也不会消失 —— 名字不像凭据的标识符本来就不在这条正则的
  射程内。真实形态的数是 1 → 0。)
  scrub 逻辑抽成模块级 `_scrub_report`,两条 hook 共用同一套规则和同一套
  失败模式。今天仓里没有 import 期发网络请求的模块,所以是**地雷不是活故障**;补它是因为 hook
  对外宣称的是「报告级覆盖」。
  **同时确认够不到、如实记录的第三条残留:warnings summary。** `UserWarning` 的消息带 URL 时,
  它由 `pytest_terminal_summary` 从记录下来的 `warning_message` 对象渲染,**不经过任何 report**
  —— 实测 `origin/main` 与本分支都是 1 次,接线前后不变。关它要去改写警告对象而不是报告,
  与本 hook 的边界不同,不半修,写进 docstring。
- **本轮自查发现之二:F3 的失败模式还有一个更宽的同类。** hook 对 `longrepr` 无条件 `str()`,
  而 pytest 自己**是设防的**(`TestReport.toterminal` 把 `str(longrepr)` 包在 try 里,失败回落
  `<unprintable longrepr>`)—— 我们在更早一步碰它,异常从报告 hook 逃出去就是整跑夭折。
  今天仓里没有这种 repr(所以是地雷不是活故障),但失败方向必须选**闭**:读不出来的文本就是
  脱不了敏的文本,不渲染它。同时把 11 种畸形报告(None / 纯 str / 非 dataclass 的 `reprcrash` /
  没有 `message` 的 crash / 2 元组 / bytes section / 非 str 的 `wasxfail` / 没有 `sections` 属性 …)
  逐个喂给 hook 实测:**无一抛异常,无一泄漏**。
- **F7[INFO] changelog 算术已按实测改正**(见上面 N1 那条):`origin/main` 12 次 → 本分支链式脱敏
  11 次 → 加报告 hook 0 次;裸 `requests.get` 13 → 0。旧文写的「14 次,其中 2 次在异常消息里」
  两个数都不对 —— 那 2 次里有 1 次 #637 早就关掉了。`eodhd_eod_src.py` 里「整链 2 次」的注释同步
  改成实测的 1 次。

PR link: #661
