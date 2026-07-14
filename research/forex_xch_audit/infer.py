# ruff: noqa
"""Step 1 (env: cls / torch): run THEIR trained checkpoint on the test split.

Loads ``best_model.pt`` (unmodified Perceiver) and dumps per-sample predictions
+ realized next-day prices + pair + date to ``OUT_DIR/preds_test.npz``. No
retraining, no model edits — this is exactly their weights on their test set.

Run:  PYTHONPATH=. CUDA_VISIBLE_DEVICES=7 python infer.py
"""

import os
import sys
import time

import numpy as np
import torch

from common import CKPT, DATA_NPZ, FOREX_DIR, MODEL_CFG, OUT_DIR

sys.path.insert(0, FOREX_DIR)  # for models.Perceiver (their code, unmodified)
from models.Perceiver import Perceiver  # noqa: E402


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    dev = "cuda:0" if torch.cuda.is_available() else "cpu"
    model = Perceiver(**MODEL_CFG).to(dev).eval()
    sd = torch.load(CKPT, map_location="cpu")
    sd = sd.get("model_state_dict", sd) if isinstance(sd, dict) else sd
    sd = {(k[7:] if k.startswith("module.") else k): v for k, v in sd.items()}
    missing, unexpected = model.load_state_dict(sd, strict=False)
    print(f"ckpt loaded: missing={list(missing)} unexpected={list(unexpected)}", flush=True)

    d = np.load(DATA_NPZ, allow_pickle=True)
    split = "test"
    x = d[f"X_{split}"]
    y = d[f"y_{split}"].astype(np.int64)
    tgt = d[f"targets_{split}"]
    pair = np.asarray(d[f"pair_names_{split}"]).astype(str)
    ts = np.asarray(d[f"timestamp_{split}"], dtype="datetime64[D]").astype(np.int64)
    day128 = x[:, -1, 3].astype(np.float64)  # last close in window
    day129 = tgt[:, 3].astype(np.float64)  # target-day close

    n = x.shape[0]
    probs = np.empty((n, 3), dtype=np.float32)
    t0 = time.time()
    with torch.no_grad():
        for i in range(0, n, 4096):
            xb = torch.from_numpy(x[i : i + 4096]).to(dev).float()
            with torch.autocast(device_type="cuda", dtype=torch.float16, enabled=dev == "cuda:0"):
                out = model(xb)
            probs[i : i + 4096] = torch.softmax(out.float(), dim=1).cpu().numpy()
    acc = float((probs.argmax(1) == y).mean())
    print(
        f"[{split}] N={n} argmax_acc={acc * 100:.2f}% elapsed={time.time() - t0:.1f}s", flush=True
    )

    out_path = os.path.join(OUT_DIR, f"preds_{split}.npz")
    np.savez_compressed(
        out_path,
        p_down=probs[:, 0],
        p_stable=probs[:, 1],
        p_up=probs[:, 2],
        y=y,
        day128=day128,
        day129=day129,
        pair=pair,
        ts=ts,
    )
    print(f"saved {out_path}", flush=True)


if __name__ == "__main__":
    main()
