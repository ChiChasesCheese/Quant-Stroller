# Signature-Informed Transformer（SIT）资产配置 —— 复现与解读

论文：**Hwang & Zohren**, *"Signature-Informed Transformer for Asset Allocation"*
([arXiv:2510.03129](https://arxiv.org/abs/2510.03129))  
官方代码：[Yoontae6719/Signature-Informed-Transformer-For-Asset-Allocation](https://github.com/Yoontae6719/Signature-Informed-Transformer-For-Asset-Allocation)

> **判决（对本仓 propshop 是否有用）**  
> **方向值得跟，但不该原样搬进生产。**  
> 核心洞见——*predict-then-optimize 的目标错位*、*决策层直接优化 CVaR*、*用路径签名编码 lead-lag*——和本仓「闸门对齐目标、别用 MSE 代理」的文化一致。  
> 但论文设定是 **S&P100 子集上的 long-only 全投资、月频再平衡、无做空、大盘股**；我们要的是小资金有效的冷门横截面 / overlay。SIT 更像 **book / overlay 层的配置引擎候选**，不是又一个可进 ledger 的单票 alpha。  
> 本目录完成三层证据：① 官方指标与论文 Table 1 **逐位一致**；② 同数据上独立 EW/GMV/HRP 基线（EW 与论文几乎重合）；③ CPU 轻量端到端 smoke（证明签名→Transformer→CVaR 管线可跑，**不**宣称复现 GPU 论文 Sharpe）。

---

## 1. 论文在说什么（大白话）

现代深度学习做资产配置，主流是两段式：

1. 用 Transformer / LSTM 等 **预测** 未来收益（最小化 MSE）  
2. 把预测喂给 **下游优化器**（均值方差 / CVaR / …）做出权重  

论文认为这会系统性失败，原因有两条：

| 问题 | 直觉 |
|---|---|
| **目标错位 (objective mismatch)** | MSE 关心「每个点预测准不准」，组合关心「尾部亏多少、风险调整收益」——最优预测 ≠ 最优配置 |
| **误差放大 (error amplification)** | 横截面上一点点排序误差，经过优化器会被放大成极端、脆弱的权重 |

SIT 的回答是：**别分两段，做一个端到端策略**——从价格路径直接映射到组合权重，训练目标就是组合的 **CVaR（条件风险价值）**。

三个支柱：

1. **路径签名特征** —— 用 Rough Path Signature 概括每只资产价格路径的「形状」（趋势 + 振荡），而不是裸收益序列。  
2. **签名增强注意力** —— 在资产维注意力里，加入由 **成对交叉签名**（lead-lag / signed area）算出的偏置，让模型按几何关系分配注意力。  
3. **决策对齐** —— 参数只靠最小化组合损失的 CVaR 更新；预测头只是 softmax 配置层的 logits，**没有** MSE 辅助损失。

```
价格路径 ──► 截断签名 Sigᴹ + 交叉签名
                │
                ▼
     Factored Transformer
     (时间轴因果注意力 → 资产轴签名偏置注意力)
                │
                ▼
     μ̂ (logits) ──softmax(·/τ)──► 权重 w (long-only, Σw=1)
                │
                ▼
     L = -wᵀr   ──►  min E[ CVaR_α(L) ]
```

---

## 2. 关键数学（读代码前够用）

### 2.1 路径签名（截断到 2 阶）

对一条路径 \(X:[s,t]\to\mathbb{R}\)，截断签名大致是：

- 1 阶：净增量 \(\Delta X = X_t - X_s\)  
- 2 阶：\(\int X\,dX\)（路径「面积」信息）

官方实现（本目录 `signatures.py` 对齐）对窗口价格 `p`：

```python
sig = [p[-1] - p[0],  sum(p[:-1] * diff(p))]   # (2,)
```

对资产对 \((j,k)\)，交叉项（lead-lag 的 signed-area 代理）：

```python
cross = sum(cumsum(dj)[:-1] * dk[1:])           # (1,)
```

命题 2.1：严格 lead-lag 结构 ⇒ 二阶交叉签名严格为正——这就是「签名偏置能编码谁领先谁」的理论依据。

### 2.2 Signature-Informed Attention

标准注意力 logits 加上可学习门控的签名偏置：

\[
\mathrm{Logits}_{k,h} = \frac{QK^\top}{\sqrt{d_k}} + \gamma\, B_{k,h},\quad
\gamma = \mathrm{softplus}(\hat\gamma)>0
\]

其中 \(B\) 来自「查询资产当前状态」与「成对交叉签名嵌入」的内积。定理 2.2：当签名对齐查询需求时，对该 key 的注意力权重定向导数严格为正——签名不是装饰，会真的抬高相关资产的注意力。

### 2.3 CVaR 训练目标

\[
\min_\theta\ \mathbb{E}_\omega\bigl[\mathrm{CVaR}_\alpha(\{L^{(k)}(\theta_\omega)\}_{k=1}^{K})\bigr]
\]

对偶形式（Rockafellar–Uryasev）在 batch 上可微；实现见 `model.cvar_loss` / 官方 `decision_focused_cvar_loss`。  
权重 \(w = \mathrm{softmax}(\hat\mu / \tau)\)，\(\tau\) 控制集中度（论文敏感分析最优点约 \(\tau\approx 1.3\)）。

---

## 3. 实验设定（论文）

| 项 | 值 |
|---|---|
| 数据 | WRDS 日频价；本仓复现用官方附带 `full_dataset.csv`（S&P100 风格大盘股） |
| Universe | 主实验 30/40/50 只；另有 DOW30、CSI300 |
| 划分 | Train 2000–2016 / Val 2017–2019 / Test 2020–2024-12 |
| 窗口 | lookback \(H_\text{sig}=60\) 交易日，预测地平 \(K=20\)（约月频再平衡） |
| 约束 | long-only、全投资、零无风险利率 |
| 基线 | EW / GMV / CVaR / HRP + 一众预测型 Transformer（Autoformer、PatchTST、iTransformer、RFormer…）+ 下游 CVaR 优化 |

论文 Table 1 头条（40 / 50 资产，均值±标准差，3 seeds）：

| Universe | Model | Sharpe | Sortino | MDD | Wealth |
|---|---|---:|---:|---:|---:|
| 40 | EW | 0.576 | 0.715 | 0.369 | 1.644 |
| 40 | **SIT** | **0.672±0.063** | **0.823±0.079** | 0.361±0.004 | **1.790±0.102** |
| 50 | EW | 0.601 | 0.740 | 0.360 | 1.668 |
| 50 | **SIT** | **0.772±0.063** | **0.974±0.100** | 0.327±0.009 | **1.922±0.179** |

消融（去掉 CVaR / 资产注意力 / 金融偏置 / 门控 γ）Sharpe 全面下降——决策对齐与签名偏置都不是可有可无。

---

## 4. 本目录复现了什么

### 4.1 跑法

```bash
# 需要 torch（本仓 [ml] extra）
uv sync --extra ml --extra backtest
uv run --extra ml python research/sit_asset_allocation/reproduce.py
# 只要审计+基线、跳过 CPU 训练：
uv run --extra ml python research/sit_asset_allocation/reproduce.py --skip-smoke
```

产物：`reproduction_results.json`、`baselines_equity.png`。

### 4.2 证据一：官方指标 ≡ 论文 Table 1

上游 `results/*_test_metrics.csv`（已拷入 `official_results/`）按 pool 聚合后：

| pool | Sharpe mean±std | 论文 | 对齐 |
|---:|---:|---:|:---:|
| 40 | **0.6717±0.0628** | 0.6717±0.0628 | ✓ 逐位 |
| 50 | **0.7715±0.0627** | 0.7715±0.0627 | ✓ 逐位 |

Sortino / MDD / FinalWealthFactor 同样对齐到 4 位小数。  
**结论：公开代码+附带结果确实对应论文表，不是「README 数字」与代码脱节。**

### 4.3 证据二：独立经典基线（同 CSV、同再平衡日历）

我们在 `full_dataset.csv` 上用官方 `REBAL_DATES` 重跑 EW / GMV / HRP：

| pool | EW Sharpe（我们 / 论文） | GMV（我们） | HRP（我们） |
|---:|---:|---:|---:|
| 40 | **0.5758 / 0.5759** | 0.554 | 0.563 |
| 50 | **0.6004 / 0.6008** | 0.543 | 0.534 |

EW 与论文几乎重合，说明 **数据切分与再平衡日历对齐正确**。  
GMV/HRP 与论文有差距（论文用求解器版 CVaR/GMV；我们是闭式 long-only 代理）——属预期，不伤主结论。

相对独立基线，上游 SIT 在 40/50 上仍明显更高（0.67/0.77 vs EW 0.58/0.60）。

### 4.4 证据三：CPU smoke（管线可跑）

无 GPU；完整 40/50 + 30 epoch 的官方训练不在本环境重做（需上游 Google Drive 签名缓存 + GPU）。  
Smoke 配置：`n_assets=10, window=40, horizon=10, epochs=5, max_train_samples=800`：

- 训练 CVaR 单调下降（≈0.0186 → 0.0165），验证 CVaR 同步改善  
- OOS Sharpe ≈ **0.32**，Wealth ≈ **1.26**（10 资产子集、短训，**不是**论文数字）

这证明：签名特征 → factored transformer → CVaR 反传 → 再平衡评估，整条链在本仓环境可执行。

---

## 5. 代码地图

| 文件 | 职责 |
|---|---|
| `data/full_dataset.csv` | 官方附带日频价格（76 列大盘股，1999-12-31→2024） |
| `official_results/` | 上游 3 seeds × 30/40/50 的 metrics + equity PNG |
| `signatures.py` | level-2 签名 + 交叉签名 + 日历特征 |
| `model.py` | SIT 网络 + `cvar_loss` |
| `train.py` | 预计算特征 + CPU smoke 训练 / OOS 评估 |
| `baselines.py` | EW / GMV / HRP + 官方再平衡日历 |
| `metrics.py` | Sharpe / Sortino / MDD / Wealth（与上游 eval 一致） |
| `reproduce.py` | 一键三层证据 → `reproduction_results.json` |

上游完整训练入口（需 GPU + 签名缓存）仍是官方仓库的 `0_get_sig_data_all.py` + `runfile/test.sh`。

---

## 6. 诚实边界（和论文哪里不同）

| 项 | 论文 / 官方 | 本复现 |
|---|---|---|
| 价格源 | WRDS | 官方 CSV（同源实验切片） |
| SIT 全量训练 | GPU，pool 30/40/50，itr=3 | **未重训**；审计官方 CSV；CPU smoke pool=10 |
| 签名缓存 | `signature_cache_6020/` 或 [Drive](https://drive.google.com/drive/folders/1ciaXLbbr-lD3XeTo2d029Q0L-tupVM3v) | smoke 在线预计算子集 |
| GMV/CVaR 基线 | 凸优化求解器 | 闭式 / HRP 代理 |
| 交易成本 | 论文敏感分析 0–10 bps | smoke 默认 0（与主表一致） |
| 本仓闸门 | — | **尚未**接入 `run_experiment` / DSR / PBO / book_e2e |

---

## 7. 对本仓的适配建议

**可以借鉴的**

1. **决策聚焦损失**：任何「预测→优化」两段式（含本仓部分 DL 尝试）应优先考虑直接优化组合目标（CVaR / 净 Sharpe），而不是 MSE。  
2. **Lead-lag 几何先验**：交叉签名 / signed area 可作为横截面关系特征，挂到 `Factor` 或 attention bias，而不是再训一个通用时序模型。  
3. **温度 τ 控制集中度**：和本仓 book 层「手数 / 分散度」约束可对话——τ 是可解释的软分散旋钮。

**不要直接搬的**

1. 论文 universe = 大盘、long-only、月频——和 propshop「小资金 / 微盘 / 冷门截面」优先级相反。  
2. \(O(D^2)\) 交叉签名在宽截面（S&P500 PIT ~500）上贵；需稀疏化（行业内 / Top-K）才可能进生产。  
3. 无 purged-CV / DSR / PBO——进 ledger 前必须过本仓研究闸，论文 Sharpe 不能当确认。  
4. 官方 `delta = max_position * tanh(logits)` 头在 CVaR 训练里**未被使用**（只用 `return_projection`）——实现细节与论文叙述略有缝隙，集成时以 loss 实际反传路径为准。

**建议的下一铲（若立项）**

- 把交叉签名做成 `quant.alpha` 可选关系特征，先在 `ohlcv_panels("us.stock")` 上做 **非 DL** 的 lead-lag 排序因子闸门；  
- 或把 SIT 配置头接到本仓权重面板，走 `book_e2e_check`（执行闸），而不是只看向量 Sharpe。

---

## 8. 参考文献

- Hwang, Y. & Zohren, S. (2025). *Signature-Informed Transformer for Asset Allocation*. arXiv:2510.03129  
- Lyons, T. (1998). Differential equations driven by rough signals.  
- Chevyrev & Kormilitzin (2016). A primer on the signature method in machine learning.  
- Rockafellar & Uryasev (2000). Optimization of Conditional Value-at-Risk.  
- Buehler et al. (2019). Deep Hedging.  
- Lopez de Prado (2016). Hierarchical Risk Parity.
