"""Pod V — re-judge ``deep_macro_trend_mop2012`` with measured pre-1990 rates + dividend history.

Pre-registration: ``README.md`` in this directory (committed before the rerun).

ZERO new trials: this runs ``research/deep_macro_trend_e2e.py --data qs-2ytu.7`` — the SAME
exp_id, family ``multiasset_tsmom``, one specification, the family's prior charge read from the
canonical ledger (``use_ledger_trials=True``; expected ``n_trials_effective`` = 6). The row lands
in this pod's SCRATCH ledger (``ledger/`` next to this file, in the fornax run dir) — never the
canonical one; the PM overwrites the canonical row once, after review.

Run on fornax::

    FORNAX_DIR=workspace/zc/pods-run-podV_carry_data scripts/pod_fleet.sh run podV_carry_data

Offline smoke (synthetic raw root in a temp dir: every adapter on the real code path, fake
numbers; temp canonical + scratch ledgers)::

    uv run python research/pods/podV_carry_data/eval.py --synthetic
"""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
import pandas as pd

FAMILY = "multiasset_tsmom"
HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
E2E = REPO / "research" / "deep_macro_trend_e2e.py"
#: fornax's canonical ledger (ADR-0009) — what ``scripts/fornax`` exports as QUANT_LEDGER.
FORNAX_CANONICAL = Path("~/workspace/zc/.quant/ledger").expanduser()


def _e2e() -> ModuleType:
    spec = importlib.util.spec_from_file_location("deep_macro_trend_e2e", E2E)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --- synthetic raw root --------------------------------------------------------------------

_CODES = [
    "GSPC",
    "N225",
    "GDAXI",
    "HSI",
    "KS11",
    "TWII",
    "AORD",
    "GSPTSE",
    "AEX",
    "SPGSCI",
    "NYICDX",
]
#: (TR sibling, its price index or None = the leg itself, start year, annual income)
_TR = {
    "SP500TR": ("GSPC", 1988, 0.025),
    "TRGSPTSE": ("GSPTSE", 1975, 0.03),
    "AXJOA": ("AXJO", 2001, 0.04),
    "SPGSCITR": ("SPGSCI", 1975, 0.03),
    "HSIDV": ("HSI", 1990, 0.035),
}


def _write_eod(root: Path, code: str, close: pd.Series) -> None:
    d = root / "raw" / "eodhd" / "eod" / "INDX"
    d.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "date": close.index.tz_localize(None),
            "open": close.values,
            "high": close.values,
            "low": close.values,
            "close": close.values,
            "adjusted_close": close.values,
            "volume": 1.0,
        }
    ).to_parquet(d / f"{code}.parquet")


def _french_dat(rows: dict[str, float]) -> str:
    hdr = [
        "     Value-Weight Local  Returns      All 4 Data Items Not Reqd",
        "                -- BE/ME --   --- E/P ---",
        "          Mkt   High    Low",
    ]
    return "\n".join(["", *hdr, *(f"{k}  {v:6.2f}   0.00   0.00" for k, v in rows.items()), ""])


def build_synthetic_raw(root: Path, seed: int = 7) -> None:
    """Eleven trending/noisy indices on staggered calendars + every carry source, 1970-2026."""
    rng = np.random.default_rng(seed)
    days = pd.date_range("1970-01-02", "2026-06-30", freq="B", tz="UTC")
    regime = np.sign(np.sin(np.arange(len(days)) / 700.0))  # slow trends MOP can ride
    closes: dict[str, pd.Series] = {}
    for i, code in enumerate(_CODES):
        keep = rng.random(len(days)) > 0.03 + 0.005 * i  # each market its own holidays
        idx = days[keep]
        drift = 0.0004 * regime[keep] * (1 if i % 3 else -1)
        r = drift + rng.normal(0.0, 0.009 + 0.001 * i, len(idx))
        closes[code] = pd.Series(1000 * np.cumprod(1 + r), index=idx)
        _write_eod(root, code, closes[code])
    closes["AXJO"] = closes["AORD"] * 1.1
    _write_eod(root, "AXJO", closes["AXJO"])
    for tr, (px, start, inc) in _TR.items():
        p = closes[px][closes[px].index.year >= start]
        _write_eod(root, tr, p * np.cumprod(np.full(len(p), 1 + inc / 252)))
    _write_eod(root, "IRX", pd.Series(7.0, index=days))
    fred = root / "raw" / "fred"
    fred.mkdir(parents=True)
    bill = 4.0 + 4.0 * np.cos(np.arange(len(days)) / 3000.0)
    (fred / "DTB3.csv").write_text(
        "observation_date,DTB3\n"
        + "\n".join(f"{d.date()},{v:.2f}" for d, v in zip(days, bill, strict=True))
        + "\n"
    )
    months = pd.period_range("1975-01", "2026-05", freq="M")
    french = root / "raw" / "french"
    french.mkdir(parents=True)
    for name, gap in (
        ("F-F_International_Countries.zip", 0.3),
        ("F-F_International_Countries_Wout_Div.zip", 0.0),
    ):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for country in ("Japan", "HongKong", "Austrlia", "Nethrlnd"):
                rows = {p.strftime("%Y%m"): 1.0 + gap for p in months}
                zf.writestr(f"{country}.Dat", _french_dat(rows))
        (french / name).write_bytes(buf.getvalue())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--synthetic", action="store_true", help="offline smoke on a fake raw root")
    args = ap.parse_args(argv)

    if args.synthetic:
        tmp = Path(tempfile.mkdtemp(prefix="podV_synth_"))
        build_synthetic_raw(tmp / "lake")
        os.environ["QUANT_RAW_ROOT"] = str(tmp / "lake")
        os.environ["QUANT_LEDGER"] = str(tmp / "canonical")  # empty: no real family history
        ledger, out = tmp / "scratch", HERE / "results_synthetic.json"
    else:
        if "QUANT_LEDGER" not in os.environ and FORNAX_CANONICAL.is_dir():
            os.environ["QUANT_LEDGER"] = str(FORNAX_CANONICAL)  # the family charge reads this
        ledger, out = HERE / "ledger", HERE / "results.json"
    print(f"podV: QUANT_LEDGER={os.environ.get('QUANT_LEDGER')}  scratch ledger={ledger}")

    payload: dict[str, Any] = _e2e().main(
        ["--data", "qs-2ytu.7", "--ledger", str(ledger), "--out", str(out)]
    )
    if args.synthetic:
        payload["synthetic"] = True
        out.write_text(json.dumps(payload, indent=2, default=str))
    n_eff = payload["charge"]["n_trials_effective"]
    if not args.synthetic and n_eff != 6:
        print(f"podV: WARNING n_trials_effective={n_eff}, admission expected 6 — report it")
    print(f"podV: verdict {payload['verdict']}  n_trials_effective {n_eff}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
