"""Acquire the Ken French Data Library into the raw zone as parquet.

Why: the crisis / turning-point study needs MANY crisis events (1929, 1937, 1973-74,
1987, 2000, 2008, 2020), not the two that fit inside a 2004-2026 panel.  The Ken French
Data Library is the only free, no-key source that reaches back to 1926 with daily and
monthly US equity factor and portfolio returns.

Two axes matter beyond the plain factors:

* ``Portfolios_Formed_on_ME`` carries BOTH a value-weighted and an equal-weighted return
  section.  VW minus EW is a free ~100-year market-BREADTH / CONCENTRATION proxy
  (gains concentrated in a few mega-caps).
* ``Portfolios_Formed_on_BE-ME`` (plus ``BE-ME_Breakpoints``) is the growth-vs-value
  VALUATION-SPREAD axis.

Raw zone rules (see ``CONTEXT.md`` / ADR-0002): this writer is **vendor-verbatim**.
Returns stay in PERCENT exactly as French publishes them; only the sentinel missing
codes (-99.99 / -999 / -9999) become NaN and the date token becomes a real timestamp.
Every downstream unit assumption must read ``kenfrench_manifest.json``.

Usage::

    uv run python research/crisis/fetch_kenfrench.py            # cached zips reused
    uv run python research/crisis/fetch_kenfrench.py --refresh  # re-download everything
    uv run python research/crisis/fetch_kenfrench.py --only Portfolios_Formed_on_ME
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd

FTP_BASE = "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) quant-research/1.0"
POLITE_DELAY_S = 2.0
TIMEOUT_S = 180

# French encodes missing observations with these sentinels (stated in the file preambles).
MISSING_SENTINELS = (-99.99, -999.0, -9999.0, -99.9999, -999.99, -9999.99)
MISSING_TOL = 1e-6

# ---------------------------------------------------------------------------
# Dataset catalogue.  Ordered by priority; every entry was confirmed present on
# data_library.html.  We deliberately do NOT mirror the whole library.
# ---------------------------------------------------------------------------

#: ``(zip_basename, why_we_want_it)`` — the zip URL is ``{FTP_BASE}/{basename}.zip``.
DATASETS: tuple[tuple[str, str], ...] = (
    # 1. core research factors
    ("F-F_Research_Data_Factors_CSV", "Mkt-RF/SMB/HML/RF monthly, 1926+"),
    ("F-F_Research_Data_Factors_daily_CSV", "Mkt-RF/SMB/HML/RF daily"),
    ("F-F_Research_Data_5_Factors_2x3_CSV", "adds RMW/CMA, monthly"),
    ("F-F_Research_Data_5_Factors_2x3_daily_CSV", "adds RMW/CMA, daily"),
    # 2. momentum & reversal (crash-sensitive factors)
    ("F-F_Momentum_Factor_CSV", "momentum monthly (momentum crashes at turning points)"),
    ("F-F_Momentum_Factor_daily_CSV", "momentum daily"),
    ("F-F_ST_Reversal_Factor_CSV", "short-term reversal monthly"),
    ("F-F_LT_Reversal_Factor_CSV", "long-term reversal monthly"),
    # 3. valuation-spread axis (Fisher top indicator #5: growth/value at an extreme)
    ("Portfolios_Formed_on_BE-ME_CSV", "BE/ME deciles monthly, VW + EW, 1926+"),
    ("Portfolios_Formed_on_BE-ME_Daily_CSV", "BE/ME deciles daily, VW + EW"),
    ("BE-ME_Breakpoints_CSV", "NYSE BE/ME percentile distribution — spread width"),
    # 4. breadth / concentration axis (Fisher top indicator #4: mega-cap concentration)
    ("Portfolios_Formed_on_ME_CSV", "size deciles monthly, VW + EW, 1926+ (VW-EW = breadth)"),
    ("Portfolios_Formed_on_ME_Daily_CSV", "size deciles daily, VW + EW"),
    ("ME_Breakpoints_CSV", "NYSE market-cap percentile distribution — concentration"),
    # 5. sector concentration / which sector drives the advance
    ("49_Industry_Portfolios_CSV", "49 industries monthly, VW + EW"),
    ("49_Industry_Portfolios_daily_CSV", "49 industries daily"),
    ("12_Industry_Portfolios_CSV", "12 industries monthly — dense back to 1926"),
    ("12_Industry_Portfolios_daily_CSV", "12 industries daily — dense back to 1926"),
    # 6. non-US (Fisher 2002 bottom signal: non-US markets turn first)
    ("Developed_5_Factors_CSV", "developed-world factors monthly"),
    ("Developed_5_Factors_Daily_CSV", "developed-world factors daily"),
    ("Developed_ex_US_5_Factors_CSV", "developed ex-US monthly — the lead/lag test"),
    ("Developed_ex_US_5_Factors_Daily_CSV", "developed ex-US daily"),
    ("North_America_5_Factors_CSV", "North America monthly"),
    ("Europe_5_Factors_CSV", "Europe monthly"),
    ("Japan_5_Factors_CSV", "Japan monthly"),
    ("Asia_Pacific_ex_Japan_5_Factors_CSV", "Asia-Pacific ex-Japan monthly"),
    ("Emerging_5_Factors_CSV", "emerging markets monthly"),
)

#: The country file is NOT a ``_CSV.zip`` — it is a zip of fixed-width ``.Dat`` files,
#: one per country, monthly from 1975.  Handled by a dedicated parser.
COUNTRY_ZIP = "F-F_International_Countries"

PREAMBLE_MARKERS = (
    "this file was created",
    "it contains",
    "copyright",
    "missing data",
    "the portfolios are constructed",
    "annual returns are",
    "the 1-month tbill",
    "the annual tbill",
    "be/me is book equity",
    "of december of the prior year",
    "the last fiscal year end",
)

DATE_TOKEN_RE = re.compile(r"^\d{4}(\d{2})?(\d{2})?$")


# ---------------------------------------------------------------------------
# paths
# ---------------------------------------------------------------------------


def repo_root() -> Path:
    """Main-checkout root, so every git worktree shares one raw lake under ``data/``."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
            cwd=Path(__file__).resolve().parent,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        if out:
            return Path(out).parent
    except (subprocess.CalledProcessError, OSError):  # pragma: no cover - defensive
        pass
    return Path(__file__).resolve().parents[2]


