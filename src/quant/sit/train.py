"""Training loop for SIT — a faithful port of the official ``exp/exp_main.py``.

Same optimiser (Adam), schedule (learning rate halves every epoch, the official
``lradj=type1``), early stopping (patience on validation CVaR, best checkpoint
restored), and batching (shuffled, drop-last on train *and* validation).

Requires the ``ml`` extra (torch).
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import torch

from quant.sit.dataset import SitSamples
from quant.sit.loss import cvar_loss, portfolio_weights
from quant.sit.model import SIT, SITConfig


@dataclass(frozen=True)
class TrainConfig:
    """Optimisation hyper-parameters; defaults match the official ``run.py`` flags."""

    epochs: int = 30
    batch_size: int = 64
    learning_rate: float = 1e-3
    patience: int = 3
    cvar_alpha: float = 0.95
    temperature: float = 1.3
    seed: int = 2023
    device: str = "cpu"


@dataclass
class TrainResult:
    model: SIT
    best_val_loss: float
    history: list[dict[str, float]] = field(default_factory=list)


def _tensors(samples: SitSamples, device: torch.device) -> dict[str, torch.Tensor]:
    return {
        "x_sigs": torch.from_numpy(samples.x_sigs).to(device),
        "cross_sigs": torch.from_numpy(samples.cross_sigs).to(device),
        "date_feats": torch.from_numpy(samples.date_feats).to(device),
        "fut_ret": torch.from_numpy(samples.fut_ret).to(device),
    }


def _epoch_losses(
    model: SIT,
    data: dict[str, torch.Tensor],
    order: torch.Tensor,
    cfg: TrainConfig,
    optimizer: torch.optim.Optimizer | None,
) -> float:
    """One pass over ``data`` in ``order``; trains when ``optimizer`` is given."""
    n = int(order.shape[0])
    n_batches = n // cfg.batch_size  # drop_last, official behaviour on train and val
    if n_batches == 0:
        raise ValueError(f"split of {n} samples smaller than batch_size={cfg.batch_size}")
    losses: list[float] = []
    for b in range(n_batches):
        idx = order[b * cfg.batch_size : (b + 1) * cfg.batch_size]
        _, mu = model(data["x_sigs"][idx], data["cross_sigs"][idx], data["date_feats"][idx])
        loss = cvar_loss(
            mu, data["fut_ret"][idx], alpha=cfg.cvar_alpha, temperature=cfg.temperature
        )
        if optimizer is not None:
            optimizer.zero_grad()
            loss.backward()  # type: ignore[no-untyped-call]
            optimizer.step()
        losses.append(float(loss.item()))
    return float(np.mean(losses))


def train_sit(
    train: SitSamples,
    val: SitSamples,
    model_cfg: SITConfig,
    cfg: TrainConfig | None = None,
    *,
    log: Any = None,
) -> TrainResult:
    """Train on ``train``, early-stop on ``val`` CVaR, return the best model."""
    cfg = cfg if cfg is not None else TrainConfig()
    torch.manual_seed(cfg.seed)
    device = torch.device(cfg.device)

    model = SIT(model_cfg).to(device)
    optimizer = torch.optim.Adam(model.parameters(), lr=cfg.learning_rate)
    generator = torch.Generator().manual_seed(cfg.seed)

    train_t = _tensors(train, device)
    val_t = _tensors(val, device)
    val_order = torch.arange(val.n_samples)

    best_state: dict[str, torch.Tensor] | None = None
    best_val = float("inf")
    patience_left = cfg.patience
    history: list[dict[str, float]] = []

    for epoch in range(1, cfg.epochs + 1):
        model.train()
        order = torch.randperm(train.n_samples, generator=generator)
        train_loss = _epoch_losses(model, train_t, order, cfg, optimizer)

        model.eval()
        with torch.no_grad():
            val_loss = _epoch_losses(model, val_t, val_order, cfg, optimizer=None)

        lr_now = optimizer.param_groups[0]["lr"]
        history.append(
            {"epoch": epoch, "train_loss": train_loss, "val_loss": val_loss, "lr": lr_now}
        )
        if log is not None:
            log(f"epoch {epoch:02d} train={train_loss:.6f} val={val_loss:.6f} lr={lr_now:.2e}")

        if val_loss < best_val:  # official EarlyStopping: strict improvement resets patience
            best_val = val_loss
            best_state = copy.deepcopy(model.state_dict())
            patience_left = cfg.patience
        else:
            patience_left -= 1
            if patience_left <= 0:
                break

        # official adjust_learning_rate(type1): after 1-based epoch e the lr becomes
        # lr0 * 0.5 ** (e - 1) — i.e. unchanged after epoch 1, then halving.
        new_lr = cfg.learning_rate * (0.5 ** (epoch - 1))
        for group in optimizer.param_groups:
            group["lr"] = new_lr

    assert best_state is not None
    model.load_state_dict(best_state)
    model.eval()
    return TrainResult(model=model, best_val_loss=best_val, history=history)


def predict_weights(
    model: SIT,
    samples: SitSamples,
    *,
    temperature: float = 1.3,
    batch_size: int = 256,
    device: str = "cpu",
) -> np.ndarray:
    """Softmax weights for every (sample, horizon-step): ``(n, horizon, n_assets)``."""
    dev = torch.device(device)
    data = _tensors(samples, dev)
    out: list[np.ndarray] = []
    model.eval()
    with torch.no_grad():
        for start in range(0, samples.n_samples, batch_size):
            sl = slice(start, start + batch_size)
            _, mu = model(data["x_sigs"][sl], data["cross_sigs"][sl], data["date_feats"][sl])
            out.append(portfolio_weights(mu, temperature).cpu().numpy())
    return np.concatenate(out, axis=0)
