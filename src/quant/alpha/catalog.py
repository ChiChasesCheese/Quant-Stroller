"""Unified factor catalog — every factor source normalized into one tagged schema.

The repo accumulates factors from several sources: the public alpha zoos wrapped by
:mod:`quant.alpha.library` (WorldQuant 101 / GTJA 191 via ta_cn), the in-house
combinatorial :mod:`quant.alpha.generator` pool, and web-scouted paper candidates
(``research/alpha2026_candidates.json``). This module flattens all of them into one
:class:`CatalogEntry` schema — id / family / formula / provenance (source, license) /
style tags — and joins the experiment ledger for an honest per-factor gate status
(PASS / REJECT / untested). Sources that cannot load (a missing optional extra) are
reported in a ``skipped`` mapping, never silently dropped, mirroring
``compute_library``'s contract. The web factor-catalog endpoint serves
:func:`catalog_table` verbatim.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from quant.alpha import library

GENERATOR_MARKETS = ("us.stock", "cn.stock", "crypto.spot", "fx.spot")

# style tag -> lowercase keywords matched against family + mechanism + formula text.
# Deterministic and intentionally coarse: a tag is a browse facet, not a claim.
_TAG_KEYWORDS: dict[str, tuple[str, ...]] = {
    "momentum": ("momentum", "mom_", "动量", "延续", "trend", "52w", "frog_in_pan"),
    "reversal": ("reversal", "revers", "反转", "回归", "contrarian", "过度反应"),
    "volatility": ("volatility", "波动", "std(", "vol_", "bollinger", "atr", "variance"),
    "volume": ("volume", "turnover", "换手", "amount", "vwap", "obv", "量"),
    "liquidity": ("illiq", "amihud", "liquidity", "流动性", "spread"),
    "value": ("value", "估值", "book_to", "earnings_yield", "pe_", "pb_"),
    "quality": ("quality", "roe", "净利", "accrual", "profitab"),
    "candle": ("candle", "k线", "kmid", "klen", "实体", "上影", "下影", "intraday_range"),
    "correlation": ("correlation", "corr(", "lead_lag", "联动", "beta"),
    "seasonality": ("season", "calendar", "月份", "weekday", "月末"),
    "skewness": ("skew", "偏度", "lottery", "彩票", "max_ret"),
    "carry": ("carry", "利差", "roll_yield", "basis"),
}


@dataclass(frozen=True)
class CatalogEntry:
    """One factor, source-agnostic: identity + formula + provenance + browse tags."""

    id: str
    name: str
    family: str
    origin: str  # "alpha101" | "alpha191" | "generator" | "scouted"
    formula: str
    mechanism: str = ""
    source: str = ""
    license: str = ""
    markets: tuple[str, ...] = ()
    inputs: tuple[str, ...] = ()
    published: str = ""
    horizon: int | None = None
    tags: tuple[str, ...] = ()


def style_tags(*texts: str) -> tuple[str, ...]:
    """Deterministic style facets from keyword scan over family/mechanism/formula text.

    A family name containing ``+`` is a composite blend and gets the extra tag. Unknown
    text yields ``()`` — untagged is honest, not an error."""
    blob = " ".join(texts).lower()
    tags = {tag for tag, keys in _TAG_KEYWORDS.items() if any(k in blob for k in keys)}
    if texts and "+" in texts[0]:
        tags.add("composite")
    return tuple(sorted(tags))


# ------------------------------------------------------------------ sources


def generator_entries() -> list[CatalogEntry]:
    """The in-house combinatorial pool (deterministic; includes pairwise composites)."""
    from quant.alpha.generator import generate_formulas

    out: list[CatalogEntry] = []
    for spec in generate_formulas(pairwise=True):
        fam, formula, mech = spec["family"], spec["formula"], spec["mechanism"]
        out.append(
            CatalogEntry(
                id=spec["id"],
                name=spec["id"],
                family=fam,
                origin="generator",
                formula=formula,
                mechanism=mech,
                source="quant.alpha.generator (机制族 x 窗口模板)",
                license="in-house",
                markets=GENERATOR_MARKETS,
                tags=style_tags(fam, mech, formula),
            )
        )
    return out


def scouted_entries(path: Path) -> list[CatalogEntry]:
    """Web-scouted paper candidates (the alpha2026 JSON schema); missing file -> []."""
    if not path.exists():
        return []
    out: list[CatalogEntry] = []
    for c in json.loads(path.read_text()):
        fam = str(c.get("family") or c["id"])
        formula = str(c.get("formula_py", ""))
        mech = str(c.get("mechanism", ""))
        horizon = c.get("horizon_days")
        out.append(
            CatalogEntry(
                id=str(c["id"]),
                name=str(c.get("name", c["id"])),
                family=fam,
                origin="scouted",
                formula=formula,
                mechanism=mech,
                source=str(c.get("source", "")),
                license=str(c.get("license", "")),
                markets=tuple(c.get("markets", ())),
                published=str(c.get("published", "")),
                horizon=int(horizon) if horizon is not None else None,
                tags=style_tags(fam, mech, formula),
            )
        )
    return out


def library_entries() -> tuple[list[CatalogEntry], dict[str, str]]:
    """The public factor libraries (ta_cn zoos + ta indicators); a missing extra is
    reported per source, not raised."""
    entries: list[CatalogEntry] = []
    skipped: dict[str, str] = {}
    loaders = {
        "alpha101": (library.load_alpha101, ("us.stock", "cn.stock")),
        "alpha191": (library.load_alpha191, ("us.stock", "cn.stock")),
        "ta": (library.load_ta, GENERATOR_MARKETS),
        "tsfresh": (library.load_tsfresh, GENERATOR_MARKETS),
    }
    for origin, (load, markets) in loaders.items():
        try:
            specs = load()
        except ImportError as e:
            skipped[origin] = str(e)
            continue
        for spec in specs.values():
            entries.append(
                CatalogEntry(
                    id=spec.name,
                    name=spec.name,
                    family=spec.family,
                    origin=origin,
                    formula=spec.formula,
                    source=spec.source,
                    license=spec.license,
                    markets=markets,
                    inputs=spec.inputs,
                    tags=style_tags(spec.family, spec.formula),
                )
            )
    return entries, skipped


def qlib_entries(path: Path) -> list[CatalogEntry]:
    """Microsoft qlib's Alpha158/Alpha360 expression sets, from the committed JSON that
    ``qlib_lab/scripts/export_expressions.py`` machine-generates inside the isolated lab
    env (pyqlib never imports here — the JSON is the seam). Missing file -> []."""
    if not path.exists():
        return []
    payload = json.loads(path.read_text())
    meta = payload.get("meta", {})
    license_ = str(meta.get("license", "MIT (Microsoft qlib)"))
    version = str(meta.get("qlib_version", ""))
    out: list[CatalogEntry] = []
    for family, prefix in (("alpha158", "qlib158"), ("alpha360", "qlib360")):
        for item in payload.get(family, ()):
            name, expr = str(item["name"]), str(item["expression"])
            out.append(
                CatalogEntry(
                    id=f"{prefix}_{name}",
                    name=name,
                    family=family,
                    origin=f"qlib_{family}",
                    formula=expr,
                    source=f"pyqlib {version} (Microsoft, MIT) {family.capitalize()}DL",
                    license=license_,
                    markets=("us.stock", "cn.stock"),
                    tags=style_tags(name, expr),
                )
            )
    return out


def vault_entries(vault_root: Path) -> list[CatalogEntry]:
    """Mined factor *objects* persisted in the vault (qlib lab / factory survivors) —
    the catalog lists them with their recipe and provenance; a missing/empty vault
    (fresh checkout, artifacts gitignored) yields [] honestly."""
    try:
        from quant import vault

        metas = vault.list_factors(root=vault_root)
    except Exception:
        return []
    if metas.empty:
        return []
    out: list[CatalogEntry] = []
    for _, m in metas.iterrows():
        fam = str(m.get("family") or m.get("name") or m["factor_id"])
        recipe = str(m.get("recipe", ""))
        out.append(
            CatalogEntry(
                id=str(m["factor_id"]),
                name=str(m.get("name", m["factor_id"])),
                family=fam,
                origin="vault",
                formula=recipe,
                source=f"vault({m.get('source', '')})",
                license="in-house",
                tags=style_tags(fam, recipe),
            )
        )
    return out


def ledger_entries(ledger: pd.DataFrame, covered: set[str]) -> list[CatalogEntry]:
    """One entry per gated family that no systematic source covers — the hand-written
    research rounds (bab / fx_carry / capstone ...) exist only as ledger verdicts, and
    the catalog's contract is that every family ever gated is browsable."""
    if ledger.empty or "family" not in ledger.columns:
        return []
    out: list[CatalogEntry] = []
    for fam in sorted(set(ledger["family"].dropna().astype(str))):
        # vault_<family> is gate_vault_factor's alias for an already-cataloged family
        if fam in covered or fam.removeprefix("vault_") in covered:
            continue
        out.append(
            CatalogEntry(
                id=fam,
                name=fam,
                family=fam,
                origin="ledger",
                formula="",
                source="experiment ledger(手写研究轮,公式见对应 research/ 脚本)",
                license="in-house",
                tags=style_tags(fam),
            )
        )
    return out


