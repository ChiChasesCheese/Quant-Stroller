# SIT 复现 — Signature-Informed Transformer (arXiv:2510.03129)

Hwang & Zohren 的端到端 CVaR 组合配置 Transformer。讲解见
[docs/ideas/sit-signature-transformer.md](../../docs/ideas/sit-signature-transformer.md);
可复用模块在 `research/sit_reproduction/sit/`(signature / dataset / model / loss / train / backtest,
qs-6yyk.13 迁出 `src/`——0 个 src 消费方,research 自用不进 mypy strict),
本目录只放编排脚本与结果工件。

## 与官方实现的对齐清单

逐项 port 自官方仓库(MIT),等价性由 `tests/sit/` 钉死:

| 项 | 官方 | 我们 |
| --- | --- | --- |
| 签名特征 | 逐样本 Python 三重循环 + 磁盘缓存 | 每窗口算一次的 einsum(`test_signature` 逐位对照) |
| 特征缩放 | sklearn StandardScaler,按展平位置 | 等价 per-position 标准化(零方差位保持 scale=1) |
| 样本索引/PIT | `Dataset_Sig`(窗口止于预测日前一天) | 相同(`test_dataset` 有 PIT 断言) |
| 日历特征 | `time_features(freq='b')` | 逐位一致(已对照官方实现验证,diff=0.0) |
| 模型 | `model/SIT.py` | 逐层等价 port,含未用的 delta 头 |
| 损失 | horizon 维 CVaR₀.₉₅,softmax(μ/1.3) | 相同(`test_model` 手算对照) |
| 训练 | Adam 1e-3,每 epoch lr 减半,patience 3,drop_last(train+val) | 相同 |
| 评估 | 首现权重表 + 每 20 交易日调仓 + 换手×bps 成本 | 相同(`test_backtest` 手算对照) |
| 随机性 | 单进程 itr 3 次(RNG 连续消耗) | 显式 seed 列表(2023,2024,2025),无法逐位复刻官方 seed 流 |

## 跑法

```bash
# 本地(官方数据集自动下载到 research/data_cache/,~2 分钟/epoch/seed @ CPU)
uv run python research/sit_reproduction/reproduce.py --pool 30

# 三个池 + 过研究闸(闸按 family=sit 记账,n-trials 诚实累计)
for p in 30 40 50; do
  uv run python research/sit_reproduction/reproduce.py --pool $p --gate --n-trials 3
done
```

### fornax(GPU)runbook

代码走 git(只同步已提交内容),分支用隔离 worktree,不碰 fornax 的 main 工作树:

```bash
# 1) 本地:提交 + 推分支
git push fornax sit-reproduction

# 2) fornax:建隔离 worktree(一次性)
ssh chi-chenheng 'cd ~/workspace/zc/quant && git worktree add ../quant-sit sit-reproduction 2>/dev/null; cd ../quant-sit && git checkout sit-reproduction && git reset --hard sit-reproduction'

# 3) 数据集(一次性;fornax 不出墙,直接从本地推)
rsync research/data_cache/sit_full_dataset.csv chi-chenheng:workspace/zc/quant-sit/research/data_cache/

# 4) tmux 跑三个池(zc env 需有 torch:pip install torch 一次)
ssh chi-chenheng 'cd ~/workspace/zc/quant-sit && mkdir -p research/logs && tmux new -d -s sit \
  "for p in 30 40 50; do CUDA_VISIBLE_DEVICES=4 PYTHONPATH=src \
   ~/miniconda3/envs/zc/bin/python research/sit_reproduction/reproduce.py \
   --pool \$p --device cuda --out research/sit_reproduction >> research/logs/sit.log 2>&1; done"'

# 5) 轮询 + 取回小工件
ssh chi-chenheng 'tail -20 ~/workspace/zc/quant-sit/research/logs/sit.log'
rsync 'chi-chenheng:workspace/zc/quant-sit/research/sit_reproduction/*_results.json' research/sit_reproduction/
rsync 'chi-chenheng:workspace/zc/quant-sit/research/sit_reproduction/*_equity.png' research/sit_reproduction/
```

PIT 版实验(去幸存者偏差,才是能当真的版本)——在 fornax 上把数据源换成
仓库数据面(EODHD lake + SP500 PIT mask):

```bash
--market us.stock --start 1999-12-01 --end 2024-12-31
```

注意 `prices_from_panels(min_coverage=1.0)` 会把全期覆盖不满的名字剔掉——
这本身又引回一种幸存偏(必须全期存活才入池)。诚实的 PIT 版需要按年滚动重建
universe,超出本轮范围,先在结果里声明。

## 结果文件

- `pool{N}_official_results.json` — 每 seed 官方协议指标 + seed 均值 + 等权基线 +
  官方参考数 + (若 `--gate`)闸门判决
- `pool{N}_official_equity.png` — 净值曲线(各 seed / seed 均值 / 等权)
- ledger:`research/ledger`,family=`sit`,stack=`book`

## 读数警告

官方数据集是幸存者大盘股(今日名单回填 1999),同期等权基线本身 Sharpe ≈ 0.5+;
先看 SIT−EW 差值,再看绝对值。任何"可交易"结论必须等 PIT universe 版本。

## 终局结果(2026-07-17)

fornax GPU 全量复现(3 池 × 3 seeds):dp30/40/50 seed 均值 Sharpe 0.481 / 0.518 / 0.598,
vs 官方 0.550 / 0.672 / 0.771,vs 等权 0.506 / 0.560 / 0.583 —— 换 seed 后 SIT ≈ 等权,
官方数落在我们种子分布顶部。三池 seed-mean 权重过 `run_experiment` 全部 **REJECT**
(PIT/lookahead/trade_mode 过,deflated Sharpe 杀:P(real)≈0.70)。
详见 docs/ideas/sit-signature-transformer.md 的「我们实测的结果」。
