"""Unified factor catalog — every factor source normalized into one tagged schema.

The repo accumulates factors from several sources: the public alpha zoos wrapped by
:mod:`quant.alpha.library` (WorldQuant 101 / GTJA 191 via ta_cn), the in-house
combinatorial :mod:`quant.alpha.generator` pool, and web-scouted paper candidates
(``research/alpha2026_candidates.json``). This module flattens all of them into one
:class:`CatalogEntry` schema — id / family / formula / provenance (source, license) /
style tags — and joins the experiment ledger for an honest per-factor gate status
(PASS / REJECT / untested). Sources that cannot load (a missing optional extra) are
reported in a ``skipped`` mapping, never silently dropped, mirroring
``compute_library``'s contract.

The status join is a **projection of the ledger, and not the only one** — the scoreboard
projects the same rows. Both must read one candidate rule or the stricter of the two gets
quietly undone (qs-e1nu.23), so :func:`join_ledger_status` takes the pool as an argument and
every surface that renders a status passes it. The web factor-catalog endpoint composes
``entries_table`` + ``join_ledger_status`` itself in order to pass it; it does **not** serve
:func:`catalog_table`, which is the deps-light convenience for callers that have no ledger
rule to hand.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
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


def fundamental_cn_entries() -> list[CatalogEntry]:
    """A-share accounting characteristics — the catalog's first NON price-volume origin.

    Every other origin here is a price-volume construction, so this block is what lets a
    campaign reach for a Value or Accruals exposure at all. Measured orthogonality against
    the existing block: cross |rho| median 0.038 vs 0.097 within (qs-v6mg).

    cn.stock only, by construction: the definitions are generic but the implementation binds
    to jqdata statement fields, and claiming us.stock coverage we have never computed would
    put an unearned market tag on 73 rows."""
    from quant.alpha import fundamental_cn_specs

    return [
        CatalogEntry(
            id=f"fund_cn_{spec.name}",
            name=spec.name,
            family=f"fundamental_{spec.cluster.lower()}",
            origin="fundamental_cn",
            formula=spec.formula,
            source=spec.source,
            license=spec.license,
            markets=("cn.stock",),
            inputs=(),
            tags=style_tags(spec.cluster, spec.formula),
        )
        for spec in fundamental_cn_specs.all_specs()
    ]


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
    # unconditional: the fundamental specs are pure definitions, so they enumerate on any
    # host. Only their VALUES need jqdata, and the catalog stores definitions, not values.
    try:
        entries.extend(fundamental_cn_entries())
    except Exception as exc:  # pragma: no cover - a source may never take the catalog down
        skipped["fundamental_cn"] = f"{type(exc).__name__}: {exc}"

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


def entries_table(entries: list[CatalogEntry]) -> pd.DataFrame:
    """Flatten entries to one table, status columns defaulted to ``untested``/NaN.

    Tuple fields are flattened to comma-joined strings for JSON/CSV transport. This is
    the deps-heavy half (building ``entries`` needs ``alphas`` extra for full coverage)
    and is what :func:`export_catalog` persists — deliberately *without* a ledger join,
    so the persisted snapshot never goes stale on judgments (see :func:`join_ledger_status`)."""
    rows = [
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
        for e in entries
    ]
    table = pd.DataFrame(rows).drop_duplicates(subset="id", keep="first").reset_index(drop=True)
    # Force a stable dtype regardless of whether any row in *this* batch has a real
    # horizon — an all-None batch (e.g. ledger_entries()) would otherwise infer `object`
    # while a mixed batch infers `float64`, and concatenating the two later triggers a
    # pandas dtype-inference FutureWarning. Matches what a CSV round-trip produces too.
    # (An empty `entries` list -> zero-column frame; nothing to normalize.)
    if "horizon" in table.columns:
        table["horizon"] = pd.to_numeric(table["horizon"], errors="coerce")
    return table


#: What this table shows for a family that was searched but never declared a candidate row.
#: Value-identical to ``quant.experiment.ledger.VERDICT_UNDECLARED`` and pinned equal by
#: ``tests/alpha/test_alpha_catalog.py`` — spelled out again rather than imported because the
#: ``.importlinter`` tier spine puts ``quant.alpha`` BELOW ``quant.experiment``.
UNDECLARED_STATUS = "UNDECLARED"


def _best_per_family(pool: pd.DataFrame) -> pd.DataFrame:
    """One row per family — max Sharpe, with the all-NA guard the narrowed pool made necessary.

    ``groupby(...).idxmax()`` returns NaN for a group whose scores are all NA, and the
    ``pool.loc[...]`` that follows then dies with ``KeyError: '[nan] not in index'`` — taking
    the whole factor-catalog page (and ``/api/reports/factor-catalog``) with it, not just the
    one family. Reading over the *whole* ledger this was unreachable in practice: some row of a
    family had a score. Narrowing ``pool`` to candidates made "the candidate rows have no
    Sharpe while a non-candidate does" reachable for the first time — the same shape
    ``quant.experiment.ledger._headline_index`` guards on the scoreboard side, so both
    projections of this rule survive it (qs-e1nu.23).

    A family with nothing comparable still gets its line, carried by its first row: the caller
    reports that row's verdict with no Sharpe, and never borrows a non-candidate's number."""
    if pool.empty:
        return pd.DataFrame(index=pd.Index([], name="family"))
    scores = pd.to_numeric(pool["sharpe"], errors="coerce")
    idx = [
        grp.idxmax() if bool(grp.notna().any()) else grp.index[0]
        for _, grp in scores.groupby(pool["family"], sort=False)
    ]
    return pool.loc[idx].set_index("family")


def _explode_factor_ids(frame: pd.DataFrame) -> pd.DataFrame:
    """One row per (run, factor id) from the ``factor_ids`` list column — empty if absent.

    Legacy rows carry NULL under ``union_by_name``; they simply contribute nothing here and
    keep matching by family/id spelling as before. Built over whatever frame the caller hands
    in, so the candidate-pool narrowing and the honest full-ledger ``n_runs`` are both applied
    by the caller exactly once, never re-derived in this helper."""
    if frame.empty or "factor_ids" not in frame.columns:
        return pd.DataFrame(columns=[*frame.columns, "factor_id"])
    ex = frame.copy()
    ex["factor_id"] = ex["factor_ids"].apply(
        lambda v: list(v) if isinstance(v, (list, tuple)) or hasattr(v, "__array__") else []
    )
    ex = ex.explode("factor_id")
    ex = ex[ex["factor_id"].notna()]
    # explode keeps the source row's label on every child, so a run that declared two ids
    # yields two rows sharing one label; the idxmax/.loc pass downstream would then return
    # BOTH rows for that label and float() on the Series dies. Fresh labels make each
    # (run, factor) row addressable on its own.
    return ex.reset_index(drop=True)


def _best_per_factor(pool: pd.DataFrame) -> pd.DataFrame:
    """Mirror of :func:`_best_per_family` keyed by catalog factor id (qs-h5vb)."""
    ex = _explode_factor_ids(pool)
    if ex.empty:
        return pd.DataFrame(index=pd.Index([], name="factor_id"))
    scores = pd.to_numeric(ex["sharpe"], errors="coerce")
    idx = [
        grp.idxmax() if bool(grp.notna().any()) else grp.index[0]
        for _, grp in scores.groupby(ex["factor_id"], sort=False)
    ]
    return ex.loc[idx].set_index("factor_id")


def join_ledger_status(
    table: pd.DataFrame,
    ledger: pd.DataFrame | None,
    *,
    candidates: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Join a flattened entries table with the best ledger run per family (in place of copy).

    The join is best-effort by name: a ledger ``family`` equal to the entry's family OR
    the entry's id counts as that factor's gate history (max-Sharpe row wins). Anything
    unmatched is honestly ``untested``. This is the deps-light half — reading the committed
    ledger needs no optional extra — so callers should run it fresh on every read
    (request / build), even when ``table`` came from a persisted snapshot, to never show
    stale judgments. Matching stays by RAW spelling: this table's key is the factor's own
    name, and collapsing aliases here would attach one direction's history to another entry.

    ``candidates`` is the subset of ``ledger`` whose rows may stand as a family's RESULT —
    pass :func:`quant.experiment.ledger.candidate_rows`. Without it this function is a second,
    more lenient projection of the same rows: blind to ``arm``, it happily reports a status
    the scoreboard has already demoted to ``UNDECLARED``. That is not theoretical — measured on
    the live canonical ledger, the catalog reported **8 PASS** against the board's **4** and
    headlined ``top_overlay_rig`` at **1.010**, the exact look-ahead oracle the board had just
    stopped presenting, on a page rendered from the same file (qs-e1nu.23). Both live callers
    (``/api/reports/factor-catalog`` and the docs hook) inject it.

    Injected rather than imported because ``.importlinter`` layers ``quant.alpha`` BELOW
    ``quant.experiment``: this module may not reach the rule, so the rule is handed down from a
    caller that may. A family present in ``ledger`` but absent from ``candidates`` reports
    :data:`UNDECLARED_STATUS` with no Sharpe — never ``untested`` (the search happened, and
    ``n_runs`` still counts every run of it) and never a verdict."""
    if table.empty or ledger is None or ledger.empty or "family" not in ledger.columns:
        return table

    pool = ledger if candidates is None else candidates
    best = _best_per_family(pool)
    n_runs = ledger.groupby("family").size()  # honest N: every run, candidate or not
    # qs-h5vb: the shared key. A run that declared which catalog factors it was built from is
    # found by those ids even when its family spells nothing the catalog knows (136 ledger
    # families vs 6454 catalog keys met in 9 rows before this). Same pool, same n_runs basis.
    best_f = _best_per_factor(pool)
    n_runs_f = _explode_factor_ids(ledger).groupby("factor_id").size()

    def _join(row: pd.Series) -> pd.Series:
        fid = row["id"]
        if fid in n_runs_f.index:
            if fid in best_f.index:
                hit = best_f.loc[fid]
                row["status"] = str(hit.get("verdict", "untested"))
                row["sharpe"] = float(hit.get("sharpe", float("nan")))
                if "dsr_prob" in best_f.columns and pd.notna(hit.get("dsr_prob")):
                    row["dsr_prob"] = float(hit["dsr_prob"])
            else:  # searched under this id, but no row of it declared itself a candidate
                row["status"] = UNDECLARED_STATUS
                row["sharpe"] = float("nan")
            row["n_runs"] = int(n_runs_f.loc[fid])
            return row
        # fallback — spelling match, unchanged: family, id, and gate_vault_factor's vault_ prefix
        for key in (row["family"], row["id"], f"vault_{row['family']}", f"vault_{row['id']}"):
            if key not in n_runs.index:
                continue
            if key in best.index:
                hit = best.loc[key]
                row["status"] = str(hit.get("verdict", "untested"))
                row["sharpe"] = float(hit.get("sharpe", float("nan")))
                if "dsr_prob" in best.columns and pd.notna(hit.get("dsr_prob")):
                    row["dsr_prob"] = float(hit["dsr_prob"])
            else:  # searched, but not one row of it declared itself a candidate
                row["status"] = UNDECLARED_STATUS
                row["sharpe"] = float("nan")
            row["n_runs"] = int(n_runs.loc[key])
            break
        return row

    return table.apply(_join, axis=1).reset_index(drop=True)


