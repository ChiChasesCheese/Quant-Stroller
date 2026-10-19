## 2026-10-19 · Treasury 拍卖事件表 + DGS2/DGS5 进 raw 区(qs-2ytu.27,#776)

- **新增**:`quant.data.raw_carry.treasury_auctions()` —— 读 `raw/fiscaldata/auctions_query_notes_bonds.csv`
  (Fiscal Data `auctions_query`,1979-> 全部 note/bond 拍卖:公告日 / 拍卖日 / 发行日 / 期限 /
  发行量),按拍卖日排序的类型化事件表;离线返回空表;单页存档若撑满 API 页上限即判截断并拒读。
- **新增**:`scripts/carry_raw_archive.py` 增加 `fred/DGS2.csv`、`fred/DGS5.csv` 与
  `fiscaldata/` vendor(vendor 原样、append-only、manifest 记 sha256)。podAO(Treasury
  供给日历,`ust_supply_calendar`)的数据底座;研究结论见 `research/pods/podAO_ust_supply_calendar/`。