def data_dir() -> Path:
    return repo_root() / "data" / "raw" / "kenfrench"


MANIFEST_PATH = Path(__file__).resolve().parent / "kenfrench_manifest.json"


# ---------------------------------------------------------------------------
# download
# ---------------------------------------------------------------------------


def fetch_zip(basename: str, dest_dir: Path, *, refresh: bool = False) -> tuple[Path, str, bool]:
    """Download ``{basename}.zip`` into ``dest_dir``; return (path, url, was_downloaded)."""
    url = f"{FTP_BASE}/{basename}.zip"
    path = dest_dir / f"{basename}.zip"
    if path.exists() and not refresh:
        return path, url, False
    dest_dir.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
        payload = resp.read()
    if not payload[:2] == b"PK":
        raise ValueError(f"{url} did not return a zip (got {payload[:64]!r})")
    path.write_bytes(payload)
    return path, url, True


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# parsing — French CSV layout
# ---------------------------------------------------------------------------


@dataclass
class Section:
    """One contiguous date-indexed block inside a French CSV."""

    title: str
    columns: list[str]
    rows: list[list[str]] = field(default_factory=list)


def _is_data_line(line: str) -> bool:
    first = line.split(",", 1)[0].strip()
    return bool(DATE_TOKEN_RE.fullmatch(first)) and len(first) in (4, 6, 8)


