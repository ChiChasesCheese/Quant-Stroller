"""Export qlib's Alpha158/Alpha360 feature expressions to committed JSON.

Runs inside the isolated qlib_lab env (the only place pyqlib is installed) and
machine-generates the expression sets from qlib itself — we never hand-transcribe
formulas. The output JSON is the seam the main-env factor catalog
(``quant.alpha.catalog.qlib_entries``) reads; pyqlib stays out of the main env.

Usage:  cd qlib_lab && uv run python scripts/export_expressions.py
Writes: ../research/qlib_expressions.json
"""

from __future__ import annotations

import json
from pathlib import Path

import qlib
from qlib.contrib.data.loader import Alpha158DL, Alpha360DL

OUT = Path(__file__).resolve().parents[2] / "research" / "qlib_expressions.json"


def _pairs(fields: list[str], names: list[str]) -> list[dict[str, str]]:
    return [{"name": n, "expression": f} for f, n in zip(fields, names, strict=True)]


def main() -> None:
    f158, n158 = Alpha158DL.get_feature_config(
        {
            "kbar": {},
            "price": {"windows": [0], "feature": ["OPEN", "HIGH", "LOW", "VWAP"]},
            "rolling": {},
        }
    )
    f360, n360 = Alpha360DL.get_feature_config()
    payload = {
        "meta": {
            "generator": "qlib_lab/scripts/export_expressions.py",
            "qlib_version": qlib.__version__,
            "license": "MIT (Microsoft qlib)",
            "note": "machine-generated from qlib.contrib.data.loader; do not hand-edit",
        },
        "alpha158": _pairs(f158, n158),
        "alpha360": _pairs(f360, n360),
    }
    OUT.write_text(json.dumps(payload, indent=1))
    print(f"wrote {OUT} — alpha158={len(f158)} alpha360={len(f360)}")


if __name__ == "__main__":
    main()
