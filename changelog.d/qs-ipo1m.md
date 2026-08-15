## 2026-08-15 · 美股 IPO 上市事件轴:含退市的 cohort 与上市后第一个月研究(qs-ipo1m,#677)

- **新增**:`quant.data.ipo` —— 上市事件轴(symbol x ipo_date x offer price),2019+ 全量
  **含已退市/被并购发行人**。事件研究第一次需要「过去定义的 cohort」,而 Yahoo v8 对这些
  ticker 返回 Not Found、`RawSource` 只在 fornax 说话:拿它们任何一条拼队列,少掉的正好是
  失败与被收购的那一半。PIT 由 seam 强制——`delisted` 是**今天的快照**,存但绝不出
  `quant.data.ipo.pit`;SPAC 按 $10.00 发行价机械分类(代价写在 `config/data_contracts/us_ipo.yaml`)。
- **新增**:`quant.data.sources.stockanalysis_src` —— 同 vendor 日线,退市票照给。三个 vendor
  特性写进适配器而非调用方:date-only 时间戳(按构造满足 `CONTEXT.md` 的收盘时刻约定)、
  **缺上市当日 bar**(已对 Yahoo 在 UBER/LYFT/RIVN/ARM/IPSC 上逐日核对:共有日期收盘差
  <0.5%,唯一缺的就是首日)、被并购 ticker 返回 301 时抛 `SymbolRedirectedError` 而不是把
  收购方历史顶包。复用 ticker(`CYT` 是 2005 年 Cytec 而非 2021 年 Cyteir)由
  `first_bar_matches_listing` 在 cohort 侧拦——adapter 只有 ticker,没有身份。
- **新增**:`quant.alpha.ipo_event` 四个事件时间因子 + `research/ipo_first_month_e2e.py`
  (20 格预注册网格,基准是 naive cohort 而非零)。结论见
  [上市后第一个月](ideas/post-ipo-first-month.md)。长仓 only:次新股借券不可得,空腿是假成交。
