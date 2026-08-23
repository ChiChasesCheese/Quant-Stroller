"""LightGBM and torch must coexist in one process (macOS duplicate-OpenMP deadlock, 2026-08-23).

`quant macroflow train --models ridge,lightgbm,mlp` fits every model in a single process. On
macOS LightGBM ships its own libomp and torch loads another; entering a torch parallel region
after LightGBM has already run deadlocks the process — the observed symptom was a training run
that produced no output for >10 minutes while a lone MLP fit takes 0.08s. This test runs the
exact sequence in a subprocess so a regression fails in ~2 minutes instead of hanging forever.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

pytest.importorskip("lightgbm")
pytest.importorskip("torch")

_PROGRAM = """
import numpy as np
from quant.macroflow.model import ModelSpec, fit_predict

rng = np.random.default_rng(0)
x = rng.normal(size=(1200, 12))
y = rng.normal(size=1200)
names = [f"f{i}" for i in range(12)]
fit_predict(ModelSpec("lightgbm", {"rounds": 50}), x[:1000], y[:1000], x[1000:], names)
fit_predict(ModelSpec("mlp", {"epochs": 30}), x[:1000], y[:1000], x[1000:], names)
print("OK")
"""


def test_mlp_fit_after_lightgbm_fit_does_not_deadlock() -> None:
    proc = subprocess.Popen(
        [sys.executable, "-c", _PROGRAM],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        out, err = proc.communicate(timeout=120)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        pytest.fail("mlp fit deadlocked after a lightgbm fit in the same process (OpenMP clash)")
    assert proc.returncode == 0, err
    assert "OK" in out
