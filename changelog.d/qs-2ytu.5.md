## 2026-10-13 · FRED DGS10 reader + constant-maturity Treasury total return(qs-2ytu.5,#743)

- **新增**:`quant.data.raw_carry.fred_daily`(读 raw/fred 任意 FRED 日序列,`.` 缺值丢弃不补零)、
  `par_bond_price` / `cmt_total_return`(从 10 年期 CMT 收益率重建恒定久期国债日总回报:前一日按面值
  买入、次日按新收益率重定价 + ACT/365.25 应计票息)。`scripts/carry_raw_archive.py` 新增
  `fred/DGS10.csv` 归档源。服务于 podZ 养老金月末再平衡研究(`research/pods/podZ_pension_rebal/`)
  的债券腿,#743。