def catalog_table(
    entries: list[CatalogEntry],
    ledger: pd.DataFrame | None,
    *,
    candidates: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """One table: entries flattened, then joined with ledger status.

    Thin composition of :func:`entries_table` + :func:`join_ledger_status`, forwarding
    ``candidates`` so this convenience cannot become the lenient way back in. It is the last
    entry point that *can* project a status without the candidate rule, and an un-narrowed
    public function is precisely how the demotion gets quietly undone on the next surface
    someone wires up (qs-e1nu.23) — omitting the pool is now a visible choice at the call
    site, the same as calling :func:`join_ledger_status` directly."""
    return join_ledger_status(entries_table(entries), ledger, candidates=candidates)


def export_catalog(
    root: Path,
    *,
    candidates_path: Path | Iterable[Path] | None = None,
    qlib_path: Path | None = None,
    vault_root: Path | None = None,
) -> Path:
    """Materialize *entries only* (no ledger join) to disk: ``entries.csv`` + ``meta.json``.

    Deliberately excludes the ledger join: entries (formula/tags/source) only change when
    a source is added and depend on the ``alphas`` extra for full coverage — worth
    persisting for deps-light readers (a plain ``mkdocs build``, any host lacking ta_cn/
    ta/tsfresh). Judgments (status/sharpe) change daily as batteries land and need no
    special deps to read — callers must re-join fresh via :func:`join_ledger_status` on
    every read, never bake them into this snapshot (a stale joined table would silently
    show yesterday's verdicts). ``meta.json`` states exactly which sources were skipped
    at export time, so a degraded snapshot is auditable, never silently wrong."""
    from quant.vault import current_git_sha

    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    entries, skipped = build_entries(
        candidates_path=candidates_path, qlib_path=qlib_path, vault_root=vault_root
    )
    table = entries_table(entries)
    csv_path = root / "entries.csv"
    table.to_csv(csv_path, index=False)

    meta = {
        "total": len(table),
        "origins": {k: int(v) for k, v in table["origin"].value_counts().items()},
        "skipped_sources": skipped,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "generated_from": current_git_sha(),
    }
    (root / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1))
    return csv_path


