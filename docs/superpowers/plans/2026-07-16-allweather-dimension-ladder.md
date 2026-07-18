# 计划:维度假说检验 + 全天候因子择时工具(2026-07-16)

回答用户问题「其他市场择时无增量,是不是只因维度不够?」并交付标准化全天候工具。
承接 PR #252(引擎 `quant.factortiming` + 数据源 `quant.data.factors` 已合 main)。

## 假说与实验设计

**H(维度假说)**:择时溢价 ≈ f(KJ/T 与 K 的信息广度),单一小市场失败是因为 K 太小。
对立解释:①验证窗太短(λ 不可识别);②那些市场本就没有可择时结构。

**判别实验(同市场对照,排除"市场不同"混杂):**

1. **CN 关键实验**(fornax jqdata 个股横截面):同一 A 股市场、同一 OOS 窗口
   - 低维臂:6 个指数价差因子(已有,timed 0.22 ≈ static 0.25)
   - 高维臂:hs300+zz500+zz1000 PIT 成员 → ~17 个风格因子(动量/反转/波动/beta/
     Amihud/52 周高/隔夜 + size/BP/EP/SP/DP/换手族,估值来自 jqdata valuation)
   - 若高维臂择时增量显著转正 → 维度假说成立;若仍无 → 维度不是充分条件
2. **US 维度阶梯**:同窗口 K∈{5,20} × J 阶梯 → KJ∈{25,115,540,1600} 溢价曲线(数据已有,补同窗对照)
3. **结构性结论**:FX/crypto 的 K 无法自然扩大(可交易因子就那几类)→ 它们的
   低维是结构性的,正解是并入 global 池(#252 已证:0.23 vs 0.09)

## 全天候工具 `quant.factortiming.allweather`

数据留存标准化(hedge fund level):
- **所有市场因子收益统一落 `FactorReturnStore` 契约** `(factor_id,date,ret)`,
  committed 到 `market_data/factors/`:US(已有 KF)+ `CN_*`(fornax 回传)+
  `FX_*`/`CRYPTO_*`(refresh 脚本产出)
- ~~catalog 注册 derived 因子~~(**裁剪,2026-07-16 审查后确认**:derived 因子由自家管线产出,store 即其 source of truth;catalog 只映射 vendor 拉取序列。`load_factors` 的 vendor 路径不服务 `CN_*`/`FX_*` id 是刻意的——allweather 经 `load_factor_library` 直读 store)

模块 API:
- `load_factor_library(markets, store=...)` → 合并的 date×factor 面板(按前缀归市场)
- `run_allweather(library, config)` → `AllWeatherResult`:当期目标书权重、λ 序列
  + 横跳诊断(风控仪表盘)、轮动换手、毛/净 Sharpe、分市场归因
- CLI `quant allweather`(表格 + `--json`)
- 测试:tmp store 合成数据,零网络,mypy strict

## 数据工程(fornax,隔离 worktree `~/workspace/zc/ft_allweather`)
- `research/factor_timing_nagel/cn_stock_factors.py`:读 `~/dataset/cn_stock`
  (price: paused/涨跌停/factor;valuation: pb/pe/ps/turnover/流通市值/股息率),
  月频十分位 L/S,formation 日剔除停牌/涨跌停锁死(可交易纪律),PIT membership
- 产出 CSV rsync 回本地 → 审计(覆盖率/缺口/极值)→ commit

## 审查协议(用户指定)
开发+自测后:独立 reviewer subagent(只读)按【需求完整性/逻辑正确性/边界情况/
代码质量/测试覆盖/实跑结果】六维审查 → 修复清单 → 主线程修复 → 复验,循环至
审查线程确认目标完整实现并给出验证依据。

## 交付
中文报告(维度问题直接证据 + 工具手册)、changelog、PR(分支 `claude/allweather-cn-highdim`)。
