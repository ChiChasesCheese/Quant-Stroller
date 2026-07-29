## 2026-07-29 · Nautilus 1.221→1.230 升级评估:裁决不升,Deribit 期权覆盖判词更正(qs-lwdv)

- **裁决**:隔离 py3.12 venv(不碰仓库 pin,`pyproject.toml`/`uv.lock` 全程未动)实测
  `nautilus_trader==1.230.0`(PyPI latest,2026-06-29)。三档对照(1.221→1.224→1.230,只换
  nautilus 一个包,pandas 2.3.3/numpy 2.4.6 与 `uv.lock` 完全一致)把破坏面精确拆成三类:
  (a) 环境 artifact(`lint-imports` PATH 问题,不算数);(b) py3.12 环境本身的问题,与
  nautilus 版本无关(prefect `GatherTaskGroup` abstract class × 19、`test_replay_matches_
  committed_golden[us_diversified]` 的 cp311→cp312 wheel ABI 浮点求和顺序噪声
  `max_abs_deviation≈2.78e-17`——已用真实生产环境 py3.11.5+nautilus 1.221.0 核实该测试
  2/2 全绿,证明与 nautilus 无关);(c) **真正可归因于 nautilus 版本本身的回归**——
  `nautilus_time_bars()`(`src/quant/data/tick/nautilus_bars.py`)与 `panel_view` 的
  `aggregated_N` 路径在 1.221 下全绿、1.224/1.230 下逐字节相同失败(`TestClock.
  advance_time_c` 抛 `to_time_ns was < time_ns (not monotonic)`,drop_partial 场景产出
  0 根 bar)。另外发现 `nautilus_trader>=1.222`(Deribit adapter 首次出现的版本)起
  `requires-python` 变成 `>=3.12`——升级即项目 python 下限跟着提升,是比"换个依赖版本"
  大得多的决定。**裁决:不升,等 X**(qs-eiy0 py3.12 floor 决定 + qs-bwsq bar 聚合器回归
  排查两票都过前继续钉 1.221.0)。
- **判词更正**:`docs/adr/0010-nautilus-as-hard-dependency-retire-parallel-abstractions.md`
  的「Deribit 无原生适配器」判词已证伪并更正——源码 + 运行时实测确认 `DeribitProductType.
  OPTION`/`OPTION_COMBO` 存在,`instruments_from_pyo3` 能把期权 instrument load 成
  `CryptoOption`/`CryptoOptionSpread`,`adapters/deribit/data.py` 有期权专属的
  `_subscribe_option_greeks`,订单簿/下单路径通用不按品类过滤。qs-y1na 的 `BaseBroker`
  桥保留理由从「无原生适配器可选」改为「原生适配器存在但迁移没有紧迫性,桥已建好在用」。
  `OrderStatus` 的 `VOIDED` 枚举分歧(jao4 记录的风险)核实仍未出现——1.230.0 里 Python/
  Rust 两侧都还是 14 态。
- **产出**:`bd show qs-lwdv` notes(完整三档对照数据 + Deribit 源码取证)、跟进票
  qs-eiy0(py3.12 floor 决定)、qs-bwsq(bar 聚合器回归排查)。本票零 pin 变更;收工前
  `uv sync` 确认仓库环境回到 1.221.0 且全量测试仍绿。
