## 2026-07-28 · drawdown breaker latches to REDUCING, not HALTED (qs-cyre,#TBD)

- **变更**: `RiskManager.max_intraday_drawdown_pct` 的 AUTOMATIC circuit breaker 触发后，
  `TradingState` latch 目标从 `HALTED` 改为 `REDUCING`（`src/quant/execution/risk.py`）——
  止损后出场门保持敞开（reduce-only 放行），加仓/开仓一律拒；`HALTED` 保留给
  `RiskManager.halt()` 的手动"停且冻"，语义完全不变（连 reduce-only 都拒）。裁决依据：
  Nautilus `risk/engine.pyx`（v1.221.0）实证 HALTED 拒绝一切 Submit/Modify 含
  reduce-only，REDUCING 放行 reduce-only、拒绝加仓——我们复刻的 `TradingState` 三态本就是
  Nautilus 的 analog，这个 latch 目标的选择此前选错了。旧行为下一次自动触发的回撤断路
  会让整本 book 在人工 `resume()` 之前连自己的仓位都平不掉；新行为下止损后仍可减仓/平仓，
  只是不能再开新仓或加仓。断路器只从 `ACTIVE` 升级，不会把已存在的手动 `HALTED` 降级为
  `REDUCING`。解除路径未变：仍是显式 `resume()` 回 `ACTIVE`，本票不涉及。
  `tests/execution/test_risk_trading_state.py` 逐条改写/新增（每条 docstring 引用
  Nautilus 证据），`replay-decisions` golden 照跑不变（风控在权重下游，必要不充分，
  真正验收看语义测试）。见 `bd show qs-cyre`。
