# SIT:签名特征 Transformer 端到端配置组合(arXiv:2510.03129)

> Hwang & Zohren (Oxford), *Signature-Informed Transformer for Asset Allocation*,
> 2025-10。官方 PyTorch 代码 MIT 开源(含数据集),我们做了忠实复现:
> `research/sit_reproduction/sit/` + `research/sit_reproduction/reproduce.py`
> (qs-6yyk.13 迁出 `src/`——0 个 src 消费方,三池全 REJECT,只剩 research 自用)。

## 一句话

不先预测收益再优化组合,而是让一个 Transformer **直接输出组合权重**,
用"组合亏损的尾部风险(CVaR)"当训练损失端到端反传;喂给它的特征不是原始价格,
而是路径签名(path signature)——一种把"这段走势的几何形状"压缩成几个数的数学变换。

## 背后的知识点(从零讲)

**预测-优化分离的病根。** 传统深度学习做配置是两步:先训一个模型预测每只股票
下期收益(用 MSE 之类的预测损失),再把预测塞进均值-方差优化器。问题:预测误差
和投资目标不对齐——模型可能把所有股票的收益都预测得很准但排序错一位,组合就翻车;
反过来预测很差但错得"方向一致"反而没事。端到端(decision-focused)学习的思路是:
**既然最终要的是权重,就直接对权重的投资结果定义损失**,让梯度穿过"权重←模型"
整条链路。

**路径签名(path signature)。** 来自粗糙路径理论(rough path theory)的特征变换:
把一条路径(比如 60 天的价格曲线)映射成一列迭代积分。一阶项就是净涨跌
`p_end - p_start`;二阶项 `∫p dp` 编码"先涨后跌还是先跌后涨"这类时序形状;
两条路径之间的二阶交叉项 `∫(p_j - p_j0) dp_k` 的反对称部分是 **Lévy 面积**,
直观含义是"j 先动、k 后动"的领先-滞后(lead-lag)信息。签名的卖点:对时间
重参数化不变、天然编码路径几何、低阶截断就有很强的表达力。**本文只用到二阶截断**
——每只股票每窗口 2 个数 + 每对股票 1 个数,不需要 signatory 之类的专用库,
官方实现就是手写的离散求和(我们的 `sit.signature` 与之逐位等价,但向量化了)。

**CVaR(条件在险价值/期望损失)。** `VaR_α` 是损失分布的 α 分位数;
`CVaR_α = VaR + 超出部分的均值/(1-α)`,即"最糟的那 (1-α) 尾巴平均亏多少"。
比方差更贴近实际风控(只罚下行、盯尾部),而且对权重可微,能当神经网络损失。

**因子化注意力(factored attention)。** token 网格是 (时间步 × 资产)。直接在
H×D 个 token 上做全注意力是 O((HD)²);SIT 拆成两步:先沿时间轴对每只资产做
**因果**注意力(未来步被 -inf mask 掉),再沿资产轴对每个时间步做截面注意力。
资产轴注意力的分数上叠加一个**签名知情偏置**:交叉签名经 MLP 嵌入后与 query
做双线性打分,再乘一个 softplus 门控 γ(可学,初始 softplus(0)=ln2)。
这就是标题里 "signature-informed" 的落点:**pairwise 的 lead-lag 几何直接
进注意力分数**,而不是拼在输入特征里。论文附了个定理证明这个偏置会放大
签名信号(形式化的"注意力确实用上了它")。

## 为什么它可能有效?谁在另一边亏钱?

论文自己的故事是方法论层面的("分离式管线错位"),不是经济故事——这是要警惕的点。
勉强能讲的版本:(1) 跨资产 lead-lag(大盘股领先小盘股、行业内传导)是有文献的
慢扩散现象,输在另一边的是只看单资产时序、忽略截面传导结构的交易者;(2) CVaR
目标学出来的组合在尾部事件里少亏,收益来源类似"卖不掉尾部保险的人被迫折价平仓,
它接盘"。但**这两条都不是论文验证过的机制**;它的实证只是"指标比基线好"。
没有清晰的对手盘故事,按我们的选题铁律就要打个问号。

## 怎么把它变成一个信号?

每个交易日 t:取过去 60 天收盘价窗口,算每只股票的 2 个签名特征 + 每对股票的
交叉签名(全部只用 t-1 及以前的数据,窗口截止在预测日前一天,严格因果——我们
测试里有 PIT 断言);过 Transformer 得到每只股票的分数 μ,`softmax(μ/1.3)`
变成**只多、满仓**的权重;每 20 个交易日按当天权重调仓,期间持有不动。
训练时损失 = 每个样本 20 天 horizon 内组合日亏损序列的 CVaR₀.₉₅ 均值。

## 有什么坑?

