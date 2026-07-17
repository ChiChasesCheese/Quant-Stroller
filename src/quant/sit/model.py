"""The Signature-Informed Transformer, ported from the official ``model/SIT.py``.

Architecture (faithful to the release): tokens live on a (horizon-step x asset)
grid. Each token embeds its own-signature vector, a calendar embedding shared
across assets, and a learned asset-identity embedding. Every layer factors
attention into (1) causal attention along the time axis per asset and (2)
attention along the asset axis per time step, where the asset-axis scores get an
additive *signature-informed bias*: a bilinear form between a query-token
embedding and the pairwise cross-signature embedding, gated by a learned
softplus scalar. Two linear heads read the encoding: ``delta`` (a tanh position
head the official training never optimises — kept for fidelity) and ``mu`` (the
score head that becomes softmax portfolio weights in :mod:`quant.sit.loss`).

Requires the ``ml`` extra (torch).
"""

from __future__ import annotations

from dataclasses import dataclass

import torch
import torch.nn.functional as F  # noqa: N812
from torch import nn


@dataclass(frozen=True)
class SITConfig:
    """Hyper-parameters, official flag names in comments. Defaults = paper dp30 run."""

    n_assets: int  # --data_pool
    d_model: int = 8  # --d_model
    n_heads: int = 8  # --n_heads
    num_layers: int = 1  # --num_layers
    ff_dim: int = 64  # --ff_dim
    hidden_c: int = 64  # --hidden_c
    dropout: float = 0.1
    sig_input_dim: int = 2  # depth-2 own signature
    cross_sig_dim: int = 1  # scalar cross signature
    max_position: float = 5.0  # scale of the (unused) delta head
    time_feat_dim: int = 3
    bias_embed_dim: int = 16  # hard-coded in the official model


class FeedForwardBlock(nn.Module):
    def __init__(self, d_model: int, ff_dim: int, dropout: float) -> None:
        super().__init__()
        self.fc1 = nn.Linear(d_model, ff_dim)
        self.fc2 = nn.Linear(ff_dim, d_model)
        self.dropout = nn.Dropout(dropout)
        self.norm = nn.LayerNorm(d_model)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        residual = x
        x = self.dropout(F.relu(self.fc1(x)))
        x = self.dropout(self.fc2(x))
        out: torch.Tensor = self.norm(residual + x)
        return out


class MultiHeadSelfAttention(nn.Module):
    """Pre-projection MHSA with an additive score bias and post-norm residual."""

    def __init__(self, d_model: int, num_heads: int, dropout: float) -> None:
        super().__init__()
        if d_model % num_heads != 0:
            raise ValueError(f"d_model={d_model} not divisible by num_heads={num_heads}")
        self.num_heads = num_heads
        self.head_dim = d_model // num_heads
        self.w_q = nn.Linear(d_model, d_model)
        self.w_k = nn.Linear(d_model, d_model)
        self.w_v = nn.Linear(d_model, d_model)
        self.out_proj = nn.Linear(d_model, d_model)
        self.dropout = nn.Dropout(dropout)
        self.norm = nn.LayerNorm(d_model)

    def forward(self, x: torch.Tensor, attn_bias: torch.Tensor | None = None) -> torch.Tensor:
        batch, n, d_model = x.shape
        q = self.w_q(x).view(batch, n, self.num_heads, self.head_dim).transpose(1, 2)
        k = self.w_k(x).view(batch, n, self.num_heads, self.head_dim).transpose(1, 2)
        v = self.w_v(x).view(batch, n, self.num_heads, self.head_dim).transpose(1, 2)

        scores = q @ k.transpose(-1, -2) / self.head_dim**0.5  # (B, H, n, n)
        if attn_bias is not None:
            if attn_bias.dim() == 2:
                attn_bias = attn_bias.unsqueeze(0)
            if attn_bias.dim() == 3:
                attn_bias = attn_bias.unsqueeze(1)
            scores = scores + attn_bias
        out = F.softmax(scores, dim=-1) @ v
        out = out.transpose(1, 2).contiguous().view(batch, n, d_model)
        out = self.dropout(self.out_proj(out))
        normed: torch.Tensor = self.norm(x + out)
        return normed


