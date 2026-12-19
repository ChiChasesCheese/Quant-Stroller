"""quant.data.warehouse_report — data warehouse status page generated dynamically from live sources.

This is not a hand-written document but a **generator**: it reads every data contract
(``config/data_contracts/*.yaml``, via :func:`quant.data.contract.load_catalog`) plus a fornax
inventory snapshot (JSON) and reconciles them into

1. **Data contract table** — each dataset's declaration (schema/coverage/PIT/freshness/owner…);
2. **Reachability** — which contracts are really on disk on fornax and which are declared only;
3. **Archive inventory x market** — per-axis file count / size / covered dates, summarised by market;
4. **Monitoring** — freshness (last update vs ``freshness_sla_days``), stale alerts, and the
   fetch failures summarised from ``_state/failures.jsonl``.

**Axis != archive endpoint (qs-2fgw)**: an axis's freshness is judged **only** by the newest
observation on the axis (``max_date``); ``last_fetched`` (when cron last pulled the endpoint) is
**not evidence**. A divergence between the two is the most dangerous case — the vendor stopped
publishing or changed schema, the axis data stops three months ago, yet the endpoint is still
pulled daily and the page is all green. Anything without a ``max_date`` attributable to this axis
(including a match to an archive directory shared by several contracts, the "endpoint, not axis"
case) is recorded as :data:`ENDPOINT_ONLY`: the SLA is **not verified**, and an unverified SLA
does not count as met.

Pure logic, zero network. **Runs off fornax too**: when the inventory is unavailable it degrades
to a "declarations only" contract table and marks the page head with
``inventory: unavailable off-host``. Two artifacts are produced: a machine JSON
(:func:`build_report`) and a human-readable mkdocs page (:func:`render_markdown`).

Inventory JSON schema (a cron / long-running dump on fornax, pulled back locally to feed the generator):

.. code-block:: json

    {
      "as_of": "2026-07-18T03:00:00+00:00",
      "host": "fornax",
      "axes": {
        "<contract-id-or-zone-key>": {
          "files": 5511,
          "mb": 1843.2,
          "min_date": "2005-01-04",
          "max_date": "2026-07-17",
          "last_fetched": "2026-07-18T03:00:00+00:00"
        }
      },
      "failures": [
        {"key": "eod/US/AAPL", "error": "OSError: forbidden", "at": "2026-07-18T02:10:00+00:00"}
      ]
    }

``scripts/eodhd_archive.py --inventory`` currently emits an older shape,
``{as_of, zones, done_keys, credits_spent_today}`` (zones carry only ``files``/``mb``);
:meth:`Inventory.from_dict` accepts both shapes — old ``zones`` are merged into ``axes``
(``min_date``/``max_date``/``last_fetched`` left empty). Axis keys are named by contract id first;
when nothing matches, the directory segment of the contract ``path`` is used as a fallback bridge.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from loguru import logger

from quant.data.contract import Contract, load_catalog

# repo-root/docs/deep/data-warehouse.md (this file -> src/quant/data/ -> parents[3] = repo root)
_REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_PAGE_PATH = _REPO_ROOT / "docs" / "deep" / "data-warehouse.md"

# contract-id prefix -> human market label (ids are dotted: us.eod / cn.price / xa.commodities)
_MARKET_LABELS: dict[str, str] = {
    "us": "US",
    "cn": "CN (A股)",
    "xa": "XA (跨资产)",
    "fx": "FX",
    "crypto": "Crypto",
    "macro": "Macro",
    "global": "Global",
    "openbb": "OpenBB",
    "cftc": "US (CFTC)",
}


def market_of(contract_id: str) -> str:
    """Human market label from a contract id's dotted prefix (``us.eod`` -> ``US``)."""
    prefix = contract_id.split(".", 1)[0]
    return _MARKET_LABELS.get(prefix, prefix)


def _parse_date(value: str | None) -> date | None:
    """Parse an ISO date or datetime string to a ``date`` (first 10 chars); ``None`` on failure."""
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except (ValueError, TypeError):
        return None


