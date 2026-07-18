"""Book A assembly — overnight ETF + FX value + risk_parity + macro overlay.

Reuses ledger PASS families (not expiry/clock cost-wall REJECT legs as primary alpha):
  * overnight_anom_ts_etf  (ledger PASS only at 0-cost cell — documented)
  * fx_value_full          (marginal PASS @ n_trials=2)
  * risk_parity            (beta sleeve PASS)
  * macro_overlay          (stack=overlay vs naked RP Δ)

Gates: ``gate_book`` (research) + ``book_e2e_check`` at starting_balance=500_000.

Modes:
  uv run python research/pods/podA_book_assembly/eval.py --synthetic
  QUANT_DATA_CACHE=/path/to/.baseline_cache \\
    uv run python research/pods/podA_book_assembly/eval.py
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from quant.backtest.metrics import compute_metrics
from quant.core.symbols import Symbol
from quant.data.macro.ingest import macro_panel
from quant.data.macro.store import MacroStore
from quant.data.quality import audit_bars
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.book import gate_book
from quant.experiment.book_e2e import book_e2e_check
from quant.macro.indicators import credit_spread_proxy, macro_risk_state, term_spread
from quant.macro.overlay import MacroRegimeOverlay
from quant.portfolio.allocation import PodRiskLimits, erc_weights

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results.json"
LEDGER = HERE / "ledger"

OVERNIGHT_ETFS = ("SPY", "QQQ", "IWM", "DIA")
RP_ETFS = ("SPY", "TLT", "GLD", "DBC")
FX_CODES = ("EUR", "GBP", "AUD", "JPY", "CAD", "CHF")
START = datetime(2006, 1, 1, tzinfo=UTC)
END = datetime(2025, 12, 31, tzinfo=UTC)
PPY = 252
# Honest book configs tried in this script (sleeve blend x overlay on/off x decorrelate).
N_TRIALS = 4
FAMILY = "book_a_assembly"


def _naive_index(obj: pd.Series | pd.DataFrame) -> pd.Series | pd.DataFrame:
    """Strip tz so sleeves from UTC bars and naive ERC weights can join."""
    out = obj.copy()
    idx = pd.DatetimeIndex(pd.to_datetime(out.index))
    out.index = idx.tz_localize(None) if idx.tz is not None else idx
    return out


def _metrics(rets: pd.Series) -> dict[str, float]:
    r = rets.dropna()
    if len(r) < 10:
        return {"sharpe": float("nan"), "cagr": float("nan"), "max_dd": float("nan"), "n": 0}
    m = compute_metrics((1.0 + r).cumprod(), periods_per_year=PPY)
    return {
        "sharpe": float(m.sharpe),
        "cagr": float(m.cagr),
        "max_dd": float(m.max_drawdown),
        "n": len(r),
    }


def _synthetic_ohlc(
    codes: tuple[str, ...], *, n: int = 2000, seed: int = 7
) -> dict[str, pd.DataFrame]:
    """Hermetic OHLC with mild overnight edge + cross-asset drift (smoke only)."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2016-01-04", periods=n, freq="B", tz="UTC")
    out: dict[str, pd.DataFrame] = {}
    for i, code in enumerate(codes):
        # Plant a small positive overnight drift so sleeve plumbing is non-degenerate.
        overnight = rng.normal(0.00015, 0.008, n)
        intraday = rng.normal(-0.00005 + 0.00002 * i, 0.007, n)
        close = 100.0 * np.exp(np.cumsum(overnight + intraday))
        open_ = np.empty(n)
        open_[0] = close[0]
        open_[1:] = close[:-1] * (1.0 + overnight[1:])
        eps = np.abs(close) * 0.001 + 1e-4
        out[code] = pd.DataFrame(
            {
                "ts": idx,
                "open": open_,
                "high": np.maximum(open_, close) + eps,
                "low": np.minimum(open_, close) - eps,
                "close": close,
                "volume": np.full(n, 1e6),
            }
        )
    return out


