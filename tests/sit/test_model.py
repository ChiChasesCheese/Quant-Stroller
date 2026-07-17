"""Model contract: shapes, causal temporal mask, signature-bias gate. Needs [ml]."""

import numpy as np
import pytest

torch = pytest.importorskip("torch", reason="ml extra not installed")

from quant.sit.loss import cvar_loss, portfolio_weights  # noqa: E402
from quant.sit.model import SIT, SITConfig  # noqa: E402


def _cfg(n_assets: int = 4) -> SITConfig:
    return SITConfig(n_assets=n_assets, d_model=8, n_heads=2, num_layers=2, ff_dim=16, hidden_c=8)


def _inputs(
    batch: int = 3, horizon: int = 5, n_assets: int = 4, seed: int = 0
) -> tuple["torch.Tensor", "torch.Tensor", "torch.Tensor"]:
    gen = torch.Generator().manual_seed(seed)
    x = torch.randn(batch, horizon, n_assets, 2, generator=gen)
    cross = torch.randn(batch, horizon, n_assets, n_assets, 1, generator=gen)
    feats = torch.randn(batch, horizon, 3, generator=gen)
    return x, cross, feats


def test_forward_shapes_and_weight_simplex() -> None:
    torch.manual_seed(0)
    model = SIT(_cfg()).eval()
    x, cross, feats = _inputs()
    with torch.no_grad():
        delta, mu = model(x, cross, feats)
    assert delta.shape == mu.shape == (3, 5, 4)
    assert float(delta.abs().max()) <= 5.0  # max_position * tanh bound
    weights = portfolio_weights(mu, temperature=1.3)
    np.testing.assert_allclose(weights.sum(dim=-1), 1.0, rtol=1e-5)
    assert bool((weights > 0).all())


def test_temporal_attention_is_causal() -> None:
    """Perturbing horizon step t must not change mu at steps < t."""
    torch.manual_seed(1)
    model = SIT(_cfg()).eval()
    x, cross, feats = _inputs(batch=1)
    with torch.no_grad():
        _, mu_base = model(x, cross, feats)
        x2 = x.clone()
        x2[:, 3:] += 10.0  # blast the tail steps
        cross2 = cross.clone()
        cross2[:, 3:] += 10.0
        feats2 = feats.clone()
        feats2[:, 3:] += 10.0
        _, mu_pert = model(x2, cross2, feats2)
    np.testing.assert_allclose(mu_base[:, :3], mu_pert[:, :3], atol=1e-5)
    assert not np.allclose(mu_base[:, 3:], mu_pert[:, 3:], atol=1e-5)


def test_cross_signature_bias_feeds_the_asset_attention() -> None:
    """Gate starts at softplus(0) > 0 and cross-signatures influence the output."""
    torch.manual_seed(2)
    model = SIT(_cfg()).eval()
    gamma = torch.nn.functional.softplus(model._cross_gate_raw).detach()
    assert float(gamma) == pytest.approx(np.log(2.0), rel=1e-6)
    x, cross, feats = _inputs(batch=1)
    with torch.no_grad():
        _, mu_a = model(x, cross, feats)
        _, mu_b = model(x, cross + 1.0, feats)
    assert not np.allclose(mu_a, mu_b, atol=1e-6)


def test_cvar_loss_matches_hand_computation() -> None:
    """B=1, equal mu -> equal weights; CVaR at alpha over horizon computed by hand."""
    horizon, n_assets = 4, 2
    mu = torch.zeros(1, horizon, n_assets)  # softmax -> 0.5 / 0.5 at any temperature
    fut = torch.tensor([[[0.02, 0.0], [-0.04, 0.0], [0.01, 0.03], [-0.02, -0.02]]])
    alpha = 0.5
    loss = cvar_loss(mu, fut, alpha=alpha, temperature=1.0)

    port_loss = -(0.5 * fut.numpy()).sum(axis=-1)[0]  # [-0.01, 0.02, -0.02, 0.02]
    var = np.quantile(port_loss, alpha)  # torch.quantile uses the same linear interpolation
    excess = np.clip(port_loss - var, 0, None)
    expected = var + excess.mean() / (1 - alpha)
    assert float(loss) == pytest.approx(float(expected), rel=1e-6)


def test_loss_is_differentiable_end_to_end() -> None:
    torch.manual_seed(3)
    model = SIT(_cfg())
    x, cross, feats = _inputs()
    fut = torch.randn(3, 5, 4) * 0.01
    _, mu = model(x, cross, feats)
    loss = cvar_loss(mu, fut)
    loss.backward()
    grads = [p.grad for p in model.parameters() if p.grad is not None]
    assert grads and any(float(g.abs().sum()) > 0 for g in grads)
