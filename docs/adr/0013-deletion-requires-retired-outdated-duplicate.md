# ADR-0013 · 删除代码须证明 RETIRED / OUTDATED / DUPLICATE——静态零 importer 不构成删除理由

- 状态:已裁决(2026-08-18,用户裁决;2026-08-20 落地为文)
- 背景票:epic `qs-6yyk`(codebase shrink 2026-08);判据修正记录见
  `docs/superpowers/specs/2026-08-16-codebase-shrink-plan.md` §「2026-08-18 判据修正」

## 背景

2026-08 收缩战役最初用「静态零消费者」作删除判据:AST importer 计数(src/tests/research/scripts)
+ ledger family 字面量 + 生产入口运行时载入探针。按此口径,18 个 PR 一度删/迁了约 2 万行。

用户指出该判据的盲区并要求重审:**本仓大量工作由 agent 临场完成——`import` 一个工具模块、
取到结果、不留档代码。** 这类用法不在 importer 图、不在 ledger、不在 CLI 注册表里;
静态「零消费者」因此系统性地把**能力型工具**误判为死代码。重审后约 54% 的「删除量」被恢复;
事后生成的模块地图(`docs/architecture/module-map.md`)印证了规模:480 个模块中 **324 个(68%)**
是零跨包 importer 但带测试/职责说明的 `tool`。

## 裁决

删除或迁出 `quant.*` 命名空间,必须证明属于以下三类之一(证据随 PR,按 ADR-0012 带探针):

| 类 | 判据 | 例 |
| --- | --- | --- |
| **RETIRED** | ADR/文档已判退役;所依赖的引擎/数据源已死;被另一实现整体取代 | `data.feed`(ADR-0008 归 Nautilus DataClient)、`positions.py`(ADR-0010 平行抽象) |
| **OUTDATED** | 指向已死基础设施;一次性迁移/种子任务已完成 | `intraday-accumulate`(EODHD 已 401)、`migrate_ledger.py` |
| **DUPLICATE** | 同概念在 src 另有一份,且数值等价(atol=0 对齐并公示差异表) | Sharpe 多实现、`yfinance_src` ≡ `yahoo_chart`、bd_cli ×2 |

反面规则:

- **「零静态 importer」永远不是第四类理由。** 零 importer + 可拿来取结果 = **CAPABILITY**,
  不删不迁;在模块地图登记(role=`tool`)即可。
- **迁到 `research/` 等同移出命名空间**(agent 的 `from quant.x import` 会失败),
  只适用于 REJECT 家族与 legacy 策略;工具箱(优化器、执行策略、面板原语、探针脚本、
  横截面/预测工具)不迁。
- demo/玩具入口是灰区:默认删,但须在 PR/报告单列,便于翻回。
- 删除前仍须 `rg -w` 复核 + 探针先红后绿(ADR-0012);模块角色以
  `docs/architecture/module-map.md`(`python -m quant.docsgov module-map`,CI 新鲜度闸)为准。

## 后果

- 好处:能力面(agent 的临场工具箱)不再被"清理"误伤;删除决策有可审计的三类证据;
  模块地图把「谁是工具」显式化,新 agent 不再靠 importer 图猜。
- 代价:src 永久保有一批零 importer 模块(≈68%),LOC 不再是收缩 KPI;
  真正的收缩空间只剩三类证据能覆盖的部分。
- 被此 ADR 撤回的两个 PR:#682(scout social/douyin)、#691(组合优化器 zoo)——代码留在 src。