_STRING_COLS = (
    "id",
    "name",
    "family",
    "origin",
    "tags",
    "markets",
    "status",
    "formula",
    "mechanism",
    "inputs",
    "source",
    "license",
    "published",
)


def load_catalog_snapshot(root: Path) -> pd.DataFrame:
    """Read a persisted entries snapshot (``export_catalog`` output); missing -> empty.

    CSV doesn't distinguish "empty string" from "missing" — a default-empty-string field
    like ``published`` round-trips as NaN and pandas mis-infers the column as ``float64``,
    which breaks any string-typed read (``.str.contains`` etc). Restored here to match
    :func:`entries_table`'s own dtypes exactly, so a snapshot and a live build are
    interchangeable to every caller.

    Caller still owns the ledger join (:func:`join_ledger_status`) so status/sharpe are
    always current, never from snapshot time."""
    path = Path(root) / "entries.csv"
    if not path.exists():
        return pd.DataFrame()
    table = pd.read_csv(path, keep_default_na=True)
    for col in _STRING_COLS:
        if col in table.columns:
            table[col] = table[col].fillna("").astype(str)
    if "horizon" in table.columns:
        table["horizon"] = pd.to_numeric(table["horizon"], errors="coerce")
    if "sharpe" in table.columns:
        table["sharpe"] = pd.to_numeric(table["sharpe"], errors="coerce")
    if "dsr_prob" in table.columns:
        table["dsr_prob"] = pd.to_numeric(table["dsr_prob"], errors="coerce")
    if "n_runs" in table.columns:
        table["n_runs"] = pd.to_numeric(table["n_runs"], errors="coerce").fillna(0).astype(int)
    return table


