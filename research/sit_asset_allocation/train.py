"""CPU-friendly SIT smoke trainer on a subset of the paper universe.

Precomputes signature features once (the slow step), then runs a short
decision-focused CVaR training loop. This is intentionally a *smoke / pipeline*
reproduction — full paper hyper-parameters need a GPU and the upstream
precomputed signature cache (Google Drive link in the official README).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from baselines import REBAL_DATES_STR, load_prices
from metrics import compute_metrics
from model import SIT, SITConfig, cvar_loss
from signatures import build_window_features, calendar_feats
from torch.utils.data import DataLoader, Dataset


@dataclass
class SmokeConfig:
    n_assets: int = 10
    window: int = 40
    horizon: int = 10
    d_model: int = 8
    n_heads: int = 4
    num_layers: int = 1
    ff_dim: int = 32
    hidden_c: int = 16
    temperature: float = 1.3
    cvar_alpha: float = 0.95
    batch_size: int = 32
    epochs: int = 5
    lr: float = 1e-3
    seed: int = 2023
    max_train_samples: int = 800  # keep CPU runtime bounded
    max_val_samples: int = 200
    max_test_samples: int = 400


class SigTensorDataset(Dataset):
    def __init__(
        self,
        x: np.ndarray,
        cross: np.ndarray,
        ret: np.ndarray,
        dates: list[list[str]],
        feats: np.ndarray,
    ) -> None:
        self.x = x
        self.cross = cross
        self.ret = ret
        self.dates = dates
        self.feats = feats

    def __len__(self) -> int:
        return self.x.shape[0]

    def __getitem__(self, idx: int) -> dict[str, object]:
        return {
            "x_sigs": torch.from_numpy(self.x[idx]),
            "cross_sigs": torch.from_numpy(self.cross[idx]),
            "future_return": torch.from_numpy(self.ret[idx]),
            "date_feats": torch.from_numpy(self.feats[idx]),
            "dates": self.dates[idx],
        }


def _sample_indices(
    n_prices: int,
    window: int,
    horizon: int,
    dates: pd.DatetimeIndex,
    *,
    pred_start: pd.Timestamp | None = None,
    pred_end: pd.Timestamp | None = None,
) -> list[int]:
    max_start = n_prices - window - horizon
    out: list[int] = []
    for i in range(max_start):
        first_pred = dates[i + window]
        last_pred = dates[i + window + horizon - 1]
        if pred_start is not None and first_pred < pred_start:
            continue
        if pred_end is not None and last_pred > pred_end:
            continue
        out.append(i)
    return out


def precompute_split(
    prices: pd.DataFrame,
    window: int,
    horizon: int,
    indices: list[int],
) -> SigTensorDataset:
    arr = prices.values.astype(np.float64)
    dates = prices.index
    xs, cs, rs, ds, fs = [], [], [], [], []
    n = len(indices)
    for i, start in enumerate(indices):
        if i % max(1, n // 10) == 0:
            print(f"  precompute {i}/{n}", flush=True)
        x_steps, c_steps, r_steps, d_steps = [], [], [], []
        for step in range(horizon):
            p_slice = arr[start + step : start + window + step]
            x, c = build_window_features(p_slice)
            x_steps.append(x)
            c_steps.append(c)
            t = start + window + step
            if t + 1 >= len(arr):
                break
            r_steps.append((arr[t + 1] - arr[t]) / (arr[t] + 1e-8))
            d_steps.append(dates[t].strftime("%Y-%m-%d"))
        if len(r_steps) < horizon:
            continue
        xs.append(np.stack(x_steps, axis=0))
        cs.append(np.stack(c_steps, axis=0))
        rs.append(np.stack(r_steps, axis=0).astype(np.float32))
        ds.append(d_steps)
        fs.append(calendar_feats(np.array(d_steps)))
    return SigTensorDataset(
        np.stack(xs).astype(np.float32),
        np.stack(cs).astype(np.float32),
        np.stack(rs).astype(np.float32),
        ds,
        np.stack(fs).astype(np.float32),
    )


def _standardize_train_val(
    train: SigTensorDataset, val: SigTensorDataset, test: SigTensorDataset
) -> None:
    """Per-feature z-score fit on train flat signatures; apply to all splits."""
    flat = np.concatenate(
        [train.x.reshape(len(train), -1), train.cross.reshape(len(train), -1)], axis=1
    )
    mu = flat.mean(axis=0)
    std = flat.std(axis=0) + 1e-6

    def _apply(ds: SigTensorDataset) -> None:
        n = len(ds)
        f = np.concatenate([ds.x.reshape(n, -1), ds.cross.reshape(n, -1)], axis=1)
        f = (f - mu) / std
        n_x = ds.x[0].size
        ds.x = f[:, :n_x].reshape(ds.x.shape).astype(np.float32)
        ds.cross = f[:, n_x:].reshape(ds.cross.shape).astype(np.float32)

    _apply(train)
    _apply(val)
    _apply(test)


def train_smoke(csv_path: str | Path, cfg: SmokeConfig | None = None) -> dict[str, object]:
    cfg = cfg or SmokeConfig()
    torch.manual_seed(cfg.seed)
    np.random.seed(cfg.seed)

    prices = load_prices(str(csv_path), cfg.n_assets)
    train_df = prices.loc["2000-01-01":"2016-12-31"]
    val_df = prices.loc["2017-01-01":"2019-12-31"]
    # context pad for test signatures
    test_start = pd.Timestamp("2020-01-01")
    pad = cfg.window + 1
    ctx_idx = prices.index.get_indexer([test_start], method="backfill")[0]
    ctx_start = prices.index[max(0, ctx_idx - pad)]
    test_df = prices.loc[ctx_start:"2024-12-31"]

    tr_idx = _sample_indices(len(train_df), cfg.window, cfg.horizon, train_df.index)
    va_idx = _sample_indices(len(val_df), cfg.window, cfg.horizon, val_df.index)
    te_idx = _sample_indices(
        len(test_df),
        cfg.window,
        cfg.horizon,
        test_df.index,
        pred_start=pd.Timestamp("2020-01-01"),
        pred_end=pd.Timestamp("2024-12-27"),
    )

    # subsample for CPU budget (evenly spaced, keep chronology)
    def _sub(idxs: list[int], k: int) -> list[int]:
        if len(idxs) <= k:
            return idxs
        step = max(1, len(idxs) // k)
        return idxs[::step][:k]

    tr_idx = _sub(tr_idx, cfg.max_train_samples)
    va_idx = _sub(va_idx, cfg.max_val_samples)
    te_idx = _sub(te_idx, cfg.max_test_samples)

    train_ds = precompute_split(train_df, cfg.window, cfg.horizon, tr_idx)
    val_ds = precompute_split(val_df, cfg.window, cfg.horizon, va_idx)
    test_ds = precompute_split(test_df, cfg.window, cfg.horizon, te_idx)
    _standardize_train_val(train_ds, val_ds, test_ds)

    device = torch.device("cpu")
    model = SIT(
        SITConfig(
            n_assets=cfg.n_assets,
            d_model=cfg.d_model,
            n_heads=cfg.n_heads,
            num_layers=cfg.num_layers,
            ff_dim=cfg.ff_dim,
            hidden_c=cfg.hidden_c,
        )
    ).to(device)
    opt = torch.optim.Adam(model.parameters(), lr=cfg.lr)
    train_loader = DataLoader(train_ds, batch_size=cfg.batch_size, shuffle=True)
    val_loader = DataLoader(val_ds, batch_size=cfg.batch_size, shuffle=False)

    history: list[dict[str, float]] = []
    best_val = float("inf")
    best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}

    for epoch in range(1, cfg.epochs + 1):
        model.train()
        losses = []
        for batch in train_loader:
            opt.zero_grad()
            _, mu = model(
                batch["x_sigs"].to(device),
                batch["cross_sigs"].to(device),
                batch["date_feats"].to(device),
            )
            loss = cvar_loss(
                mu,
                batch["future_return"].to(device),
                alpha=cfg.cvar_alpha,
                temperature=cfg.temperature,
            )
            loss.backward()
            opt.step()
            losses.append(float(loss.item()))
        model.eval()
        vlosses = []
        with torch.no_grad():
            for batch in val_loader:
                _, mu = model(
                    batch["x_sigs"].to(device),
                    batch["cross_sigs"].to(device),
                    batch["date_feats"].to(device),
                )
                vlosses.append(
                    float(
                        cvar_loss(
                            mu,
                            batch["future_return"].to(device),
                            alpha=cfg.cvar_alpha,
                            temperature=cfg.temperature,
                        ).item()
                    )
                )
        tr_m, va_m = float(np.mean(losses)), float(np.mean(vlosses))
        history.append({"epoch": epoch, "train_cvar": tr_m, "val_cvar": va_m})
        if va_m < best_val:
            best_val = va_m
            best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
        print(f"[smoke] epoch {epoch}/{cfg.epochs} train_cvar={tr_m:.6f} val_cvar={va_m:.6f}")

    model.load_state_dict(best_state)
    model.eval()
    rebal_set = set(REBAL_DATES_STR)
    record: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    with torch.no_grad():
        for i in range(len(test_ds)):
            item = test_ds[i]
            _, mu = model(
                item["x_sigs"].unsqueeze(0).to(device),
                item["cross_sigs"].unsqueeze(0).to(device),
                item["date_feats"].unsqueeze(0).to(device),
            )
            w = torch.softmax(mu / cfg.temperature, dim=-1)[0].cpu().numpy()
            fut = item["future_return"].numpy()
            dates = item["dates"]
            assert isinstance(dates, list)
            for t, d in enumerate(dates):
                if d not in record:
                    record[d] = (w[t], fut[t])

    sorted_dates = sorted(record.keys(), key=pd.to_datetime)
    current_w: np.ndarray | None = None
    daily = []
    for d in sorted_dates:
        w, r = record[d]
        if current_w is None or d in rebal_set:
            current_w = w
        daily.append(float(np.dot(current_w, r)))
    met = compute_metrics(np.asarray(daily))
    return {
        "config": asdict(cfg),
        "history": history,
        "best_val_cvar": best_val,
        "test_metrics": met,
        "n_train": len(train_ds),
        "n_val": len(val_ds),
        "n_test": len(test_ds),
        "n_test_days": len(daily),
    }
