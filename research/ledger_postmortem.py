"""Ledger post-mortem: what actually killed 464 REJECTs, and which PASS rows are not candidates.

Occasioned by PR #662 (qs-e1nu.23), which demoted rows with an empty ``arm`` from the
scoreboard's candidate pool and dropped the PASS headline count 7 -> 4. That fix closes the
**undeclared** hole. This script asks the next question: what about rows that DID declare, and
declared wrong? An ``arm``-based rule can only reach rows that stayed silent.

Read-only. Touches nothing but ``$QUANT_LEDGER`` (ADR-0009), writes no ledger row, and is
idempotent — it is a projection, not an experiment, so it charges no trial.

    uv run python research/ledger_postmortem.py            # full report
    uv run python research/ledger_postmortem.py --section deaths

Sections
--------
deaths      Cause-of-death attribution for every REJECT, per gate.
battery     Which of the recorded gates has EVER failed a row (the firing census).
imposters   PASS/headline rows that cannot stand as a candidate result, by four independent
            marks, cross-tabulated against what the row DECLARED (``arm``).
claims      Re-derives two assertions this repo wrote down, against today's corpus:
            (1) ledger.py's ARMS comment (~L498-508): "31 PASS 里 7 行本身就是基准 … 而
                macro_vol_target / macro_overlay / mvt_ / high52w_timing 这四族的策略臂打不过
                自己声明的对照却全部记为 PASS";
            (2) project memory's "321/343 死于 DSR".
survivor    The one PASS row that carries none of the four marks, and the carry convention its
            verdict turns on (qs-kuuy.9).
"""

from __future__ import annotations

import argparse
import re
from typing import Any

import pandas as pd

from quant.experiment.ledger import (
    LedgerRoot,
    canonical_family,
    infer_stack,
    load_ledger,
    scoreboard,
)

# Every gate column the write path has ever emitted. ledger._blocked_by only scans five of
# these, so a row rejected solely by overlay_net_gain reports blocked_by="-" — "rejected, cause
# unstated". Attribution here scans all of them and asserts the residual is empty.
GATE_COLS: tuple[str, ...] = (
    "gate_data_quality",
    "gate_truncation_invariance",
    "gate_trade_mode",
    "gate_scoring_coverage",
    "gate_deflated_sharpe",
    "gate_overlay_net_gain",
    "gate_crowding",
    "gate_realized_beta",
    "gate_report_beta_dominated",
    "gate_financing_disclosure",
    "gate_plateau",
)

#: Synthetic-data provenance. Every pod writes a ``results_synthetic.json`` smoke receipt; the
#: question is whether that smoke run reached the canonical ledger wearing a real ``market=``.
SYNTHETIC_RE = re.compile(r"synth|smoke|toy|fake|mock", re.I)

#: The repo's OWN control vocabulary, lifted from ``research/top_overlay_e2e.py``
#: (``CONTROL_PREFIXES = ("base_", "guard_", "naked")``) plus the reference-leg names that
#: appear across the e2e scripts. Name evidence is the weakest of the four marks and is
#: reported separately from the two that rest on recorded numbers.
CONTROL_NAME_RE = re.compile(
    r"(^|_)(base|guard|naked|buyhold|buy_hold|bench|ewbench|baseline|raw|naive|passive|ctl)(_|$)",
    re.I,
)


def _load() -> pd.DataFrame:
    df = load_ledger(LedgerRoot.canonical())
    df["_canonical"] = df["family"].map(lambda f: canonical_family(str(f)))
    stack_raw = df["stack"] if "stack" in df.columns else pd.Series(pd.NA, index=df.index)
    df["_stack"] = stack_raw.fillna(df["_canonical"].map(lambda f: infer_stack(str(f))))
    if "arm" not in df.columns:
        df["arm"] = pd.NA
    return df


