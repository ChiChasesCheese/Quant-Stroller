"""数据仓库状态 endpoint — 契约 x 可达性 x 库存 x 新鲜度,一份实时对账的机器 JSON。

Read-only. Builds the report live from ``config/data_contracts/*.yaml`` (pure, network-free)
joined against an optional fornax inventory snapshot. The snapshot path comes from the
``QUANT_WAREHOUSE_INVENTORY`` env var (a fornax cron dumps it, it's pulled back and pointed
at here); absent/off-host, the report degrades to the declared-only view — never a 500.

Mirrors ``quant.web.routers.pages`` (committed-artifact reads): no mutable store, no vendor call.
"""

from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter

from quant.data.contract import load_catalog
from quant.data.warehouse_report import Inventory, build_report

router = APIRouter()


@router.get("/warehouse")
def warehouse_report() -> dict[str, Any]:
    """The live data-warehouse status report (contracts + reachability + market + monitoring)."""
    inventory_path = os.environ.get("QUANT_WAREHOUSE_INVENTORY") or None
    catalog = load_catalog()
    inventory = Inventory.from_path(inventory_path)
    return build_report(catalog, inventory)
