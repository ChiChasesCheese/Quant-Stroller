# Signature-Informed Transformer（签名知情 Transformer）资产配置

Hwang & Zohren (arXiv:2510.03129)。端到端、决策对齐的多资产配置网络；本仓复现见 `research/sit_asset_allocation/`。

## 一句话

**别先猜涨跌再优化仓位——直接让模型对着「组合最坏那截亏损」练出权重**；并用「路径签名」记住每只股票走势形状和谁领先谁。

## 背后的知识点(从零讲)

**什么是资产配置？** 不是「买哪一只」，而是「一篮子里每只放多少钱」。约束常常是：只能做多、仓位加起来 = 100%。

**什么是两段式（predict-then-optimize）？** 先用神经网络预测明天收益（训练目标常是 MSE：预测误差平方平均最小），再把预测塞进优化器算权重。听起来合理，但有两个坑：

1. **目标错位**：MSE 关心「每个点准不准」；你真正关心的是「组合赚多少、最惨时亏多少」。准的预测 ≠ 好的仓位。
2. **误差放大**：横截面上一点点排序错，优化器可能把钱堆到「看起来最好」的几只上，组合变得脆。

**什么是 CVaR？** Conditional Value-at-Risk：在最坏的那 \(\alpha\) 分位损失之上，平均还要亏多少。比「平均收益」更盯尾部。SIT 的训练目标就是最小化组合损失的 CVaR。

**什么是路径签名（path signature）？** 来自 Rough Path 理论：用一串「迭代积分」概括一条曲线的形状。直觉版：

- 一阶 ≈ 这段时间净涨了多少；
- 二阶 ≈ 路径「扫过的面积」——两只资产的交叉项能反映 **lead-lag**（谁先动、谁跟着动），比裸相关系数更有几何含义。

**什么是签名增强注意力？** Transformer 本来用 Q/K 点积决定「谁看谁」。SIT 在资产维注意力上再加一项：由成对交叉签名算出来的偏置，并用可学习的正门控 \(\gamma\) 调节强弱——市场关系乱的时候，可以更听「几何先验」的话。

## 为什么它可能有效?谁在另一边亏钱?

经济/工程故事不是「捡行为偏差的钱」，而是 **纠正常见 ML 管线的系统性错误**：

- 另一边亏的是：**用预测损失当交易损失的代理** 的两段式系统——它们在回测里可能 MSE 好看，实盘权重却不稳。
- 签名偏置提供的是金融归纳偏置（lead-lag），让模型少把噪声相关当成可交易关系。

这更像「修好目标函数与结构」，不是经典的风险溢价收割。

## 怎么把它变成一个信号?

1. 对每只资产的历史价格窗口算截断签名；对资产对算交叉签名。  
2. Factored Transformer：先沿时间做因果注意力，再沿资产做「签名偏置」注意力。  
3. 输出当作 logits，`softmax(·/τ)` 得到 long-only 权重。  
4. **只**用组合 CVaR 反传，不加 MSE。

细节与公式：`research/sit_asset_allocation/README.md`。

## 有什么坑?

- **Universe 偏见**：论文主表是 S&P100 风格大盘股、long-only、约月频——和本仓「小资金 / 微盘 / 冷门截面」优先级不同。  
- **算力与宽度**：交叉签名 \(O(D^2)\)，宽到全市场 PIT 会很贵。  
- **未过本仓闸门**：论文 Sharpe **不能**直接当 confirmed；还需 purged-CV / DSR / PBO，组合级还要 `book_e2e`。  
- **实现缝隙**：官方代码里 `tanh` 仓位头在 CVaR 训练中实际未参与 loss——集成时以梯度真实路径为准。  
- 易撞回测陷阱：固定成分列表、零成本主表、深度学习的多重试验——见 [为什么回测会撒谎](../concepts/why-backtests-lie.md)。

## 我们实测的结果

**结论：方法洞见 ✅ 值得吸收；原样部署 ❌ 尚未立项过闸。**

三层证据（`uv run --extra ml python research/sit_asset_allocation/reproduce.py`）：

1. **官方结果 CSV ≡ 论文 Table 1**（40/50 资产 Sharpe 0.6717 / 0.7715，逐位一致）。  
2. **独立 EW 基线** 与论文几乎重合（40 资产 0.5758 vs 0.5759）——数据与再平衡日历对齐正确；上游 SIT 仍明显高于 EW。  
3. **CPU smoke**（10 资产、短训）管线可跑（CVaR 下降，OOS Sharpe≈0.32）——**不**宣称复现 GPU 论文数字。

对本仓的定位：更像 **book/overlay 配置引擎的结构参考**（决策对齐 + lead-lag 先验），不是又一个单票 alpha family。完整数字与适配建议见 research note。

## 延伸

- 研究笔记与复现脚本：`research/sit_asset_allocation/README.md`  
- 论文：<https://arxiv.org/abs/2510.03129>  
- 代码：<https://github.com/Yoontae6719/Signature-Informed-Transformer-For-Asset-Allocation>  
- 相关概念：CVaR、决策聚焦学习、[多资产组合 book](multi-asset-book.md)