def build_entries(
    *,
    candidates_path: Path | Iterable[Path] | None = None,
    qlib_path: Path | None = None,
    vault_root: Path | None = None,
    ledger: pd.DataFrame | None = None,
) -> tuple[list[CatalogEntry], dict[str, str]]:
    """Union all sources, deduped by id (first wins), with per-source skip reasons."""
    entries, skipped = library_entries()
    entries.extend(generator_entries())
    if candidates_path is not None:
        paths = [candidates_path] if isinstance(candidates_path, Path) else candidates_path
        for p in paths:
            entries.extend(scouted_entries(p))
    if qlib_path is not None:
        entries.extend(qlib_entries(qlib_path))
    if vault_root is not None:
        entries.extend(vault_entries(vault_root))
    if ledger is not None:
        covered = {e.family for e in entries} | {e.id for e in entries}
        entries.extend(ledger_entries(ledger, covered))
    seen: set[str] = set()
    unique: list[CatalogEntry] = []
    for e in entries:
        if e.id in seen:
            continue
        seen.add(e.id)
        unique.append(e)
    return unique, skipped


# ------------------------------------------------------------------ ledger join


def catalog_table(entries: list[CatalogEntry], ledger: pd.DataFrame | None) -> pd.DataFrame:
    """Flatten entries to one web-ready table, joined with the best ledger run per family.

    The join is best-effort by name: a ledger ``family`` equal to the entry's family OR
    the entry's id counts as that factor's gate history (max-Sharpe row wins, mirroring
    the scoreboard). Anything unmatched is honestly ``untested``. Tuple fields are
    flattened to comma-joined strings for JSON/table transport."""
    rows = []
    for e in entries:
        rows.append(
            {
                "id": e.id,
                "name": e.name,
                "family": e.family,
                "origin": e.origin,
                "tags": ",".join(e.tags),
                "markets": ",".join(e.markets),
                "horizon": e.horizon,
                "status": "untested",
                "sharpe": float("nan"),
                "dsr_prob": float("nan"),
                "n_runs": 0,
                "formula": e.formula,
                "mechanism": e.mechanism,
                "inputs": ",".join(e.inputs),
                "source": e.source,
                "license": e.license,
                "published": e.published,
            }
        )
    table = pd.DataFrame(rows).drop_duplicates(subset="id", keep="first")
    if ledger is None or ledger.empty or "family" not in getattr(ledger, "columns", ()):
        return table.reset_index(drop=True)

    best = ledger.loc[ledger.groupby("family")["sharpe"].idxmax()].set_index("family")
    n_runs = ledger.groupby("family").size()

    def _join(row: pd.Series) -> pd.Series:
        # vault_<family>: gate_vault_factor's recorded name for battery-gated factors
        for key in (row["family"], row["id"], f"vault_{row['family']}", f"vault_{row['id']}"):
            if key in best.index:
                hit = best.loc[key]
                row["status"] = str(hit.get("verdict", "untested"))
                row["sharpe"] = float(hit.get("sharpe", float("nan")))
                if "dsr_prob" in best.columns and pd.notna(hit.get("dsr_prob")):
                    row["dsr_prob"] = float(hit["dsr_prob"])
                row["n_runs"] = int(n_runs.loc[key])
                break
        return row

    return table.apply(_join, axis=1).reset_index(drop=True)