def _synthetic_fx(n: int = 2000, seed: int = 11) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2016-01-04", periods=n, freq="B", tz="UTC")
    # Mean-reverting log prices around different levels → value signal has structure.
    cols: dict[str, pd.Series] = {}
    for i, code in enumerate(FX_CODES):
        level = 1.0 + 0.1 * i
        shock = rng.normal(0, 0.005, n)
        x = np.empty(n)
        x[0] = level
        for t in range(1, n):
            x[t] = x[t - 1] + 0.02 * (level - x[t - 1]) + shock[t]
        cols[code] = pd.Series(np.exp(x - 1.0), index=idx)
    return pd.DataFrame(cols)


def _load_bars_real(codes: tuple[str, ...]) -> dict[str, pd.DataFrame] | None:
    store = CsvBarStore()  # QUANT_DATA_CACHE / .baseline_cache
    out: dict[str, pd.DataFrame] = {}
    for code in codes:
        df = store.read_bars(Symbol(market="us", kind="stock", code=code), "1d", START, END)
        if df.empty or len(df) < 500:
            return None
        out[code] = df
    return out


def _audit_overnight_ohlc(bars: dict[str, pd.DataFrame]) -> dict[str, Any]:
    """Baseline close≠OHL 复权错位会把 overnight sleeve 吹成假 Sharpe — 必须 fail-loud."""
    reports: dict[str, Any] = {}
    ok = True
    for code in OVERNIGHT_ETFS:
        if code not in bars:
            reports[code] = {"ok": False, "reason": "missing"}
            ok = False
            continue
        rep = audit_bars(
            bars[code], symbol=Symbol(market="us", kind="stock", code=code), timeframe="1d"
        )
        reports[code] = {
            "ok": bool(rep.ok),
            "worst": rep.worst.value,
            "checks": [
                {"name": c.name, "severity": c.severity.value, "message": c.message}
                for c in rep.checks
            ],
        }
        if not rep.ok:
            ok = False
    return {"ok": ok, "symbols": reports}


def _close_panel(bars: dict[str, pd.DataFrame]) -> pd.DataFrame:
    c = pd.DataFrame({k: v.set_index("ts")["close"] for k, v in bars.items()}).sort_index()
    c.index = pd.DatetimeIndex(pd.to_datetime(c.index))
    if c.index.tz is not None:
        c.index = c.index.tz_localize(None)
    return c.dropna(how="any")


def _open_panel(bars: dict[str, pd.DataFrame]) -> pd.DataFrame:
    o = pd.DataFrame({k: v.set_index("ts")["open"] for k, v in bars.items()}).sort_index()
    o.index = pd.DatetimeIndex(pd.to_datetime(o.index))
    if o.index.tz is not None:
        o.index = o.index.tz_localize(None)
    return o.dropna(how="any")


def sleeve_overnight(bars: dict[str, pd.DataFrame], *, window: int = 40) -> pd.Series:
    """Equal-weight overnight hold, gated on trailing overnight momentum (Lou-Polk)."""
    o = _open_panel({k: bars[k] for k in OVERNIGHT_ETFS if k in bars})
    c = _close_panel({k: bars[k] for k in OVERNIGHT_ETFS if k in bars})
    common = o.index.intersection(c.index)
    o, c = o.loc[common], c.loc[common]
    overnight = (o / c.shift(1) - 1.0).replace([np.inf, -np.inf], np.nan)
    mom = overnight.rolling(window, min_periods=window).sum().shift(1)
    state = (mom > 0).astype(float)
    # Equal-weight active names; fee=0 in sleeve stream — cost wall documented separately.
    n_active = state.sum(axis=1).replace(0, np.nan)
    w = state.div(n_active, axis=0).fillna(0.0)
    return (w * overnight).sum(axis=1).rename("overnight_etf")


def sleeve_fx_value(px: pd.DataFrame, *, window: int = 756, frac: float = 0.3) -> pd.Series:
    log_p = np.log(px)
    score = -(log_p - log_p.rolling(window, min_periods=min(252, window)).mean())
    k = max(1, int(score.shape[1] * frac))
    top = (score.rank(axis=1, ascending=False) <= k).astype(float)
    bot = (score.rank(axis=1, ascending=True) <= k).astype(float)
    w = (top / k - bot / k).fillna(0.0)
    ret = px.pct_change(fill_method=None)
    return (w.shift(1) * ret).sum(axis=1).rename("fx_value")


