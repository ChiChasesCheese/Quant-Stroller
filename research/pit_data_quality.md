# PIT S&P 500 数据集 — 数据质量报告

> 由 `scripts/build_pit_artifact.py` 生成。这是横截面股票研究的 canonical 数据集:
> point-in-time 成分股、分红复权、稳健清洗、内容哈希版本化。

## 版本与覆盖
- **版本(内容哈希)**: `9bea68f524e0ce91`
- **复权**: 分红+拆股(YahooChartSource adjusted)
- **区间**: 2004-01-01 → 2026-06-01(22.4 年)
- **有价格的成分股**: 733 只
- **每日平均在册成员**: 414 只

## 清洗(robust_v2)
- **丢弃的垃圾票**(反复 >100% 单日 = Yahoo 对退市股的垃圾 feed): 6 只
  - BOL, CBE, CFC, CPWR, MEE, TIE
- **清洗置 NaN 的 cell 数**: 6744

## 已知缺口(诚实披露)
- **无价格的历史成员**(破产/并购后 Yahoo 清空): 253 只 → 这部分 ~80% 覆盖率的缺口会**轻微低估"输家"那一头**;研究 note 须说明。
- 样本: AABA, ABC, ABKFQ, ABMD, ACAS, ACS, ADS, AGN, AKS, ALTR, ALXN, AMCC, ANDW, ANRZQ, ANSS ...

## Survivorship 状态
- OK (delistings present) —— 有成员中途终止(退市),说明 PIT 去偏差生效,不是只看幸存者。

## 怎么用
```python
from quant.data.artifacts import load_artifact
close = load_artifact("sp500_pit_adjusted", "9bea68f524e0ce91", root="data/artifacts")
```
bulk parquet 在 `data/`(gitignored);本报告 + manifest 是可提交的 lineage。
