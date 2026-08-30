"""Decision-focused CVaR loss — the paper's end-to-end training objective.

The model's ``mu`` head is turned into long-only, fully-invested weights with a
temperature softmax, and the loss is the empirical CVaR (expected shortfall) of
the resulting portfolio's *loss* distribution across the horizon steps of each
sample: ``CVaR_alpha = VaR_alpha + E[(loss - VaR_alpha)+] / (1 - alpha)`` with
the VaR taken as the ``alpha``-quantile over the horizon dimension. Gradients
flow through the weights into the transformer — there is no separate
return-forecasting target.

Requires the ``ml`` extra (torch).
"""

from __future__ import annotations

import torch
import torch.nn.functional as F  # noqa: N812


def portfolio_weights(mu: torch.Tensor, temperature: float) -> torch.Tensor:
    """Softmax allocation over the asset axis: ``(B, H, D) -> (B, H, D)``, rows sum to 1."""
    return F.softmax(mu / temperature, dim=-1)


def cvar_loss(
    mu: torch.Tensor,  # (B, H, D) score head output
    fut_ret: torch.Tensor,  # (B, H, D) realised next-day returns
    *,
    alpha: float = 0.95,
    temperature: float = 1.3,
) -> torch.Tensor:
    """Mean over the batch of per-sample horizon CVaR of portfolio losses."""
    weights = portfolio_weights(mu, temperature)
    port_loss = -(weights * fut_ret).sum(dim=-1)  # (B, H)
    var = torch.quantile(port_loss, alpha, dim=1, keepdim=True)  # (B, 1)
    excess = F.relu(port_loss - var)
    cvar = var.squeeze(-1) + excess.mean(dim=1) / (1.0 - alpha)  # (B,)
    return cvar.mean()
