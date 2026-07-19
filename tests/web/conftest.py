"""Web tests run on the synthetic baseline — hermetic, no key, no committed data.

The web tier's data root is the bars-baseline cache; in tests it is the seeded
synthetic cache from the top-level ``synthetic_baseline_cache`` fixture, applied
autouse so every endpoint spec exercises the real load path (store -> panels ->
router) without depending on the developer's provisioned cache or a vendor key.
"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _web_baseline(synthetic_baseline_cache: Path) -> None:
    yield
