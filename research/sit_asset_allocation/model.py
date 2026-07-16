"""Signature-Informed Transformer (SIT) - clean reimplementation of the paper model.

Faithful to ``model/SIT.py`` in the official repo:
  - signature / calendar / asset-id token fusion
  - factored temporal then asset attention
  - signature-derived dynamic attention bias gated by softplus(gamma)
  - softmax allocation logits trained by CVaR (see ``train.py``)
"""

from __future__ import annotations

from dataclasses import dataclass

import torch
import torch.nn as nn
import torch.nn.functional as F  # noqa: N812


class FeedForwardBlock(nn.Module):
    def __init__(self, d_model: int, ff_dim: int, dropout: float = 0.1) -> None:
        super().__init__()
        self.fc1 = nn.Linear(d_model, ff_dim)
        self.fc2 = nn.Linear(ff_dim, d_model)
        self.dropout = nn.Dropout(dropout)
        self.activation = nn.ReLU()
        self.norm = nn.LayerNorm(d_model)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        residual = x
        x = self.dropout(self.fc2(self.activation(self.fc1(x))))
        return self.norm(residual + x)


class MultiHeadSelfAttention(nn.Module):
    def __init__(self, d_model: int, num_heads: int, dropout: float = 0.1) -> None:
        super().__init__()
        assert d_model % num_heads == 0
        self.d_model = d_model
        self.num_heads = num_heads
        self.head_dim = d_model // num_heads
        self.W_q = nn.Linear(d_model, d_model)
        self.W_k = nn.Linear(d_model, d_model)
        self.W_v = nn.Linear(d_model, d_model)
        self.out_proj = nn.Linear(d_model, d_model)
        self.dropout = nn.Dropout(dropout)
        self.norm = nn.LayerNorm(d_model)

    def forward(
        self,
        x: torch.Tensor,
        attn_bias: torch.Tensor | None = None,
    ) -> torch.Tensor:
        b, n, _ = x.shape
        q = self.W_q(x).view(b, n, self.num_heads, self.head_dim).transpose(1, 2)
        k = self.W_k(x).view(b, n, self.num_heads, self.head_dim).transpose(1, 2)
        v = self.W_v(x).view(b, n, self.num_heads, self.head_dim).transpose(1, 2)
        scores = torch.matmul(q, k.transpose(-1, -2)) / (self.head_dim**0.5)
        if attn_bias is not None:
            if attn_bias.dim() == 3:
                attn_bias = attn_bias.unsqueeze(1)
            scores = scores + attn_bias
        alpha = F.softmax(scores, dim=-1)
        out = torch.matmul(alpha, v).transpose(1, 2).contiguous().view(b, n, self.d_model)
        return self.norm(x + self.dropout(self.out_proj(out)))


class FactoredTransformerBlock(nn.Module):
    def __init__(
        self,
        d_model: int,
        num_heads: int,
        ff_dim: int,
        dropout: float,
        bias_embed_dim: int,
        hidden_c: int,
    ) -> None:
        super().__init__()
        self.num_heads = num_heads
        self.bias_embed_dim = bias_embed_dim
        self.temporal_attn = MultiHeadSelfAttention(d_model, num_heads, dropout)
        self.temporal_ffn = FeedForwardBlock(d_model, ff_dim, dropout)
        self.asset_attn = MultiHeadSelfAttention(d_model, num_heads, dropout)
        self.asset_ffn = FeedForwardBlock(d_model, ff_dim, dropout)
        self.query_token_mlp = nn.Sequential(
            nn.Linear(d_model, hidden_c),
            nn.ReLU(),
            nn.Linear(hidden_c, num_heads * bias_embed_dim, bias=False),
        )

    def forward(
        self,
        x: torch.Tensor,
        beta_embeds: torch.Tensor,
        gamma: torch.Tensor,
        temporal_mask: torch.Tensor,
    ) -> torch.Tensor:
        b, h, d, m = x.shape
        x_tmp = x.permute(0, 2, 1, 3).contiguous().view(b * d, h, m)
        x_tmp = self.temporal_ffn(self.temporal_attn(x_tmp, attn_bias=temporal_mask))
        x_after = x_tmp.view(b, d, h, m).permute(0, 2, 1, 3)

        q_vec = self.query_token_mlp(x_after).view(b, h, d, self.num_heads, self.bias_embed_dim)
        beta = beta_embeds.view(b, h, d, d, self.num_heads, self.bias_embed_dim)
        dyn_bias = torch.einsum("btjhe,btjlhe->bthjl", q_vec, beta)
        asset_bias = (gamma * dyn_bias).view(b * h, self.num_heads, d, d)

        x_ast = x_after.reshape(b * h, d, m)
        x_ast = self.asset_ffn(self.asset_attn(x_ast, attn_bias=asset_bias))
        return x_ast.view(b, h, d, m)


