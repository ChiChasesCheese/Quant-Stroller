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
  本地端口)实测,pytest long 渲染里 key 出现 **14 次**:2 次在异常消息里,**12 次是帧实参**
  (urllib3 的 `url=`、requests 的 `params=`/`kwargs=`、以及 literal 的 HTTP 请求字节)。
  链式脱敏把 14 → 12(消息那 2 次归零)。**`SecretStr` 一次也关不掉**:`requests` 必须拿到明文
  才能鉴权,`params` 里注定是明文,URL 里注定内嵌它 —— SecretStr 关的是 `repr(settings())` /
  pydantic `ValidationError` 那条**另外**的向量(那正是 qs-08h7 note 给它的范围)。
  所以本票走链式脱敏,**不**顺手做 SecretStr;若 qs-08h7 将来要做,爆炸半径是 7 个读取点
  (`config.py:82`、`scheduler/flows/daily.py`、三个 EODHD 源、`provision.py`)+ 4 个测试 + 2 个
  research 脚本,仓内现有 `SecretStr` 用法为 0。
- **剩下那 12 次**由第二层关掉:`tests/conftest.py` 的 `pytest_runtest_makereport` wrapper 在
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
  整条原样透出。改成五个捕获组(标识符 / 分隔符 / 开引号 / 值 / 闭引号),分隔符接受 `:` 与
  `=` 及其前置引号,分隔符与引号原样保留 ⇒ 脱敏后的行仍读得出它本来是 JSON 还是 repr。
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
- **探针**:`tests/probes/test_qs_e1nu_18.py`(ADR-0012),16 条,零网络。红版是独立的一个 commit:
  实跑 **12 failed / 4 passed** —— 每条缺陷主张都红过,每条阳性对照当时就绿。阳性对照钉住边界:
  401 顶层路径仍 0 次(**#637 不回归**)、indicator 的 403 仍点名 endpoint、无凭据的文本逐字保留、
  不含凭据的失败报告保留原对象不被拍平、以及「不脱敏时帧实参确实印得出来」(否则那条测试
  从来没有能力答错)。
