"""Funding-rate cross-source reconciliation — Binance vs Deribit (qs-m74.4).

Runs on fornax (public venue data, no keys). Binance (data.binance.vision zips) vs Deribit
(public funding API), via :func:`quant.data.funding.deribit.reconcile_funding` (daily-sum corr).

**Finding (2026-07-19): funding is NOT a data-quality cross-validation domain.** Unlike prices
(US-EOD) or macro (yields) where independent vendors report the *same* quantity and must agree,
each venue has its OWN funding mechanism — so BTC corr 0.53 / ETH 0.77 across Binance↔Deribit is
the real **cross-venue funding basis** (a trading signal), not a vendor error. This tool therefore
measures venue basis; it is deliberately NOT fed into the warehouse "交叉验证" (quality) section,
which is for same-quantity domains only.

Run on fornax:  PYTHONPATH=src ~/miniconda3/envs/zc/bin/python \
    research/xsource_funding_reconcile.py --out ~/workspace/zc/xval_funding.json
"""

from __future__ import annotations

import argparse
import json
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from quant.data.funding.binance_vision import funding_zip_url, parse_funding_zip
from quant.data.funding.deribit import (
    funding_history_url,
    parse_funding_history,
    reconcile_funding,
)

# canonical Binance symbol ↔ independent Deribit perpetual instrument.
PAIRS: dict[str, tuple[str, str]] = {
    "BTC": ("BTCUSDT", "BTC-PERPETUAL"),
    "ETH": ("ETHUSDT", "ETH-PERPETUAL"),
}
MONTHS = [(2024, m) for m in range(1, 7)]  # 2024 H1 sample
START_MS, END_MS = 1704067200000, 1719792000000  # 2024-01-01 .. 2024-07-01


def _get(url: str, *, binary: bool = False) -> Any:
    with urllib.request.urlopen(url, timeout=45) as r:
        data = r.read()
    return data if binary else json.loads(data)


def _binance(symbol: str) -> Any:
    import pandas as pd

    frames = []
    for year, month in MONTHS:
        try:
            frames.append(
                parse_funding_zip(
                    _get(funding_zip_url(symbol, year, month), binary=True), symbol=symbol
                )
            )
        except Exception:
            continue
    return pd.concat(frames, ignore_index=True) if frames else None


def _deribit(instrument: str, symbol: str) -> Any:
    payload = _get(funding_history_url(instrument, START_MS, END_MS))
    return parse_funding_history(payload, symbol=symbol)


def _pair(name: str, binance_sym: str, deribit_inst: str) -> dict[str, Any]:
    a, b = _binance(binance_sym), _deribit(deribit_inst, binance_sym)
    if a is None or a.empty or b is None or b.empty:
        return {"symbol": name, "corroborator": "deribit", "verdict": "skip", "n_overlap": 0}
    rec = reconcile_funding(a, b)  # {n_overlap, corr, mean_abs_diff}
    corr = float(rec.get("corr", float("nan")))
    verdict = "ok" if (rec.get("n_overlap", 0) >= 20 and corr >= 0.9) else "fail"
    return {
        "symbol": name,
        "corroborator": "deribit",
        "verdict": verdict,
        "correlation": round(corr, 5),
        "max_abs_diff": round(float(rec.get("mean_abs_diff", 0.0)), 6),
        "n_overlap": int(rec.get("n_overlap", 0)),
        "n_divergent": 0,
        "divergent_dates": [],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    pairs = [_pair(name, bs, di) for name, (bs, di) in PAIRS.items()]
    flagged = sorted(p["symbol"] for p in pairs if p["verdict"] == "fail")
    report = {
        "domain": "funding",
        "canonical": "binance",
        "corroborators": ["deribit"],
        "n_pairs": len(pairs),
        "n_flagged": len(flagged),
        "flagged_symbols": flagged,
        "canonical_suspects": [],
        "pairs": pairs,
        "note": "cross-venue funding BASIS (not data quality) — venues differ legitimately",
        "as_of": datetime.now(tz=UTC).isoformat(timespec="seconds"),
    }
    for p in pairs:
        print(
            f"  {p['symbol']:5} {p['verdict']:5} corr={p.get('correlation')} "
            f"mean|Δ|={p.get('max_abs_diff')} n={p.get('n_overlap')}"
        )
    print(f"funding: {len(flagged)}/{len(pairs)} flagged: {flagged}")
    if args.out:
        args.out.write_text(json.dumps([report], ensure_ascii=False, indent=1))
        print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
