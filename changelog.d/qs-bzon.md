## 2026-08-30 · CPCV 路径 Sharpe:平坦路径不再报成 0.0(qs-bzon,#712)

- **修复**:`quant.experiment.overfitting._series_sharpe` 的零方差路径由 `0.0` 改为 `-inf`,
  与同模块 `_col_sharpe` 对齐(qs-pbbj / #555 已在列这一侧做过同一次修正,理由相同:把未定义
  Sharpe 填成 0 会让「现金」排在**每一条真亏损之上**)。`path_sharpe` 是一张 paths × configs
  的表,任何人拿它排序,`0.0` 就会把一条从不承担风险的惰性配置顶到头名。
- **为什么是 `-inf` 而不是 `NaN`**:`NaN` 会被 `.mean()` / `.max()` **静默跳过**,惰性路径于是
  从排序里消失 —— 那是**宽松**方向。`-inf` 在这里是保守方向,且让同一个模块里「未定义的
  Sharpe」只有一个意思。
- **影响面(已核)**:`path_sharpe` **只进报告、不进选择**。两个 research 消费方
  (`zz1000_futures_hedge_e2e.py:331`、`scout_gate_c7_readjudicate.py:446`)都把它显式**排除**在
  落盘 JSON 之外;`cpcv_pbo` 的 `pbo` 由 `_col_sharpe` 那条腿算,不经过本函数。
  **没有任何已落账的数字改变。** 非退化路径逐位不变(有阳性对照钉住)。
- **探针**:`tests/probes/test_qs_bzon.py` —— 走公开 API `cpcv_pbo`,三条真亏损配置 + 一条零方差
  「现金」列。修复前 1 红 3 绿,修复后 4 绿。