class FactoredTransformerBlock(nn.Module):
    """One SIT layer: causal time-axis attention, then biased asset-axis attention."""

    def __init__(self, cfg: SITConfig) -> None:
        super().__init__()
        self.num_heads = cfg.n_heads
        self.bias_embed_dim = cfg.bias_embed_dim
        self.temporal_attn = MultiHeadSelfAttention(cfg.d_model, cfg.n_heads, cfg.dropout)
        self.temporal_ffn = FeedForwardBlock(cfg.d_model, cfg.ff_dim, cfg.dropout)
        self.asset_attn = MultiHeadSelfAttention(cfg.d_model, cfg.n_heads, cfg.dropout)
        self.asset_ffn = FeedForwardBlock(cfg.d_model, cfg.ff_dim, cfg.dropout)
        self.query_token_mlp = nn.Sequential(
            nn.Linear(cfg.d_model, cfg.hidden_c),
            nn.ReLU(),
            nn.Linear(cfg.hidden_c, cfg.n_heads * cfg.bias_embed_dim, bias=False),
        )

    def forward(
        self,
        x: torch.Tensor,  # (B, H, D, d_model)
        beta_embeds: torch.Tensor,  # (B, H, D, D, n_heads * bias_embed_dim)
        gamma: torch.Tensor,  # scalar gate
        temporal_mask: torch.Tensor,  # (H, H) causal -inf mask
    ) -> torch.Tensor:
        batch, horizon, n_assets, d_model = x.shape

        x_tmp = x.permute(0, 2, 1, 3).reshape(batch * n_assets, horizon, d_model)
        x_tmp = self.temporal_ffn(self.temporal_attn(x_tmp, attn_bias=temporal_mask))
        x_t = x_tmp.view(batch, n_assets, horizon, d_model).permute(0, 2, 1, 3)

        q_vec = self.query_token_mlp(x_t).view(
            batch, horizon, n_assets, self.num_heads, self.bias_embed_dim
        )
        beta = beta_embeds.view(
            batch, horizon, n_assets, n_assets, self.num_heads, self.bias_embed_dim
        )
        dyn_bias = torch.einsum("btjhe,btjlhe->bthjl", q_vec, beta)
        asset_bias = (gamma * dyn_bias).reshape(batch * horizon, self.num_heads, n_assets, n_assets)

        x_a = x_t.reshape(batch * horizon, n_assets, d_model)
        x_a = self.asset_ffn(self.asset_attn(x_a, attn_bias=asset_bias))
        out: torch.Tensor = x_a.view(batch, horizon, n_assets, d_model)
        return out


class SIT(nn.Module):
    """Full model: embeddings -> factored layers -> (delta, mu) heads."""

    def __init__(self, cfg: SITConfig) -> None:
        super().__init__()
        self.cfg = cfg
        self.sig_embed = nn.Linear(cfg.sig_input_dim, cfg.d_model)
        self.asset_id_embed = nn.Embedding(cfg.n_assets, cfg.d_model)
        self.date_proj = nn.Linear(cfg.time_feat_dim, cfg.d_model)
        self.concat_proj = nn.Linear(3 * cfg.d_model, cfg.d_model)
        self.layers = nn.ModuleList(FactoredTransformerBlock(cfg) for _ in range(cfg.num_layers))
        self.final_norm = nn.LayerNorm(cfg.d_model)
        self.beta_mlp = nn.Sequential(
            nn.Linear(cfg.cross_sig_dim, cfg.hidden_c),
            nn.ReLU(),
            nn.Linear(cfg.hidden_c, cfg.n_heads * cfg.bias_embed_dim, bias=False),
        )
        self._cross_gate_raw = nn.Parameter(torch.tensor(0.0))
        self.projection = nn.Linear(cfg.d_model, 1)
        self.return_projection = nn.Linear(cfg.d_model, 1)

    def forward(
        self,
        x_sigs: torch.Tensor,  # (B, H, D, sig_input_dim)
        cross_sigs: torch.Tensor,  # (B, H, D, D, cross_sig_dim)
        date_feats: torch.Tensor,  # (B, H, time_feat_dim)
    ) -> tuple[torch.Tensor, torch.Tensor]:
        batch, horizon, n_assets, _ = x_sigs.shape
        device = x_sigs.device

        sig_emb = self.sig_embed(x_sigs)
        date_emb = self.date_proj(date_feats).unsqueeze(2).expand(-1, -1, n_assets, -1)
        asset_emb = (
            self.asset_id_embed(torch.arange(n_assets, device=device))
            .view(1, 1, n_assets, -1)
            .expand(batch, horizon, -1, -1)
        )
        x = self.concat_proj(torch.cat([sig_emb, date_emb, asset_emb], dim=-1))

        beta_embeds = self.beta_mlp(cross_sigs)
        gamma = F.softplus(self._cross_gate_raw)
        temporal_mask = torch.triu(
            torch.full((horizon, horizon), float("-inf"), device=device), diagonal=1
        )
        for layer in self.layers:
            x = layer(x, beta_embeds, gamma, temporal_mask)
        enc = self.final_norm(x)

        logits = self.projection(enc).squeeze(-1)  # (B, H, D)
        delta = self.cfg.max_position * torch.tanh(logits)
        mu = self.return_projection(enc).squeeze(-1)
        return delta, mu
