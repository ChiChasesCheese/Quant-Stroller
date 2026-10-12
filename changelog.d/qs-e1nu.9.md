## 2026-08-30 · ledger root 统一:CLI 与 web 对同一份账本不再给出不同答案(qs-e1nu.9,#712)

- **修复**:`quant scoreboard` 的 `--ledger` 默认值从字面量 `"research/ledger"` 改为
  `readable_ledger()` 那条缝(canonical `$QUANT_LEDGER` → git 快照 → 迁移前的仓内旧目录)。
  ADR-0009 把判决账本迁出了工作树,所以那个字面量在干净 checkout 里**指向一个不存在的目录**:
  同一台机器上 `quant scoreboard` 报 "No experiments",而 `GET /api/reports/scoreboard`
  ——它早就走了这条缝——报出真实的 family 数。**两个界面、同一个事实、两个答案。**
  `show_default=True` 还会把那条死路径印进 `--help`,现在改成描述那条缝。
  **显式 `--ledger <dir>` 行为逐字不变。**
- **修复**:`web/routers/research_os.py` 的 `_LEDGER_ROOT` 同款硬编码(它是三个 web 路由里
  唯一漏改的一个 —— `scoreboard.py` / `factor_catalog.py` 早已在缝上)。后果是 promote 漏斗
  在任何账本已迁走的机器上恒计零,而它旁边的记分板数的是真行。
- **探针**:`tests/probes/test_qs_e1nu_9.py` —— 在 tmp 目录里现造一份三 family 的 canonical
  账本、`$QUANT_LEDGER` 指过去,断言 CLI 与 web **报同一个 family 数**。修复前红
  (web=3 / CLI=0),修复后绿。钉的是用户看得见的那个事实,不是「默认值等于某个字符串」
  ——后者钉的是实现,改个写法就假绿。零联网、零 `~/` 依赖。
- **未做(刻意)**:票面建议的 `ResearchOsProjection`(照 `DeskProjection` 收 path 细节)是一次
  独立重构,与本票要修的分叉无关;`tests/web/test_research_os_api.py` 的 stub 打补丁方式
  一字未动仍全绿(87 passed),说明这条缝的形状本身没变。