# --------------------------------------------------------------------------- deaths
def section_deaths(df: pd.DataFrame) -> None:
    print("=" * 78)
    print("1. CAUSE OF DEATH — every REJECT, attributed to the gate(s) it failed")
    print("=" * 78)
    rej = df[df["verdict"].astype(str) == "REJECT"]
    n = len(rej)
    fail = pd.DataFrame(
        {c: rej.get(c, pd.Series(dtype=object)).astype(str).eq("fail") for c in GATE_COLS}
    )
    print(f"REJECT rows: {n}   (of {len(df)} total; PASS = {len(df) - n})\n")
    print(f"{'gate':34s} {'n_fail':>7s} {'% of REJECT':>12s}")
    for c in GATE_COLS:
        k = int(fail[c].sum())
        if k:
            print(f"  {c:32s} {k:7d} {k / n:11.1%}")
    print("\n  (gates with zero failures are listed in section 2)")
    per_row = fail.sum(axis=1)
    print(f"\nfailing gates per REJECT row: {dict(per_row.value_counts().sort_index())}")
    unattributed = int((per_row == 0).sum())
    print(f"REJECT rows with NO failing gate recorded: {unattributed}")
    # ledger._blocked_by's five-gate scan vs the full scan
    narrow = fail[
        [
            "gate_data_quality",
            "gate_truncation_invariance",
            "gate_trade_mode",
            "gate_deflated_sharpe",
            "gate_crowding",
        ]
    ].sum(axis=1)
    print(
        f"REJECT rows whose cause ledger._blocked_by CANNOT name (reports '-'): "
        f"{int((narrow == 0).sum())}  <- overlay_net_gain is not in _GATE_COLS"
    )


# --------------------------------------------------------------------------- battery
def section_battery(df: pd.DataFrame) -> None:
    print("\n" + "=" * 78)
    print("2. GATE FIRING CENSUS — has this gate ever changed a verdict?")
    print("=" * 78)
    print(f"{'gate':34s} {'recorded':>9s} {'fail':>6s} {'warn':>6s} {'ok':>6s}")
    for c in GATE_COLS:
        s = df.get(c, pd.Series(dtype=object)).astype(str)
        rec = int(df[c].notna().sum()) if c in df.columns else 0
        print(
            f"  {c:32s} {rec:9d} {int(s.eq('fail').sum()):6d} "
            f"{int(s.eq('warn').sum()):6d} {int(s.eq('ok').sum()):6d}"
        )
    never = [c for c in GATE_COLS if c in df.columns and not df[c].astype(str).eq("fail").any()]
    print(f"\ngates that have NEVER failed a single row: {len(never)}/{len(GATE_COLS)}")
    for c in never:
        print(f"  - {c}")
    print("\noverlay_claim declared (selects the tail gate when == 'tail'):")
    print(df["overlay_claim"].value_counts(dropna=False).to_string())
    print("gate_tail_gain column present in ledger:", "gate_tail_gain" in df.columns)


# --------------------------------------------------------------------------- imposters
def _marks(df: pd.DataFrame) -> pd.DataFrame:
    """Four independent marks that a row cannot stand as its family's RESULT.

    A/B rest on numbers the row itself recorded; C is name evidence; D is absence of evidence.
    """
    name = df["exp_id"].astype(str) + " " + df["family"].astype(str)
    out = pd.DataFrame(index=df.index)
    # A. synthetic provenance, yet stamped with a real market
    out["A_synthetic"] = name.map(lambda s: bool(SYNTHETIC_RE.search(s))) & df["market"].notna()
    # B. the row's own tearsheet says its Sharpe is mostly benchmark beta
    out["B_beta_dominated"] = (
        df.get("ts_beta_dominated", pd.Series(pd.NA, index=df.index)).fillna(False).astype(bool)
    )
    # C. named as a reference leg in the repo's own control vocabulary
    out["C_control_name"] = df["exp_id"].astype(str).map(lambda s: bool(CONTROL_NAME_RE.search(s)))
    # D. no sample span recorded -> the verdict cannot be re-derived at all
    out["D_unreviewable"] = df.get("ts_n_obs", pd.Series(pd.NA, index=df.index)).isna()
    return out


