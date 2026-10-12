## 2026-10-11 · triage-queue --json/--text 成对开关(qs-94of,#722)

- **修复**:`quant triage-queue` 的 `--json` 原为单名 `is_flag=True, default=True`,Click 下传 `--json` 反而翻成 False 输出文本。改为 `--json/--text`(默认 JSON,`--text` 人类可读);裸调用行为不变。探针 `tests/probes/test_qs_94of.py` 摘掉 xfail 转为永久回归守卫;CLI help golden 重生成。取代 #720。
