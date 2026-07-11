"""Suite-wide wiring for the baseline provisioning seam (quant.data.provision).

The suite is hermetic by convention — network is never hit. The one sanctioned
exception is tests marked ``baseline_data``: they exercise real end-to-end paths on
the research baseline. Under the default ``QUANT_DATA_MODE=committed`` they read the
committed ``market_data/`` exactly as before (still no network). Under
``QUANT_DATA_MODE=remote`` (CI with the vendor key, or a local run migrating off
git-committed data) this hook provisions the gitignored cache from the remote source
of truth ONCE per session — incremental, so an already-covered cache fetches nothing
— and the marked tests run against it. No key in remote mode -> the marked tests
skip with the reason instead of failing on a missing local file.
"""

from __future__ import annotations

import pytest

_provisioned = False


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "baseline_data: reads the research baseline (committed market_data/ or, under "
        "QUANT_DATA_MODE=remote, the vendor-provisioned cache — the only tests allowed "
        "to touch the network, and only in remote mode)",
    )


def pytest_runtest_setup(item: pytest.Item) -> None:
    if item.get_closest_marker("baseline_data") is None:
        return
    from quant.config import settings

    settings.cache_clear()
    if settings().quant_data_mode != "remote":
        return  # committed mode: read the git baseline as before, no network
    from quant.data.provision import ensure_remote_baseline, resolve_baseline_root

    try:
        root = resolve_baseline_root()  # raises when the vendor key is missing
    except RuntimeError as exc:
        pytest.skip(f"baseline_data in remote mode: {exc}")
    global _provisioned
    if not _provisioned:
        ensure_remote_baseline(root)
        _provisioned = True
