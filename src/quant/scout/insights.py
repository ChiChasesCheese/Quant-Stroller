"""Scout insight layer — encodes the methodology of "where to find an edge" as buckets, generated daily, archived and inspectable.

Methodology (the empirical conclusion of the 2026-07-08 factor-library campaign, 282 gate
verdicts): **the public formula space has been arbitraged clean** — US large caps carry zero
information, and CN is "IC exists, the book does not earn". So the "unknown unknowns" are not in
the transform space (new formulas) but in the input space and the structure space. This module
encodes that pricing as buckets:

* **tier 1 (high value, the search budget should concentrate here)**
  - ``data_axis`` new data axis: most alpha comes from inputs others do not have, not from
    transforms nobody thought of
  - ``capacity_niche`` capacity niche: where big money cannot operate is propshop's structural refuge
  - ``structure_window`` structure-change window: alpha is fattest in the first 1-2 years after a
    new instrument / rule change
* **tier 2 (secondary signals)**
  - ``who_knows_what`` who knows what: proxies for "what data are others using", e.g. 13F /
    hiring JDs
  - ``execution`` execution layer: saving 5bps = the equivalent alpha that turns a row of REJECTs into PASS
* **tier 3 (archive bucket)**
  - ``formula_space`` formula space: decays on publication (McLean-Pontiff); automatic insights
    only archive it and do not chase it

Automatic insights (``daily_digest``) bucket live scout results (arXiv/GitHub) by a keyword
heuristic; distilled human/agent insights go through ``post_insight`` (origin=curated). The two
share one git-friendly store (``research/insights/items/<insight_id>.json``; the old
``YYYY-MM-DD.json`` is read-only backfill), the web endpoint serves it as-is, and the frontend
"Scout Insights" page shows it by day and bucket.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path

import pandas as pd

from quant.core.io import atomic_write_json
from quant.scout.models import VideoItem
from quant.scout.sources import ScoutResult


@dataclass(frozen=True)
class Category:
    """One bucket = one line of the methodology: what to look for, why, and how much it is worth (tier)."""

    key: str
    label: str
    tier: int  # 1 high value / 2 secondary / 3 archive
    what_to_look_for: str
    rationale: str
    keywords: tuple[str, ...]


CATEGORIES: dict[str, Category] = {
    c.key: c
    for c in (
        Category(
            key="data_axis",
            label="新数据轴",
            tier=1,
            what_to_look_for="新数据集/新端点/更细粒度事件数据(earnings、news、filings、"
            "订单流、另类数据);数据可得性变化 > 新公式",
            rationale="alpha 大多来自别人没有的输入;PEAD 线卡死的是数据不是想法",
            keywords=(
                "dataset",
                "data set",
                "database",
                "satellite",
                "credit card",
                "alternative data",
                "point-in-time",
                "pit timestamp",
                "filing",
                "filings",
                "earnings call",
                "order flow",
                "news archive",
                "新数据",
            ),
        ),
        Category(
            key="capacity_niche",
            label="容量角落",
            tier=1,
            what_to_look_for="微盘/冷门品种/低流动性角落的机制;容量 <$5M、大钱不碰的策略",
            rationale="propshop 的结构性庇护所——zz1000 微盘 sleeve 是仓库唯一 confirmed",
            keywords=(
                "microcap",
                "micro-cap",
                "small cap",
                "small-cap",
                "illiquid",
                "illiquidity",
                "capacity constraint",
                "微盘",
                "小市值",
            ),
        ),
        Category(
            key="structure_window",
            label="结构变化窗口",
            tier=1,
            what_to_look_for="交易所规则变更/新品种上市/制度变化(tick size、T+0、新期权、"
            "新 ETF);变化后头 1-2 年的窗口",
            rationale="结构变化重置竞争,新市场未被套利",
            keywords=(
                "rule change",
                "regulation",
                "regulatory",
                "tick size",
                "new contract",
                "listing",
                "launch of",
                "market structure change",
                "t+0",
                "规则变更",
                "新品种",
            ),
        ),
        Category(
            key="who_knows_what",
            label="谁知道什么",
            tier=2,
            what_to_look_for="13F 持仓聚类/基金招聘 JD 的数据源关键词/大机构行为代理",
            rationale="别人已在用的数据是「我们不知道但可知」的最短路径",
            keywords=(
                "13f",
                "holdings",
                "institutional ownership",
                "hedge fund position",
                "hiring",
                "job posting",
            ),
        ),
        Category(
            key="execution",
            label="执行层",
            tier=2,
            what_to_look_for="成本模型/市场冲击/订单拆分/做市与流动性提供",
            rationale="省 5bps = 等效 alpha;成本墙两边是两个物种",
            keywords=(
                "transaction cost",
                "market impact",
                "slippage",
                "execution",
                "order splitting",
                "limit order book",
                "microstructure",
                "spread",
                "liquidity provision",
            ),
        ),
        Category(
            key="formula_space",
            label="公式空间(存档)",
            tier=3,
            what_to_look_for="新因子/新变换论文——只存档备查,不主动追",
            rationale="发表即衰减;2026-07-08 战役 282 判决实证:公开公式无一过闸",
            keywords=(),  # default bucket
        ),
    )
}


@dataclass(frozen=True)
class Insight:
    """One insight: automatic (auto:arxiv/auto:github) or distilled (curated), with bucket and provenance."""

    date: str  # YYYY-MM-DD
    category: str  # CATEGORIES key
    tier: int
    title: str
    body: str
    source: str  # url / session identifier
    origin: str  # "auto:arxiv" | "auto:github" | "curated"
    next_action: str = ""  # an executable action the curator leaves for the next agent
    module: str = ""  # beads module:<name> label
    ticket_id: str = ""  # bd ticket id, filled by attach_ticket()


_COLUMNS = [
    "date",
    "category",
    "tier",
    "title",
    "body",
    "source",
    "origin",
    "next_action",
    "module",
    "ticket_id",
]


def insight_id(insight: Insight | Mapping[str, object]) -> str:
    """Stable identity for one logical insight, shared by item files and dedupe."""
    row: Mapping[str, object] = asdict(insight) if isinstance(insight, Insight) else insight
    key = f"{row['date']}|{row['origin']}|{row['title']}|{row['source']}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def classify(title: str, summary: str = "") -> str:
    """Keyword-heuristic bucketing; no hit means formula space (archive bucket) — bucketing is the methodology's pricing."""
    blob = f"{title} {summary}".lower()
    for cat in CATEGORIES.values():
        if any(k in blob for k in cat.keywords):
            return cat.key
    return "formula_space"