@dataclass
class SITConfig:
    n_assets: int
    d_model: int = 8
    n_heads: int = 4
    num_layers: int = 1
    ff_dim: int = 32
    sig_input_dim: int = 2
    cross_sig_dim: int = 1
    hidden_c: int = 16
    time_feat_dim: int = 3
    dropout: float = 0.1
    bias_embed_dim: int = 16
    max_position: float = 5.0


class SIT(nn.Module):
    def __init__(self, cfg: SITConfig) -> None:
        super().__init__()
        self.cfg = cfg
        self.sig_embed = nn.Linear(cfg.sig_input_dim, cfg.d_model)
        self.asset_id_embed = nn.Embedding(cfg.n_assets, cfg.d_model)
        self.date_proj = nn.Linear(cfg.time_feat_dim, cfg.d_model)
        self.concat_proj = nn.Linear(3 * cfg.d_model, cfg.d_model)
        self.layers = nn.ModuleList(
            [
                FactoredTransformerBlock(
                    cfg.d_model,
                    cfg.n_heads,
                    cfg.ff_dim,
                    cfg.dropout,
                    cfg.bias_embed_dim,
                    cfg.hidden_c,
                )
                for _ in range(cfg.num_layers)
            ]
        )
        self.final_norm = nn.LayerNorm(cfg.d_model)
        self.beta_mlp = nn.Sequential(
            nn.Linear(cfg.cross_sig_dim, cfg.hidden_c),
            nn.ReLU(),
            nn.Linear(cfg.hidden_c, cfg.n_heads * cfg.bias_embed_dim, bias=False),
        )
        self._cross_gate_raw = nn.Parameter(torch.tensor(0.0))
        self.projection = nn.Linear(cfg.d_model, 1, bias=True)
        self.return_projection = nn.Linear(cfg.d_model, 1, bias=True)

    def forward(
        self,
        x_sigs: torch.Tensor,
        cross_sigs: torch.Tensor,
        date_feats: torch.Tensor,
    ) -> tuple[torch.Tensor, torch.Tensor]:
        b, h, d, _ = x_sigs.shape
        device = x_sigs.device
        sig_emb = self.sig_embed(x_sigs)
        date_emb = self.date_proj(date_feats).unsqueeze(2).expand(-1, -1, d, -1)
        asset_ids = torch.arange(d, device=device)
        asset_emb = self.asset_id_embed(asset_ids).view(1, 1, d, -1).expand(b, h, -1, -1)
        x = self.concat_proj(torch.cat([sig_emb, date_emb, asset_emb], dim=-1))
        beta_embeds = self.beta_mlp(cross_sigs)
        gamma = F.softplus(self._cross_gate_raw)
        temporal_mask = torch.triu(torch.full((h, h), float("-inf"), device=device), diagonal=1)
        for layer in self.layers:
            x = layer(x, beta_embeds, gamma, temporal_mask)
        enc = self.final_norm(x)
        logits = self.projection(enc).squeeze(-1)
        delta = self.cfg.max_position * torch.tanh(logits)
        ret = self.return_projection(enc).squeeze(-1)
        return delta, ret


def cvar_loss(
    mu_hat: torch.Tensor,
    fut_ret: torch.Tensor,
    *,
    alpha: float = 0.95,
    temperature: float = 1.3,
) -> torch.Tensor:
    """Decision-focused CVaR of portfolio loss (paper Eq. 17-20)."""
    weights = F.softmax(mu_hat / temperature, dim=-1)
    port_ret = torch.sum(weights * fut_ret, dim=-1)  # (B, H)
    port_loss = -port_ret
    var = torch.quantile(port_loss, alpha, dim=1, keepdim=True)
    excess = F.relu(port_loss - var)
    cvar = var.squeeze(-1) + excess.mean(dim=1) / (1.0 - alpha)
    return cvar.mean()
