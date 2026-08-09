## 2026-08-08 · 一把失效的 key 曾让整条 baseline 闸报 ERROR,并把自己印进错误消息(qs-wm55,#637)

- **修复**:`tests/conftest.py` 的 `baseline_data` 闸只认「**没有** key」这一种缺席。`.env` 里躺着
  一把已失效的 key 时(qs-08h7:23/23 路由 401),`settings().eodhd_api_key` 非空 ⇒ 守卫放行 ⇒
  `ensure_remote_baseline()` 撞上 401 ⇒ 异常从 `pytest_runtest_setup` 里逃出去 ⇒
  `tests/cli/test_cli.py` 两条 e2e **collection ERROR**。缺席和被拒是**同一种处境**:缓存供给不上,
  该 skip 并说明原因;报 ERROR 只是把一张过期账单翻译成了一次代码故障。
- **变更**:`quant.data.provision` 新增 `BaselineAuthError`(带 `status`)——401/403 转它,其余照旧抛。
  用**类型**而不是布尔来分流,因为调用点要据此做不同的事;一个「什么都算」的异常会让**损坏的数据**
  也被 skip 掉,那比原来的 ERROR 更坏。闸只捕这一类,并把结论记在 session 里,不为同一把死 key 二次问价。
- **修复(泄密)**:`requests` 的异常消息带**完整请求 URL**,而我们的 URL 带 `api_token=<key>`
  —— 于是一把被拒的 key 变成一把**被公开的** key,落进 pytest 输出、CI 日志、和任何一次粘贴出去的
  traceback。新增 `quant.config.redact_secrets()`(持有凭据的模块负责让它不进文本),在 EODHD 适配器的
  抛出点与 provision 的循环上**就地**脱敏 `args`。
- **更重的那一半是复审补上的**:第一版只捕 `HTTPError` 且只过滤字符串 `args`。而**传输类**失败
  (`ConnectionError` 包着 urllib3 的 `MaxRetryError`)同样带完整 query,却把它藏在一个**异常对象**里,
  字符串过滤器原样放行 —— 且这条路径在 key **还活着**时就会走(网络抖动、CI 出网受限),泄的是
  当前有效凭据,比 401 泄死 key 更重。现在两处都捕 `requests.RequestException` 并对每个 arg 取 `str`。
  同一轮补上全仓唯二把 vendor 异常写进 **log sink** 的地方(`macro/sources/eodhd_src.py`、
  `eodhd_intraday_src.py`)。
- **覆盖面(据实,别读宽了)**:脱敏覆盖的是**顶层异常消息**与 **log sink**。
  **异常链(`__cause__` / `__context__`)与 traceback 帧实参不在覆盖面内。**
  实测:401 路径整条 traceback **0 次**泄漏;而传输路径顶层干净、`__context__` 里那个 urllib3
  原件仍持有活 key(`exc.request.url` 同理),于是它仍会随 traceback 打印出去。
  就地改 `args` 只能管住我们**自己**抛的那一层,管不了 `requests` 在 `except` 里替我们
  链上的上一层。根治要么把 key 移出 query、要么 `SecretStr`,随 qs-08h7 与 follow-up 票走。
- **正则也漏了一种拼法**:`\b` 挡在 `_` 上,于是 `EODHD_API_KEY=<key>`(env dump 里最可能的写法)
  完全不被匹配。改成吸收前缀标识符,并接受「宁可多脱敏」——少脱一次是公开凭据,多脱一次只是少一段诊断串。
- **「就地」是有代价换来的**:第一版写的是 `raise 新异常 from None`。探针的第二条主张当场抓到——
  `from None` 只是让默认打印器**不显示**原件,未脱敏的原文仍然挂在 `__context__` 上,任何走异常链的
  工具(错误上报、调试器)照样读得出来。就地改 `args` + 裸 `raise` 则不再**自己**造原件,
  且保住完整 traceback ——但管不住 `requests` 替我们链上的那一层,见上条「覆盖面」。
- **探针**:`tests/probes/test_qs_wm55.py`(ADR-0012)。零网络——在 `requests.get` 的缝上塞 401 应答,
  真 `EODHDEODSource` → 真 `load_bars` → 真 `ensure_remote_baseline` → 真 conftest 闸整条跑一遍。
  两条主张下红上绿(红的那一版在提交历史里),多条阳性对照钉住边界:无 key 照旧 skip / 无标记的测试
  不受影响 / **非 auth 的 500 与传输类失败必须继续响亮地抛** / 泄漏检测器对已知泄漏真的会响。
  **已知盲区**:探针构造异常时不在 `except` 块里,于是 `__context__` 恒为空 —— 上面那条
  链式残留正因此逃过了探针,是 re-review 实测抓出来的。
- **CI 假绿已在本票堵上一半**:`baseline-remote` job 是全仓唯一的死 key 探测器(周二 cron 金丝雀),
  而 401→skip 会把它从红变绿。conftest 现在认 `QUANT_BASELINE_STRICT`:设了就对 auth 失败照旧抛。
  workflow 里加那一行环境变量归 **qs-e1nu.15**(本 PR 不改 workflow)。「marker 收集为 0 ⇒ exit 5」
  的既有机制不受影响(实测仍为 5)。