- **幸存者偏差(最大的坑)**:官方数据集是"今天还活着的 ~75 只美股大盘"回填到
  1999 年,DOW30/SP 成分今日名单——正是我们 PIT 铁律禁止的做法。论文所有指标
  都建立在这个 universe 上。复现时忠实沿用(为了对表),但**任何数字都不能直接
  当可交易 alpha 读**;要下真结论得换 PIT universe 重跑(fornax 上
  `ohlcv_panels("us.stock")` 就是为这准备的)。
- **基线弱**:对照组是 1/N、均值-方差、若干预测式深度模型;没有对照
  "1/N + 同样的 20 天调仓 + 同样零成本"下的风险平价/最小方差这类强基线。
  我们的复现里 EW 基线同协议同成本直接一起跑。
- **成本敏感**:官方主结果 `trade_cost_bps=0`。月调仓 + softmax 权重换手不高,
  但零成本仍是学术设定;`--cost-bps` 可加压。
- **样本内选择**:每池 3 个 seed、超参数按池调过(dp30/40/50 三套),
  论文没报调参预算 → 我们过闸时 `n_trials` 至少按池数计。
- **CVaR 分位数的自由度**:α=0.95 对 20 个点的 horizon 其实就是"最差 1-2 天
  的插值",统计意义单薄,更像 max-loss 平滑版。

## 我们实测的结果

**REJECT(2026-07-17,fornax GPU 全量复现,3 池 × 3 seeds,官方数据集官方协议零成本)。**

| 池 | 我们(3 seeds 均值) | seed 区间 | 官方发布(3 seeds 均值) | 等权基线 |
| --- | --- | --- | --- | --- |
| dp30 | 0.481 | 0.41–0.57 | 0.550 | 0.506 |
| dp40 | 0.518 | 0.43–0.65 | 0.672 | 0.560 |
| dp50 | 0.598 | 0.49–0.77 | 0.771 | 0.583 |

三个读数(细节见 `research/sit_reproduction/*_results.json` 与 ledger `family=sit`):

1. **换 seed 后 SIT ≈ 等权**:dp30/dp40 的 seed 均值低于 1/N,dp50 勉强高 0.03。
   官方发布数恰好落在我们种子分布的**顶部**(种子方差 0.4–0.8 Sharpe),
   与"发布的是较好的 RNG 流"一致——不是指控造假,官方就是单进程连跑 3 次,
   但这说明论文的超额对随机性极不稳健。
2. **闸门判决**:PIT / lookahead / trade_mode 三闸全过(实现本身因果干净),
   死在 deflated Sharpe:OOS Sharpe 0.44–0.67,五年日频下 P(real) 0.56–0.68 < 0.95
   (ledger `sit_pool30/40/50`),
   与运气不可区分——这还是在幸存者 universe + 零成本的**顺风**设定下。
3. 训练是真的收敛快(GPU 上每 seed 6–38 秒,4–7 epoch 早停,lr 每 epoch 减半
   意味着实际只有前两三个 epoch 在学)——模型容量极小(d_model=8),
   学到的东西看起来更接近"温和地偏离等权",而非可辨认的 alpha。

结论:作为**方法论**(签名特征进注意力、CVaR 端到端)复现成功、代码可复用;
作为**alpha** 在我们的标准下不成立。若要继续,值得试的不是调参,而是
换 PIT universe + 真成本重跑(预期更差,可以快速盖棺),或把签名/交叉签名
特征单独抽出来喂给现有因子闸门(特征或许有值,包装它的端到端管线没有)。

## 延伸

- 官方代码: <https://github.com/Yoontae6719/Signature-Informed-Transformer-For-Asset-Allocation>
- 路径签名入门: Chevyrev & Kormilitzin, *A Primer on the Signature Method* (arXiv:1603.03788)
- 端到端组合优化同族: Zhang, Zohren & Roberts, *Deep Learning for Portfolio Optimization* (JFDS 2020)
- 仓库内同类先例: [Alpha-Jungle(LLM+MCTS)](alpha-jungle-llm-mcts.md) — 同样"论文提议、闸门裁决"
- 模块 API: `research/sit_reproduction/sit/`(signature/dataset/model/loss/train/backtest 六件套,
  qs-6yyk.13 迁出 `src/`)

## 相关页面

| 方向 | 页面 |
|---|---|
| 上游 | [想法库总览](index.md) · [catalog 总览](../catalog/index.md) |
| 下游 | [研究总账](../research-log.md) · [跑一个实验](../guides/run-an-experiment.md) |
| 同域 | [策略家族图谱](../reference/strategy-families.md) · [playbook](../playbook.md) |
| ADR / concepts | [为什么回测会撒谎](../concepts/why-backtests-lie.md) · [多重检验](../concepts/multiple-testing.md) |

## 深入阅读 / 学习 / 拓展

- **站内:** [给 AI Agent](../for-agents.md) · 模板 [`_template.md`](_template.md)
- **证据:** 页内 ledger / `research/` 笔记链接;闸门见 [`experiment/gates.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/experiment/gates.py)