def _is_header_line(line: str) -> bool:
    """Header rows have an empty first cell and at least one named cell."""
    if "," not in line:
        return False
    cells = line.split(",")
    return not cells[0].strip() and any(c.strip() for c in cells[1:])


def _is_title_line(line: str) -> bool:
    """French indents section titles; the file preamble starts at column 0."""
    stripped = line.strip()
    if not stripped:
        return False
    low = stripped.lower()
    if any(marker in low for marker in PREAMBLE_MARKERS):
        return False
    if line[:1].isspace():
        return True
    # Un-indented and sentence-shaped => prose, not a section title.
    return len(stripped) <= 70 and not stripped.endswith((".", ":"))


def _dedupe(names: list[str]) -> list[str]:
    seen: dict[str, int] = {}
    out: list[str] = []
    for name in names:
        if name in seen:
            seen[name] += 1
            out.append(f"{name}_{seen[name]}")
        else:
            seen[name] = 0
            out.append(name)
    return out


def _clean_columns(cells: list[str]) -> list[str]:
    names = [c.strip() for c in cells[1:]]
    while names and not names[-1]:
        names.pop()
    names = [n if n else f"col_{i + 1}" for i, n in enumerate(names)]
    return _dedupe(names)


def split_sections(text: str) -> list[Section]:
    """Split a French CSV into its titled date-indexed sections.

    Handles the three layouts actually present in the library:

    * titled sections (``  Average Value Weight Returns -- Monthly`` + header row),
    * an untitled leading section (the plain factor files: preamble, blank, header),
    * headerless files (``ME_Breakpoints``: data starts straight after the preamble).
    """
    sections: list[Section] = []
    pending_title = ""
    current: Section | None = None

    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if not line.strip():
            continue
        if _is_data_line(line):
            if current is None:
                # Headerless file (breakpoints): synthesise positional columns.
                width = len(line.split(",")) - 1
                current = Section(
                    title=pending_title, columns=[f"col_{i + 1}" for i in range(width)]
                )
                sections.append(current)
                pending_title = ""
            current.rows.append(line.split(","))
            continue
        if _is_header_line(line):
            current = Section(title=pending_title, columns=_clean_columns(line.split(",")))
            sections.append(current)
            pending_title = ""
            continue
        # Non-data, non-header: a title or preamble prose.
        current = None
        pending_title = line.strip() if _is_title_line(line) else ""

    return [s for s in sections if s.rows]


def _to_float(token: str) -> float:
    token = token.strip()
    if not token:
        return float("nan")
    try:
        value = float(token)
    except ValueError:
        return float("nan")
    if any(abs(value - s) < MISSING_TOL for s in MISSING_SENTINELS):
        return float("nan")
    return value


def _parse_dates(tokens: list[str]) -> tuple[pd.Series, str, str]:
    """Return (dates, frequency, convention)."""
    width = len(tokens[0])
    series = pd.Series(tokens, dtype="string")
    if width == 8:
        return (
            pd.to_datetime(series, format="%Y%m%d"),
            "daily",
            "YYYYMMDD -> that trading date (midnight, naive)",
        )
    if width == 6:
        return (
            pd.to_datetime(series, format="%Y%m") + pd.offsets.MonthEnd(0),
            "monthly",
            "YYYYMM -> last calendar day of that month",
        )
    return (
        pd.to_datetime(series, format="%Y") + pd.offsets.YearEnd(0),
        "annual",
        "YYYY -> 31 December of that year",
    )


