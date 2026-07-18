"""Scout 洞见层 — 把「edge 在哪找」的方法论编码成分档,按日生成、归档、可检查。

方法论(2026-07-08 因子库战役的实证定论,282 个闸门判决):**公开公式空间已被
套利干净**——US 大盘信息为零,CN「IC 有、书不赚」。所以「你不知道你不知道」的
东西不在变换空间(新公式),在输入空间和结构空间。本模块把这个定价编码成分档:

* **tier 1(高价值,搜索预算应集中于此)**
  - ``data_axis`` 新数据轴:alpha 大多来自别人没有的输入,不是没想到的变换
  - ``capacity_niche`` 容量角落:大钱做不了的地方是 propshop 的结构性庇护所
  - ``structure_window`` 结构变化窗口:新品种/规则变更后头 1-2 年 alpha 最肥
* **tier 2(次级信号)**
  - ``who_knows_what`` 谁知道什么:13F/招聘 JD 等「别人在用什么数据」的代理
  - ``execution`` 执行层:省 5bps = 把一排 REJECT 变 PASS 的等效 alpha
* **tier 3(存档档)**
  - ``formula_space`` 公式空间:发表即衰减(McLean-Pontiff),自动洞见只存档不追

自动洞见(``daily_digest``)从 live scout(arXiv/GitHub)按关键词启发式分档;
蒸馏后的人工/agent 洞见走 ``post_insight``(origin=curated)。两者共用一个
git-friendly 存储(``research/insights/items/<insight_id>.json``;旧
``YYYY-MM-DD.json`` 只读回填),web 端点原样服务,前端「Scout 洞见」页按日按档展示。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from pathlib import Path

import pandas as pd

from quant.scout.models import VideoItem
from quant.scout.sources import ScoutResult


@dataclass(frozen=True)
class Category:
    """一个分档 = 方法论的一条:找什么、为什么、值多少(tier)。"""

    key: str
    label: str
    tier: int  # 1 高价值 / 2 次级 / 3 存档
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
            keywords=(),  # 默认档
        ),
    )
}


@dataclass(frozen=True)
class Insight:
    """一条洞见:自动(auto:arxiv/auto:github)或蒸馏(curated),带档位与出处。"""

    date: str  # YYYY-MM-DD
    category: str  # CATEGORIES key
    tier: int
    title: str
    body: str
    source: str  # url / 会话标识
    origin: str  # "auto:arxiv" | "auto:github" | "curated"
    next_action: str = ""  # curator 写给下一位 agent 的可执行动作
    module: str = ""  # research/backlog/<module>.md / beads module label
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
    """关键词启发式分档;无命中即公式空间(存档档)——分档就是方法论的定价。"""
    blob = f"{title} {summary}".lower()
    for cat in CATEGORIES.values():
        if any(k in blob for k in cat.keywords):
            return cat.key
    return "formula_space"


def daily_digest(date: str, result: ScoutResult) -> list[Insight]:
    """把一次 live scout 变成当日自动洞见(逐条分档,tier 由档决定)。"""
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
    """把一批视频元数据(标题+简介)变成当日自动洞见,origin=auto:video。

    与 :func:`daily_digest` 同一分档启发式——视频只是第三条输入源。转录全文的
    蒸馏是 agent 的活(读 transcript 后走 :func:`post_insight`,origin=curated);
    这里只做元数据级的粗筛,让高 tier 关键词命中先浮出来。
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
    if path.exists():
        return False
    lock = path.with_name(f".{path.name}.lock")
    tmp = path.with_name(f".{path.stem}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    claimed = False
    try:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            return False
        os.close(fd)
        claimed = True
        if path.exists():
            return False
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
        return True
    finally:
        if tmp.exists():
            tmp.unlink()
        if claimed and lock.exists():
            lock.unlink()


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
    """读 legacy day arrays + items/*.json 洞见;缺目录返回空表,永不 raise。"""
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
    """蒸馏后的洞见写入口(agent 轮/人工),origin=curated,tier 随档。"""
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
    tmp = path.with_name(f".{path.stem}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
    return path
