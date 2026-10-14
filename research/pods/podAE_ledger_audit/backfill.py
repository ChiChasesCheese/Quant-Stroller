"""Write charge-only ledger rows for documented searches that never reached canonical (qs-2ytu.17).

Charter exemption: this pod runs 0 alpha trials. It writes no backtest. Each row records how
many trials a search ran, according to its committed write-up, and nothing else. See
:func:`quant.experiment.ledger.record_charge_only` for what such a row may and may not carry.

Charge rule (applied per family spelling, the unit ``family_history`` reads):

    charge = max(the pod's documented / pre-registered n_trials,
                 distinct configurations its committed eval script ran through run_experiment)

* A 2x-cost rerun of the same configuration is not a new trial.
* A control arm is a trial. The ledger charges controls (``ARMS`` in ledger.py).
* A second universe is a trial (podJ's hs300 run).
* The larger number wins. Charging too much shows up as REJECTs and gets investigated;
  charging too little shows up as nothing.

Usage::

    uv run python research/pods/podAE_ledger_audit/backfill.py               # -> HERE/ledger
    uv run python research/pods/podAE_ledger_audit/backfill.py --ledger DIR  # any scratch dir
    uv run python research/pods/podAE_ledger_audit/backfill.py --report ~/.quant/ledger
        # charge before -> after per family against a canonical ledger; writes nothing
    uv run python research/pods/podAE_ledger_audit/backfill.py --manifest   # refresh the JSON

The PM promotes the scratch rows with ``promote_scratch`` (see README.md, "PM action list").
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from pathlib import Path

import pandas as pd

from quant.experiment.family_aliases import canonical_family, names_for_family
from quant.experiment.ledger import (
    LedgerRoot,
    _cumulative_trials,
    load_ledger,
    record_charge_only,
)

HERE = Path(__file__).resolve().parent
SOURCE_SCRIPT = "research/pods/podAE_ledger_audit/backfill.py"
MANIFEST = HERE / "charge_backfill.json"


@dataclass(frozen=True)
class Charge:
    """One charge-only row: a search that happened, by the count its own write-up gives."""

    exp_id: str
    family: str
    n_trials: int
    documented: int  # what the write-up states for this spelling
    distinct_configs: int  # what the committed eval script actually ran (0 = no script left)
    provenance: str
    note: str
    arm: str = "strategy"
    stack: str = "alpha"
    market: str | None = "cn.stock"


_IPO_DOCS = (
    "research/rejected/post_ipo_first_month.md; docs/ideas/post-ipo-first-month.md; "
    "rows lost: written to a scratch research/ledger in an ephemeral cloud container"
)

CHARGES: tuple[Charge, ...] = (
    # ---- ipo_first_month (+ v2/v3 registered aliases): 20 + 12 + 4 = 36, doc-stated ----
    Charge(
        "backfill_ipo_first_month_r1",
        "ipo_first_month",
        20,
        20,
        20,
        f"{_IPO_DOCS}; research/ipo_first_month_e2e.py grid 5 scores x 2 directions x 2 thresholds",
        "round 1 single-factor sweep",
        market="us.stock",
    ),
    Charge(
        "backfill_ipo_first_month_naive",
        "ipo_first_month_naive",
        1,
        1,
        1,
        f"{_IPO_DOCS}; research/ipo_first_month_e2e.py naive_cohort benchmark",
        "buy-every-listing benchmark arm",
        arm="control",
        market="us.stock",
    ),
    Charge(
        "backfill_ipo_first_month_v2",
        "ipo_first_month_v2",
        12,
        12,
        12,
        f"{_IPO_DOCS}; research/ipo_first_month_model_e2e.py grid 3 combiners x 2 sizings x 2 hedges",
        "round 2 model combination; includes the 4 degenerate ridge arms (charged, not results)",
        market="us.stock",
    ),
    Charge(
        "backfill_ipo_first_month_v3",
        "ipo_first_month_v3",
        4,
        4,
        4,
        f"{_IPO_DOCS}; research/ipo_first_month_model_e2e.py --repair-ridge",
        "round 2 ridge repair",
        market="us.stock",
    ),
    # ---- podA: CN option VRP overlay ----
    Charge(
        "backfill_podA_cn_vrp_overlay",
        "cn_vrp_overlay",
        6,
        6,
        2,
        "research/rejected/cn_vrp_overlay.md (n_trials pre-registered 6); "
        "docs/ideas/cn-option-vrp-overlay.md; research/pods/podA_cn_vrp/eval.py",
        "overlay + buy-hold control; the 2x-cost rerun is the same config",
        stack="overlay",
    ),
    # ---- podD: margin flow, three family spellings as the eval script wrote them ----
    Charge(
        "backfill_podD_margin_flow_long",
        "margin_flow_long",
        5,
        5,
        5,
        "research/rejected/margin_flow.md (n_trials pre-registered 5); docs/ideas/cn-margin-flow.md; "
        "research/pods/podD_margin_flow/eval.py lookback {3,5,10} x frac 0.2 + frac {0.1,0.3}",
        "residual long-only headline + stability sweep",
    ),
    Charge(
        "backfill_podD_margin_flow_naked_long",
        "margin_flow_naked_long",
        1,
        0,
        1,
        "research/pods/podD_margin_flow/eval.py naked (un-residualised) long arm; "
        "research/rejected/margin_flow.md raw arm -0.22",
        "raw-factor arm, not inside the pre-registered 5",
    ),
    Charge(
        "backfill_podD_margin_flow_ls",
        "margin_flow_ls",
        1,
        0,
        1,
        "research/pods/podD_margin_flow/eval.py dollar-neutral research arm",
        "long-short isolator, not inside the pre-registered 5",
    ),
    # ---- podE: billboard (dragon-tiger) informed flow ----
    Charge(
        "backfill_podE_billboard_flow",
        "billboard_flow",
        7,
        4,
        7,
        "research/rejected/billboard_flow.md (n_trials pre-registered 4); "
        "docs/ideas/cn-dragon-tiger-flow.md; research/pods/podE_billboard_flow/eval.py "
        "raw long + residual grid (3,.2)(5,.2)(5,.3)(10,.2) + raw long-short + bench",
        "eval ran 7 distinct configs; the doc's pre-registered 4 counts the grid only",
    ),
    # ---- earnings pre-announcement: podF (v1) -> podF2 (v2) -> podL (tail), one direction ----
    Charge(
        "backfill_podF_earnings_preannouncement",
        "earnings_preannouncement",
        5,
        5,
        5,
        "research/rejected/earnings_preannouncement.md (n_trials pre-registered 5); "
        "docs/ideas/cn-earnings-preannouncement.md; research/pods/podF_preannounce_drift/eval.py",
        "v1 parameter grid (frac, stale) x 5",
    ),
    Charge(
        "backfill_podF2_earnings_preannounce_neutral",
        "earnings_preannounce_neutral",
        15,
        15,
        15,
        "research/pods/podF2_preannounce_neutral/eval.py N_TRIALS=15 (5 arms x 3 fracs); "
        "research/pods/podL_preannounce_tail/results_cn_preannounce.json trial_accounting",
        "v2 beta-neutral ablation",
    ),
    Charge(
        "backfill_podL_earnings_preannounce_neutral",
        "earnings_preannounce_neutral",
        21,
        21,
        21,
        "research/pods/podL_preannounce_tail/results_cn_preannounce.json "
        "(n_trials_new_this_round 21 = 7 arms x 3 fracs; cumulative 41 incl. podF 5 + podF2 15)",
        "v3 tail-risk layers",
    ),
    # ---- podJ: CN opening call auction ----
    Charge(
        "backfill_podJ_cn_call_auction_zz1000",
        "cn_call_auction",
        26,
        26,
        26,
        "research/pods/podJ_call_auction/results_zz1000.json (n_trials 26); "
        "research/pods/podJ_call_auction/README.md; docs/ideas/cn-call-auction.md",
        "zz1000 run: cost frontier 12 + 4 arms x 3 fracs + 2 robustness",
    ),
    Charge(
        "backfill_podJ_cn_call_auction_hs300",
        "cn_call_auction",
        26,
        0,
        26,
        "docs/ideas/cn-call-auction.md:56 cites the hs300 grid (break-even 32.2 bps); "
        "research/pods/podJ_call_auction/README.md runs eval.py --universe hs300 and says "
        "family_history charges it again; no receipt file was committed",
        "second universe (liquidity control); evidenced by the doc only, see README",
    ),
    # ---- podK: CN futures exchange-member positioning ----
    Charge(
        "backfill_podK_cn_futures_member",
        "cn_futures_member",
        7,
        7,
        7,
        "research/pods/podK_futures_member/results_cn_futures.json; eval.py N_NEW_TRIALS = "
        "3 (net-tilt smooth grid) + 3 (flow-change) + 1 (carry+member); "
        "docs/ideas/cn-futures-member-flow.md",
        "member arms only; the carry arm is in cn_fut_carry's 15 (podU README trial table)",
        market=None,
    ),
    Charge(
        "backfill_podK_cn_fut_tsmom_control",
        "cn_fut_tsmom_control",
        1,
        1,
        1,
        "research/pods/podK_futures_member/results_cn_futures.json ts_momentum_control arm",
        "time-series momentum control arm",
        arm="control",
        market=None,
    ),
)


def write(root: LedgerRoot) -> list[Path]:
    """Write every charge-only row into ``root`` (a scratch ledger). Idempotent by exp_id."""
    return [
        record_charge_only(
            exp_id=c.exp_id,
            family=c.family,
            n_trials=c.n_trials,
            provenance=c.provenance,
            source_script=SOURCE_SCRIPT,
            root=root,
            note=c.note,
            arm=c.arm,
            stack=c.stack,
            market=c.market,
        )
        for c in CHARGES
    ]


def charge_table(canonical: pd.DataFrame, backfill: pd.DataFrame) -> pd.DataFrame:
    """Per research direction: the cumulative charge in ``canonical`` before and after the rows.

    Uses ``_cumulative_trials`` over every registered spelling, which is the number
    ``family_history`` reports. Rows already in canonical (same exp_id) are not counted twice,
    which matches ``promote_scratch`` skipping an existing file."""
    out = []
    fams = sorted({canonical_family(c.family) for c in CHARGES})
    known = set(canonical.get("exp_id", pd.Series(dtype=str)).astype(str))
    added = backfill[~backfill["exp_id"].astype(str).isin(known)]
    after_all = pd.concat([canonical, added], ignore_index=True) if len(added) else canonical
    for fam in fams:
        names = names_for_family(fam)

        def rows(df: pd.DataFrame, names: frozenset[str] = names) -> pd.DataFrame:
            return df[df["family"].isin(names)] if "family" in df.columns else df.iloc[:0]

        out.append(
            {
                "direction": fam,
                "spellings": ",".join(sorted(names)),
                "rows_before": len(rows(canonical)),
                "charge_before": _cumulative_trials(rows(canonical)),
                "rows_after": len(rows(after_all)),
                "charge_after": _cumulative_trials(rows(after_all)),
            }
        )
    return pd.DataFrame(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ledger", type=Path, default=HERE / "ledger", help="scratch ledger dir")
    ap.add_argument("--report", type=Path, default=None, help="canonical ledger to diff against")
    ap.add_argument("--manifest", action="store_true", help=f"rewrite {MANIFEST.name}")
    args = ap.parse_args()

    if args.manifest:
        payload = {
            "ticket": "qs-2ytu.17",
            "alpha_trials": 0,
            "rule": "charge = max(documented, distinct configs run); 2x-cost rerun not a trial",
            "rows": [asdict(c) for c in CHARGES],
        }
        MANIFEST.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
        print(f"wrote {MANIFEST}")
        return
    if args.report is not None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            write(LedgerRoot.scratch(tmp))
            backfill = load_ledger(LedgerRoot.scratch(tmp))
        canonical = load_ledger(LedgerRoot(args.report.expanduser(), "canonical"))
        print(charge_table(canonical, backfill).to_string(index=False))
        return
    paths = write(LedgerRoot.scratch(args.ledger))
    print(f"{len(paths)} charge-only rows -> {args.ledger}")


if __name__ == "__main__":
    main()
