"""Supervised learners behind one seam: ``fit_predict(spec, xtr, ytr, xte, names)``.

Five kinds — ``ridge`` / ``pcr`` / ``pls`` (closed-form numpy) and ``lightgbm`` / ``mlp``
(optional ``[ml]`` extra) — and every one of them honours ``sample_weight``. The interface is
deliberately small: a matrix in, a prediction vector and a per-feature importance out. What a
caller must know beyond the signature:

* features are standardized with **training** statistics inside the call; pass raw columns;
* NaN features are tolerated (imputed to the training mean after standardization);
* ``sample_weight`` is normalised to mean 1, so a uniform weight is the unweighted fit and the
  ridge penalty keeps its meaning — pass de Prado uniqueness weights
  (:func:`quant.model.weights.uniqueness_weights`) when labels overlap;
* asking for ``lightgbm`` / ``mlp`` without the package raises a clear ImportError rather than
  silently running another learner — a "lightgbm" result that never ran LightGBM is worse
  than no result;
* ``pcr`` / ``pls`` take ``n_components`` (default 3): they are the answer to the k/n disease
  (28 features on 283 independent observations has a noise floor of R² ≈ 0.1), which is why
  they live here and not in a research script.

This seam moved up from ``quant.macroflow.model`` on 2026-08-23: the cross-section work
(qs-5acp) needs the same learners, and a macroflow-private copy would have been a second
implementation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

KINDS = ("ridge", "pcr", "pls", "lightgbm", "mlp")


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
    return np.nan_to_num((xtr - mu) / sd), np.nan_to_num((xte - mu) / sd)


def _weights(sample_weight: np.ndarray | None, n: int) -> np.ndarray:
    if sample_weight is None:
        return np.ones(n)
    w = np.asarray(sample_weight, dtype=float).reshape(-1)
    if len(w) != n:
        raise ValueError(f"sample_weight has {len(w)} rows, training set has {n}")
    if (w < 0).any() or not np.isfinite(w).all():
        raise ValueError("sample_weight must be finite and non-negative")
    total = w.sum()
    if total <= 0:
        raise ValueError("sample_weight sums to zero")
    scaled: np.ndarray = w * (n / total)  # mean 1 -> uniform weights reproduce the unweighted fit
    return scaled


def fit_predict(
    spec: ModelSpec,
    xtr: np.ndarray,
    ytr: np.ndarray,
    xte: np.ndarray,
    feature_names: list[str],
    *,
    sample_weight: np.ndarray | None = None,
    device: str = "cpu",
    seed: int = 7,
) -> FitResult:
    """Train on ``(xtr, ytr)`` (optionally weighted), predict ``xte``."""
    a, b = _standardize(xtr, xte)
    w = _weights(sample_weight, len(ytr))
    if spec.kind == "ridge":
        return _ridge(a, ytr, b, w, feature_names, spec.params)
    if spec.kind == "pcr":
        return _pcr(a, ytr, b, w, feature_names, spec.params)
    if spec.kind == "pls":
        return _pls(a, ytr, b, w, feature_names, spec.params)
    if spec.kind == "lightgbm":
        return _lightgbm(a, ytr, b, w, feature_names, spec.params, seed)
    return _mlp(a, ytr, b, w, feature_names, spec.params, device, seed)


# --- closed-form numpy learners ---------------------------------------------------------


def _wmean(y: np.ndarray, w: np.ndarray) -> float:
    return float((w * y).sum() / w.sum())


def _ridge(
    a: np.ndarray,
    ytr: np.ndarray,
    b: np.ndarray,
    w: np.ndarray,
    names: list[str],
    params: dict[str, Any],
) -> FitResult:
    lam = float(params.get("alpha", 10.0))
    y_mu = _wmean(ytr, w)
    y = ytr - y_mu
    aw = a * w[:, None]
    beta = np.linalg.solve(a.T @ aw + lam * np.eye(a.shape[1]), aw.T @ y)
    imp = {n: float(abs(c)) for n, c in zip(names, beta, strict=True)}
    return FitResult(pred=b @ beta + y_mu, importance=imp)


def _components_regress(
    za: np.ndarray, zb: np.ndarray, y: np.ndarray, w: np.ndarray, ridge: float = 1e-8
) -> tuple[np.ndarray, np.ndarray]:
    """Weighted least squares of centred ``y`` on component scores; returns (pred, beta)."""
    k = za.shape[1]
    zw = za * w[:, None]
    beta = np.linalg.solve(za.T @ zw + ridge * np.eye(k), zw.T @ y)
    return zb @ beta, beta


def _pcr(
    a: np.ndarray,
    ytr: np.ndarray,
    b: np.ndarray,
    w: np.ndarray,
    names: list[str],
    params: dict[str, Any],
) -> FitResult:
    """Principal-components regression: regress y on the top-k variance directions of X."""
    k = int(params.get("n_components", 3))
    k = max(1, min(k, a.shape[1]))
    y_mu = _wmean(ytr, w)
    y = ytr - y_mu
    _, _, vt = np.linalg.svd(a * np.sqrt(w)[:, None], full_matrices=False)
    loadings = vt[:k].T  # features x k
    pred, beta = _components_regress(a @ loadings, b @ loadings, y, w)
    coef = loadings @ beta  # back to feature space
    imp = {n: float(abs(c)) for n, c in zip(names, coef, strict=True)}
    return FitResult(pred=pred + y_mu, importance=imp)


def _pls(
    a: np.ndarray,
    ytr: np.ndarray,
    b: np.ndarray,
    w: np.ndarray,
    names: list[str],
    params: dict[str, Any],
) -> FitResult:
    """Partial least squares (NIPALS): directions chosen by covariance with y, not by X's
    own variance — the difference from PCR that matters when the signal is quiet."""
    k = int(params.get("n_components", 3))
    k = max(1, min(k, a.shape[1]))
    y_mu = _wmean(ytr, w)
    y = ytr - y_mu
    sw = np.sqrt(w)
    ar, br, yr = a * sw[:, None], b.copy(), y * sw  # weighted rows for the covariance steps
    scores_a: list[np.ndarray] = []
    scores_b: list[np.ndarray] = []
    weights_total = np.zeros((a.shape[1], 0))
    for _ in range(k):
        direction = ar.T @ yr
        norm = np.linalg.norm(direction)
        if norm == 0:
            break
        direction = direction / norm
        t = ar @ direction
        tt = float(t @ t)
        if tt == 0:
            break
        p = (ar.T @ t) / tt
        scores_a.append(t)
        scores_b.append(br @ direction)
        weights_total = np.column_stack([weights_total, direction])
        ar = ar - np.outer(t, p)
        br = br - np.outer(br @ direction, p)
        yr = yr - t * (float(t @ yr) / tt)
    if not scores_a:
        return FitResult(pred=np.full(len(b), y_mu), importance=dict.fromkeys(names, 0.0))
    # un-weight the scores for the final WLS; a zero-weight row has no say there anyway
    ta = np.column_stack(scores_a) / np.where(sw > 0, sw, 1.0)[:, None]
    tb = np.column_stack(scores_b)
    pred, beta = _components_regress(ta, tb, y, w)
    coef = weights_total @ beta
    imp = {n: float(abs(c)) for n, c in zip(names, coef, strict=True)}
    return FitResult(pred=pred + y_mu, importance=imp)


# --- optional [ml] learners ---------------------------------------------------------------


def _lightgbm(
    a: np.ndarray,
    y: np.ndarray,
    b: np.ndarray,
    w: np.ndarray,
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
    dataset = lgb.Dataset(a, label=y, weight=w, feature_name=names)
    model = lgb.train(cfg, dataset, num_boost_round=rounds)
    pred = np.asarray(model.predict(b), dtype=float)
    gain = model.feature_importance(importance_type="gain")
    imp = {n: float(g) for n, g in zip(names, gain, strict=True)}
    return FitResult(pred=pred, importance=imp)


def _mlp(
    a: np.ndarray,
    y: np.ndarray,
    b: np.ndarray,
    w: np.ndarray,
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
        # parallel region after LightGBM has run deadlocks the process (a full train hung
        # >10min while a lone MLP fit takes 0.08s). Single-threaded intra-op keeps torch out
        # of OpenMP entirely — free here, since these nets are 64-wide on a few thousand rows.
        torch.set_num_threads(1)
    hidden = int(params.get("hidden", 64))
    epochs = int(params.get("epochs", 200))
    lr = float(params.get("lr", 1e-3))
    wd = float(params.get("weight_decay", 1e-3))
    dropout = float(params.get("dropout", 0.2))
    patience = int(params.get("patience", 20))
    y_mu = _wmean(y, w)
    y_sd = float(np.sqrt(_wmean((y - y_mu) ** 2, w))) or 1.0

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
    wt = torch.tensor(w, dtype=torch.float32, device=dev).unsqueeze(1)
    # last 15% of the training window (chronological) is the early-stopping holdout
    n_val = max(int(len(xt) * 0.15), 1)
    xtr_, ytr_, wtr_ = xt[:-n_val], yt[:-n_val], wt[:-n_val]
    xva_, yva_, wva_ = xt[-n_val:], yt[-n_val:], wt[-n_val:]
    opt = torch.optim.AdamW(net.parameters(), lr=lr, weight_decay=wd)

    def wmse(pred: torch.Tensor, target: torch.Tensor, weight: torch.Tensor) -> torch.Tensor:
        return (weight * (pred - target) ** 2).sum() / weight.sum().clamp_min(1e-12)

    # No held-out weight mass (e.g. the caller zero-weighted the most recent rows) means the
    # validation loss is identically 0 and early stopping would freeze the net at its initial
    # state; train for the full budget instead.
    use_early_stop = float(wva_.sum()) > 1e-9
    best, best_state, bad = float("inf"), None, 0
    for _ in range(epochs):
        net.train()
        opt.zero_grad()
        # typed as Any on purpose: with torch installed `.backward()` is an untyped call
        # (strict mypy objects), without it the whole module is Any (an ignore is then unused)
        loss: Any = wmse(net(xtr_), ytr_, wtr_)
        loss.backward()
        opt.step()
        if not use_early_stop:
            continue
        net.eval()
        with torch.no_grad():
            val = float(wmse(net(xva_), yva_, wva_))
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
    # input-gradient magnitude on the training set as an importance proxy
    xg = xtr_.clone().requires_grad_(True)
    net(xg).sum().backward()
    grad = xg.grad.abs().mean(dim=0).cpu().numpy() if xg.grad is not None else np.zeros(len(names))
    imp = {n: float(g) for n, g in zip(names, grad, strict=True)}
    return FitResult(pred=pred * y_sd + y_mu, importance=imp)
