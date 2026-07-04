# 为什么"测试集效果好"不够:多重检验与回测过拟合

量化研究最根本的自欺不是"单个策略过拟合训练集",而是**"试了很多个,挑了表现最好的那个"**。为什么 train/test split 防不住、学术怎么证明、框架怎么实现、以及**为什么高失败率是设计而非 bug**。

## 1. 核心问题:从一堆里挑最好的 = 挑运气

假设你有 N 个**毫无真实 skill** 的策略(纯随机)。每个的真 Sharpe 是 0,但样本里的 Sharpe 会在 0 附近抖动。你挑出**样本 Sharpe 最高**的那个——它的 Sharpe 不是 0,而是这 N 个噪声里的最大值。

关键数学事实(Bailey & López de Prado):**零 skill 下,期望的最大 Sharpe 随试验数增长**,近似

$$ \mathbb{E}[\max SR_N] \approx \sigma_{SR}\Big[(1-\gamma)\,Z^{-1}\!\big(1-\tfrac1N\big) + \gamma\,Z^{-1}\!\big(1-\tfrac1{N e}\big)\Big] $$

(γ = Euler-Mascheroni,σ_SR ≈ √(1/年数) 是 Sharpe 估计的噪声)。**试得越多,这个"纯运气门槛"越高。** 所以:

> **一个回测 / 样本外 Sharpe,在不知道你试了多少次(N)的情况下,统计上不可解读。**

## 2. 为什么 train/test split 不够

| 它管的 | 它不管的 |
|---|---|
| **单个**策略在没见过的数据上还成立吗(防 in-sample 拟合)| 我挑出来这个,是不是 N 次尝试里最幸运的一次(多重检验)|

致命点:**测试集只在"一生用一次、非自适应"时才干净。** 你拿 44 个策略都去测试集上比一遍、挑测试集 Sharpe 最高的——**你就是在过拟合测试集**,它变成了第二个训练集。

这不是比喻,是被严格证明的:**Dwork et al. (2015), "The reusable holdout," _Science_** 证明,**自适应地反复查询留出集**(看一眼→改→再看,正是研究者真实在做的)会泄漏信息、让留出集失去统计效力。你光看了一眼 scoreboard 上的 44 个,就已经"碰"过它了。

**唯一真正干净的"测试集" = 搜索时还不存在的数据**(forward / 出设计期)。现有数据怎么切都可污染;真正没碰过的未来数据才是金标准——这就是为什么我们对 FX value 反复强调 forward 验证、并专门测了"发表后(≥2013)有没有衰减"。

## 3. 学术支撑(可引用)

**核心("好回测不知道 N 就没意义"):**

- **Bailey, Borwein, López de Prado, Zhu (2014), "Pseudo-Mathematics and Financial Charlatanism: The Effects of Backtest Overfitting on Out-of-Sample Performance," _Notices of the AMS_ 61(5).** —— 证明零 skill 下期望最大 Sharpe 随 √(log N) 增长;推导"最小回测长度";直言大量发表的回测很可能是假阳性。
- **Bailey & López de Prado (2014), "The Deflated Sharpe Ratio," _Journal of Portfolio Management_ 40(5).** —— 把上面做成可计算的 haircut(= 我们的 `deflated_sharpe` 闸门)。
- **Bailey, Borwein, López de Prado, Zhu (2017), "The Probability of Backtest Overfitting," _Journal of Computational Finance_.** —— PBO / CSCV:量化"样本内最优在样本外跑输中位数的概率"。

**测试集重用会失效(直接回答"测试集不够"):**

- **Dwork, Feldman, Hardt, Pitassi, Reingold, Roth (2015), "The reusable holdout: Preserving validity in adaptive data analysis," _Science_ 349.**

**整个因子文献本身被多重检验污染:**

- **Harvey, Liu, Zhu (2016), "...and the Cross-Section of Expected Returns," _RFS_ 29(1).** —— 全行业试了上千因子,"新因子"的 t 门槛应是 ~3.0 而非 2.0。
- **Harvey & Liu (2015), "Backtesting," _JPM_**;**Harvey & Liu (2021), "Lucky Factors," _JFE_.**

