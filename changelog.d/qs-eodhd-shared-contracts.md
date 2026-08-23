## 2026-08-23 · 共享 EODHD 镜像入仓:13 份数据契约(US 期权 / 基本面 / 真 SUE / 国债曲线)

- **新增**:`config/data_contracts/` 下 13 份新契约,声明 fornax 上 `~/dataset/eodhd`(xch
  维护、我们只读)这一整根此前对 warehouse **完全不可见**的数据面。契约的 `path` 都经
  `SOURCE_ROOTS` 解析,而那张表不认识这个根 —— 于是 1.4 GB 美股期权链和 431 MB 基本面躺在
  盘上却报"未落盘"。实测逐个文件写入,不是猜:`quant warehouse-report --inventory` 的已落盘
  轴从 32 增至 45(+15.3 GB)。契约字段与 `docs/deep/data-governance.md` 一致,每份的 `notes`
  按模板要求写的是**这份数据典型的误用方式**。
  - `us.options_eod` —— 卖方差战役卡住的那根轴。10 个标的 × 2.8 年,含 bid/ask、vendor IV、
    全套 greeks 与 OI。深度不足以过 DSR 闸,定位是执行/定价对账源。
  - `us.fundamentals_snapshot` —— `pit: false` 就是标题:重述后的历史 + 14,070 只**活着**的
    票 = 双重前视。PIT 基本面仍走 `us.edgar_fundamentals`。
  - `us.calendar_earnings` —— actual/estimate 齐全,仓内**第一次**有真 SUE;但窗口一直排到
    2026-11-30(未来的预告),不按自身时钟过滤就是前视。
  - `xa.bonds` —— 240 条收益率曲线点回溯到 1987;列里是**百分数收益率不是价格**(`^TNX`
    量纲 bug 同一类陷阱)。
  - `fx.ibkr_daily` / `fx.eodhd_daily` —— 独立第三方 FX 源;并记下 994 个"pair"里约 657 个是
    合成交叉盘,必须先过 `quant.data.fx` 的可交易筛。
  - 另有 `global.eod_all_exchanges`(65 交易所,比我们停摆的 raw 更新更宽)、
    `us.intraday_1h_shared`、`xa.indices`、`us.corporate_actions`、`fx.ibkr_intraday`、
    `us.economic_events`、`macro.indicators_shared`。
- **变更**:`scripts/warehouse_inventory.py` 的 `SOURCE_ROOTS` 增加 `eodhd_shared` →
  `~/dataset/eodhd`。该镜像**不是**我们的 SoT —— SoT 仍是 data_lake 下的 `raw/eodhd`;
  注释把这条边界写在了表里。
- **修复**:`quant warehouse-report --inventory` 的 help 指向 `scripts/eodhd_archive.py
  --inventory`,而那个脚本并不产出 inventory;真正的 feeder 是
  `scripts/warehouse_inventory.py --out`。

PR: #710
