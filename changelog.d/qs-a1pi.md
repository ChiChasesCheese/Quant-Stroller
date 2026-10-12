## 2026-08-17 · IBKR 外汇 raw 区读取器 + 归档(qs-a1pi,#700)

- **新增**:`quant.data.raw_ib` —— IBKR raw 区读取器(`raw/ib/forex/<PAIR>/<1d|1h>/<MIDPOINT|BID|ASK>.parquet`):
  `ib_forex_bars` 给 `[ts,ohlcv]` UTC bars(FX 无成交,IB 的 `volume=-1` 哨兵归零)、
  `ib_forex_spread` 从 BID/ASK 给逐 bar `spread_bps`(FX 成本模型此前缺的输入)、`ib_forex_pairs`;
  `IbForexSource`(`ib_fx`)是其 `DataSource` 外壳。归档器 `research/ib_archive.py --tier fx`:
  14 对 IDEALPRO 现汇,日线 `30 Y` 一次拿全、小时线按 `2 Y` 分页,可续跑。(#700)
- **说明**:fornax LAN 出口只放行境外 :443,IB 网关 4000/4001 不通(根因记入
  `docs/reference/fornax-environments.md`);IBKR 执行迁到 chi-mini,fornax 仅研究/回测,
  故不含任何 fornax 出口挂钩。