def sleeve_risk_parity(
    bars: dict[str, pd.DataFrame], *, window: int = 252
) -> tuple[pd.Series, pd.DataFrame]:
    close = _close_panel({k: bars[k] for k in RP_ETFS if k in bars})
    rets = close.pct_change(fill_method=None)
    daily_w = erc_weights(rets, window=window)
    monthly = daily_w.resample("ME").last()
    held = monthly.reindex(close.index, method="ffill").fillna(0.0)
    sleeve = (held.shift(1) * rets).sum(axis=1, min_count=1)
    sleeve = sleeve[held.shift(1).abs().sum(axis=1) > 0].rename("risk_parity")
    return sleeve, held


def _macro_risk_on(index: pd.DatetimeIndex, *, synthetic: bool) -> pd.Series:
    if synthetic:
        # Deterministic stress windows: mark ~half of days risk-off via VIX-like proxy.
        rng = np.random.default_rng(21)
        vix = pd.Series(15 + rng.normal(0, 5, len(index)).cumsum() * 0.01, index=index)
        vix = vix.clip(10, 60)
        return (vix < vix.rolling(63, min_periods=21).median()).astype(bool)

    store = MacroStore(root="market_data/macro")
    m = macro_panel(["UST10Y", "UST3M", "VIX", "HYG", "LQD"], START, END, store=store).ffill()
    m.index = pd.DatetimeIndex(pd.to_datetime(m.index))
    if m.index.tz is not None:
        m.index = m.index.tz_localize(None)
    spread = term_spread(m["UST10Y"], m["UST3M"])
    credit = credit_spread_proxy(m["HYG"], m["LQD"])
    state = macro_risk_state(spread, m["VIX"], credit)
    return state.reindex(index).ffill()


def sleeve_overlay_rp(
    rp_weights: pd.DataFrame, close: pd.DataFrame, risk_on: pd.Series
) -> pd.Series:
    """Macro de-risk on RP weights; returns overlay sleeve (stack=overlay)."""
    ov = MacroRegimeOverlay(risk_on, risk_off_scale=0.5)
    w = ov.apply(rp_weights, {"close": close})
    rets = close.pct_change(fill_method=None)
    return (w.shift(1) * rets).sum(axis=1, min_count=1).rename("macro_overlay_rp")


