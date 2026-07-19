# 每单最低费用进成本模型(min_fee)— mini-design

2026-07-11 · 票据来源 `research/backlog/deployment.md`「每单最低费用进成本模型(A股 5 元/单、IB $1/单)」

## 问题

`CostScenario` 只有比例成本(`fee_bps`/`spread_bps`/`impact_bps`,全是 bps)。券商佣金现实里有**每单地板价**:A股 5 元/单、IB $1/单。微盘 sleeve 单票单笔千元级时,5 元最低佣金 = `5 / 1000 × 1e4 = 50bps/边`——比比例佣金(A股 ~2.5bps)高一个量级。系统性**低估微盘换仓成本**,这是 <$0.5M propshop 的微盘特有约束(与 lot_size=100 手数粒度并列)。

## 目标

单笔 notional 小到「比例费 < min_fee」时,实际费用 = `min_fee`,折算 bps = `min_fee / notional × 1e4`;单笔够大时 min_fee 不起作用,退回比例费。即**有效费 bps = max(比例费 bps, min_fee/notional×1e4)**。

## 接缝(seam)与文件域

- `config/markets/*.yaml` 的 `fees:` 块新增 `min_fee`(货币单位,券商地板价)。**禁止硬编码**,走 `market_config`。cn_stock=5(CNY)、us_stock=1(USD);crypto/fx 缺省=0(无地板)。
- `src/quant/core/cost_model.py`:
  - `CostScenario` 新增 `min_fee: float = 0.0`(货币单位,非 bps)。`total_bps` **不变**(仍是比例三件套之和)——保证向后兼容。
  - 纯函数 `min_fee_floor_bps(min_fee, notional)`:地板价折算成单笔 notional 的 bps(`min_fee<=0` 或 `notional<=0` → 0)。
  - `CostScenario.effective_fee_bps(notional)` = `max(fee_bps, min_fee_floor_bps(...))`;`effective_total_bps(notional)` = 有效费 + spread + impact。`notional=None` → 退回 `fee_bps`/`total_bps`(逐字节不变)。
  - `market_min_fee(market)`:从 yaml `fees.min_fee` 读地板价。
  - `cost_profile(market)` 把 `market_min_fee` 注入三档 scenario(artifact CSV 不含 min_fee——它是券商 schedule,不是实测量)。
  - `resolve_fee_bps(..., notional=None)`:新增可选 `notional`;给定 notional + 具名 market 时,费按地板价取 max。`notional=None` 时**逐字节不变**。
- `src/quant/portfolio/sizing.py`:`lot_allocate(..., min_fee=0.0)`;`LotAllocation` 新增 `fee_floor_bps: pd.Series`(每只 kept name 按实际部署 notional=lots×price×lot_size 折算的地板价 bps)——直观展示微盘单票落在哪个 bps 区间。`min_fee=0` → 全 0,向后兼容。

## 向后兼容契约

- `min_fee` 缺省(0/None)时:`total_bps`、`cost_bps`、`resolve_fee_bps(notional=None)`、`lot_allocate` 现有行为逐字节不变。既有 `tests/backtest/test_cost_model.py`/`test_lot_allocate.py`/`test_execution.py` 全绿。
- `min_fee` 是货币单位、只作用于**费(fee)**分量;spread/impact 不受影响。

## 验收(dataviz 硬交付)

`research/min_fee_cost_e2e.py`:有效成本 bps vs 单笔 notional 曲线(不同 min_fee 档),标出微盘千元级单票的 bps 区间——直观展示「5 元 min 在小单上就是 10-50bps」。

## 边界

`notional=0`、`min_fee=0`、比例费恰等于 min_fee 的临界点(有效 bps 连续、取 max 无跳变)。