**最早的实证打脸(数据窥探):**

- **Sullivan, Timmermann, White (1999), "Data-Snooping, Technical Trading Rule Performance, and the Bootstrap," _Journal of Finance_.** —— 把"试了几千条规则"算进去,技术交易规则的超额收益基本消失。
- **White (2000), "A Reality Check for Data Snooping," _Econometrica_ 68(5)**;**Hansen (2005) SPA test.**

**教科书:** López de Prado (2018), _Advances in Financial Machine Learning_, Wiley(DSR、purged/embargo CV、CSCV/PBO 的系统化)。

## 4. 我们框架怎么实现这套文献

我们不是发明,是**直接实现 López de Prado / Harvey-Liu 这条线**:

| 文献机制 | 我们的实现 |
|---|---|
| Deflated Sharpe(按 N 的期望最大值折扣,**序统计**视角)| `experiment/gates.py::deflated_sharpe_gate` + `experiment/stats.py::expected_max_sharpe`(就是上面的公式)|
| **Harvey-Liu Sharpe 折价(按 N 校正 p 值,**逐检验**视角)** | `experiment/stats.py::haircut_sharpe` —— 把观测 Sharpe 的 t 值转单边 p、Bonferroni 放大 N 倍、再反解"幸存"的 Sharpe。Harvey-Liu 的题眼:折价是**非线性**的 —— 强信号几乎不掉、边缘信号几乎被砍光(`haircut_ratio`∈[0,1]),民间"砍一半"的规则是错的。和 Deflated Sharpe 是同一件事的两个角度(期望最大值 vs 逐检验 p 校正)。|
| Purged + embargo CV | `experiment/splits.py::purged_embargo_split`(防时序泄漏的单条 walk-forward OOS 折)|
| **Combinatorial Purged CV(CPCV,AFML ch.12)** | `experiment/splits.py::combinatorial_purged_split` —— N 组里每选 k 组当测试集(`C(N,k)` 种),各自 purge+embargo;`reconstruct_cpcv_paths` 把每个切分的 OOS 片段拼回 `C(N-1,k-1)` 条**全样本回测路径**,于是 OOS 指标(如 Sharpe)成了一个**分布**(PBO/DSR 想要的就是这个分布,而不是一个脆弱的点估计)。`n_backtest_paths(N,k)` 给路径数。|
| PBO / CSCV(回测过拟合概率)| `experiment/overfitting.py::probability_of_backtest_overfitting`(对整个 sweep 测"IS 最优在 OOS 是否反转")|
| 可见的分母(试了多少)| `experiment/ledger.py::scoreboard`(`quant scoreboard`)—— 把"开了几枪"摊开 |
| **诚实总报告(一站式前门)** | `stats.honesty_report` → `HonestyReport`:一次跑完整套(naive vs Lo 年化 Sharpe / PSR / MinTRL 需多少年 / Harvey-Liu 折价 / `significant` 总判决)。`research/grinold_pipeline_e2e.py` 手动跑的那套,封装成一个调用 |
| 最小业绩记录长度(MinTRL,Bailey-LdP)| `stats.minimum_track_record_length` —— PSR 按样本长度反演:这个 Sharpe 要多少观测才对基准统计显著(含 skew/kurt);和 minBTL 互补(那个是多重检验角度,这个是单策略显著性) |
| Sharpe 年化的序列相关修正(Lo 2002)| `stats.sharpe_annualization_factor` / `lo_annualized_sharpe` —— naive `√q` 年化假设 iid;正自相关的策略真年化 Sharpe **更低**(`η(q)=q/√(q+2Σ(q-k)ρ_k)`),又一处回测高估自己的地方 |
| 反推门槛(三条腿)| `stats.breakeven_sharpe`(过闸门需多少 Sharpe)/ `stats.max_trials`(一个 Sharpe 能扛几次试错)/ `stats.minimum_backtest_length`(试了 N 次后,这个 Sharpe 需要多少年回测才不算 N 次试错的期望最大值,Bailey & López de Prado minBTL)|
| 真正的样本外 | 强调 forward / 出设计期验证(见 [FX value](../ideas/fx-value.md) 的 holdout)|

