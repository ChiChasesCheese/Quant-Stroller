# 前置风控网关三查(fat-finger 价格带 / 下单速率 / 出门持仓限额)设计

票据:`research/backlog/risk.md`「前置风控网关三查 + 消息速率 throttle」(M 票,mini-design)。
动机:`RiskManager` 现仅 blacklist + 单笔/gross(只查 BUY)——agent 自治下单缺硬杀开关;
SELL 完全绕过暴露检查,翻空超限的单也放行。

## 接缝选择

不新增 seam:三查全部进既有 `quant.execution.risk.RiskManager.check`——它已经是
"BrokerRouter 之前、paper/live 同路径"的唯一闸口(`LiveEngine.tick` 与 daily flow 都走它)。
`check` 签名追加可选 `now: datetime | None = None`(速率检查的时钟注入,测试确定性;
不传时仅在启用速率限制后回退墙钟),向后兼容。

## 三查语义

| 检查 | 参数(构造器,默认 None=关) | 规则 |
|---|---|---|
| fat-finger 价格带 | `price_band_pct` | LIMIT 单 `|limit_price/mark − 1| > band` 拒;MARKET 单不适用(其参考价即 mark) |
| 下单速率 | `max_orders_per_window` + `rate_window_sec`(默认 60s) | 滚动窗口内**审批通过**的单数达上限即拒(目的=venue 消息速率,计数通过而非尝试);窗口滑出自动恢复 |
| 出门持仓限额 | `max_symbol_position_pct` | 按 fill 后 resulting 单票持仓 `|qty±Δ|×mark/equity` 超限即拒;**风险减仓单豁免**(|resulting| < |current| 且不翻向);SELL 翻空超限同样拒——堵现有 BUY-only 旁路 |

检查顺序:blacklist → equity → fat-finger → 持仓限额 → 既有单笔/gross → 速率
(速率最后:只有其余全过才消耗窗口配额)。

## 状态与因果

速率检查使 RiskManager 带状态(通过单的时间戳 deque)。时间来源优先级:
显式 `now` 参数 > `order.created_at` > 墙钟(仅速率启用时才触碰墙钟)。
回放/测试注入 `now` 即完全确定。

## 配置外置

三查是**账户级风控参数**,不是市场规则,故走构造器参数(与既有 `max_position_pct` 同模式),
不进 `config/markets/*.yaml`(A股涨跌停价格带属 MarketStructure,是另一层,非目标)。
`daily_flow` 的 RiskManager 构造点开启保守默认(band 20% / 60 单每分钟 / 单票 25%)。

## 文件域

`src/quant/execution/risk.py` · `src/quant/scheduler/flows/daily.py`(一行开启)·
`tests/risk/test_risk_gateway.py`(新)· `docs/changelog.md` · `research/backlog/risk.md`(认领/回写)·
本文件。**不碰**:router/broker/LiveEngine(自动获益,零改动)、`src/quant/risk/`(F1-F5 因子
风险层,同名不同物)。

## 测试策略

新文件 `tests/risk/test_risk_gateway.py`,TDD 逐行为:价格带拒/带内过/MARKET 豁免/未配置关;
速率窗口内拒、滑出恢复、只计通过单;持仓限额拒 BUY、减仓豁免、SELL 翻空拒;
默认参数全关=存量行为不变(既有 `test_risk_router.py` 三例继续绿)。
模块过滤:`pytest -k "risk_gateway or risk_router or live_engine"`。

## 淘汰路径

删三个构造器参数 + `check` 内三个 if 块 + 测试文件;无外部依赖。