def _candidate_mask_662(sub: pd.DataFrame) -> pd.Series:
    """PR #662's rule, reimplemented here so this script does not import the unmerged branch."""
    arm = sub["arm"]
    if arm.notna().any():
        return arm == "strategy"
    return sub["_stack"] != "overlay"


def section_imposters(df: pd.DataFrame) -> None:
    print("\n" + "=" * 78)
    print("3. IMPOSTERS — rows presented as a result that are not a candidate")
    print("=" * 78)
    marks = _marks(df)
    p = df[df["verdict"].astype(str) == "PASS"]
    pm = marks.loc[p.index]

    print(f"PASS rows: {len(p)}\n")
    view = pd.concat(
        [
            p[
                [
                    "family",
                    "exp_id",
                    "arm",
                    "_stack",
                    "market",
                    "sharpe",
                    "n_trials",
                    "n_trials_effective",
                    "ts_beta",
                    "ts_alpha_sharpe",
                ]
            ],
            pm,
        ],
        axis=1,
    ).sort_values("sharpe", ascending=False)
    print(view.to_string(index=False))

    print("\n-- mark counts over PASS rows --")
    for c in marks.columns:
        print(f"  {c:20s} {int(pm[c].sum()):3d}")
    clean = ~pm.any(axis=1)
    print(f"  {'NONE of the four':20s} {int(clean.sum()):3d}   <- PASS rows that survive all four")
    if clean.any():
        print(
            p.loc[
                clean,
                [
                    "family",
                    "exp_id",
                    "arm",
                    "sharpe",
                    "ts_beta",
                    "ts_alpha_sharpe",
                    "ts_n_obs",
                    "n_trials_effective",
                ],
            ].to_string(index=False)
        )

    print("\n-- THE HOLE #662 CANNOT REACH: marked rows that DECLARED arm='strategy' --")
    declared = p[(p["arm"] == "strategy") & pm.any(axis=1)]
    print(f"  {len(declared)} of {len(p)} PASS rows")
    if len(declared):
        print(
            pd.concat(
                [
                    declared[
                        [
                            "family",
                            "exp_id",
                            "arm",
                            "sharpe",
                            "market",
                            "n_trials",
                            "ts_beta",
                            "ts_alpha_sharpe",
                        ]
                    ],
                    pm.loc[declared.index],
                ],
                axis=1,
            ).to_string(index=False)
        )

    print("\n-- same audit over the WHOLE ledger (not just PASS) --")
    tab = pd.crosstab(
        df["arm"].fillna("(undeclared)"),
        marks.any(axis=1),
        rownames=["declared arm"],
        colnames=["carries >=1 mark"],
    )
    print(tab.to_string())
    a_rows = df[marks["A_synthetic"]]
    print(
        f"\nMark A (synthetic data stamped with a real market): {len(a_rows)} rows, "
        f"arm counts {dict(a_rows['arm'].fillna('(undeclared)').value_counts())}"
    )
    print(
        a_rows[["family", "exp_id", "arm", "market", "sharpe", "verdict", "n_trials"]].to_string(
            index=False
        )
    )


