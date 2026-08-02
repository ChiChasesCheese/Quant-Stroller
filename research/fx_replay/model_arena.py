# ruff: noqa
"""Three arms on ONE clean dataset: their trained checkpoint, their architecture retrained,
and a linear control. Same inputs, same labels, same split, same evaluation.

Why all three. The checkpoint tells you what *those weights* learned (they were fitted on
934 series, 657 of them synthetic). Retraining tells you what the *architecture* can learn
when the untradeable 98% of the universe is removed. The linear control tells you whether
either result needed a transformer at all — the question the original work never asked, and
the one that decides whether "transformer" belongs in the explanation of anything.

Evaluation is deliberately the same for all three and deliberately not accuracy-first:

* **accuracy vs the majority class** — a 3-class problem whose flat class is ~50% of the
  test set can be "50% accurate" by predicting flat forever;
* **daily cross-sectional IC** of the directional score, averaged over days and never pooled
  over (pair x day) — pooling is how the original work reported 0.43;
* **net P&L** of the book the score implies, at the *measured* spread for each pair, with
  turnover reported. This is the only number that is an answer to "is there alpha".

Runs in the ``cls`` env (py3.10 + torch + sklearn). It imports their unmodified
``models/Perceiver.py`` and never writes into their directory.

Usage (fornax)::

    CUDA_VISIBLE_DEVICES=4,5,6,7 python research/fx_replay/model_arena.py \
        --data ~/workspace/zc/bscratch/clean_fx.npz --seeds 5
"""

import argparse
import json
import os
import sys
import time

import numpy as np

FOREX_DIR = os.environ.get("QUANT_FOREX_DIR", "/home/chenheng/workspace/xch/fin/forex")
CKPT = os.environ.get("QUANT_FOREX_CKPT", os.path.join(FOREX_DIR, "checkpoints", "best_model.pt"))

MODEL_CFG = dict(
    hidden_dim=256,
    num_layers=3,
    seq_size=96,
    num_features=10,
    num_heads=16,
    num_classes=3,
    dropout=0.2,
    patch_size=8,
    mlp_ratio=4,
)

#: Measured full spread per pair, quote-weighted over 2007-2025 (research/fx_replay/
#: fx_verdict.json). Not an assumption — the same files the prices came from.
SPREAD_BPS = {
    "EURUSD": 0.98,
    "GBPUSD": 2.14,
    "AUDUSD": 2.72,
    "NZDUSD": 4.29,
    "USDCAD": 3.36,
    "USDCHF": 3.30,
    "USDNOK": 5.21,
    "USDSEK": 4.47,
    "USDJPY": 2.38,
}


# --------------------------------------------------------------------------- evaluation


def evaluate(name, score, y, pairs, times, target_open, target_close, out, probs=None):
    """One report card, identical for every arm."""
    import pandas as pd

    n = len(y)
    majority = float(np.bincount(y, minlength=3).max() / n)
    # Argmax accuracy where the arm emits class probabilities; for score-only baselines
    # there is no argmax to take, so accuracy is simply not reported rather than faked by
    # forcing a tercile split (which would guarantee a low number against a 50% flat class).
    acc = float((probs.argmax(1) == y).mean()) if probs is not None else float("nan")

    ret = (target_close - target_open) / target_open  # the label's own return definition
    df = pd.DataFrame({"t": pd.to_datetime(times), "pair": pairs, "s": score, "r": ret})

    # Daily cross-sectional IC — per day, then averaged. Never pooled.
    def _ic(g):
        if g["s"].nunique() < 4:
            return np.nan
        return g["s"].rank().corr(g["r"].rank())

    ics = df.groupby("t", group_keys=False).apply(_ic, include_groups=False).dropna()
    ic_mean = float(ics.mean())
    ic_t = float(ic_mean / (ics.std() / np.sqrt(len(ics)))) if ics.std() > 0 else 0.0

    # The book the score implies: rank the 9 pairs daily, long top / short bottom tercile,
    # hold one day, pay each pair's own measured spread on the turnover it causes.
    wide_s = df.pivot_table(index="t", columns="pair", values="s")
    wide_r = df.pivot_table(index="t", columns="pair", values="r")
    rank = wide_s.rank(axis=1, pct=True)
    long = (rank > 2 / 3).astype(float)
    short = (rank < 1 / 3).astype(float)
    w = long.div(long.sum(axis=1).replace(0, np.nan), axis=0) - short.div(
        short.sum(axis=1).replace(0, np.nan), axis=0
    )
    w = w.fillna(0.0) * 0.5
    cost_v = np.array([SPREAD_BPS.get(c, 3.2) for c in w.columns]) / 1e4
    # Entry is at the target day's OPEN and the signal is known at the prior close, so the
    # weight for day t is applied to day t's own open->close return — no extra shift.
    pnl = (w * wide_r.reindex(columns=w.columns)).sum(axis=1)
    turn = (w - w.shift(1)).abs()
    cost = (turn * cost_v).sum(axis=1)
    net = pnl - cost
    a = np.sqrt(252)
    card = {
        "arm": name,
        "n_test": n,
        "accuracy": acc,
        "majority_class_accuracy": majority,
        "accuracy_edge": acc - majority,
        "ic_mean": ic_mean,
        "ic_t": ic_t,
        "n_days": int(len(ics)),
        "gross_sharpe": float(pnl.mean() / pnl.std() * a) if pnl.std() > 0 else 0.0,
        "net_sharpe": float(net.mean() / net.std() * a) if net.std() > 0 else 0.0,
        "ann_turnover": float(turn.sum(axis=1).mean() * 252),
        "ann_vol_pct": float(pnl.std() * a * 100),
        "ann_cost_pct": float(cost.mean() * 252 * 100),
    }
    if probs is not None:
        # The one surviving claim of the 2026-07-14 audit was "only trade the confident
        # signals". Test it here on clean data, on its own terms: among samples the model
        # calls up or down with p > 0.5, how often was the realized move that direction?
        direction = probs.argmax(1)
        conf = probs.max(1)
        take = (conf > 0.5) & (direction != 1)
        card["highconf_share"] = float(take.mean())
        if take.sum() >= 30:
            want_up = direction[take] == 2
            got_up = ret[take] > 0
            card["highconf_hit_rate"] = float((want_up == got_up).mean())
            card["highconf_n"] = int(take.sum())
        else:
            card["highconf_hit_rate"] = float("nan")
            card["highconf_n"] = int(take.sum())
    out.append(card)
    acc_s = (
        f"acc={acc:.4f} (maj {majority:.4f}, edge {acc - majority:+.4f})"
        if acc == acc
        else "acc=   n/a                       "
    )
    hc = ""
    if "highconf_hit_rate" in card:
        hc = f"  hiconf {card['highconf_share'] * 100:4.1f}% n={card['highconf_n']:5d} hit={card['highconf_hit_rate']:.3f}"
    print(
        f"  {name:26s} {acc_s}  IC={ic_mean:+.4f} (t={ic_t:+5.1f})  "
        f"gross={card['gross_sharpe']:+.2f} net={card['net_sharpe']:+.2f} "
        f"turn={card['ann_turnover']:.0f}x{hc}",
        flush=True,
    )
    return card