@dataclass
class AxisInventory:
    """One archived axis's on-disk footprint + coverage, as scanned on fornax."""

    key: str
    files: int = 0
    mb: float = 0.0
    min_date: str | None = None
    max_date: str | None = None
    last_fetched: str | None = None

    @classmethod
    def from_dict(cls, key: str, d: Mapping[str, Any]) -> AxisInventory:
        return cls(
            key=key,
            files=int(d.get("files", 0) or 0),
            mb=float(d.get("mb", 0.0) or 0.0),
            min_date=(str(d["min_date"]) if d.get("min_date") else None),
            max_date=(str(d["max_date"]) if d.get("max_date") else None),
            last_fetched=(str(d["last_fetched"]) if d.get("last_fetched") else None),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "files": self.files,
            "mb": self.mb,
            "min_date": self.min_date,
            "max_date": self.max_date,
            "last_fetched": self.last_fetched,
        }

    def last_obs_date(self) -> date | None:
        """Date of the newest OBSERVATION on this axis — ``max_date``, and nothing else.

        Deliberately does NOT fall back to ``last_fetched`` (qs-2fgw). A fetch timestamp says
        the cron ran; it says nothing about whether the vendor still publishes. The dangerous
        state is exactly the divergence — endpoint pulled last night, newest datum three months
        old — and a fallback would paint it green. No ``max_date`` ⇒ freshness is *unverified*
        (:data:`ENDPOINT_ONLY`), never fresh."""
        return _parse_date(self.max_date)

    def last_fetch_date(self) -> date | None:
        """Date the ARCHIVE ENDPOINT was last pulled. Liveness of the cron, not of the data."""
        return _parse_date(self.last_fetched)


@dataclass
class Inventory:
    """A fornax inventory snapshot (or the ``unavailable`` sentinel, off-host)."""

    available: bool
    as_of: str | None = None
    host: str | None = None
    axes: dict[str, AxisInventory] = field(default_factory=dict)
    failures: list[dict[str, Any]] = field(default_factory=list)

    @classmethod
    def unavailable(cls) -> Inventory:
        """The off-host sentinel: no fornax scan, so reachability is unknown."""
        return cls(available=False)

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> Inventory:
        """Build from either the rich ``{axes: …}`` schema or the legacy ``{zones: …}`` shape."""
        axes: dict[str, AxisInventory] = {}
        raw_axes = d.get("axes")
        if isinstance(raw_axes, Mapping):
            for key, spec in raw_axes.items():
                if isinstance(spec, Mapping):
                    axes[str(key)] = AxisInventory.from_dict(str(key), spec)
        # legacy scripts/eodhd_archive.py --inventory: {zones: {name: {files, mb}}}
        raw_zones = d.get("zones")
        if isinstance(raw_zones, Mapping):
            for key, spec in raw_zones.items():
                if str(key) not in axes and isinstance(spec, Mapping):
                    axes[str(key)] = AxisInventory.from_dict(str(key), spec)
        failures = d.get("failures")
        fail_list: list[dict[str, Any]] = (
            [dict(f) for f in failures if isinstance(f, Mapping)]
            if isinstance(failures, list)
            else []
        )
        return cls(
            available=True,
            as_of=(str(d["as_of"]) if d.get("as_of") else None),
            host=(str(d["host"]) if d.get("host") else None),
            axes=axes,
            failures=fail_list,
        )

    @classmethod
    def from_path(cls, path: str | Path | None) -> Inventory:
        """Load an inventory JSON; a missing/None path degrades to :meth:`unavailable`."""
        if path is None:
            return cls.unavailable()
        p = Path(path)
        if not p.is_file():
            logger.warning("warehouse inventory not found at {} — degrading to unavailable", p)
            return cls.unavailable()
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            logger.warning("warehouse inventory {} is not a JSON object — ignoring", p)
            return cls.unavailable()
        return cls.from_dict(data)

    def asof_date(self) -> date:
        """The snapshot's as-of date; falls back to today (UTC) when unset."""
        return _parse_date(self.as_of) or datetime.now(tz=UTC).date()


def _path_tokens(contract: Contract) -> set[str]:
    """Directory-segment tokens of a contract's ``path`` (+ its id tail), for fuzzy axis matching.

    ``us.eod`` with path ``eod/US/{code}.parquet`` yields ``{"eod", "US", "eod"}`` so a legacy
    zone key ``eod`` bridges to the id-less scan; ``{token}`` glob segments are dropped."""
    tokens = {
        seg
        for seg in str(contract.path).split("/")
        if seg and not seg.startswith("{") and len(seg) >= 3
    }
    tokens.add(contract.id.split(".")[-1])
    return tokens


