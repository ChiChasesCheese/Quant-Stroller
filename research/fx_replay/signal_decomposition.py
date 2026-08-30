# ruff: noqa
"""Where does the model's signal actually live: the overnight gap, or the tradeable session?

For each sample the window's last close (c_prev), the target day's open (o) and close (c)
give three returns:
    r_gap = o/c_prev - 1     the jump from the printed close to the next quoted price
    r_oc  = c/o - 1          the session you could actually trade (the LABEL's own return)
    r_cc  = c/c_prev - 1     close-to-close = gap + session
If the score predicts r_gap but not r_oc, then it is forecasting the repair of a bad closing
print, not the market."""

import os, sys
import numpy as np, pandas as pd, torch

FOREX = "/home/chenheng/workspace/xch/fin/forex"
sys.path.insert(0, FOREX)
from models.Perceiver import Perceiver

CFG = dict(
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
G10 = {"USD", "EUR", "JPY", "GBP", "CHF", "AUD", "NZD", "CAD", "SEK", "NOK"}


def klass(p):
    if len(p) != 6:
        return "other"
    b, q = p[:3], p[3:]
    if b == q:
        return "degenerate"
    if "USD" in (b, q) and {b, q} <= G10:
        return "g10_major"
    if {b, q} <= G10:
        return "g10_cross"
    if "USD" in (b, q):
        return "usd_x"
    return "synthetic"


def run(path, label):
    d = np.load(path, allow_pickle=True)
    x, y = d["X_test"], d["y_test"].astype(int)
    tgt = d["targets_test"]
    pair = np.asarray(d["pair_names_test"]).astype(str)
    ts = pd.to_datetime(pd.Series(np.asarray(d["timestamp_test"]).astype(str)))
    dev = "cuda:0" if torch.cuda.is_available() else "cpu"
    m = Perceiver(**CFG).to(dev).eval()
    sd = torch.load(f"{FOREX}/checkpoints/best_model.pt", map_location="cpu")
    sd = sd.get("model_state_dict", sd) if isinstance(sd, dict) else sd
    sd = {(k[7:] if k.startswith("module.") else k): v for k, v in sd.items()}
    m.load_state_dict(sd, strict=False)
    probs = np.empty((len(x), 3), np.float32)
    with torch.no_grad():
        for i in range(0, len(x), 8192):
            probs[i : i + 8192] = (
                torch.softmax(
                    m(
                        torch.from_numpy(np.ascontiguousarray(x[i : i + 8192])).to(dev).float()
                    ).float(),
                    1,
                )
                .cpu()
                .numpy()
            )
    score = probs[:, 2] - probs[:, 0]
    c_prev = x[:, -1, 3].astype(np.float64)
    o, c = tgt[:, 0].astype(np.float64), tgt[:, 3].astype(np.float64)
    ok = (c_prev > 0) & (o > 0) & (c > 0)
    df = pd.DataFrame(
        {
            "t": ts,
            "pair": pair,
            "s": score,
            "ok": ok,
            "r_gap": o / c_prev - 1,
            "r_oc": c / o - 1,
            "r_cc": c / c_prev - 1,
        }
    )
    df = df[df.ok & df[["r_gap", "r_oc", "r_cc"]].abs().lt(0.5).all(axis=1)]
    df["klass"] = [klass(p) for p in df["pair"]]
    print(f"\n===== {label}  n={len(df):,}  days={df.t.nunique():,}  pairs={df.pair.nunique():,}")

    def xsic(g, col):
        if g["s"].nunique() < 20:
            return np.nan
        return g["s"].rank().corr(g[col].rank())

    print(
        f"  {'subset':12s} {'n':>9s} {'IC(gap)':>9s} {'IC(open→close)':>15s} {'IC(close→close)':>16s}"
        f" {'|gap| bps':>10s} {'|oc| bps':>9s}"
    )
    for name, sub in [("ALL", df)] + [
        (k, df[df.klass == k]) for k in ["g10_major", "g10_cross", "usd_x", "synthetic"]
    ]:
        if len(sub) < 500:
            continue
        ics = {
            col: sub.groupby("t", group_keys=False)
            .apply(xsic, col, include_groups=False)
            .dropna()
            .mean()
            for col in ("r_gap", "r_oc", "r_cc")
        }
        print(
            f"  {name:12s} {len(sub):9,d} {ics['r_gap']:+9.4f} {ics['r_oc']:+15.4f} "
            f"{ics['r_cc']:+16.4f} {sub.r_gap.abs().median() * 1e4:10.1f} {sub.r_oc.abs().median() * 1e4:9.1f}"
        )
    # how big is the gap relative to the session, by class?
    print("\n  share of close-to-close variance that is the GAP (not tradeable at the close):")
    for k, sub in df.groupby("klass"):
        if len(sub) < 500:
            continue
        print(
            f"    {k:12s} var(gap)/var(cc) = {sub.r_gap.var() / sub.r_cc.var():.3f}   "
            f"corr(gap, -prev_session) proxy: gap std {sub.r_gap.std() * 1e4:7.1f}bps vs oc std {sub.r_oc.std() * 1e4:7.1f}bps"
        )


run(f"{FOREX}/fin_factor/data.npz", "THEIR data (934 series, archive bars)")
run(
    "/home/chenheng/workspace/zc/bscratch/clean_fx.npz",
    "CLEAN data (9 majors, our bars, one clock)",
)
