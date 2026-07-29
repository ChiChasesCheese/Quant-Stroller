## 2026-07-29 · Nautilus Instrument 手数/tick 接对 instrument_spec,发现原生强制的上限(qs-30mv,#PR_NUMBER)

- **修复**:`NautilusEngine._instrument_for`(`src/quant/backtest/nautilus_engine.py`)
  的 us.stock / cn.stock 分支不再用 `TestInstrumentProvider.equity()`——那个夹具无论
  传入什么 venue 都返回 `lot_size=100`，cn.stock 的 100 手是**撞对**（yaml 恰好也是
  100），us.stock 却悄悄读到错的 100（yaml 是 1），只是没有测试响亮到让人注意。新增
  `_equity_from_spec()` 从 `instrument_spec(market)`（`config/markets/*.yaml`）构造真实
  `Equity`（`price_increment`/`lot_size` 都对，与 `target_shares` 同一个 source of
  truth）。
- **裁决（二选一，票面倾向 1，实测后为混合结果）**：**构造侧**采用裁决 1——
  instrument 现在从 spec 建，不再是夹具巧合。**强制侧**降级为裁决 2——实测证明
  nautilus-trader 1.221.0 的 `Instrument.make_qty` 只按 `size_increment` 的**小数精度**
  取整（整数增量精度为 0），从不按整数倍/步长量化，`Equity` 类还硬编码
  `size_increment=1`；一张 lot_size=100 的 instrument 上下 150 股订单会被原样接受，不
  取整（`test_nautilus_lot_size_is_documented_decorative_not_enforced` 钉死这一行为，
  代码里附 `equity.pyx`/`base.pyx` 出处）。这是 nautilus-trader 这个版本的上游限制，
  不是我们的设计选择——`target_shares`（`quant.portfolio.sizing`）因此仍是唯一板手数
  强制层，`book_engine.py` 加了注释说明二者绝不能失联。
- **测试**：`tests/backtest/test_nautilus_engine.py` 新增 us.stock/cn.stock 的
  lot/tick 对齐测试 + 一条 decorative 守卫测试；`tests/backtest/test_book_engine.py`
  新增跨市场 `spec.lot_size == instrument.lot_size` 一致性测试（不再靠夹具巧合钉死
  cn.stock）。`uv run quant replay-decisions --book {us_diversified,overnight_etf}
  --against golden` 两 book 决策序列逐位 identical（预期如此：决策序列纯粹来自
  `spec.target_weights`，从不触达 Nautilus instrument 构造，这次改动的作用域完全在
  决策序列之外）。
- **范围外发现**：`config/markets/crypto_option.yaml` 的 `contract_size` 从未映射到
  Nautilus `OptionContract`/`CryptoOption`（两类已在 1.221.0 确认存在）——期权
  instrument 构造（strike/expiry/underlying/settlement）代价远超本票的 equity 小修，
  另立 qs-odmp。
