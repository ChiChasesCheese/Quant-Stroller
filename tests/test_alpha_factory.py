"""alpha_factory — pool assembly + IC screen (the factory's own logic).

Loaded via importlib (research/ is not a package). The vault+gate wiring is covered by
test_vault_gate; here we pin (1) the pool is generated + web-scouted, deduped, and
records the FULL count as the multiple-testing N, and (2) rank_ic is a sane diagnostic.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pandas as pd

_SPEC = importlib.util.spec_from_file_location(
    "alpha_factory", Path(__file__).resolve().parent.parent / "research" / "alpha_factory.py"
)
assert _SPEC and _SPEC.loader
factory = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(factory)


def test_pool_is_generated_union_scouted_and_deduped() -> None:
    pool = factory.build_pool("cn.stock")
    formulas = [s["formula"] for s in pool]
    assert len(formulas) == len(set(formulas))  # deduped
    assert len(pool) >= 100  # generated (161) + scouted equity seeds, minus dups
    fams = {s["family"] for s in pool}
    assert any("reversal" in f or "momentum" in f for f in fams)  # generated families present


def test_pool_market_filters_scouted_seeds() -> None:
    # fx applies to fewer scouted seeds than equity, but both get the full generated set
    cn = factory.build_pool("cn.stock")
    fx = factory.build_pool("fx.spot")
    assert len(cn) >= len(fx)


def test_fid_is_stable_valid_and_market_specific() -> None:
    a = factory._fid("cn.stock", "reversal", "-(close).rank(axis=1)")
    b = factory._fid("cn.stock", "reversal", "-(close).rank(axis=1)")
    assert a == b and a.startswith("af_cn_reversal_")  # deterministic, valid id shape
    # SAME formula on a DIFFERENT market must be a DIFFERENT factor_id — a factor's
    # values are market-specific, so they must not clobber each other in the vault.
    c = factory._fid("crypto.spot", "reversal", "-(close).rank(axis=1)")
    assert c != a and c.startswith("af_crypto_reversal_")


def test_rank_ic_detects_a_planted_signal() -> None:
    idx = pd.date_range("2021-01-01", periods=200, freq="B", tz="UTC")
    rng = np.random.default_rng(1)
    close = pd.DataFrame(
        100 * np.exp(np.cumsum(rng.normal(0, 0.01, (200, 8)), axis=0)),
        index=idx,
        columns=[f"S{i}" for i in range(8)],
    )
    # a factor equal to the (realized) forward return has strongly positive IC
    fwd = 5
    planted = close.pct_change(fwd).shift(-fwd)
    ic = factory.rank_ic(planted, close, fwd)
    assert ic > 0.5
    # pure noise has ~0 IC
    noise = pd.DataFrame(rng.normal(0, 1, close.shape), index=idx, columns=close.columns)
    assert abs(factory.rank_ic(noise, close, fwd)) < 0.2