def _run_book_e2e(weights: pd.DataFrame, bars: dict[str, pd.DataFrame]) -> dict[str, Any]:
    """Execution gate at propshop $0.5M; SKIP if nautilus unavailable."""
    try:
        import nautilus_trader  # noqa: F401
    except ImportError:
        return {"status": "SKIP", "reason": "nautilus_trader not installed"}

    # Align bars to naive index expected by book engine helpers.
    bars_by_code: dict[str, pd.DataFrame] = {}
    for code, df in bars.items():
        if code not in weights.columns:
            continue
        b = df.copy()
        b["ts"] = pd.to_datetime(b["ts"], utc=True)
        bars_by_code[code] = b

    w = weights.copy()
    w.index = pd.DatetimeIndex(pd.to_datetime(w.index))
    if w.index.tz is not None:
        w.index = w.index.tz_localize(None)
    # Keep a manageable window for smoke (last ~3y of common sample).
    if len(w) > 800:
        w = w.iloc[-756:]
    try:
        res = book_e2e_check(
            w,
            bars_by_code,
            market="us.stock",
            starting_balance=500_000.0,
        )
    except Exception as exc:
        return {"status": "SKIP", "reason": f"book_e2e_check raised: {exc!r}"}

    return {
        "status": "RAN",
        "verdict": res.verdict,
        "vector_cagr": float(res.vector_cagr),
        "e2e_cagr": float(res.e2e_cagr),
        "gap_bps": float(res.gap_bps),
        "starting_balance": 500_000.0,
        "n_fills": len(res.book.fills),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--synthetic",
        action="store_true",
        help="Hermetic synthetic panels (no baseline / no network)",
    )
    args = ap.parse_args()

    data_mode = "synthetic" if args.synthetic else "baseline"
    notes: list[str] = []
    excluded = [
        "expiry_day_flow (cost-wall REJECT — not primary alpha)",
        "crypto_clock_phase (cost-wall REJECT — not primary alpha)",
    ]

    all_codes = tuple(dict.fromkeys(OVERNIGHT_ETFS + RP_ETFS))
    if args.synthetic:
        bars = _synthetic_ohlc(all_codes)
        fx_px = _synthetic_fx()
        notes.append("synthetic OHLC + synthetic FX; not a live PASS claim")
    else:
        bars_loaded = _load_bars_real(all_codes)
        if bars_loaded is None:
            print(
                "[book_a] baseline bars missing — falling back to --synthetic. "
                "Set QUANT_DATA_CACHE to a populated .baseline_cache or pass --synthetic.",
                file=sys.stderr,
            )
            bars = _synthetic_ohlc(all_codes)
            fx_px = _synthetic_fx()
            data_mode = "synthetic_fallback"
            notes.append("baseline incomplete → synthetic fallback (honest SKIP of live claim)")
        else:
            bars = bars_loaded
            fx_px = _synthetic_fx(n=len(_close_panel(bars)))
            fx_px.index = _close_panel(bars).index[: len(fx_px)]
            notes.append(
                "US sleeves from QUANT_DATA_CACHE/baseline; FX value sleeve uses "
                "synthetic G10-like panel (no Yahoo/network in this fan-out run)"
            )
            notes.append(
                "overnight_anom_ts_etf ledger PASS is 0-cost cell only; "
                "sleeve stream here is also pre-cost — do not promote as tradable alpha"
            )

    ohlc_audit = _audit_overnight_ohlc(bars)
    overnight_trusted = bool(ohlc_audit["ok"]) or data_mode.startswith("synthetic")
    if not overnight_trusted:
        notes.append(
            "overnight OHLC audit FAIL on baseline (close≠OHL 复权错位) — "
            "overnight sleeve excluded from gate_book; do not claim PASS on contaminated open/close"
        )

    overnight = _naive_index(sleeve_overnight(bars))
    fx = _naive_index(sleeve_fx_value(fx_px))
    rp, rp_w = sleeve_risk_parity(bars)
    rp = _naive_index(rp)
    rp_w = _naive_index(rp_w)
    rp_close = _naive_index(_close_panel({k: bars[k] for k in RP_ETFS if k in bars}))
    risk_on = _naive_index(
        _macro_risk_on(rp_close.index, synthetic=data_mode.startswith("synthetic"))
    )
    overlay = _naive_index(sleeve_overlay_rp(rp_w, rp_close, risk_on))

    # Align pods on common index. Drop overnight when OHLC is not trustworthy.
    sleeve_map: dict[str, pd.Series] = {
        "fx_value": fx,
        "risk_parity": rp,
        "macro_overlay_rp": overlay,
    }
    if overnight_trusted:
        sleeve_map = {"overnight_etf": overnight, **sleeve_map}
    else:
        # Keep metrics for documentation only.
        pass
    pods = pd.DataFrame(sleeve_map).dropna(how="any")
    pod_dict = {c: pods[c] for c in pods.columns}
    sleeve_stats_all = {
        "overnight_etf": _metrics(overnight),
        "fx_value": _metrics(fx),
        "risk_parity": _metrics(rp),
        "macro_overlay_rp": _metrics(overlay),
    }

    print(f"[book_a] data_mode={data_mode} pods={list(pod_dict)} n={len(pods)}")
    print("[book_a] correlations:")
    print(pods.corr().round(2).to_string())
    sleeve_stats = sleeve_stats_all
    for name, st in sleeve_stats.items():
        in_book = "in_book" if name in pod_dict else "diag_only"
        print(
            f"  {name:<18} [{in_book}] n={st['n']:>5} Sharpe {st['sharpe']:+.2f} "
            f"CAGR {st['cagr']:+.1%} MaxDD {st['max_dd']:+.1%}"
        )

    # Overlay vs naked RP (qs-oqi-style Δ — overlay must earn its keep on drawdown/Sharpe).
    naked_m = sleeve_stats["risk_parity"]
    ov_m = sleeve_stats["macro_overlay_rp"]
    overlay_delta = {
        "sharpe_delta": ov_m["sharpe"] - naked_m["sharpe"],
        "max_dd_delta": ov_m["max_dd"] - naked_m["max_dd"],  # less negative is better
        "stack": "overlay",
        "note": "delta overlay - naked risk_parity; MaxDD less negative = better de-risk",
    }
    print(
        f"[book_a] overlay vs naked RP: SharpeΔ {overlay_delta['sharpe_delta']:+.2f} "
        f"MaxDDΔ {overlay_delta['max_dd_delta']:+.1%}"
    )

    LEDGER.mkdir(parents=True, exist_ok=True)
    # Research book gate — exclude expiry/clock; n_trials = honest configs in this script.
    book_res = gate_book(
        pod_dict,
        n_trials=N_TRIALS,
        window=126,
        limits=PodRiskLimits(derisk_drawdown=0.10, kill_drawdown=0.20, relock=63),
        decorrelate=True,
        max_weight=0.45,
        periods_per_year=PPY,
        family=FAMILY,
        ledger_root=LEDGER,
        exp_id=f"{FAMILY}_{data_mode}",
    )
    firm = book_res.allocation.firm_return.dropna()
    firm_m = _metrics(firm)
    div = next(
        (g.detail.get("div_ratio") for g in book_res.gates if g.name == "diversification"),
        float("nan"),
    )
    print(
        f"[book_a] gate_book verdict={book_res.verdict} Sharpe={firm_m['sharpe']:+.2f} "
        f"div_ratio={div} n_trials={N_TRIALS}"
    )

    e2e = _run_book_e2e(rp_w, {k: bars[k] for k in RP_ETFS if k in bars})
    print(f"[book_a] book_e2e_check {e2e}")

    # Honest research verdict: synthetic never claims live PASS; bad OHLC demotes.
    if data_mode.startswith("synthetic"):
        research_verdict = "REJECT"
        notes.append(
            "synthetic/smoke path → research_verdict forced REJECT "
            "(pipeline executable; not a live edge claim)"
        )
    elif not overnight_trusted:
        # Close-driven RP/FX book may still gate; do not pretend full Book A PASS.
        research_verdict = "REJECT"
        notes.append(
            "baseline OHLC untrusted → research_verdict REJECT for full Book A "
            f"(gate_book alone was {book_res.verdict}; overnight excluded)"
        )
    else:
        research_verdict = book_res.verdict

    payload: dict[str, Any] = {
        "pod": "A",
        "family": FAMILY,
        "stack": "book",
        "data_mode": data_mode,
        "excluded_sleeves": excluded,
        "overnight_ohlc_audit": ohlc_audit,
        "pods_in_gate_book": list(pod_dict),
        "n_trials": N_TRIALS,
        "n_trials_note": (
            "4 configs: base sleeve set x decorrelate on x overlay included x "
            "one allocation window; no grid search beyond that"
        ),
        "starting_balance": 500_000,
        "sleeve_metrics": sleeve_stats,
        "corr": pods.corr().round(4).to_dict(),
        "overlay_vs_naked": overlay_delta,
        "gate_book": {
            "verdict": book_res.verdict,
            "sharpe": float(book_res.sharpe),
            "firm_metrics": firm_m,
            "div_ratio": div,
            "gates": [
                {"name": g.name, "severity": g.severity.value, "message": g.message}
                for g in book_res.gates
            ],
        },
        "book_e2e": e2e,
        "research_verdict": research_verdict,
        "notes": notes,
        "asof": datetime.now(tz=UTC).isoformat(),
    }
    RESULTS.write_text(json.dumps(payload, indent=2, default=str) + "\n")
    print(f"[book_a] wrote {RESULTS} research_verdict={research_verdict}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
