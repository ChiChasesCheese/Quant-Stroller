# 公开 alpha 因子库 —— 归档与可组合性

网上公开的 alpha 大致分两层:**短周期价量 alpha 工厂**(Alpha101 / GTJA191 / qlib,单个弱、数量大、靠 ML 拼)和**同行评审的少量强异象**(OSAP / 学术因子,偏基本面、当先验)。本页归档它们的规模、输入、我们能不能算、开源出处/许可,以及**怎么组合而不踩多重检验的坑**。

## 归档表

| 库 | 数量 | 输入 | 我们能算? | 开源出处 / 许可 |
|---|--:|---|---|---|
| **WorldQuant Alpha101** | 101 | O/H/L/C/V/vwap/returns/cap | ✅ **已接入**:`quant.alpha.library.load_alpha101()`(via ta_cn,`--extra alphas`);~86 个可算,industry/cap 依赖的跳过有因 | 实现:**ta_cn(wukan1986, MIT, pip)**;公式:Kakushadze 2016, **arXiv:1601.00991** |
| **国泰君安 Alpha191** | 191 | OHLCV + vwap + amount + benchmark | ✅ **已接入**:`load_alpha191()`(同上);~180 个可算,benchmark 依赖的跳过有因 | 实现:**ta_cn(MIT)**;公式:GTJA 2017 研报《基于短周期价量特征的多因子选股体系》 |
| **Chen-Zimmermann OSAP** | ~212 已发表异象 | 价量 + 基本面(PIT) | 🟡 CN 部分(有 PIT 财务)· US 需 EDGAR | **openassetpricing.com**,含复现代码 + 数据;引用 Chen & Zimmermann 2022, *Critical Finance Review* |
| **Microsoft qlib Alpha158 / Alpha360** | 158 / 360 | 滚动价量特征 | ✅ CN/US 都能算(纯价量) | github.com/microsoft/qlib,**MIT** |
| **学术因子集**(FF5+mom / AQR / Hou-Xue-Zhang q5) | 5–10 | 基本面 + 价量 | ✅ 少而强(BAB/value/mom 已部分在仓) | Ken French Data Library · AQR Datasets · global-q.org(均公开,注明引用) |

**开源纪律**:实现任何一套时,在因子的 `tag`/docstring 里注明**来源 + 论文/研报 + 原始许可**;我们的实现是"按公开公式的独立复现",不搬运受限代码。

## 在我们数据上的可算性

| 底座 | 有什么 | 适配 |
|---|---|---|
| **CN A-share**(fornax jqdata) | OHLCV + `money`(成交额) + `avg`(≈vwap) + 市值 + PIT 财务三表 + PIT 指数成分 | **最富** —— Alpha101 ✅、GTJA191 ✅ 原生、OSAP 基本面部分 ✅、qlib ✅ |
| **US / 全球 npz** | OHLCV(无 amount / 无 cap) | Alpha101 大部分(vwap 近似)、qlib ✅、cap 依赖的略 |
| **FX / 商品 / crypto** | 多为 close/OHLC,部分无 volume | alpha 工厂受限;更适合 TS/carry/value |

算子原语(`quant.alpha.operators`:ts_rank/delta/correlation/decay_linear/ts_argmax/scale/signedpower/…,全因果)是两套 zoo 的共同底座。

## 怎么组合(关键:别踩多重检验)

**❌ 错**:191 个各跑一遍 `run_experiment` 挑最好——那是 191 次试验,DSR 把你 haircut 到死,且必然选出运气冠军。

**✅ 对**(框架已有零件):
1. **当特征不当策略**:alpha → `alpha/features.py`(cs_zscore/rank/neutralize/winsorize/lag)标准化成因果特征面板。
2. **先去冗余**:191 个高度共线(有效独立维度大概 10–30)。用 `alpha/orthogonalize.py`(对称/Gram-Schmidt 正交化)或 PCA/聚类砍掉重复,估**有效 breadth**。
3. **因果 ML 集成**:`model/combine.py`(`rolling_ridge` / `ic_weight`)或 LightGBM,把 N 个 alpha 压成**一个**横截面分数——**验证这个集成,不是每个 alpha**,`n_trials` = 模型/特征搜索的真实次数。
4. **CPCV 出分布**:`experiment/splits.py` 的 combinatorial purged CV → 集成 OOS Sharpe 的**分布**(PBO/DSR 要的就是它)。
5. **可解释性**:IC 衰减(`alpha/decay.py`)+ 特征重要性/SHAP,确认集成的钱来自哪些 alpha、是不是经济上讲得通,而非黑箱过拟合。
6. **当一条 breadth sleeve 进 Pod book**:和已确认的危机凸性腿(TSMOM、FX value)拼——宽 breadth 横截面 alpha + 正交凸性腿,才是真正 hedge-fund 结构。

**差异化**:所有人都建 alpha 动物园,几乎没人**诚实验证**。我们有 PIT + 生存者无偏的 CN 数据 + 反自欺闸门(DSR/PBO/CPCV/MinTRL)——能分清集成是真 alpha 还是过拟合。为什么这些闸门必要见 [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md)。