def _match_axis(contract: Contract, inventory: Inventory) -> AxisInventory | None:
    """Find the inventory axis that materializes this contract: id-exact first, then path tokens."""
    if contract.id in inventory.axes:
        return inventory.axes[contract.id]
    tokens = _path_tokens(contract)
    for key, axis in inventory.axes.items():
        if key in tokens:
            return axis
    return None


# freshness classifications (also the monitoring buckets)
FRESH = "fresh"
STALE = "stale"
UNKNOWN = "unknown"
DECLARED_ONLY = "declared-only"
FROZEN = "frozen"
#: The axis is materialized and its archive endpoint was pulled, but nothing proves the DATA is
#: current: either the scan carries no ``max_date`` at all, or the matched key is a shared archive
#: directory serving several contracts (an endpoint, not an axis), so its dates cannot be
#: attributed to this one. Never counted as fresh — an unverified SLA is not a met SLA (qs-2fgw).
ENDPOINT_ONLY = "endpoint-only"


@dataclass
class ContractStatus:
    """One contract joined against the inventory: reachability + freshness verdict."""

    contract: Contract
    market: str
    reachable: bool
    match_key: str | None
    axis: AxisInventory | None
    freshness: str
    lag_days: int | None

    def to_dict(self) -> dict[str, Any]:
        c = self.contract
        return {
            "id": c.id,
            "market": self.market,
            "source": c.source,
            "stage": c.stage,
            "path": c.path,
            "grain": c.grain,
            "schema_cols": list(c.schema),
            "coverage": c.coverage,
            "cadence": c.cadence,
            "pit": c.pit,
            "freshness_sla_days": c.freshness_sla_days,
            "owner": c.owner,
            "notes": c.notes,
            "reachable": self.reachable,
            "match_key": self.match_key,
            "freshness": self.freshness,
            "lag_days": self.lag_days,
            "files": self.axis.files if self.axis else None,
            "mb": self.axis.mb if self.axis else None,
            "min_date": self.axis.min_date if self.axis else None,
            "max_date": self.axis.max_date if self.axis else None,
            "last_fetched": self.axis.last_fetched if self.axis else None,
        }


def _classify(
    contract: Contract,
    axis: AxisInventory | None,
    asof: date,
    *,
    axis_is_endpoint: bool = False,
) -> tuple[str, int | None]:
    """Freshness verdict for one contract given its matched axis (if any) and the as-of date.

    ``axis_is_endpoint`` marks a match whose inventory key is a shared ARCHIVE DIRECTORY rather
    than this contract's own axis (see :func:`_endpoint_keys`) — its dates describe whichever
    axis under that directory is still moving, so they cannot vouch for this one."""
    if axis is None or axis.files <= 0:
        return DECLARED_ONLY, None
    end = str(contract.coverage.get("end", "")).lower()
    if end != "rolling" or contract.freshness_sla_days is None:
        return FROZEN, None
    last = axis.last_obs_date()
    if last is None:
        # nothing at all is known about the data's recency: no observation date, no fetch stamp
        return (ENDPOINT_ONLY if axis.last_fetch_date() else UNKNOWN), None
    if axis_is_endpoint:
        return ENDPOINT_ONLY, None
    lag = (asof - last).days
    return (STALE if lag > contract.freshness_sla_days else FRESH), lag


def _endpoint_keys(catalog: Mapping[str, Contract], inventory: Inventory) -> set[str]:
    """Inventory keys that several contracts bridge to — archive endpoints, not data axes.

    ``scripts/finra_archive.py`` writes the daily Reg SHO short-VOLUME files and the half-monthly
    short-INTEREST partitions under one ``raw/finra/`` tree; a directory-level scan emits a single
    ``finra`` key. Letting it vouch for both would allow the still-running flow archive to certify
    a dead stock axis. An id-exact match is never an endpoint — that key names one contract."""
    if not inventory.available:
        return set()
    claims: dict[str, int] = {}
    for contract in catalog.values():
        axis = _match_axis(contract, inventory)
        if axis is not None and axis.key != contract.id:
            claims[axis.key] = claims.get(axis.key, 0) + 1
    return {key for key, n in claims.items() if n > 1}