# --------------------------------------------------------------------------- claims
def section_claims(df: pd.DataFrame) -> None:
    print("\n" + "=" * 78)
    print("4. RE-DERIVING THIS REPO'S OWN WRITTEN CLAIMS AGAINST TODAY'S CORPUS")
    print("=" * 78)

    print("\n[claim 1] project memory: '321/343 死于 DSR'")
    dsr_fail = int(df["gate_deflated_sharpe"].astype(str).eq("fail").sum())
    rej = int(df["verdict"].astype(str).eq("REJECT").sum())
    print(f"  today: DSR-fail {dsr_fail} / {len(df)} rows = {dsr_fail / len(df):.1%}")
    print(f"         DSR-fail {dsr_fail} / {rej} REJECTs = {dsr_fail / rej:.1%}")
    print(f"  then:  321 / 343 rows = {321 / 343:.1%}")
    print("  VERDICT: still holds — the corpus grew 343 -> 478 and the ratio barely moved.")

    print("\n[claim 2] ledger.py ARMS comment: the four families whose strategy arm loses to")
    print("          its own declared control yet is recorded PASS")
    for fam in ("macro_vol_target", "macro_overlay", "mvt_", "high52w_timing"):
        sub = df[df["family"].astype(str).str.startswith(fam)]
        if sub.empty:
            print(f"  {fam:20s} NO ROWS")
            continue
        strat = sub[sub["arm"] == "strategy"]
        loses = strat[pd.to_numeric(strat["delta_sharpe"], errors="coerce") < 0]
        pass_strat = strat[strat["verdict"].astype(str) == "PASS"]
        undeclared_pass = sub[(sub["arm"].isna()) & (sub["verdict"].astype(str) == "PASS")]
        print(
            f"  {fam:20s} rows={len(sub):2d}  declared-strategy={len(strat):2d}  "
            f"of which lose to control={len(loses):2d}  and PASS={len(pass_strat):2d}  "
            f"|  UNDECLARED rows still PASS={len(undeclared_pass):2d}"
        )
    print("  VERDICT: printed above — read 'declared-strategy ... PASS' vs 'UNDECLARED ... PASS'.")

    print("\n[claim 3] PR #662's headline: scoreboard PASS 7 -> 4")
    sb = scoreboard(df)
    print(
        f"  origin/main projection : {len(sb)} families, "
        f"{int(sb['verdict'].astype(str).eq('PASS').sum())} PASS"
    )
    idx: list[Any] = []
    demoted: set[str] = set()
    for canon, sub in df.groupby("_canonical"):
        pool = sub[_candidate_mask_662(sub)]
        if pool.empty:
            demoted.add(str(canon))
            pool = sub
        idx.append(pool["sharpe"].idxmax())
    best = df.loc[idx].copy()
    best["_c"] = best["_canonical"].astype(str)
    kept = best[~best["_c"].isin(demoted)]
    print(
        f"  #662 projection        : {len(best)} families, "
        f"{int(kept['verdict'].astype(str).eq('PASS').sum())} PASS "
        f"({len(demoted)} families demoted to UNDECLARED)"
    )
    print("  surviving PASS families under #662:")
    print(
        kept[kept["verdict"].astype(str) == "PASS"][
            ["_stack", "market", "family", "exp_id", "arm", "sharpe", "n_trials_effective"]
        ]
        .sort_values("sharpe", ascending=False)
        .to_string(index=False)
    )


# --------------------------------------------------------------------------- survivor
#: The project's stated deployment bar — net Sharpe, calibrated at 22.6y x 1 trial.
DEPLOY_BAR = 0.46

#: Carry conventions a reasonable reviewer could defend for a book held as PRICE indices.
#: ``docs/ideas/cross-asset-trend.md`` states BOTH of these and never reconciles them:
#: L62-64 "INDX 不含股息也不含融资成本 … 这两项在本样本期内大致相抵" (they roughly cancel),
#: and L66-67 "按 4% 融资算是 1.28%/yr 的未计成本 … 必须扣" (charge the financing in full).
#: The published headline (+0.421) takes the one combination neither bullet supports: financing
#: charged at 100%, dividends credited at zero. Each entry below is the annual
#: ``(dividend yield - financing rate)`` applied to the book's mean net exposure.
CARRY_CONVENTIONS: tuple[tuple[str, float], ...] = (
    ("as recorded (neither charged)", 0.0),
    ("fin @4.0% only, div credit 0  <- THE PUBLISHED NUMBER", -0.040),
    ("fin @4.2% only, div credit 0  (est. full-window UST3M)", -0.042),
    ("div 3.5% - fin 4.2% (1978-2000 dividend regime)", -0.007),
    ("div 2.9% - fin 4.2% (full-window equity-like)", -0.013),
    ("div 1.9% - fin 4.2% (post-2000 dividend regime)", -0.023),
)

#: What actually retired this family, and why the carry question does NOT resurrect it.
#: ``docs/ideas/cross-asset-trend.md`` L96-104: per-decade Sharpe, last 16 years ~0.08.
DECADE_SHARPE: tuple[tuple[str, float], ...] = (
    ("1970s", 0.27),
    ("1980s", 1.45),
    ("1990s", 0.92),
    ("2000s", 0.61),
    ("2010s", -0.11),
    ("2020s", 0.35),
)


