"""Three lightweight learners behind one ``fit_predict`` seam: ridge / lightgbm / mlp.

Ridge is closed-form numpy (no sklearn dependency on the hot path). LightGBM and torch are
optional (``[ml]`` extra); asking for them without the package raises a clear ImportError
instead of silently falling back to something else — a silent fallback would report a
"lightgbm" result that never ran LightGBM.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

KINDS = ("ridge", "lightgbm", "mlp")


@dataclass(frozen=True)
class ModelSpec:
    kind: str
    params: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"unknown model kind {self.kind!r}; choose from {KINDS}")


@dataclass
class FitResult:
    pred: np.ndarray
    importance: dict[str, float]


def _standardize(xtr: np.ndarray, xte: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    mu = np.nanmean(xtr, axis=0)
    sd = np.nanstd(xtr, axis=0)
    sd = np.where(sd > 0, sd, 1.0)
    a = (xtr - mu) / sd
    b = (xte - mu) / sd
    return np.nan_to_num(a), np.nan_to_num(b)


def fit_predict(
    spec: ModelSpec,
    xtr: np.ndarray,
    ytr: np.ndarray,
    xte: np.ndarray,
    feature_names: list[str],
    *,
    device: str = "cpu",
    seed: int = 7,
) -> FitResult:
    """Train on ``(xtr, ytr)``, predict ``xte``. Features are standardized with train stats."""
    a, b = _standardize(xtr, xte)
    y = ytr - ytr.mean()
    if spec.kind == "ridge":
        return _ridge(a, y, b, ytr.mean(), feature_names, spec.params)
    if spec.kind == "lightgbm":
        return _lightgbm(a, ytr, b, feature_names, spec.params, seed)
    return _mlp(a, ytr, b, feature_names, spec.params, device, seed)


def _ridge(
    a: np.ndarray,
    y: np.ndarray,
    b: np.ndarray,
    y_mean: float,
    names: list[str],
    params: dict[str, Any],
) -> FitResult:
    lam = float(params.get("alpha", 10.0))
    k = a.shape[1]
    beta = np.linalg.solve(a.T @ a + lam * np.eye(k), a.T @ y)
    pred = b @ beta + y_mean
    imp = {n: float(abs(w)) for n, w in zip(names, beta, strict=True)}
    return FitResult(pred=pred, importance=imp)


def _lightgbm(
    a: np.ndarray,
    y: np.ndarray,
    b: np.ndarray,
    names: list[str],
    params: dict[str, Any],
    seed: int,
) -> FitResult:
    try:
        import lightgbm as lgb
    except ImportError as exc:  # pragma: no cover - exercised only without the extra
        raise ImportError("lightgbm missing: uv sync --extra ml") from exc
    cfg = {
        "objective": "regression",
        "learning_rate": 0.03,
        "num_leaves": 7,
        "max_depth": 3,
        "min_data_in_leaf": 50,
        "feature_fraction": 0.8,
        "bagging_fraction": 0.8,
        "bagging_freq": 1,
        "lambda_l2": 5.0,
        "verbose": -1,
        "seed": seed,
        "num_threads": int(params.get("num_threads", 4)),
    }
    rounds = int(params.get("rounds", 300))
    model = lgb.train(cfg, lgb.Dataset(a, label=y, feature_name=names), num_boost_round=rounds)
    pred = np.asarray(model.predict(b), dtype=float)
    gain = model.feature_importance(importance_type="gain")
    imp = {n: float(g) for n, g in zip(names, gain, strict=True)}
    return FitResult(pred=pred, importance=imp)


def _mlp(
    a: np.ndarray,
    y: np.ndarray,
    b: np.ndarray,
    names: list[str],
    params: dict[str, Any],
    device: str,
    seed: int,
) -> FitResult:
    try:
        import torch
        from torch import nn
    except ImportError as exc:  # pragma: no cover
        raise ImportError("torch missing: uv sync --extra ml") from exc
    torch.manual_seed(seed)
    dev = torch.device(device if (device == "cpu" or torch.cuda.is_available()) else "cpu")
    if dev.type == "cpu":
        # macOS ships one libomp with LightGBM and another with torch; entering a torch CPU
        # parallel region after LightGBM has run deadlocks the process (a full `macroflow train`
        # hung >10min while a lone MLP fit takes 0.08s). Single-threaded intra-op keeps torch out
        # of OpenMP entirely — free here, since these nets are 64-wide on a few thousand rows.
        torch.set_num_threads(1)
    hidden = int(params.get("hidden", 64))
    epochs = int(params.get("epochs", 200))
    lr = float(params.get("lr", 1e-3))
    wd = float(params.get("weight_decay", 1e-3))
    dropout = float(params.get("dropout", 0.2))
    patience = int(params.get("patience", 20))
    y_sd = float(y.std()) or 1.0
    y_mu = float(y.mean())

    net = nn.Sequential(
        nn.Linear(a.shape[1], hidden),
        nn.GELU(),
        nn.Dropout(dropout),
        nn.Linear(hidden, hidden),
        nn.GELU(),
        nn.Dropout(dropout),
        nn.Linear(hidden, 1),
    ).to(dev)
    xt = torch.tensor(a, dtype=torch.float32, device=dev)
    yt = torch.tensor((y - y_mu) / y_sd, dtype=torch.float32, device=dev).unsqueeze(1)
    # last 15% of the training window (chronological) is the early-stopping holdout
    n_val = max(int(len(xt) * 0.15), 1)
    xtr_, ytr_, xva_, yva_ = xt[:-n_val], yt[:-n_val], xt[-n_val:], yt[-n_val:]
    opt = torch.optim.AdamW(net.parameters(), lr=lr, weight_decay=wd)
    loss_fn = nn.MSELoss()
    best, best_state, bad = float("inf"), None, 0
    for _ in range(epochs):
        net.train()
        opt.zero_grad()
        loss = loss_fn(net(xtr_), ytr_)
        loss.backward()
        opt.step()
        net.eval()
        with torch.no_grad():
            val = float(loss_fn(net(xva_), yva_))
        if val < best - 1e-6:
            best, bad = val, 0
            best_state = {k: v.detach().clone() for k, v in net.state_dict().items()}
        else:
            bad += 1
            if bad >= patience:
                break
    if best_state is not None:
        net.load_state_dict(best_state)
    net.eval()
    with torch.no_grad():
        pred = net(torch.tensor(b, dtype=torch.float32, device=dev)).squeeze(1).cpu().numpy()
        # permutation-free importance proxy: input-gradient magnitude on the training set
        xg = xtr_.clone().requires_grad_(True)
    out = net(xg).sum()
    out.backward()
    grad = xg.grad.abs().mean(dim=0).cpu().numpy() if xg.grad is not None else np.zeros(len(names))
    imp = {n: float(g) for n, g in zip(names, grad, strict=True)}
    return FitResult(pred=pred * y_sd + y_mu, importance=imp)
