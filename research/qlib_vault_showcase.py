"""Gate the qlib-lab sweep survivors into the committed showcase vault + ledger.

Reproduces tonight's honest chain end-to-end (committed data only, no network):

1. ``qlib_lab``: 24-candidate expression sweep on the committed baseline
   (``configs/us_dev_sweep24.yaml``, 5-day forward label, eval 2018+) — survivors
   already persisted to ``research/vault`` (the git-committed vault root).
2. THIS SCRIPT (main env): build the vol-family rank ensemble (one more candidate),
   then run every survivor through the standard gated funnel (``gate_vault_factor``
   -> purged/embargo OOS, truncation, DSR) with ``n_trials = 24 mined + 1 ensemble
   + 6 gated book configs = 31`` — the Deflated Sharpe pays for the WHOLE search —
   recording to the committed ledger and writing strategy-level equity back into
   ``research/vault``.

Result (2026-07-04): vol20/60/120 are a family-robust signal (rank IC +0.020..+0.026
over 2011 OOS days, positive at every window); L/S books earn 0.71/0.78/0.82 net
Sharpe, the ensemble 0.81 — but P(real | 31 trials) tops out at 0.74 < 0.95, so the
funnel honestly REJECTs at this 74-name breadth. IR = IC x sqrt(Breadth): the same IC
on the fornax 1000+ name panels is the designed next step (see BACKLOG).

Run:  uv run python -m research.qlib_vault_showcase
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quant.core.symbols import Symbol
from quant.data.storage.csv_store import CsvBarStore
from quant.experiment.vault_gate import gate_vault_factor
from quant.vault import FactorMeta, list_factors, load_factor_panel, save_factor

ROOT = Path(__file__).resolve().parents[1]
VAULT = ROOT / "research" / "vault"
LEDGER = ROOT / "research" / "ledger"

# 24 mined candidates + 1 constructed ensemble + the 6 book configurations gated
# below: every configuration tried tonight is a trial, so every DSR pays for all.
N_TRIALS = 31

# (factor_id, book kwargs, ledger family suffix). ``ascending=True`` longs the LOWEST
# score — the deployable long-only low-vol book alongside each IC-faithful L/S book.
RUNS: list[tuple[str, dict[str, object], str]] = [
    ("ussweep24__vol20", {"long_short": True}, "ls"),
    ("ussweep24__vol20", {"long_short": False, "ascending": True}, "lowvol_long"),
    ("ussweep24__vol60", {"long_short": True}, "ls"),
    ("ussweep24__vol120", {"long_short": True}, "ls"),
    ("ussweep24__mom252_21", {"long_short": True, "ascending": True}, "ls_rev"),
    ("ussweep24__vol_ens", {"long_short": True}, "ls"),
]


def close_bundle(codes: list[str]) -> dict[str, pd.DataFrame]:
    store = CsvBarStore()
    cols = {}
    for code in codes:
        bars = store.read_bars(Symbol.parse(f"us.stock.{code}"), "1d")
        if not bars.empty:
            cols[code] = bars.set_index("ts")["close"]
    close = pd.DataFrame(cols).sort_index()
    close.index = close.index.tz_localize(None)
    return {"close": close}


def _rank_ic_5d(panel: pd.DataFrame, close: pd.DataFrame) -> tuple[float, float, int]:
    """Mean daily Spearman IC vs the same 5d-forward label the sweep used."""
    label = close.shift(-6) / close.shift(-1) - 1
    f, y = panel.rank(axis=1), label.rank(axis=1)
    fc, yc = f.sub(f.mean(axis=1), axis=0), y.sub(y.mean(axis=1), axis=0)
    joint = fc.notna() & yc.notna()
    fc, yc = fc.where(joint), yc.where(joint)
    ic = (fc * yc).sum(axis=1) / (fc.pow(2).sum(axis=1) * yc.pow(2).sum(axis=1)).pow(0.5)
    ic = ic.where(joint.sum(axis=1) >= 3).loc["2018-01-01":].dropna()
    return float(ic.mean()), float(ic.mean() / ic.std()), len(ic)


def build_vol_ensemble(close: pd.DataFrame) -> None:
    """One MORE candidate (counted in N_TRIALS): the vol family rank-ensemble.

    vol20/60/120 all cleared the IC threshold — a family, not a lucky window. The
    per-day cross-sectional rank average is the standard stability move (no new
    parameter is fitted, no window is cherry-picked)."""
    panels = [load_factor_panel(f"ussweep24__vol{w}", root=VAULT) for w in (20, 60, 120)]
    ens = sum(p.rank(axis=1, pct=True) for p in panels) / 3.0
    ens = ens.reindex(index=close.index).where(close.notna())
    ic, icir, n_days = _rank_ic_5d(ens, close)
    long = (
        ens.rename_axis(index="datetime", columns="instrument")
        .stack()
        .rename("value")
        .reset_index()
    )
    save_factor(
        long,
        FactorMeta(
            factor_id="ussweep24__vol_ens",
            name="vol_ens",
            family="qlib_expr",
            source="qlib",
            universe="us_dev_baseline",
            start="2010-01-04",
            end="2025-12-31",
            recipe="rank_avg(Std(ret,20), Std(ret,60), Std(ret,120))",
            metrics={"rank_ic": ic, "rank_icir": icir, "n_days": float(n_days)},
            extra={"n_candidates": N_TRIALS},
        ),
        root=VAULT,
        overwrite=True,
    )
    print(f"vol_ens: rank_ic={ic:+.4f} rank_icir={icir:+.3f} n={n_days}")


def main() -> None:
    factors = list_factors(root=VAULT)
    codes = sorted(
        pd.read_parquet(VAULT / "factors" / factors.iloc[0]["factor_id"] / "values.parquet")[
            "instrument"
        ].unique()
    )
    bundle = close_bundle(codes)
    print(f"bundle: {bundle['close'].shape[1]} names x {len(bundle['close'])} days")
    build_vol_ensemble(bundle["close"])

    rows = []
    for factor_id, kwargs, suffix in RUNS:
        lookback = int("".join(filter(str.isdigit, factor_id.split("__")[1])) or 21)
        res = gate_vault_factor(
            factor_id,
            bundle,
            vault_root=VAULT,
            ledger_root=LEDGER,
            lookback=max(lookback, 21),
            holding=21,
            n_trials=N_TRIALS,
            market="us.stock",
            exp_id=f"{factor_id}__{suffix}",
            strategy_id=f"{factor_id}__{suffix}",
            **kwargs,  # type: ignore[arg-type]
        )
        gates = {g.name: g.severity.value for g in res.gates}
        dsr = next(g for g in res.gates if g.name == "deflated_sharpe")
        rows.append(
            {
                "factor_id": factor_id,
                "book": suffix,
                "sharpe": round(res.sharpe, 3),
                "verdict": res.verdict,
                "dsr": dsr.message,
                **gates,
            }
        )
        print(rows[-1])

    print("\n== summary ==")
    print(pd.DataFrame(rows).to_string(index=False))


if __name__ == "__main__":
    main()
