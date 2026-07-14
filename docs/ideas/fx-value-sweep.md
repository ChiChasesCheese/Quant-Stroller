# FX value 参数扫描

> `fx_value` 的参数敏感度扫描(lookback × holding 网格)。全部 9 格 REJECT——Sharpe 0.39–0.61,被 DSR 闸门拦下。结论:FX value 在参数空间里没有"隐藏的甜点窗口",边际改善不足以穿过多重检验门槛。

## 一句话

扫描 FX value 的 lookback(回看窗口)和 holding(持有期)参数组合,看是否存在"某个窗口特别好"的甜点。

## 结论

无甜点。9 个参数组合全部 REJECT。Sharpe 最高的组合(0.61)仍被 DSR 折价后不及门槛。详见 [G10 FX value](fx-value.md) 的主页面——那里有完整的经济故事与证伪记录。

## 延伸

- [G10 FX value（发达货币的均值回归）](fx-value.md) —— 主思路页(含 2026-06-29 证伪更新)
- [多重检验与回测过拟合](../concepts/multiple-testing.md) —— 为什么参数扫描也要过 DSR