def status_for(
    contract: Contract,
    inventory: Inventory,
    asof: date,
    *,
    endpoint_keys: frozenset[str] | set[str] = frozenset(),
) -> ContractStatus:
    """Join one contract against the inventory into a :class:`ContractStatus`."""
    axis = _match_axis(contract, inventory) if inventory.available else None
    reachable = axis is not None and axis.files > 0
    is_endpoint = axis is not None and axis.key != contract.id and axis.key in endpoint_keys
    freshness, lag = _classify(contract, axis, asof, axis_is_endpoint=is_endpoint)
    return ContractStatus(
        contract=contract,
        market=market_of(contract.id),
        reachable=reachable,
        match_key=axis.key if axis else None,
        axis=axis if reachable else None,
        freshness=freshness,
        lag_days=lag,
    )


def build_report(
    catalog: Mapping[str, Contract],
    inventory: Inventory,
    *,
    asof: date | None = None,
    cross_validation: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Compute the full machine report: contracts x reachability x market x monitoring.

    Pure and network-free. ``asof`` defaults to the inventory's snapshot date (or today UTC
    off-host). The returned dict is the JSON artifact and the input to :func:`render_markdown`."""
    asof = asof or inventory.asof_date()
    endpoint_keys = _endpoint_keys(catalog, inventory)
    statuses = [
        status_for(c, inventory, asof, endpoint_keys=endpoint_keys)
        for _, c in sorted(catalog.items())
    ]

    # per-market rollup (axes only counted once, from reachable contracts)
    markets: dict[str, dict[str, Any]] = {}
    for st in statuses:
        m = markets.setdefault(
            st.market,
            {
                "market": st.market,
                "n_contracts": 0,
                "n_reachable": 0,
                "files": 0,
                "mb": 0.0,
                "min_date": None,
                "max_date": None,
            },
        )
        m["n_contracts"] += 1
        if st.reachable and st.axis is not None:
            m["n_reachable"] += 1
            m["files"] += st.axis.files
            m["mb"] = round(m["mb"] + st.axis.mb, 1)
            m["min_date"] = _min_date(m["min_date"], st.axis.min_date)
            m["max_date"] = _max_date(m["max_date"], st.axis.max_date)

    stale = [st for st in statuses if st.freshness == STALE]
    unknown = [st for st in statuses if st.freshness == UNKNOWN]
    fresh = [st for st in statuses if st.freshness == FRESH]
    endpoint_only = [st for st in statuses if st.freshness == ENDPOINT_ONLY]

    report: dict[str, Any] = {
        "generated_at": datetime.now(tz=UTC).isoformat(timespec="seconds"),
        "asof": asof.isoformat(),
        "inventory_available": inventory.available,
        "inventory_as_of": inventory.as_of,
        "host": inventory.host,
        "summary": {
            "n_contracts": len(statuses),
            "n_reachable": sum(1 for st in statuses if st.reachable),
            "n_declared_only": sum(1 for st in statuses if not st.reachable),
            "n_fresh": len(fresh),
            "n_stale": len(stale),
            "n_unknown": len(unknown),
            "n_endpoint_only": len(endpoint_only),
            "n_failures": len(inventory.failures),
        },
        "contracts": [st.to_dict() for st in statuses],
        "markets": sorted(markets.values(), key=lambda m: str(m["market"])),
        "monitoring": {
            "stale": [
                {
                    "id": st.contract.id,
                    "lag_days": st.lag_days,
                    "sla_days": st.contract.freshness_sla_days,
                    "max_date": st.axis.max_date if st.axis else None,
                }
                for st in stale
            ],
            "unknown": [st.contract.id for st in unknown],
            "endpoint_only": [st.contract.id for st in endpoint_only],
            "failures": inventory.failures[-20:],
        },
        "cross_validation": cross_validation or [],
    }
    return report


def _min_date(cur: str | None, new: str | None) -> str | None:
    d_new = _parse_date(new)
    if d_new is None:
        return cur
    d_cur = _parse_date(cur)
    if d_cur is None or d_new < d_cur:
        return d_new.isoformat()
    return cur


def _max_date(cur: str | None, new: str | None) -> str | None:
    d_new = _parse_date(new)
    if d_new is None:
        return cur
    d_cur = _parse_date(cur)
    if d_cur is None or d_new > d_cur:
        return d_new.isoformat()
    return cur


# --------------------------------------------------------------------------- render


_FRESH_BADGE = {
    FRESH: "🟢 fresh",
    STALE: "🔴 stale",
    UNKNOWN: "🟡 unknown",
    DECLARED_ONLY: "⚪ declared-only",
    FROZEN: "🔵 frozen",
    ENDPOINT_ONLY: "🟠 endpoint-only",
}


def _md_cell(value: Any) -> str:
    """Render one Markdown table cell: None -> ``—``, pipes escaped."""
    if value is None or value == "":
        return "—"
    return str(value).replace("|", "\\|").replace("\n", " ")


def _md_table(headers: list[str], rows: list[list[Any]]) -> str:
    head = "| " + " | ".join(headers) + " |"
    sep = "| " + " | ".join(["---"] * len(headers)) + " |"
    body = "\n".join("| " + " | ".join(_md_cell(c) for c in r) + " |" for r in rows)
    return "\n".join([head, sep, body]) if rows else head + "\n" + sep + "\n"


def render_markdown(report: Mapping[str, Any]) -> str:
    """Render the report dict as a mkdocs-material Markdown page (the human artifact)."""
    s = report["summary"]
    lines: list[str] = []
    lines.append("# 数据仓库状态(自动生成)")
    lines.append("")
    lines.append(
        "> 本页由 `quant warehouse-report` 从活数据源生成 —— **不要手改**。"
        "源:`config/data_contracts/*.yaml`(契约)+ fornax 库存快照(JSON)。"
        "重跑即刷新。"
    )
    lines.append("")
    lines.append(f"- 生成时间(UTC):`{report['generated_at']}` · as-of `{report['asof']}`")
    if report["inventory_available"]:
        host = report.get("host") or "fornax"
        lines.append(
            f"- 库存快照:**可用**(host `{host}`,as-of `{report.get('inventory_as_of') or '—'}`)"
        )
    else:
        lines.append(
            "- 库存快照:**unavailable off-host** —— 只展示声明的契约,"
            "可达性/库存/监控列降级为 `—`。在 fornax 上用 "
            "`scripts/eodhd_archive.py --inventory` dump JSON、拉回本地后 "
            "`quant warehouse-report --inventory <path>` 重跑即可填充。"
        )
    lines.append("")
    lines.append(
        f"契约 **{s['n_contracts']}** · 已落盘 **{s['n_reachable']}** · 仅声明 "
        f"**{s['n_declared_only']}** | 新鲜 **{s['n_fresh']}** · 陈旧 **{s['n_stale']}** · "
        f"SLA 未验证 **{s.get('n_endpoint_only', 0)}** · 未知 **{s['n_unknown']}** | "
        f"抓取失败 **{s['n_failures']}**"
    )
    lines.append("")
    lines.append("## 怎么读本页")
    lines.append("")
    lines.append(
        "四(或五)块快照叠在一起:**契约声明** → **fornax 是否真落盘** → **按市场汇总** → "
        "**新鲜度 vs SLA** →(有对账 JSON 时)**跨源交叉验证**。"
        "表头列名保持英文标识符(`id` / `match_key` / `lag(d)` …)——与 "
        "`config/data_contracts/*.yaml` 字段同构,重跑生成器会覆盖表体,**勿手改单元格**。"
        "读结论时优先看摘要行与「陈旧告警」;细节轴再下钻 YAML / `quant data-contracts`。"
    )
    lines.append("")

    # 1. contracts
    lines.append("## 1. 数据契约(Data Contracts)")
    lines.append("")
    contract_rows = [
        [
            c["id"],
            c["market"],
            c["source"],
            c["stage"],
            c["grain"],
            f"{c['coverage'].get('start', '?')} → {c['coverage'].get('end', '?')}",
            c["cadence"],
            "yes" if c["pit"] else "no",
            c["freshness_sla_days"],
            len(c["schema_cols"]),
            c["owner"],
        ]
        for c in report["contracts"]
    ]
    lines.append(
        _md_table(
            [
                "id",
                "market",
                "source",
                "stage",
                "grain",
                "coverage",
                "cadence",
                "PIT",
                "SLA(d)",
                "schema(#)",
                "owner",
            ],
            contract_rows,
        )
    )
    lines.append("")

    # 2. reachability
    lines.append("## 2. 数据可达性(Reachability)")
    lines.append("")
    lines.append("契约声明了,fornax 上是否真的落了盘。`match_key` 是命中的库存轴。")
    lines.append("")
    reach_rows = [
        [
            c["id"],
            "✅" if c["reachable"] else "❌",
            c["match_key"],
            c["files"],
            c["mb"],
            c["min_date"],
            c["max_date"],
        ]
        for c in report["contracts"]
    ]
    lines.append(
        _md_table(
            ["id", "materialized", "match_key", "files", "MB", "min_date", "max_date"],
            reach_rows,
        )
    )
    lines.append("")

    # 3. inventory x market
    lines.append("## 3. 归档库存 x 市场(Inventory x Market)")
    lines.append("")
    market_rows = [
        [
            m["market"],
            m["n_contracts"],
            m["n_reachable"],
            m["files"],
            m["mb"],
            m["min_date"],
            m["max_date"],
        ]
        for m in report["markets"]
    ]
    lines.append(
        _md_table(
            ["market", "#contracts", "#materialized", "files", "MB", "min_date", "max_date"],
            market_rows,
        )
    )
    lines.append("")

    # 4. monitoring
    lines.append("## 4. 数据监控(Monitoring / Freshness)")
    lines.append("")
    lines.append(
        "每个 rolling 契约的新鲜度:**轴上最后一条观测**(`max_date`)vs 契约声明的 "
        "`freshness_sla_days`。"
    )
    lines.append("")
    lines.append(
        "**轴 ≠ 归档端点**:`last_fetched` 是 cron 最后一次拉端点的时间,**不作新鲜度证据** —— "
        "端点天天照拉、轴上数据早已停更(vendor 停发 / schema 变了)是最危险的情形,看起来一切正常。"
        "拿不到 `max_date`(或匹配到的是被多个契约共用的归档目录,那是端点不是轴)一律记 "
        "🟠 **endpoint-only**:SLA **未被验证**,而未验证的 SLA 不算达标。"
        "⚪ **declared-only** = 契约声明了 SLA,但 fornax 上没有落盘,同样**没有**被验证过。"
    )
    lines.append("")
    fresh_rows = [
        [
            c["id"],
            _FRESH_BADGE.get(c["freshness"], c["freshness"]),
            c["lag_days"],
            c["freshness_sla_days"],
            c["max_date"],
            c["last_fetched"],
        ]
        for c in report["contracts"]
    ]
    lines.append(
        _md_table(
            ["id", "freshness", "lag(d)", "SLA(d)", "max_date(轴)", "last_fetched(端点)"],
            fresh_rows,
        )
    )
    lines.append("")
    if mon_endpoint_only := report["monitoring"].get("endpoint_only"):
        lines.append("### SLA 未验证(endpoint-only)")
        lines.append("")
        lines.append(
            "这些轴在 fornax 上有文件、端点也在跑,但**没有可归属于本轴的观测日期**,"
            "因此它们的 `freshness_sla_days` 从未被真正检验过。要么让归档扫描按**轴**"
            "(而非目录)上报 `max_date`,要么承认这条轴的新鲜度处于未知状态。"
        )
        lines.append("")
        endpoint_rows = [
            [c["id"], c["match_key"], c["freshness_sla_days"], c["last_fetched"]]
            for c in report["contracts"]
            if c["id"] in set(mon_endpoint_only)
        ]
        lines.append(_md_table(["id", "match_key", "SLA(d)", "last_fetched(端点)"], endpoint_rows))
        lines.append("")
    mon = report["monitoring"]
    if mon["stale"]:
        lines.append("### 陈旧告警(超 SLA)")
        lines.append("")
        lines.append(
            _md_table(
                ["id", "lag(d)", "SLA(d)", "max_date"],
                [[r["id"], r["lag_days"], r["sla_days"], r["max_date"]] for r in mon["stale"]],
            )
        )
        lines.append("")
    if mon["failures"]:
        lines.append("### 抓取失败(`_state/failures.jsonl`,最近 20)")
        lines.append("")
        lines.append(
            _md_table(
                ["key", "error", "at"],
                [[f.get("key"), f.get("error"), f.get("at")] for f in mon["failures"]],
            )
        )
        lines.append("")

    xval = report.get("cross_validation") or []
    if xval:
        lines.append("## 5. 交叉验证(Cross-validation)")
        lines.append("")
        lines.append(
            "同域独立源对账(收益率/复权感知):canonical 与独立 corroborator 不一致 = 有一方 vendor "
            "复权错(MO spinoff / WMT 拆股类)。多数不一致 → canonical 可疑。"
        )
        lines.append("")
        for dom in xval:
            corr = ", ".join(dom.get("corroborators", []))
            lines.append(f"### {dom.get('domain')} — canonical `{dom.get('canonical')}` vs {corr}")
            n_pairs, n_flag = dom.get("n_pairs", 0), dom.get("n_flagged", 0)
            suspects = dom.get("canonical_suspects") or []
            severe = dom.get("canonical_suspects_severe")
            summary = f"{n_pairs} 对 · {n_flag} 标红"
            if suspects:
                summary += f" · **canonical 可疑(多数决)**: {', '.join(suspects)}"
                if severe is not None:
                    tag = ", ".join(severe) if severe else "无(均为量级噪音,见 qs-thq)"
                    summary += f" · **量级过闸后**: {tag}"
            lines.append(summary)
            fails = [p for p in dom.get("pairs", []) if p.get("verdict") == "fail"]
            if fails:
                lines.append(
                    _md_table(
                        ["symbol", "vs", "corr", "maxΔret", "n_div", "first divergent"],
                        [
                            [
                                p.get("symbol"),
                                p.get("corroborator"),
                                p.get("correlation"),
                                p.get("max_abs_diff"),
                                p.get("n_divergent"),
                                ", ".join((p.get("divergent_dates") or [])[:3]),
                            ]
                            for p in fails
                        ],
                    )
                )
            lines.append("")

    lines.append("---")
    lines.append("")
    lines.append(
        "重新生成:`uv run quant warehouse-report --inventory research/warehouse_inventory.json`"
        "(离 fornax 省略 `--inventory` 即得声明视图)。"
    )
    lines.append("")
    lines.append("## 相关页面")
    lines.append("")
    lines.append("| 方向 | 页面 |")
    lines.append("|---|---|")
    lines.append(
        "| 上游 | [数据管线 raw→bars→panel](data-pipeline.md) · "
        "[数据治理:契约](data-governance.md) |"
    )
    lines.append(
        "| 下游 | [OpenBB 接入](openbb-integration.md) · "
        "[EODHD 仓库里程碑](../milestones/2026-07-19-eodhd-data-warehouse.md) |"
    )
    lines.append(
        "| 同域 | [数据层与自动化](data-layer-and-automation.md) · "
        "[2 · 数据面](../architecture/data-flow.md) |"
    )
    lines.append(
        "| ADR / concepts | [ADR-0002](../adr/0002-data-stages-raw-bars-panel-not-lake-layers.md) · "
        "[架构与数据流](../concepts/architecture-and-data-flow.md) |"
    )
    lines.append("")
    lines.append("## 深入阅读 / 学习 / 拓展")
    lines.append("")
    lines.append(
        "- **站内:** [能力速查](../reference/capabilities.md) · "
        "[入职 · 数据面](../engineer/index.md)"
    )
    lines.append(
        "- **源码:** [`warehouse_report.py`](https://github.com/ChiChasesCheese/Quant-Stroller/blob/main/src/quant/data/warehouse_report.py) · "
        "[`reconcile/`](https://github.com/ChiChasesCheese/Quant-Stroller/tree/main/src/quant/data/reconcile) · "
        "`config/data_contracts/` · CLI `quant warehouse-report` / `quant data-contracts`"
    )
    lines.append(
        "- **运维:** fornax 库存 dump=`scripts/eodhd_archive.py --inventory`;"
        "跨源对账 epic=`qs-m74`(已合引擎;域报告 JSON 喂本页第 5 节)"
    )
    lines.append("")
    return "\n".join(lines)


def generate(
    *,
    contracts_dir: str | Path | None = None,
    inventory_path: str | Path | None = None,
    asof: date | None = None,
    cross_validation_path: str | Path | None = None,
) -> tuple[dict[str, Any], str]:
    """Load catalog + inventory and return ``(machine_report, markdown_page)`` — the one entry point.

    ``contracts_dir=None`` reads the repo's ``config/data_contracts/``; ``inventory_path=None``
    (or a missing file) degrades to the off-host declared-only view. ``cross_validation_path``
    points at a JSON list of domain reconcile reports (dumped by a fornax cron / a
    ``reconcile_domain`` driver) to render the cross-validation section."""
    catalog = load_catalog(contracts_dir)
    inventory = Inventory.from_path(inventory_path)
    xval: list[dict[str, Any]] | None = None
    if cross_validation_path is not None:
        p = Path(cross_validation_path)
        if p.is_file():
            loaded = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                xval = loaded
        else:
            logger.warning("cross-validation JSON not found at {} — omitting the section", p)
    report = build_report(catalog, inventory, asof=asof, cross_validation=xval)
    return report, render_markdown(report)
