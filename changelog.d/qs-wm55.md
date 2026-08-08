## 2026-08-08 · 一把失效的 key 曾让整条 baseline 闸报 ERROR,并把自己印进错误消息(qs-wm55,#637)

- **修复**:`tests/conftest.py` 的 `baseline_data` 闸只认「**没有** key」这一种缺席。`.env` 里躺着
  一把已失效的 key 时(qs-08h7:23/23 路由 401),`settings().eodhd_api_key` 非空 ⇒ 守卫放行 ⇒
  `ensure_remote_baseline()` 撞上 401 ⇒ 异常从 `pytest_runtest_setup` 里逃出去 ⇒
  `tests/cli/test_cli.py` 两条 e2e **collection ERROR**。缺席和被拒是**同一种处境**:缓存供给不上,
  该 skip 并说明原因;报 ERROR 只是把一张过期账单翻译成了一次代码故障。
- **变更**:`quant.data.provision` 新增 `BaselineAuthError`(带 `status`)——401/403 转它,其余照旧抛。
  用**类型**而不是布尔来分流,因为调用点要据此做不同的事;一个「什么都算」的异常会让**损坏的数据**
  也被 skip 掉,那比原来的 ERROR 更坏。闸只捕这一类,并把结论记在 session 里,不为同一把死 key 二次问价。
- **修复(泄密)**:`requests` 的 `HTTPError` 消息带**完整请求 URL**,而我们的 URL 带
  `api_token=<key>` —— 于是一把被拒的 key 变成一把**被公开的** key,落进 pytest 输出、CI 日志、
  和任何一次粘贴出去的 traceback。新增 `quant.config.redact_secrets()`(持有凭据的模块负责让它不进文本),
  在 EODHD 适配器的抛出点与 provision 的循环上**就地**脱敏 `args`。
- **「就地」是有代价换来的**:第一版写的是 `raise 新异常 from None`。探针的第二条主张当场抓到——
  `from None` 只是让默认打印器**不显示**原件,未脱敏的原文仍然挂在 `__context__` 上,任何走异常链的
  工具(错误上报、调试器)照样读得出来。就地改 `args` + 裸 `raise` 则既不留原件、又保住完整 traceback。
- **探针**:`tests/probes/test_qs_wm55.py`(ADR-0012)。零网络——在 `requests.get` 的缝上塞 401 应答,
  真 `EODHDEODSource` → 真 `load_bars` → 真 `ensure_remote_baseline` → 真 conftest 闸整条跑一遍。
  两条主张下红上绿(红的那一版在提交历史里),四条阳性对照钉住边界:无 key 照旧 skip / 无标记的测试
  不受影响 / **非 auth 的 500 必须继续响亮地抛** / 泄漏检测器对已知泄漏真的会响。
- **CI 未改**:`.github/workflows/baseline.yml` 的「marker 收集为 0 ⇒ `pytest` exit 5 ⇒ 响亮失败」
  机制不受影响(实测仍为 5)。但死 key 现在会让那个 job 变成**绿色的 skip**,而不是红色的 ERROR ——
  取舍与后续选项见 PR 说明,本票不擅改 workflow 语义。