def load_catalog_meta(root: Path) -> dict[str, object]:
    """Read the sibling ``meta.json`` of a persisted snapshot; missing -> ``{}``."""
    path = Path(root) / "meta.json"
    if not path.exists():
        return {}
    result: dict[str, object] = json.loads(path.read_text())
    return result


def load_or_build_entries_table(
    snapshot_root: Path,
    *,
    candidates_path: Path | Iterable[Path] | None = None,
    qlib_path: Path | None = None,
    vault_root: Path | None = None,
    ledger: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, dict[str, str]]:
    """The standard read path for routers/docs: prefer the persisted snapshot (full
    entity coverage without needing ``alphas`` installed on this host), fall back to a
    live :func:`build_entries` when no snapshot exists. Ledger-only families (deps-light,
    change daily) are always computed fresh and appended regardless of snapshot use —
    reading a snapshot must never hide a hand-written research family that landed today.

    Callers still own the ledger *status* join (:func:`join_ledger_status`) — this
    function only assembles entities, not judgments."""
    snapshot = load_catalog_snapshot(snapshot_root)
    if not snapshot.empty:
        table = snapshot
        raw_skipped = load_catalog_meta(snapshot_root).get("skipped_sources", {})
        skipped = (
            {str(k): str(v) for k, v in raw_skipped.items()}
            if isinstance(raw_skipped, dict)
            else {}
        )
    else:
        entries, skipped = build_entries(
            candidates_path=candidates_path, qlib_path=qlib_path, vault_root=vault_root
        )
        table = entries_table(entries)

    if ledger is not None and not ledger.empty:
        covered = set(table["family"]) | set(table["id"])
        ledger_rows = entries_table(ledger_entries(ledger, covered))
        if not ledger_rows.empty:
            table = pd.concat([table, ledger_rows], ignore_index=True).drop_duplicates(
                subset="id", keep="first"
            )
    return table, skipped
