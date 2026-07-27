"""forex 模型作为 dry-run 阴性对照:复现盲审结论,确认其可交易期望 ≈ 0。

**这不是在部署一个策略。** 该模型已被盲审否决:自报 Sharpe 2.7-4.6 / IC 0.43 全部来自
不可交易的**合成交叉盘**「陈旧报价均值回复」微结构假象。本脚本重跑 checkpoint,按
major vs synthetic 拆开命中率——若 G10 主流对(唯一真实可交易的)确为抛硬币,
则该信号的**已知真实期望为零**,正是检验新 dry-run 管线的试纸:
管线若在它身上跑出可观正收益,那是管线在撒谎,不是发现了 alpha。

**2026-07-27 复现(fornax,`cls` 环境,后 4 卡):**

===================  ==========  ========
子集                 方向命中率   样本
===================  ==========  ========
全部                 **0.7327**  54,268
**G10 主流对**       **0.5000**  1,056
合成交叉盘           0.7373      53,212
===================  ==========  ========

权重 ``strict=True`` 加载,0 missing / 0 unexpected —— 是真模型,不是近似。主流对**恰好
0.5000**(原盲审 0.5068),而全样本 0.7327 的漂亮数字**全部来自不可交易的合成交叉盘**。

**结论:该模型的可交易期望为零,可作为 dry-run 管线的阴性对照。** 若把它接进
papertrack 并跑出显著正的净收益,应当先怀疑管线(前视 / 成本未计 / 撮合过宽),
而不是庆祝。

运行:``CUDA_VISIBLE_DEVICES=4,5,6,7 ~/miniconda3/envs/cls/bin/python research/fx_negative_control.py``
(在 fornax 的 ``~/workspace/xch/fin/forex`` 下;该目录**只读**,产物不写回)

**遗失记录**:干净重训的产物(``clean_fx.npz`` / ``checkpoints/best_clean.pt`` / ``audit/``)
在 fornax 上**已不存在**,只剩 2026-07-13 的原始 checkpoint 与 ``fin_factor/data.npz``。
一个 REJECT 判决的审计留痕丢失本身值得记一笔 —— 结论仍可复现,靠的是原始 checkpoint。
"""

import sys

import numpy as np
import torch

sys.path.insert(0, "/home/chenheng/workspace/xch/fin/forex")
from models.Perceiver import Perceiver

d = np.load("fin_factor/data.npz", allow_pickle=True)
X, y, names = d["X_test"], d["y_test"], d["pair_names_test"]
print(
    f"test 样本 {X.shape[0]:,} · 窗口 {X.shape[1]} · 特征 {X.shape[2]} · 标的 {len(set(names.tolist()))}"
)

ck = torch.load("checkpoints/best_model.pt", map_location="cpu", weights_only=False)
sd = ck.get("model_state_dict", ck.get("state_dict", ck)) if isinstance(ck, dict) else ck
print("checkpoint 键样例:", list(sd)[:3])

# 从 state_dict 反推超参,避免猜
# 超参从 checkpoint 权重形状反推,不猜:
hidden = sd["patch_embed.projection.weight"].shape[0]
nfeat = sd["instance_norm.weight"].shape[0]
patch = sd["patch_embed.projection.weight"].shape[-1] // nfeat  # 80 = patch x features
nlayer = 1 + max(int(k.split(".")[1]) for k in sd if k.startswith("transformer_blocks."))
print(f"反推超参: hidden={hidden} num_features={nfeat} patch={patch} layers={nlayer}")
model = Perceiver(
    hidden_dim=hidden,
    num_layers=nlayer,
    seq_size=X.shape[1],
    num_features=nfeat,
    num_classes=3,
    patch_size=patch,
)
missing, unexpected = model.load_state_dict(sd, strict=True)
print(f"load: missing={len(missing)} unexpected={len(unexpected)}")
if len(missing) > len(sd) // 2:
    print("FAIL 权重对不上,拒绝用一个没真正加载的模型冒充对照")
    sys.exit(3)

# CUDA_VISIBLE_DEVICES=4,5,6,7 已把后 4 卡重映射为 0-3;写 cuda:4 会越界。
dev = "cuda:0" if torch.cuda.is_available() else "cpu"
model = model.to(dev).eval()
N = min(200_000, X.shape[0])
idx = np.arange(N)
preds = []
with torch.no_grad():
    for i in range(0, N, 8192):
        b = torch.tensor(X[idx[i : i + 8192]][:, :, :nfeat], dtype=torch.float32, device=dev)
        preds.append(model(b).argmax(-1).cpu().numpy())
p = np.concatenate(preds)
yy = y[idx]
nm = np.array([str(s) for s in names[idx]])

G10 = {"EUR", "USD", "JPY", "GBP", "CHF", "AUD", "NZD", "CAD", "SEK", "NOK"}


def is_major(s):
    t = s.replace("/", "").replace("_", "").upper()
    return len(t) == 6 and t[:3] in G10 and t[3:] in G10 and "USD" in t


maj = np.array([is_major(s) for s in nm])


def hit(mask):
    m = mask & (yy != 1) & (p != 1)  # 只看有方向的样本
    return (p[m] == yy[m]).mean() if m.sum() else float("nan"), int(m.sum())


hm, nmaj = hit(maj)
hs, nsyn = hit(~maj)
ha, nall = hit(np.ones_like(maj))
print("\n方向命中率(去掉平盘预测):")
print(f"  全部     {ha:.4f}  n={nall:,}")
print(f"  G10 主流对 {hm:.4f}  n={nmaj:,}   <- 唯一真实可交易")
print(f"  合成交叉盘 {hs:.4f}  n={nsyn:,}")
print(
    f"\n判定:主流对命中率 {hm:.4f} —— {'≈抛硬币,阴性对照成立' if abs(hm - 0.5) < 0.02 else '偏离抛硬币,需复查'}"
)
