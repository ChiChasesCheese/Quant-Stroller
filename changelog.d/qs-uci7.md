## 2026-07-28 · 分钟档成本 cadence + LatencyModel 接线——v0.7 分钟研究闸的钥匙(qs-uci7, ADR-0011, #590)

- **新增**:`quant.core.cost_model.cost_profile`/`cost_bps` 加 `cadence: str = "daily"` 轴(默认
  值保证既有调用零变化)。`market_data/reference/cost_profiles.csv` 加 `cadence` 列,同一 seam
  里补 `us.stock`/`crypto.spot` 的 `minute` 档(不另起平行结构)。标定**有实测出处,不拍脑袋**:
  真实 EODHD 1m 数据(SPY/AAPL,55 天)实测 Corwin-Schultz 半价差呈经典 U 型——开盘 30 分钟价差是
  午盘的 1.63x(SPY)/2.65x(AAPL)(`research/logs/adhoc_measure_ushape.py`),分钟档对 spread+impact
  两腿取 2.0x(留有余量,低于实测比值);crypto 分钟档 aggressive 档 fee 从 maker 2.0bps 改判 taker
  10.0bps(分钟紧迫性等不及被动单成交),spread 同样 x2.0(自家 BTC/ETH 周末 vs 工作日价差探测未见
  crypto 特有的流动性周期溢价,`research/logs/adhoc_measure_crypto_cycle.py`,故沿用跨市场先验而非
  编一个 crypto 专属数);us.stock central 5.4bps vs 日频 2.8bps(1.93x),crypto central 14.0bps vs
  日频 12.0bps(1.17x,较小是因为 crypto 日频档本就假设 taker/紧迫执行,分钟惩罚主要体现在假设"耐心
  执行"的股票日频基线上)。`cn.stock`/`fx.spot` 分钟档**显式缺失**(cn: fornax jqdata 只有日线,
  没有分钟数据源;fx: Corwin-Schultz 对做市商报价的 FX 日频已经没意义,分钟更没有可用 tick 数据)——
  `cost_profile(market, cadence="minute")` 对未测市场**抛错**而不是静默退化成便宜的 flat fee,这正是
  这条 cadence 轴存在的理由。`quant.backtest.costs.ProfileCost` 加 `cadence=` kwarg 转发。
- **新增**:`NautilusEngine` 接 `LatencyModel`(`_make_latency_model`,旁接在既有 `_make_fill_model`
  边上)。默认 `latency_model_base_nanos=0` → 不挂任何 LatencyModel 对象(Nautilus 自身的零延迟路径,
  不是 `LatencyModel()` 自己的默认值——那是整整 1 秒,会悄悄改掉每一个既有回测),日频行为
  byte-for-byte 不变。IB 网关本身本仓库没有(no ib_insync/ibapi 依赖、无 gateway 启停脚本,票据 notes
  里"已有 IB 往返延迟数据"的断言核实后是不准的)——改用本仓库真实接入的 broker(Alpaca 分纸面 API)
  做同类真实网络往返测量:warm/keep-alive ~75ms,cold(全新 TCP+TLS)~235ms(8 次 curl 探测,
  2026-07-28,没起本地进程所以没有"测完关掉"这一步)。
- **验证**:`uv run quant replay-decisions --book {us_diversified,overnight_etf} --against golden`
  两本 book 逐位匹配(日频判决零变化,硬验收);新测试
  `tests/backtest/test_cost_model_minute.py`(cadence 守卫:分钟档全场景严格高于日频且 ≥1.1x,
  us.stock central 有 ≥1.8x 的实测余量;未测市场抛错)、
  `tests/backtest/test_nautilus_engine_latency.py`(默认零延迟不挂模型 + golden 不变 + 大延迟确实
  推迟成交价)、`tests/experiment/test_minute_cadence_gate_demo.py`(同一合成全换手信号,过真实
  `run_experiment` 闸:日频成本下 PASS,分钟成本下 REJECT——这正是不做分钟档会得到的假通过)。
  `uv run pytest`(1195+ passed,唯一失败是既有已记录的 `.baseline_cache` 状态 flake
  `test_dryrun_book_suite.py::test_suite_has_no_unexplained_problems`,stash 本票 diff 后在 main
  上同样复现,与本票无关)+ ruff check/format + `mypy src`(451 files 全绿)+ `lint-imports`
  (8 kept / 0 broken)。