def section_frame(section: Section) -> tuple[pd.DataFrame, str, str]:
    """Materialise a section as ``date`` + float columns."""
    width = max(len(r) for r in section.rows) - 1
    columns = list(section.columns)
    if len(columns) < width:  # e.g. BE-ME_Breakpoints names only the two count columns
        columns += [f"col_{i + 1}" for i in range(len(columns), width)]
    columns = _dedupe(columns)[:width]

    date_tokens = [r[0].strip() for r in section.rows]
    if len({len(t) for t in date_tokens}) != 1:
        raise ValueError(f"mixed date token widths in section {section.title!r}")

    data: dict[str, list[float]] = {name: [] for name in columns}
    for row in section.rows:
        cells = row[1:]
        for i, name in enumerate(columns):
            data[name].append(_to_float(cells[i]) if i < len(cells) else float("nan"))

    dates, frequency, convention = _parse_dates(date_tokens)
    frame = pd.DataFrame(data)
    frame.insert(0, "date", dates.to_numpy())
    frame = frame.sort_values("date").reset_index(drop=True)
    return _trim_generated_empty_columns(frame), frequency, convention


def _trim_generated_empty_columns(frame: pd.DataFrame) -> pd.DataFrame:
    """Drop trailing synthesised columns that are entirely NaN (French's trailing comma)."""
    while len(frame.columns) > 1:
        last = str(frame.columns[-1])
        if last.startswith("col_") and bool(frame[last].isna().all()):
            frame = frame.drop(columns=[last])
            continue
        break
    return frame


def name_breakpoint_columns(dataset: str, frame: pd.DataFrame) -> pd.DataFrame:
    """Breakpoint files ship (almost) no header — name the percentile grid explicitly.

    ``ME_Breakpoints``   : date, number of NYSE firms, then every 5th ME percentile.
    ``*-*_Breakpoints``  : date, count(s) named by the partial header, then percentiles.
    """
    if not dataset.endswith("_Breakpoints"):
        return frame
    names = [str(c) for c in frame.columns[1:]]
    if dataset == "ME_Breakpoints" and names and names[0] == "col_1":
        names[0] = "n_firms"
    generated = [i for i, n in enumerate(names) if n.startswith("col_")]
    if not generated:
        return frame
    # Verified against det_me_breakpoints.html: "every fifth percentile ... from 5% to 100%",
    # i.e. 20 columns spanning 5..100 inclusive (the last one is the largest firm).
    step = 100.0 / len(generated)
    for k, i in enumerate(generated, start=1):
        names[i] = f"p{step * k:g}".replace(".", "_")
    frame.columns = ["date", *names]
    return frame


# ---------------------------------------------------------------------------
# labelling
# ---------------------------------------------------------------------------


