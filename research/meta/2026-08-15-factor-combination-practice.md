# 方法学备忘:多因子该怎么合成,以及它在这次 IPO 研究里改变了什么

**Date:** 2026-08-15 **PR:** #677 **触发**:对 round 1(`research/ipo_first_month_e2e.py`)
「单因子 + 阈值 + 等权」这套做法的质疑 —— 真正的 quant 不该上 ML / 数学模型 / 主成分,
把很多候选因子按相关性拼起来吗?

这份备忘做两件事:(1) 把「桌面上到底怎么做」写清楚,分清哪些是共识、哪些是流行的误解;
(2) 把这套做法**真的跑一遍**(`research/ipo_first_month_model_e2e.py`),看它改变了什么结论。

结论先说:**质疑里有两条是对的,而且改了之后结论确实变了 —— 变得更差,不是更好。**

---

## 一、桌面上的共识做法(systematic equity / prop shop)

### 1. 估计层:截面标准化 → 多元估计 → 正则化合成

| 步骤 | 做法 | 为什么 |
|---|---|---|
| 标准化 | 每个日期把因子在**截面**上 z-score / 分位化 | 让不同量纲、不同厚尾的因子可加;避免一只 300% 的 pop 主导整本书 |
| 多元估计 | **Fama-MacBeth**:每个日期跑一次截面回归,再对系数时间序列取均值 + **Newey-West** | 对截面异方差天然稳健;重叠期收益的自相关必须 HAC 修正,否则 t 值虚高 |
| 共线性 | 先看**相关矩阵 / PCA / VIF**,再读系数 | 两个相关 0.9 的因子放进同一个回归,系数会变成互相抵消的巨值,谁都不显著 |
| 合成 | IC 加权 / **ridge**(L2)/ 等权 z | 权重本身要**样本外因果**估计;正则化是小样本下唯一诚实的「ML」 |

### 2. 组合层:风险预算,不是等份

按 1/σ 或风险平价配权、单票上限、目标波动、换手惩罚。**但**——

### 3. 一条被广泛忽略的实证:1/N 很难被打败

DeMiguel-Garlappi-Uppal(RFS 2009)在 7 个数据集上比了 14 种优化规则,**没有一种在样本外
Sharpe 上稳定胜过 1/N**;估计误差吃掉了优化的全部收益。他们估算:25 只资产要 ~3000 个月
的估计窗口,均值-方差才开始赢过 1/N。

所以「等权=不专业」是个误解。等权是**基准**,别的方法要赢它才算数。round 1 真正的缺陷
不是「权重太朴素」,而是**一次只看一个因子**。

### 4. ML 的位置:容量要配得上信噪比

这次的**有效样本量**:1369 个上市事件,持有 20 天 → 独立观测大致就是 1369 个;
特征 7-8 个;信噪比是月度截面收益(R² 千分位)。在这个规模上:

- **能做**:岭回归 / 逻辑回归 + 强正则(这就是 L2 意义上的 ML)、分位数分箱、简单集成;
- **做了会自欺**:梯度提升 / 深度网络。1369 个观测上一棵深树能把噪音记下来,而
  purged-CV 只能告诉你它过拟了,不能把样本变大。