# --------------------------------------------------------------------------- arms


def perceiver_scores(model, x, dev, bs=2048):
    import torch

    n = len(x)
    probs = np.empty((n, 3), dtype=np.float32)
    with torch.no_grad():
        for i in range(0, n, bs):
            xb = torch.from_numpy(x[i : i + bs]).to(dev).float()
            probs[i : i + bs] = torch.softmax(model(xb).float(), dim=1).cpu().numpy()
    return probs


def arm_checkpoint(d, dev, out):
    """Their weights, unchanged, on the clean test set."""
    import torch

    sys.path.insert(0, FOREX_DIR)
    from models.Perceiver import Perceiver

    model = Perceiver(**MODEL_CFG).to(dev).eval()
    sd = torch.load(CKPT, map_location="cpu")
    sd = sd.get("model_state_dict", sd) if isinstance(sd, dict) else sd
    sd = {(k[7:] if k.startswith("module.") else k): v for k, v in sd.items()}
    missing, unexpected = model.load_state_dict(sd, strict=False)
    print(f"  checkpoint loaded: missing={list(missing)} unexpected={list(unexpected)}")
    p = perceiver_scores(model, d["X_test"], dev)
    return evaluate(
        "their_checkpoint",
        p[:, 2] - p[:, 0],
        d["y_test"].astype(int),
        d["pair_names_test"],
        d["timestamp_test"],
        d["targets_test"][:, 0],
        d["targets_test"][:, 3],
        out,
        probs=p,
    )


def arm_retrain(d, dev, seed, epochs, out):
    """Their architecture, from scratch, on clean data only."""
    import torch
    from torch import nn
    from torch.utils.data import DataLoader, TensorDataset

    sys.path.insert(0, FOREX_DIR)
    from models.Perceiver import Perceiver

    torch.manual_seed(seed)
    np.random.seed(seed)
    model = Perceiver(**MODEL_CFG).to(dev)
    n_par = sum(p.numel() for p in model.parameters())
    xtr = torch.from_numpy(np.ascontiguousarray(d["X_train"])).float()
    ytr = torch.from_numpy(d["y_train"].astype(np.int64))
    xva = np.ascontiguousarray(d["X_val"])
    yva = d["y_val"].astype(np.int64)
    loader = DataLoader(TensorDataset(xtr, ytr), batch_size=256, shuffle=True, drop_last=True)
    opt = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-2)
    lossf = nn.CrossEntropyLoss()
    best, best_state, patience = -1.0, None, 0
    t0 = time.time()
    for ep in range(epochs):
        model.train()
        for xb, yb in loader:
            opt.zero_grad()
            loss = lossf(model(xb.to(dev)), yb.to(dev))
            loss.backward()
            opt.step()
        model.eval()
        # Batched: a full-set forward on a 200k-row validation split OOMs a 24GB card
        # inside attention, and silently doing it only for small sets would make the
        # control run and the clean run differ in something other than the data.
        with torch.no_grad():
            hit = 0
            for i in range(0, len(xva), 4096):
                xb = torch.from_numpy(xva[i : i + 4096]).to(dev).float()
                hit += int((model(xb).argmax(1).cpu().numpy() == yva[i : i + 4096]).sum())
            va = hit / len(xva)
        if va > best:
            best, best_state, patience = (
                va,
                {k: v.detach().clone() for k, v in model.state_dict().items()},
                0,
            )
        else:
            patience += 1
            if patience >= 10:
                break
    if best_state:
        model.load_state_dict(best_state)
    model.eval()
    print(
        f"  seed {seed}: {n_par:,} params on {len(xtr):,} train samples "
        f"({n_par / len(xtr):.0f} params/sample), best val acc {best:.4f}, "
        f"{ep + 1} epochs, {time.time() - t0:.0f}s",
        flush=True,
    )
    p = perceiver_scores(model, d["X_test"], dev)
    return evaluate(
        f"retrained_seed{seed}",
        p[:, 2] - p[:, 0],
        d["y_test"].astype(int),
        d["pair_names_test"],
        d["timestamp_test"],
        d["targets_test"][:, 0],
        d["targets_test"][:, 3],
        out,
        probs=p,
    )