def daily_digest(date: str, result: ScoutResult) -> list[Insight]:
    """Turn one live scout into the day's automatic insights (bucketed one by one; the tier is decided by the bucket)."""
    out: list[Insight] = []
    for p in result.papers:
        cat = classify(p.title, p.summary)
        out.append(
            Insight(
                date=date,
                category=cat,
                tier=CATEGORIES[cat].tier,
                title=p.title.strip(),
                body=re.sub(r"\s+", " ", p.summary).strip()[:400],
                source=p.url,
                origin="auto:arxiv",
            )
        )
    for r in result.repos:
        cat = classify(r.full_name, r.description or "")
        out.append(
            Insight(
                date=date,
                category=cat,
                tier=CATEGORIES[cat].tier,
                title=r.full_name,
                body=(r.description or "")[:400],
                source=r.url,
                origin="auto:github",
            )
        )
    return out


def video_digest(date: str, videos: list[VideoItem]) -> list[Insight]:
    """Turn a batch of video metadata (title + description) into the day's automatic insights, origin=auto:video.

    The same bucketing heuristic as :func:`daily_digest` — video is just the third input source.
    Distilling the full transcript is the agent's job (after reading the transcript, go through
    :func:`post_insight`, origin=curated); here we only do a metadata-level coarse screen, so
    that high-tier keyword hits surface first.
    """
    out: list[Insight] = []
    for v in videos:
        cat = classify(v.title, v.description)
        out.append(
            Insight(
                date=date,
                category=cat,
                tier=CATEGORIES[cat].tier,
                title=v.title.strip(),
                body=(v.description or "")[:400],
                source=v.url,
                origin="auto:video",
            )
        )
    return out