每个进入 `run_experiment` 的想法都必须把"试了几次"作为 `n_trials` 传进 DSR 闸门——**门槛随搜索规模机械抬高,不靠自觉**。

### 已知缺口:N 必须跨轮累计,而不是每轮从零数(2026-07-03 澄清)

当前实现的 `n_trials` 是**每次调用传入的局部值**——`experiment/search.py` 传本次 sweep 的格点数,`promote()`/`book` 靠调用者手传。ledger 是 append-only、每 run 一行,`scoreboard` 也统计了每个 family 的 `n_runs`——**素材齐全,但 DSR 计算时并不回读它**。于是跨多轮研究同一个方向时,每轮只被本轮的试验数折扣,历史试验被"遗忘",闸门系统性偏松。

业界实践(Bailey & López de Prado 的 DSR 原论文及后续)有三个要点,对应三处改法:

1. **记录每一次回测,N 取研究计划内该方向的累计数**——不是"当前这批"。改法:`run_experiment` 默认 `n_trials = max(传入值, ledger 内该 direction 的累计数)`。
2. **N 应是"有效独立试验数"**:150 个格点里很多参数组合收益高度相关,字面 N=150 会过度惩罚;López de Prado 建议对试验收益的相关矩阵做聚类(ONC)估有效 N。
3. **`trials_sr_std` 应从实测分布估计**:`expected_max_sharpe` 需要 trials 的 Sharpe 标准差,`gates.py` 现在用 null 近似(`sqrt(ppy/n_obs)`);有 ledger 累计后应直接用该方向历史 runs 的实测 Sharpe 分布。

Harvey & Liu 甚至主张把文献中他人试过的因子也计入基线(其因子研究的 t 值门槛 ≈3.0 就是这么来的);"自己试过的全算上"是底线。

**2026-07-04 状态:①③ 已落地,② 仍开放。** `ledger.family_trials` 把 ledger 变成了多重检验记忆:`run_experiment` 现在按 `FamilyTrials.charge(declared) = max(声明值, 历史行数+1, 历史最大声明批量)` 收费——同一 sweep 内的格点保持按格点总数平坦收费(声明批量已覆盖同批格点),但跨轮复跑同一 family 会被强制按累计 N 折扣;family 累计 ≥5 行后,`trials_sr_std` 改用该 family 实测 Sharpe 分布的标准差(带 `max(解析 null, 实测)` 护栏,只会更严不会更松)。`scoreboard` 新增 `cum_trials` 列(dashboard 记分板同步可见)。仍未做的是 ②:对试验收益相关矩阵聚类(ONC)估**有效独立 N**——当前字面计数对高度相关的调参格点偏严,是保守方向的误差。

## 5. 为什么高失败率是设计的一部分(不是方向错)

这是关键的心态校正:**如果门槛正确地把 N 算进去了,那么大多数东西_必然_失败。**

我们的 `quant scoreboard` 实测:**90 次运行、44 个 family → 只有 1 个过全闸门(2%)**,42 个全死于 `deflated_sharpe`。顶部 quality_roe(0.79)、bab(0.65)看着不错的,都被多重检验折扣掉。

- **2% 的通过率不是"我们很差",是"闸门在工作"。** 真正该恐慌的是**高通过率**——那意味着门槛太松、你在自欺。
- 真实世界的 base rate 就是这样:Harvey-Liu-Zhu 统计的上千个已发表因子,扣掉多重检验后**大半站不住**。我们一个免费数据的小框架捞到 1 个 borderline 真 lead,**完全符合甚至好于**这个 base rate。
- **找到能赚钱的策略本来就该极其罕见。** 如果它不罕见,要么市场不有效(它不是),要么你在骗自己(大多数人是)。

**所以:方向正确,高失败率不可避免——而且高失败率正是诚实的标志。** 我们框架最值钱的不是任何单一策略,是**它机械地保证你不会把那 42 个噪声当成发现**。

> 延伸:[验证方法论](../reference/validation-methodology.md) · [为什么回测会撒谎](why-backtests-lie.md) · [G10 FX value 的六向验证](../ideas/fx-value.md)。