def arm_linear(d, out):
    """The control the line never had: multinomial logistic on the SAME inputs.

    Standardized first, because a linear model on raw price levels is not a fair control —
    it is a broken one. (The transformer gets no such courtesy: its own pipeline feeds it
    raw levels, which is itself a finding.)"""
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler

    def flat(x):
        return x.reshape(len(x), -1)

    scaler = StandardScaler().fit(flat(d["X_train"]))
    clf = LogisticRegression(max_iter=2000, C=0.01)
    clf.fit(scaler.transform(flat(d["X_train"])), d["y_train"].astype(int))
    p = clf.predict_proba(scaler.transform(flat(d["X_test"])))
    return evaluate(
        "linear_control",
        p[:, 2] - p[:, 0],
        d["y_test"].astype(int),
        d["pair_names_test"],
        d["timestamp_test"],
        d["targets_test"][:, 0],
        d["targets_test"][:, 3],
        out,
        probs=p,
    )


def arm_lagged_return(d, out):
    """The dumbest possible baseline: yesterday's log return, sign-flipped (reversal).

    Feature 9 is their own log-return column; the last step of the window is the most recent
    day. If this matches the model, the model is a reversal signal with extra steps."""
    score = -d["X_test"][:, -1, 9]
    return evaluate(
        "lag1_reversal",
        score,
        d["y_test"].astype(int),
        d["pair_names_test"],
        d["timestamp_test"],
        d["targets_test"][:, 0],
        d["targets_test"][:, 3],
        out,
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True)
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--out", default="model_arena.json")
    ap.add_argument(
        "--subsample",
        type=int,
        default=0,
        help="cap train/val/test at N samples (for their 5.2M-row npz)",
    )
    ap.add_argument("--only", default="", help="comma list: lag1,linear,ckpt,retrain")
    args = ap.parse_args()

    import torch

    dev = "cuda:0" if torch.cuda.is_available() else "cpu"
    src = np.load(args.data, allow_pickle=True, mmap_mode="r")
    d = {}
    for k in src.files:
        v = src[k]
        if args.subsample and v.ndim >= 1 and len(v) > args.subsample and k != "pairs":
            # Stride, never shuffle: a random subsample of an overlapping-window dataset
            # would put near-duplicate neighbours on both sides of the split.
            step = max(1, len(v) // args.subsample)
            v = v[::step]
        d[k] = v
    print(
        f"clean dataset: train {d['X_train'].shape} val {d['X_val'].shape} "
        f"test {d['X_test'].shape}  device={dev}"
    )
    # Input scale, stated once — the first op in the model is a bare Linear over these.
    tr = d["X_train"]
    print("  per-feature |median| across train (O,H,L,C,MACD,signal,hist,RSI,BBw,logret):")
    print("   ", np.round(np.median(np.abs(tr.reshape(-1, 10)), axis=0), 6).tolist())

    only = set(args.only.split(",")) if args.only else {"lag1", "linear", "ckpt", "retrain"}
    out = []
    print("\narms:")
    if "lag1" in only:
        arm_lagged_return(d, out)
    if "linear" in only:
        arm_linear(d, out)
    if "ckpt" in only:
        arm_checkpoint(d, dev, out)
    if "retrain" in only:
        for s in range(args.seeds):
            arm_retrain(d, dev, 42 + s, args.epochs, out)

    rets = [c["net_sharpe"] for c in out if c["arm"].startswith("retrained")]
    if rets:
        print(
            f"\nretrained seed spread: net Sharpe {min(rets):+.2f} .. {max(rets):+.2f} "
            f"(mean {np.mean(rets):+.2f}, sd {np.std(rets):.2f})"
        )
    with open(args.out, "w") as fh:
        json.dump(out, fh, indent=1)
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