# ------------------------------------------------------------------ store

_DEFAULT_ROOT = Path("research/insights")


def _item_path(root: Path, insight: Insight | Mapping[str, object]) -> Path:
    return root / "items" / f"{insight_id(insight)}.json"


def _write_item_if_missing(path: Path, payload: dict[str, object]) -> bool:
    # write-once: exists-check + the atomic tmp+os.replace of core.io; under concurrency it is last-writer-wins.
    # No .lock file: an orphan lock left by SIGKILL would make every later save a silent no-op (with nothing on disk).
    if path.exists():
        return False
    atomic_write_json(path, payload, indent=1)
    return True


def save_insights(insights: list[Insight], *, root: Path | None = None) -> list[Path]:
    """Write missing per-item files only; legacy day aggregates are never rewritten."""
    root = Path(root) if root is not None else _DEFAULT_ROOT
    (root / "items").mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for insight in insights:
        path = _item_path(root, insight)
        if _write_item_if_missing(path, asdict(insight)):
            written.append(path)
    return written


def _append_row(
    rows: list[dict[str, object]], seen: set[str], row: Mapping[str, object], *, date: str | None
) -> None:
    try:
        row_id = insight_id(row)
    except Exception:
        return
    if row_id in seen or (date is not None and str(row.get("date")) != date):
        return
    seen.add(row_id)
    rows.append({col: row.get(col, "") for col in _COLUMNS})


def load_insights(*, root: Path | None = None, date: str | None = None) -> pd.DataFrame:
    """Read legacy day arrays + items/*.json insights; a missing directory returns an empty table, never raises."""
    root = Path(root) if root is not None else _DEFAULT_ROOT
    if not root.is_dir():
        return pd.DataFrame()
    files = sorted(root.glob("*.json")) if date is None else [root / f"{date}.json"]
    rows: list[dict[str, object]] = []
    seen: set[str] = set()
    for f in files:
        if not f.exists():
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(data, list):
            continue
        for row in data:
            if isinstance(row, Mapping):
                _append_row(rows, seen, row, date=date)
    items_root = root / "items"
    if items_root.is_dir():
        for f in sorted(items_root.glob("*.json")):
            try:
                row = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            if isinstance(row, Mapping):
                _append_row(rows, seen, row, date=date)
    if not rows:
        return pd.DataFrame()
    return pd.DataFrame(rows, columns=_COLUMNS)


def post_insight(
    *,
    date: str,
    category: str,
    title: str,
    body: str,
    source: str,
    next_action: str = "",
    module: str = "",
    ticket_id: str = "",
    root: Path | None = None,
) -> Path:
    """Write entry for distilled insights (agent round / human), origin=curated, tier follows the bucket."""
    cat = CATEGORIES[category]
    root = Path(root) if root is not None else _DEFAULT_ROOT
    insight = Insight(
        date=date,
        category=category,
        tier=cat.tier,
        title=title,
        body=body,
        source=source,
        origin="curated",
        next_action=next_action,
        module=module,
        ticket_id=ticket_id,
    )
    paths = save_insights([insight], root=root)
    return paths[0] if paths else _item_path(root, insight)


def attach_ticket(insight_id: str, ticket_id: str, *, root: Path | None = None) -> Path:
    """Attach a bd ticket id to one immutable item file without touching other insights."""
    root = Path(root) if root is not None else _DEFAULT_ROOT
    path = root / "items" / f"{insight_id}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"insight item {path} is not a JSON object")
    if data.get("ticket_id") == ticket_id:
        return path
    data["ticket_id"] = ticket_id
    atomic_write_json(path, data, indent=1)
    return path