行业观察也支持这个保守取向:AI/ML 理论上能让系统化策略适应新 regime,**但目前几乎没有
证据表明它做到了**([CAIA](https://caia.org/blog/2020/12/15/hedge-fund-battle-discretionary-vs-systematic-investing))。

因此 round 2 的「ML 档」是 **rolling ridge**(池化截面、`embargo=19` 防目标未实现泄漏),
不是 GBM。这是容量匹配,不是偷懒。

---

## 二、把它跑一遍,结论变了什么

因子从 4 个扩到 8 个(加 `log_dollar_vol` / `parkinson_vol` / `log_offer` / `cohort_heat`),
估计面板从「只在进场日」改成**稠密**(ages 2..22,26 991 个 name-day),这样截面才有约 12 只
可标准化、可回归。

### 发现 1:round 1 的两个「独立发现」是同一个

`pop` 与 `discount` 的相关系数 **0.92** —— 它们是同一个量(离发行价多远)在相隔几天的两次
测量。round 1 把两个 |t|≈4 当作两条证据,**实际上是一条**。8 个因子的 PCA 参与比只有
**5.58**。

### 发现 2:重叠窗口让 t 值虚高约 3 倍

20 天前瞻收益在日频上重叠 20 天,朴素 t 假设各日独立。HAC 修正后:

| 因子 | mean IC | 朴素 t | **NW t** |
|---|---|---|---|
| `parkinson_vol` | −0.1228 | −13.77 | **−4.73** |
| `log_offer` | +0.0932 | +10.34 | **+3.51** |
| `discount` | −0.0816 | −8.91 | **−3.19** |
| `pop` | −0.0593 | −6.55 | **−2.19** |
| `drift` | +0.0456 | +4.85 | +1.69 |
| `turnover_decay` | −0.0036 | −0.37 | −0.14 |
| `log_dollar_vol` | +0.0018 | +0.21 | +0.07 |

**任何报 IC t 值而不说明重叠修正的研究,默认要打 √h 的折。**

### 发现 3:多元一上,大部分信号消失

7 因子一起回归,立刻炸给你看什么叫共线性:

```
pop         +6223.458%   t  1.03
discount    -6225.187%   t -1.03
```

两个巨值互相抵消、谁都不显著 —— 0.92 相关的教科书症状。按 VIF>5 规则剔除 `pop` 后重跑
(6 个回归元,1258 个可识别截面,NW lag 20):

| 项 | 20 天溢价 | NW t |
|---|---|---|
| `log_offer` | −3.891% | **−2.84** |
| `log_dollar_vol` | +2.484% | **+2.35** |
| `discount` | −1.763% | −1.79 |
| `parkinson_vol` | −1.710% | −1.26 |
| `drift` | +1.318% | +0.90 |
| `turnover_decay` | −0.722% | −0.65 |
| intercept | −1.272% | −1.22 |

三条要记的:

1. **单变量最强的 `parkinson_vol`(NW t −4.73)多元下只剩 −1.26。** IPO 里的「低波效应」
   大部分是规模/价格轴换皮。
2. **只有 2 个因子 |t|>2,而它们彼此相关 0.61、符号相反** —— 更像一条「规模/价格」轴被拆成
   两个互相抵消的系数,而不是两个独立的赌注。
3. **截距(cohort 自身的漂移)在控制之后不显著**(t −1.22)。那 −2.55% 有相当部分是**成分**
   造成的:又便宜、又不流动、又高波的一堆票。

---

## 三、这对 round 1 的判决意味着什么

判决方向**没有翻**(细节见 `research/rejected/post_ipo_first_month.md` 与 round 2 的判决表),
但**理由的强度变了**:

- round 1 说「截面信号是真的(两个 t≈4),但池子往下漂、空腿借不到券」;
- round 2 说「那两个 t≈4 是**一个**信号,重叠修正后更小,**多元控制后基本不显著**;
  池子的漂移本身在控制成分后也不显著」。

也就是说:**做得更严谨之后,可主张的东西变少了,而不是变多了。** 这正是这套方法的用途 ——
它不是用来把弱信号加工成强策略的,是用来防止你把一条信号数成三条。

---

## 四、给下一个 agent 的可复用规则

1. 报 IC 必须同时报 **HAC(Newey-West, lag = 持有期)** t 值;重叠窗口的朴素 t 无效。
2. 多因子进模型前先跑 **相关矩阵 + PCA 参与比 + VIF**;VIF>5 就剪,剪枝规则**写死在代码里**,
   不能看着结果调。
3. **等权是基准不是稻草人**(DeMiguel 2009);任何加权方案要在样本外赢它才算数。
4. ML 的容量要配有效样本量。~10³ 量级的事件 + 7 个特征 → 正则化线性;GBM/DNN 在这里是自欺。
5. 事件研究要把 **beta 和 alpha 分开**,而且对冲腿必须是**真的能借到券**的东西
   (本例:IWM,不是那些次新股本身)。

## 参考

- [DeMiguel, Garlappi & Uppal (RFS 2009), *Optimal Versus Naive Diversification*](https://academic.oup.com/rfs/article-abstract/22/5/1915/1592901)
- [Petersen, *Estimating Standard Errors in Finance Panel Data Sets* (NBER w11280)](https://www.nber.org/system/files/working_papers/w11280/w11280.pdf)
- [AQR, *Systematic Equities: A Closer Look*](https://www.aqr.com/Learning-Center/Systematic-Equities/Systematic-Equities-A-Closer-Look)
- [CAIA, *Hedge Fund Battle: Discretionary vs Systematic*](https://caia.org/blog/2020/12/15/hedge-fund-battle-discretionary-vs-systematic-investing)
- [Ritter, *IPOs: Updated Long-run Statistics*](https://site.warrington.ufl.edu/ritter/files/IPOs-long-run-returns-on-IPOs.pdf)
