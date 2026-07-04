# qlib 挖矿实验室与首轮诚实结果

> 一句话:我们把微软 qlib 装进一个**隔离实验室**(`qlib_lab/`)负责海量提出因子候选,
> 我们自己的门禁(purged-CV / Deflated Sharpe / 成本模型)负责处决;首轮 24 个候选里
> **波动率家族真实存活**(三个窗口全部通过 IC 阈值,L/S 净 Sharpe 0.71–0.82),但为整个
> 搜索付费后 P(real) 只有 0.74,不到 0.95 的诚实线 —— **在 74 只的宽度上被正确拒绝**。

## 为什么要一个"实验室",而不是把 qlib 装进主环境

qlib 带来三件我们缺的东西:声明式**因子表达式引擎**(`Ref($close,20)/$close-1` 一行就是
一个因子)、Alpha158/360 预置因子库、以及 LightGBM→Transformer 的训练管线。但它同时拖
一整车重依赖(mlflow / gym / cvxpy / pymongo / jupyter)。所以 `qlib_lab/` 是一个**独立
的 uv 项目**(自己的 lockfile、自己的 venv),主环境永远不安装 pyqlib;耦合单向 ——
实验室 import `quant`(读数据、写 vault),`src/quant` 零 qlib import。删除整个能力 =
删一个目录 + 一个 CI job + 一个 yaml 块。

数据契约只有一个:staging CSV `date,open,high,low,close,volume,factor`(价格已复权、
`factor=1.0`),`qlab pipeline --recipe X` 一条命令完成 stage → dump(qlib .bin)→ mine。

## 首轮扫描:24 个候选,5 日前瞻 label

配方 `qlib_lab/configs/us_dev_sweep24.yaml`:committed 基线的 74 只美股单票
(2010→2025,eval 2018+),动量/反转/波动/RSV/量价相关/K线形态 × 多窗口共 24 个表达式,
label 是 5 日前瞻收益(日频 label 在大盘票上 IC≈0,第一晚已实测)。结果:

| 候选 | eval 窗口日频 rank IC | 结论 |
|---|---:|---|
| **vol20 / vol60 / vol120**(收益率滚动波动) | **+0.026 / +0.020 / +0.024** | **全家族存活** —— 不是幸运窗口 |
| mom252_21(12-1 动量) | −0.019 | 弱反转,勉强过线 |
| 其余 20 个(动量/反转/RSV/量价/K线) | −0.013 ~ +0.005 | 全部低于阈值,如实丢弃 |

n = 2011 个 OOS 交易日。**波动率家族三个窗口同向、同量级 —— 这是结构性信号的样子**
(高波动票下周平均涨得更多:风险溢价的横截面体现)。

## 过闸:框架为整个搜索付费

`research/qlib_vault_showcase.py`(可复现)把幸存者 + 一个家族 rank 集成(不挑窗口、
不拟合参数)送进标准漏斗 `gate_vault_factor`:月度分位 book、purged/embargo OOS、
US 实测成本、**n_trials = 31**(24 个挖矿候选 + 1 个集成 + 6 种 book 配置 ——
每一次尝试都算一次 trial,Deflated Sharpe 为全部付费):

| book | 净 Sharpe(OOS) | P(real \| 31 trials) | 判定 |
|---|---:|---:|---|
| vol120 L/S | **0.82** | 0.74 | REJECT |
| vol_ens(20/60/120 rank 平均)L/S | 0.81 | 0.73 | REJECT |
| vol60 L/S | 0.78 | 0.70 | REJECT |
| vol20 L/S | 0.71 | 0.61 | REJECT |
| vol20 低波多头(long-only) | 0.55 | 0.41 | REJECT |

数据质量、truncation 不变性、trade_mode、成本 —— 全过;唯一拦下它的是 **Deflated
Sharpe**。这不是失败,这是框架在说真话:31 次尝试之后,0.8 的 Sharpe 在 74 只票上
不足以证明不是运气(记分板上它诚实地排在第 5,`blocked_by = deflated_sharpe`)。

## 这个结果"有意义"在哪

1. **信号是真的,宽度不够** —— IR = IC × √Breadth。同样 +0.02 的 IC,74 只票撑不起
   0.95 的置信线;fornax 面板有 2000+ 只(hs300+zz500)、3000 只(美股全量)。
   `qlab pipeline --recipe configs/cn_hs300zz500_ohlcv.yaml` 就是为此准备的下一步。
2. **整条自动化链路被真实数据验证**:recipe → 挖矿 → vault(因子值+元数据+多重检验
   记账)→ 门禁 → ledger → 本页 + Streamlit 展示,零人工判断点。
3. **每个数字可复现**:因子值和净值曲线 committed 在 `research/vault/`
   (parquet + meta.json),ledger 行在 `research/ledger/`,脚本一条命令重跑。

## 去哪里看

- **Streamlit**:研究记分板 tab → "qlib 挖矿 vault" 区(因子表 / 策略表 / OOS 净值曲线,
  离线跑在 committed 数据上)。
- **代码**:`qlib_lab/`(实验室)、`quant.vault`(统一持久化)、
  `quant.experiment.vault_gate`(回灌门禁)、`research/qlib_vault_showcase.py`(本轮复现)。
- **设计 spec**:`docs/superpowers/specs/2026-07-04-qlib-alpha-lab-design.md`(仓库内路径,
  未发布到文档站)。

## 与已有页面的关系

- 多重检验为什么必须付费:[参数、超参与过拟合的边界](parameters-and-hyperopt.md)
- 低风险异象的经济学:[低风险与质量](../catalog/04-lowrisk-quality.md)
- alpha 的生命周期:[alpha 从哪来又为什么消失](where-alpha-comes-from.md)