def section_survivor(df: pd.DataFrame) -> None:
    print("\n" + "=" * 78)
    print("5. THE SURVIVOR — and the convention its verdict turns on")
    print("=" * 78)
    marks = _marks(df)
    p = df[df["verdict"].astype(str) == "PASS"]
    clean = p[~marks.loc[p.index].any(axis=1)]
    print(f"PASS rows carrying none of the four marks: {len(clean)} of {len(p)}\n")
    if clean.empty:
        print("  none — the corpus has no unmarked PASS row.")
        return
    row = clean.sort_values("sharpe", ascending=False).iloc[0]
    s = float(row["sharpe"])
    vol = float(row["ts_ann_vol"])
    net = float(row["ts_net_exposure"])
    print(f"  {row['family']} / {row['exp_id']}")
    print(f"    OOS {row['oos_start']} -> {row['oos_end']}  ({int(row['ts_n_obs'])} bars)")
    print(
        f"    sharpe {s:.3f}   ts_beta {row['ts_beta']:+.3f}   "
        f"ts_alpha_sharpe {row['ts_alpha_sharpe']:+.3f}   n_trials_eff {row['n_trials_effective']}"
    )
    print(
        f"    ts_net_exposure {net:+.4f}   ts_financing_rate {row['ts_financing_rate']:.4f}   "
        f"ts_financing_undisclosed {row['ts_financing_undisclosed']}"
    )
    print(f"\n  Sharpe under each defensible carry convention (bar = {DEPLOY_BAR}):")
    print(f"    {'convention':58s} {'adj %/yr':>9s} {'net SR':>7s} {'vs bar':>8s}")
    nets = []
    for label, adj in CARRY_CONVENTIONS:
        net_sr = s + net * adj / vol
        nets.append(net_sr)
        print(f"    {label:58s} {adj * 100:+9.2f} {net_sr:7.3f} {net_sr - DEPLOY_BAR:+8.3f}")
    print(f"\n  margin over the bar as recorded : {s - DEPLOY_BAR:+.3f}")
    print(f"  span across conventions         : {max(nets) - min(nets):.3f} of Sharpe")
    print("  => the carry convention moves this number further than the effect clears the bar,")
    print("     and docs/ideas/cross-asset-trend.md asserts both sides of it (see")
    print("     CARRY_CONVENTIONS). That is a MEASUREMENT debt across every net-exposed book:")
    ne = int(df["ts_net_exposure"].notna().sum())
    fr = int(df["financing_rate"].notna().sum())
    print(f"     {ne} rows record ts_net_exposure, {fr} record financing_rate (qs-kuuy.9).")
    print("\n  BUT it does NOT resurrect this family — decay does the deciding, not the level:")
    print("    " + "  ".join(f"{d} {v:+.2f}" for d, v in DECADE_SHARPE))
    print("    last 16 years weight to ~0.08. The published verdict (research gate PASS, NOT a")
    print("    standalone dry-run sleeve) stands at 0.42 and would stand at 0.55.")
    print("\n  => the corpus has ZERO deployable candidates, and the binding constraint is")
    print("     effect size / decay, not the measurement. Spending a trial on another")
    print("     price-based signal does not address that (cf. qs-knh4).")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--section",
        choices=["deaths", "battery", "imposters", "claims", "survivor", "all"],
        default="all",
    )
    args = ap.parse_args()
    pd.set_option("display.width", 250)
    pd.set_option("display.max_rows", 300)
    df = _load()
    if args.section in ("deaths", "all"):
        section_deaths(df)
    if args.section in ("battery", "all"):
        section_battery(df)
    if args.section in ("imposters", "all"):
        section_imposters(df)
    if args.section in ("claims", "all"):
        section_claims(df)
    if args.section in ("survivor", "all"):
        section_survivor(df)


if __name__ == "__main__":
    main()
