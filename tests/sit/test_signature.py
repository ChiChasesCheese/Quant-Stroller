"""Pin quant.sit.signature to the official per-window loops (straight port below)."""

import numpy as np
import pytest

from quant.sit.signature import window_signatures


def _official_sig_level2(p: np.ndarray) -> np.ndarray:
    # verbatim from the release's Dataset_Sig._sig_level2
    return np.array([p[-1] - p[0], np.sum(p[:-1] * np.diff(p))])


def _official_sig_cross(pj: np.ndarray, pk: np.ndarray) -> float:
    # verbatim from the release's Dataset_Sig._sig_cross
    dj = np.diff(pj, prepend=pj[0])
    dk = np.diff(pk, prepend=pk[0])
    return float(np.sum(np.cumsum(dj)[:-1] * dk[1:]))


def test_matches_official_loops() -> None:
    rng = np.random.default_rng(7)
    prices = 100 * np.exp(np.cumsum(rng.normal(0, 0.02, size=(40, 5)), axis=0))
    window = 12
    own, cross = window_signatures(prices, window)

    n_win = prices.shape[0] - window + 1
    assert own.shape == (n_win, 5, 2)
    assert cross.shape == (n_win, 5, 5)

    for s in range(n_win):
        block = prices[s : s + window]
        for j in range(5):
            np.testing.assert_allclose(own[s, j], _official_sig_level2(block[:, j]), rtol=1e-10)
            for k in range(5):
                expected = 0.0 if j == k else _official_sig_cross(block[:, j], block[:, k])
                np.testing.assert_allclose(cross[s, j, k], expected, rtol=1e-9, atol=1e-9)


def test_cross_symmetric_part_identity() -> None:
    """Discrete integration by parts: c_jk + c_kj = s1_j*s1_k - sum_t dp_j dp_k."""
    rng = np.random.default_rng(1)
    prices = rng.normal(size=(30, 3)).cumsum(axis=0)
    window = 10
    own, cross = window_signatures(prices, window)
    n_win = prices.shape[0] - window + 1
    off = ~np.eye(3, dtype=bool)
    for s in range(n_win):
        inc = np.diff(prices[s : s + window], axis=0)
        qv = inc.T @ inc
        outer = np.outer(own[s, :, 0], own[s, :, 0])
        sym = cross[s] + cross[s].T
        np.testing.assert_allclose(sym[off], (outer - qv)[off], rtol=1e-8, atol=1e-8)


def test_input_validation() -> None:
    with pytest.raises(ValueError, match="prices must be"):
        window_signatures(np.zeros(5), 3)
    with pytest.raises(ValueError, match="window must be"):
        window_signatures(np.zeros((5, 2)), 6)