def slugify(title: str, fallback: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")
    slug = re.sub(r"_+", "_", slug)
    return (slug or fallback)[:70]


def weighting_of(title: str) -> str | None:
    low = title.lower()
    if "value weight" in low or "value-weight" in low or "value weighted" in low:
        return "VW"
    if "equal weight" in low or "equal-weight" in low or "equal weighted" in low:
        return "EW"
    return None


def units_of(title: str, dataset: str) -> str:
    low = title.lower()
    if "number of firms" in low or low.startswith("firms"):
        return "count"
    if "firm size" in low:
        return "usd_millions"
    if "be/me" in low or "be / me" in low or "b/m" in low or "sum of be" in low:
        return "ratio"
    if "breakpoints" in dataset.lower():
        return "usd_millions" if dataset.startswith("ME_") else "ratio"
    return "percent"


# ---------------------------------------------------------------------------
# parsing — F-F_International_Countries fixed-width .Dat layout
# ---------------------------------------------------------------------------


def _spans(line: str) -> list[tuple[int, int, str]]:
    return [(m.start(), m.end(), m.group()) for m in re.finditer(r"\S+", line)]


def _group_spans(group_line: str) -> list[tuple[int, int, str]]:
    """Return the ``(start, end, label)`` extent of each bracket on a group header.

    A line such as ``-- BE/ME --   --- E/P ---   ------  Yld  -----`` heads pairs of
    identically named columns.  The label token alone (``BE/ME``) is far narrower than
    the columns it covers, so the span has to be the whole dashed bracket.  French
    separates brackets by three-plus spaces and pads inside them with at most two, so
    segmenting on runs of 3+ spaces recovers each bracket exactly.
    """
    if "--" not in group_line:
        return []
    spans: list[tuple[int, int, str]] = []
    for match in re.finditer(r"\S(?:.*?\S)?(?=\s{3,}|$)", group_line):
        unit = match.group()
        if "-" not in unit:
            continue
        label = unit.replace("-", " ").strip()
        if label:
            spans.append((match.start(), match.end(), label))
    return spans


def _country_columns(group_line: str, name_line: str) -> list[str]:
    """Qualify duplicated ``High``/``Low`` names with their overlapping group label."""
    # French brackets column groups with dashes; anything else on that line is prose.
    groups = _group_spans(group_line)
    names: list[str] = []
    for start, end, token in _spans(name_line):
        label = ""
        for gs, ge, gl in groups:
            if start < ge and gs < end:
                label = gl
                break
        names.append(f"{label}_{token}" if label else token)
    return _dedupe([re.sub(r"[^A-Za-z0-9]+", "_", n).strip("_") for n in names])


def parse_country_dat(text: str) -> list[tuple[str, pd.DataFrame, str, str]]:
    """Return ``(title, frame, frequency, convention)`` per section of a ``.Dat`` file."""
    lines = [ln.rstrip() for ln in text.splitlines()]
    out: list[tuple[str, pd.DataFrame, str, str]] = []
    i = 0
    cursor = 0  # first line after the previous section's data — keeps headers un-mixed
    while i < len(lines):
        if not re.match(r"^\s*\d{4,6}\s", lines[i]):
            i += 1
            continue
        start = i
        while i < len(lines) and re.match(r"^\s*\d{4,6}\s", lines[i]):
            i += 1
        block = lines[start:i]

        head = [ln for ln in lines[cursor:start] if ln.strip()]
        cursor = i
        name_line = head[-1] if head else ""
        group_line = head[-2] if len(head) > 1 else ""
        # Drop the parenthetical formula gloss; it crowds out the "Not Reqd"/"Required"
        # suffix that is the only thing distinguishing two otherwise identical sections.
        title_parts = [
            ln.strip()
            for ln in head[:-2]
            if ln.strip() and "--" not in ln and not ln.strip().startswith("(")
        ]
        title = " / ".join(title_parts) if title_parts else "section"

        columns = _country_columns(group_line, name_line)
        rows = [ln.split() for ln in block]
        width = max(len(r) for r in rows) - 1
        if len(columns) < width:
            columns += [f"col_{n + 1}" for n in range(len(columns), width)]
        columns = _dedupe(columns)[:width]

        data: dict[str, list[float]] = {c: [] for c in columns}
        for row in rows:
            for k, name in enumerate(columns):
                data[name].append(_to_float(row[k + 1]) if k + 1 < len(row) else float("nan"))
        dates, frequency, convention = _parse_dates([r[0] for r in rows])
        frame = pd.DataFrame(data)
        frame.insert(0, "date", dates.to_numpy())
        frame = frame.sort_values("date").reset_index(drop=True)
        out.append((title, frame, frequency, convention))
    return out


# ---------------------------------------------------------------------------
# driver
# ---------------------------------------------------------------------------


def _record(
    *,
    dataset: str,
    section: str,
    title: str,
    frame: pd.DataFrame,
    frequency: str,
    convention: str,
    units: str,
    url: str,
    zip_name: str,
    member: str,
    note: str,
    path: Path,
) -> dict[str, Any]:
    value_cols = [c for c in frame.columns if c != "date"]
    return {
        "dataset": dataset,
        "section": section,
        "section_title_verbatim": title,
        "weighting": weighting_of(title),
        "frequency": frequency,
        "parquet": str(path.relative_to(repo_root())),
        "n_rows": len(frame),
        "first_date": frame["date"].min().date().isoformat(),
        "last_date": frame["date"].max().date().isoformat(),
        "columns": ["date", *value_cols],
        "n_value_columns": len(value_cols),
        "units": units,
        "date_convention": convention,
        "source_zip_url": url,
        "source_zip": zip_name,
        "source_csv_member": member,
        "why": note,
        "nan_fraction": round(float(frame[value_cols].isna().to_numpy().mean()), 6),
    }


def process_csv_dataset(
    basename: str, note: str, out_dir: Path, zip_dir: Path, *, refresh: bool
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    path, url, downloaded = fetch_zip(basename, zip_dir, refresh=refresh)
    if downloaded:
        time.sleep(POLITE_DELAY_S)
    dataset = re.sub(r"_CSV$", "", basename)
    records: list[dict[str, Any]] = []
    provenance: dict[str, Any] = {
        "dataset": dataset,
        "source_zip_url": url,
        "zip_sha256": sha256(path),
        "zip_bytes": path.stat().st_size,
        "downloaded_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "vendor_header": "",
    }

    with zipfile.ZipFile(path) as archive:
        members = [n for n in archive.namelist() if n.lower().endswith(".csv")]
        if not members:
            raise ValueError(f"{basename}: no CSV inside the zip ({archive.namelist()})")
        member = members[0]
        text = archive.read(member).decode("latin-1")

    first = text.splitlines()[0].strip() if text.splitlines() else ""
    provenance["vendor_header"] = first

    used: set[str] = set()
    for section in split_sections(text):
        frame, frequency, convention = section_frame(section)
        frame = name_breakpoint_columns(dataset, frame)
        slug = slugify(section.title, fallback=frequency)
        while slug in used:
            slug = f"{slug}_x"
        used.add(slug)
        out_path = out_dir / f"{dataset}__{slug}.parquet"
        frame.to_parquet(out_path, index=False)
        records.append(
            _record(
                dataset=dataset,
                section=slug,
                title=section.title,
                frame=frame,
                frequency=frequency,
                convention=convention,
                units=units_of(section.title, dataset),
                url=url,
                zip_name=path.name,
                member=member,
                note=note,
                path=out_path,
            )
        )
    return records, provenance


def process_country_dataset(
    out_dir: Path, zip_dir: Path, *, refresh: bool
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    path, url, downloaded = fetch_zip(COUNTRY_ZIP, zip_dir, refresh=refresh)
    if downloaded:
        time.sleep(POLITE_DELAY_S)
    records: list[dict[str, Any]] = []
    provenance: dict[str, Any] = {
        "dataset": COUNTRY_ZIP,
        "source_zip_url": url,
        "zip_sha256": sha256(path),
        "zip_bytes": path.stat().st_size,
        "downloaded_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "vendor_header": "zip of per-country fixed-width .Dat files (no CSV variant published)",
    }
    note = "per-country monthly returns 1975+ — non-US lead/lag at turning points"

    with zipfile.ZipFile(path) as archive:
        members = sorted(n for n in archive.namelist() if n.lower().endswith(".dat"))
        for member in members:
            country = re.sub(r"\.dat$", "", member, flags=re.I)
            text = archive.read(member).decode("latin-1")
            used: set[str] = set()
            for index, (title, frame, frequency, convention) in enumerate(parse_country_dat(text)):
                slug = (
                    f"{slugify(country, 'country')}__{slugify(title, f'sec_{index}')}__{frequency}"
                )
                while slug in used:
                    slug = f"{slug}_x"
                used.add(slug)
                out_path = out_dir / f"{COUNTRY_ZIP}__{slug}.parquet"
                frame.to_parquet(out_path, index=False)
                records.append(
                    _record(
                        dataset=COUNTRY_ZIP,
                        section=slug,
                        title=f"{country}: {title}",
                        frame=frame,
                        frequency=frequency,
                        convention=convention,
                        # The ratio sections mix a firm count with French's "Ratios x 100".
                        units=("count_and_ratio_x100" if "Firms" in frame.columns else "percent"),
                        url=url,
                        zip_name=path.name,
                        member=member,
                        note=note,
                        path=out_path,
                    )
                )
    return records, provenance


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="re-download cached zips")
    parser.add_argument("--only", action="append", default=None, help="restrict to substring match")
    parser.add_argument("--skip-countries", action="store_true")
    args = parser.parse_args(argv)

    out_dir = data_dir()
    zip_dir = out_dir / "_zips"
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_dir.mkdir(parents=True, exist_ok=True)

    wanted = [
        (name, note)
        for name, note in DATASETS
        if not args.only or any(pat.lower() in name.lower() for pat in args.only)
    ]

    records: list[dict[str, Any]] = []
    provenance: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []

    for name, note in wanted:
        try:
            recs, prov = process_csv_dataset(name, note, out_dir, zip_dir, refresh=args.refresh)
        except (urllib.error.URLError, ValueError, zipfile.BadZipFile, OSError) as exc:
            failures.append({"dataset": name, "error": f"{type(exc).__name__}: {exc}"})
            print(f"  FAIL {name}: {exc}", file=sys.stderr)
            continue
        records.extend(recs)
        provenance.append(prov)
        span = f"{recs[0]['first_date']}..{recs[0]['last_date']}" if recs else "-"
        print(f"  ok  {name:<45} {len(recs):>2} sections  {span}")

    if not args.skip_countries and (
        not args.only or any(p.lower() in COUNTRY_ZIP.lower() for p in args.only)
    ):
        try:
            recs, prov = process_country_dataset(out_dir, zip_dir, refresh=args.refresh)
            records.extend(recs)
            provenance.append(prov)
            print(f"  ok  {COUNTRY_ZIP:<45} {len(recs):>2} sections")
        except (urllib.error.URLError, ValueError, zipfile.BadZipFile, OSError) as exc:
            failures.append({"dataset": COUNTRY_ZIP, "error": f"{type(exc).__name__}: {exc}"})
            print(f"  FAIL {COUNTRY_ZIP}: {exc}", file=sys.stderr)

    manifest = {
        "generated_at_utc": datetime.now(UTC).isoformat(timespec="seconds"),
        "source": "Kenneth R. French Data Library (Tuck / Dartmouth) — free, no API key",
        "library_index": "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html",
        "data_dir": str(out_dir),
        "zip_cache": str(zip_dir),
        "units_note": (
            "Raw zone is vendor-verbatim: return series stay in PERCENT (2.89 == +2.89%). "
            "Divide by 100 downstream. Sentinels -99.99 / -999 / -9999 were converted to NaN."
        ),
        "date_convention_note": (
            "YYYYMM -> last calendar day of the month; YYYYMMDD -> that trading date; "
            "YYYY (annual sections) -> 31 December. All naive (no tz)."
        ),
        "column_naming_note": (
            "Column names are vendor-verbatim and are NOT consistent across French's own "
            "files: monthly Portfolios_Formed_on_* label deciles 2..9 as '2-Dec'..'9-Dec' "
            "(an Excel date-mangling artefact upstream) while the *_Daily files use "
            "'Dec 2'..'Dec 9'. '<= 0' (negative book equity / market equity) is an "
            "all-NaN placeholder French keeps for alignment - drop it before averaging. "
            "Breakpoint files ship no usable header; p5..p100 were assigned from "
            "det_me_breakpoints.html ('every fifth percentile ... from 5% to 100%')."
        ),
        "vw_ew_note": (
            "Portfolios_Formed_on_ME / _BE-ME / *_Industry_Portfolios each carry a "
            "value-weighted AND an equal-weighted return section; they are separate "
            "parquets tagged weighting=VW / EW. VW minus EW is the breadth / "
            "concentration proxy."
        ),
        "missing_sentinels": list(MISSING_SENTINELS),
        "n_parquets": len(records),
        "failures": failures,
        "provenance": provenance,
        "parquets": records,
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"\n{len(records)} parquets -> {out_dir}")
    print(f"manifest -> {MANIFEST_PATH}")
    if failures:
        print(f"{len(failures)} dataset(s) FAILED", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
