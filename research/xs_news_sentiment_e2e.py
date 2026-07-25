"""qs-b4b — US cross-sectional news-sentiment extreme+contrarian through dual gates.

Data axis (AC): EODHD ``us.news_sentiment`` → ``raw_sentiments`` →
``SentimentProvider`` (next-day PIT + ffill). Universe = archived t3 sentiment
codes ∩ US eod (fornax ~501 liquid names as of 2026-07-19).

Prior (docs/concepts/market-sentiment-factors.md): sentiment belongs in the
**cross-section** as extreme+contrarian, not single-name timing. Adjacent
REJECT proxies: qs-byn (crossmodal smoke linear rank), qs-tp1 (news-elasticity
top-state).

Pre-declared grid (honest ``n_trials`` = len(ALPHAS), no cherry-pick):
  * tail reverse via ``-sentiment_norm`` + quantile book (frac 0.1 / 0.2)
  * |cs-z| masks (1.5 / 2.0) then reverse
  * attention-gated reverse (count ≥ row median)
  * sign-control (+sentiment_norm) and short-horizon Δsentiment reverse

Target: OOS Sharpe ≥ 0.5 net + research AND execution (book_e2e). REJECT is a
legal delivery. Data window notes are printed — qs-554v refresh may extend the
archive past 2026-07-18 but is not required for this first round.

Run on fornax (or any host with QUANT_RAW_ROOT pointing at the lake)::

    QUANT_RAW_ROOT=~/workspace/zc/data_lake \\
      PYTHONPATH=src uv run python research/xs_news_sentiment_e2e.py
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from quant.alpha.formulaic import compile_formula
from quant.alpha.providers import SentimentProvider
from quant.alpha.spec import AlphaDef
from quant.data.raw import raw_bars, raw_ohlcv_panels, raw_root
from quant.experiment.alpha_queue import run_alpha
from quant.experiment.book_e2e import book_e2e_check
from quant.experiment.vault_gate import panel_signal

ROOT = str(raw_root())
LEDGER = Path(os.environ.get("XS_SENT_LEDGER", "research/ledger"))
OUT = Path(os.environ.get("XS_SENT_OUT", "research/logs/xs_news_sentiment_e2e.json"))
FAMILY = "news_sentiment"
START = datetime(2016, 1, 1, tzinfo=UTC)

# Pre-declared search — n_trials charged to every AlphaDef equals this count.
_Z15 = (
    "(lambda z: (-sentiment_norm).where(z.abs() >= 1.5))"
    "(sentiment_norm.sub(sentiment_norm.mean(axis=1), axis=0)"
    ".div(sentiment_norm.std(axis=1).replace(0, float('nan')), axis=0))"
)
_Z20 = (
    "(lambda z: (-sentiment_norm).where(z.abs() >= 2.0))"
    "(sentiment_norm.sub(sentiment_norm.mean(axis=1), axis=0)"
    ".div(sentiment_norm.std(axis=1).replace(0, float('nan')), axis=0))"
)
_ATTN = "(-sentiment_norm).where(sentiment_count.ge(sentiment_count.median(axis=1), axis=0))"

_SPECS: list[tuple[str, str, int, float]] = [
    # name, formula, horizon, frac
    ("xs_tail_rev_f10_h5", "-sentiment_norm", 5, 0.1),
    ("xs_tail_rev_f20_h5", "-sentiment_norm", 5, 0.2),
    ("xs_tail_rev_f10_h21", "-sentiment_norm", 21, 0.1),
    ("xs_z15_rev_f20_h5", _Z15, 5, 0.2),
    ("xs_z20_rev_f20_h5", _Z20, 5, 0.2),
    ("xs_attn_rev_f20_h5", _ATTN, 5, 0.2),
    ("xs_tail_mom_f20_h5", "sentiment_norm", 5, 0.2),  # sign control
    (
        "xs_delta_rev_f20_h5",
        "-(sentiment_norm - sentiment_norm.shift(5))",
        5,
        0.2,
    ),
]
N_TRIALS = len(_SPECS)


def _universe(root: str) -> list[str]:
    """t3 sentiment archive ∩ US eod — the liquid names the archiver actually filled."""
    sent_dir = Path(root) / "raw" / "eodhd" / "sentiments" / "US"
    eod_dir = Path(root) / "raw" / "eodhd" / "eod" / "US"
    if not sent_dir.is_dir():
        raise SystemExit(
            f"no sentiments under {sent_dir} — set QUANT_RAW_ROOT to the archive "
            "(fornax: ~/workspace/zc/data_lake). Blocked on qs-554v / data_lake."
        )
    codes = sorted(
        p.stem for p in sent_dir.glob("*.json") if (eod_dir / f"{p.stem}.parquet").exists()
    )
    if len(codes) < 50:
        raise SystemExit(f"sentiment∩eod too thin: {len(codes)} names under {root}")
    return codes


def _alphas() -> list[AlphaDef]:
    return [
        AlphaDef(
            name=name,
            formula=formula,
            market="us.stock",
            data_requirements=("ohlcv", "sentiment"),
            horizon=horizon,
            long_short=True,
            frac=frac,
            n_trials=N_TRIALS,
            family=FAMILY,
        )
        for name, formula, horizon, frac in _SPECS
    ]


def _data_window(sent_norm: pd.DataFrame) -> dict[str, object]:
    nonempty = sent_norm.dropna(how="all")
    if nonempty.empty:
        return {"empty": True}
    per_name = sent_norm.notna().sum()
    return {
        "n_names_with_signal": int((per_name > 0).sum()),
        "panel_start": str(nonempty.index.min().date()),
        "panel_end": str(nonempty.index.max().date()),
        "median_name_obs": int(per_name[per_name > 0].median()),
        "coverage_note": (
            "us.news_sentiment archive as of qs-554v filing (~501 files, "
            "newest raw day ~2026-07-18). First-round research uses materialized "
            "sentiments; refresh (qs-554v) may extend the window."
        ),
    }


def _execution_gate(
    alpha: AlphaDef,
    bundle: dict[str, pd.DataFrame],
    *,
    root: str,
) -> dict[str, object]:
    """Whole-book Nautilus gap check for a research survivor (or best REJECT probe)."""
    factor = compile_formula(alpha.formula, names=tuple(bundle))(bundle)
    signal_fn = panel_signal(factor, frac=alpha.frac, long_short=alpha.long_short)
    weights = signal_fn({"close": bundle["close"]})
    held = sorted(c for c in weights.columns if (weights[c].abs() > 0).any())
    # Cap names for wall-clock: book_e2e on 500 names is heavy; keep names ever held.
    bars_by_code: dict[str, pd.DataFrame] = {}
    for code in held:
        b = raw_bars("US", code, root=root, start=START)
        if not b.empty:
            bars_by_code[code] = b
    if len(bars_by_code) < 10:
        return {"skipped": True, "reason": f"bars_by_code too thin ({len(bars_by_code)})"}
    book = book_e2e_check(weights, bars_by_code, market="us.stock")
    return {
        "skipped": False,
        "n_held": len(held),
        "n_priced": len(bars_by_code),
        "vector_cagr": float(book.vector_cagr),
        "e2e_cagr": float(book.e2e_cagr),
        "gap_bps": float(book.gap_bps),
        "book_verdict": book.verdict,
        "e2e_sharpe": float(book.book.metrics.sharpe),
    }


def main() -> None:
    LEDGER.mkdir(parents=True, exist_ok=True)
    codes = _universe(ROOT)
    px = raw_ohlcv_panels("US", codes, root=ROOT, start=START)
    close = px["close"].dropna(how="all")
    dates = pd.DatetimeIndex(close.index)
    sent = SentimentProvider("us.stock", codes=codes, dates=dates, window=5, root=ROOT).panels(
        "us.stock"
    )
    window = _data_window(sent["sentiment_norm"])
    print(
        f"universe {len(codes)} | close {close.shape[0]}d x {close.shape[1]} names "
        f"{close.index.min().date()}->{close.index.max().date()}"
    )
    print(f"sentiment PIT window: {window}")
    print(f"root={ROOT}  ledger={LEDGER}  n_trials={N_TRIALS} (pre-declared)")

    bundle = {
        "close": close,
        "open_": px["open"],
        "high": px["high"],
        "low": px["low"],
        "volume": px["volume"],
        "sentiment_norm": sent["sentiment_norm"],
        "sentiment_count": sent["sentiment_count"],
    }

    rows: list[dict[str, object]] = []
    print("\n=== research gate (VectorEngine / run_alpha) ===")
    for a in _alphas():
        res = run_alpha(a, bundle=bundle, ledger_root=LEDGER)
        if res is None:
            print(f"  {a.name:22s}  SKIPPED (idempotent / insufficient)")
            rows.append({"name": a.name, "verdict": "SKIPPED", "sharpe": float("nan")})
            continue
        print(f"  {a.name:22s}  {res.verdict:8s}  sharpe={res.sharpe:+.3f}")
        rows.append(
            {
                "name": a.name,
                "exp_id": res.exp_id,
                "verdict": res.verdict,
                "sharpe": float(res.sharpe),
                "max_dd": float(res.detail.get("max_dd", float("nan"))),
                "frac": a.frac,
                "horizon": a.horizon,
                "formula": a.formula,
            }
        )

    scored = [r for r in rows if r["verdict"] in ("PASS", "REJECT")]
    survivors = [r for r in scored if r["verdict"] == "PASS"]
    best = max(scored, key=lambda r: float(r["sharpe"])) if scored else None

    exec_result: dict[str, object] = {"skipped": True, "reason": "no research survivor"}
    target_name: str | None = None
    if survivors:
        target_name = str(max(survivors, key=lambda r: float(r["sharpe"]))["name"])
        print(f"\n=== execution gate (book_e2e) on survivor {target_name} ===")
        alpha = next(a for a in _alphas() if a.name == target_name)
        exec_result = _execution_gate(alpha, bundle, root=ROOT)
        print(f"  {exec_result}")
    elif best is not None:
        # Honest: research REJECT → skip expensive e2e, but record why.
        print(
            f"\n=== execution gate SKIPPED (research REJECT; best={best['name']} "
            f"sharpe={float(best['sharpe']):+.3f}) ==="
        )
        exec_result = {
            "skipped": True,
            "reason": "research REJECT — e2e not charged",
            "best_name": best["name"],
            "best_sharpe": float(best["sharpe"]),
        }

    research_ok = bool(survivors)
    exec_ok = (not exec_result.get("skipped")) and exec_result.get("book_verdict") == "ok"
    confirmed = research_ok and exec_ok
    best_sharpe = float(best["sharpe"]) if best else float("nan")
    meets_target = best_sharpe >= 0.5 and confirmed

    final = {
        "ticket": "qs-b4b",
        "family": FAMILY,
        "n_trials": N_TRIALS,
        "universe_n": len(codes),
        "data_window": window,
        "research": rows,
        "execution": exec_result,
        "best": best,
        "research_pass": research_ok,
        "execution_ok": exec_ok,
        "confirmed": confirmed,
        "oos_sharpe_target": 0.5,
        "meets_target": meets_target,
        "verdict": (
            "CONFIRMED" if meets_target else ("PASS_BELOW_TARGET" if confirmed else "REJECT")
        ),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(final, indent=2, default=str))
    print(
        f"\nFINAL: {final['verdict']}  best_sharpe={best_sharpe:+.3f}  "
        f"research_pass={research_ok}  execution_ok={exec_ok}  "
        f"confirmed={confirmed}  -> {OUT}"
    )


if __name__ == "__main__":
    main()
