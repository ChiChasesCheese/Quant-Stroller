"""TCA→cost_profile drift patrol — normalizes the calibration loop `#412` left manual.

`#412` (``quant.execution.tca``) landed per-fill three-price recording and
``write_cost_profiles`` — a one-shot backfill someone has to remember to run.
Nothing re-estimates measured cost periodically, and nothing tells anyone when
the measured cost has drifted away from the *committed*
``market_data/reference/cost_profiles.csv`` tiers (``us`` 1/3/10, ``cn``
10/20/45 bps one-way) that every research/execution gate reads.

This module closes that loop with exactly two verbs:

1. :func:`evaluate_cost_drift` — group fresh :class:`~quant.execution.tca.FillTCA`
   records by ``(market, scenario)``, re-estimate the same way `#412`'s backfill
   does (:func:`~quant.execution.tca.aggregate_fills_to_profiles`), and diff the
   result against the committed artifact.
2. :func:`run_cost_drift_patrol` — the periodic-task shape (mirrors
   ``DecayMonitor``'s daily patrol, `#436`): run the evaluation, then fan each
   report through the *optional* notify seam `#431` already built
   (``NotificationManager``/``emit_notify`` — ``notify=None`` keeps CI quiet).

REPORT-ONLY — read this twice
------------------------------
**Nothing in this module ever writes ``cost_profiles.csv``.** Changing a
committed tier changes the cost every historical research/promotion verdict
was judged against — that comparability break must go through a human,
who reviews the drift report and re-runs `#412`'s
``write_cost_profiles`` (or the ``scripts/seed_cost_profiles.py`` flow) by
hand. This module has no import of, and no call path to,
``write_cost_profiles`` — verified structurally in
``tests/execution/test_cost_drift.py::TestReportOnly``.

A second caveat inherited from `#412`'s author: the ``impact_bps`` bucket this
module diffs is filled from ``median(max(0, delay_bps))`` — a **calibration
approximation** of timing cost, not a causal market-impact estimate. Treat
every measured :class:`~quant.core.cost_model.CostScenario` here as a
*realized cost for tier-fitting*, nothing more; do not repurpose ``impact_bps``
as a causal quantity anywhere downstream of this module.

Threshold design
----------------
A single flat bps threshold cannot serve every market: ``us.stock`` central is
committed at ~2.8bps all-in while ``cn.stock`` central is ~21.1bps — the same
absolute 2bps wobble is noise on ``cn.stock`` and a full tier-jump on
``us.stock``. So drift is proportional by default
(``DEFAULT_RELATIVE_THRESHOLD`` = 25% of the committed total), floored by
``DEFAULT_ABSOLUTE_FLOOR_BPS`` (1.0bps) so a near-zero committed value (e.g.
``crypto.spot`` aggressive impact = 0) doesn't make the relative band collapse
to zero and alert on every fill. Both are constructor kwargs — configurable,
per the ticket.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from quant.core.cost_model import CostScenario, cost_profile
from quant.execution.tca import FillTCA, aggregate_fills_to_profiles
from quant.notify import Level, Notification, NotificationManager, emit_notify

#: Default proportional drift band: 25% of the committed scenario's total_bps.
DEFAULT_RELATIVE_THRESHOLD = 0.25

#: Absolute floor (bps) under the proportional band, so a near-zero committed
#: total (e.g. crypto aggressive impact=0) doesn't make any measurement "drift".
DEFAULT_ABSOLUTE_FLOOR_BPS = 1.0


@dataclass(frozen=True)
class CostDriftReport:
    """One ``(market, scenario)`` tier's measured-vs-committed comparison.

    Advisory only: nothing reads this to gate a backtest or change a verdict
    (see module docstring). ``measured`` is built the same way `#412`'s
    backfill builds it — ``fee_bps`` is carried over from the committed
    artifact (not measured), so ``diff_bps`` isolates the spread+impact
    (the actually-measurable) drift.
    """

    market: str
    scenario: str
    measured: CostScenario
    committed: CostScenario
    diff_bps: float
    threshold_bps: float
    drifted: bool
    n_fills: int

    @property
    def measured_total_bps(self) -> float:
        return self.measured.total_bps

    @property
    def committed_total_bps(self) -> float:
        return self.committed.total_bps


def evaluate_cost_drift(
    fills: Iterable[FillTCA],
    *,
    committed_path: str | Path,
    relative_threshold: float = DEFAULT_RELATIVE_THRESHOLD,
    absolute_floor_bps: float = DEFAULT_ABSOLUTE_FLOOR_BPS,
) -> list[CostDriftReport]:
    """Re-estimate cost per ``(market, scenario)`` from ``fills`` and diff vs committed.

    Read-only on ``committed_path`` — reused both as the fee-preservation source
    for :func:`~quant.execution.tca.aggregate_fills_to_profiles` (so ``diff_bps``
    isolates the measurable spread+impact drift, not a fee-schedule mismatch)
    and as the comparison baseline via :func:`~quant.core.cost_model.cost_profile`.
    Never opened for writing. Reports are sorted by ``(market, scenario)`` for
    deterministic patrol output.

    Raises the same ``ValueError`` `#412`'s aggregator raises if a fill's
    ``scenario`` isn't one of ``aggressive``/``central``/``conservative``, and
    silently skips a ``(market, scenario)`` pair absent from the committed
    artifact would be wrong — instead :func:`~quant.core.cost_model.cost_profile`
    degrades that market to its yaml fee schedule (see its docstring), so a
    genuinely unmeasured market still produces a report rather than vanishing.
    """
    fill_list = list(fills)
    measured = aggregate_fills_to_profiles(fill_list, fee_from=committed_path)

    counts: dict[tuple[str, str], int] = {}
    for f in fill_list:
        key = (f.market, f.scenario)
        counts[key] = counts.get(key, 0) + 1

    reports: list[CostDriftReport] = []
    for key in sorted(measured):
        market, scenario = key
        measured_sc = measured[key]
        committed_sc = cost_profile(market, artifact=committed_path).scenario(scenario)
        diff = measured_sc.total_bps - committed_sc.total_bps
        threshold = max(absolute_floor_bps, relative_threshold * committed_sc.total_bps)
        reports.append(
            CostDriftReport(
                market=market,
                scenario=scenario,
                measured=measured_sc,
                committed=committed_sc,
                diff_bps=diff,
                threshold_bps=threshold,
                drifted=abs(diff) > threshold,
                n_fills=counts[key],
            )
        )
    return reports


def cost_drift_notification(report: CostDriftReport) -> Notification:
    """Map one :class:`CostDriftReport` to a :class:`~quant.notify.Notification`.

    ``level`` is WARN on drift / INFO otherwise — never ERROR: this patrol
    reports, it does not gate, so it never claims the severity of a hard
    failure. The body states the report-only caveat explicitly so the alert
    text alone (Slack/webhook/console) can't be misread as "tier changed"."""
    status = "DRIFT" if report.drifted else "OK"
    title = f"{status} — {report.market}/{report.scenario} cost tier"
    body = (
        f"measured {report.measured_total_bps:.2f}bps vs committed "
        f"{report.committed_total_bps:.2f}bps (delta {report.diff_bps:+.2f}bps, "
        f"threshold +/-{report.threshold_bps:.2f}bps, n={report.n_fills} fills) — "
        "REPORT ONLY: cost_profiles.csv is unchanged and no verdict is affected; "
        "a human must review and re-run write_cost_profiles to update the committed tier."
    )
    return Notification(
        kind="cost_drift",
        title=title,
        body=body,
        level=Level.WARN if report.drifted else Level.INFO,
        data={
            "market": report.market,
            "scenario": report.scenario,
            "measured_total_bps": report.measured_total_bps,
            "committed_total_bps": report.committed_total_bps,
            "diff_bps": report.diff_bps,
            "threshold_bps": report.threshold_bps,
            "drifted": report.drifted,
            "n_fills": report.n_fills,
            "report_only": True,
        },
    )


def run_cost_drift_patrol(
    fills: Iterable[FillTCA],
    *,
    committed_path: str | Path,
    notify: NotificationManager | None = None,
    relative_threshold: float = DEFAULT_RELATIVE_THRESHOLD,
    absolute_floor_bps: float = DEFAULT_ABSOLUTE_FLOOR_BPS,
) -> list[CostDriftReport]:
    """The periodic-task entry point (mirrors ``DecayMonitor``'s daily patrol, `#436`).

    Callers assemble ``fills`` the same way `#436`'s ``evaluate_promoted_decay``
    expects callers to assemble ``BookDecayInput`` — this module doesn't reach
    into a ``DataSource``/ledger itself (e.g. concatenate
    ``TrackResult.fills`` across the promoted books' latest PaperTrack replay).
    ``notify`` defaults to ``None`` (the `#431` optional seam) so CI stays quiet;
    pass a :class:`~quant.notify.NotificationManager` (console/file/webhook) to
    wire the patrol into ``research/ops/*.jsonl`` or a webhook.

    Report-only: this function only reads ``committed_path`` (via
    :func:`evaluate_cost_drift`) and only *sends* notifications — it never
    writes ``cost_profiles.csv`` and never changes any promotion/backtest
    verdict."""
    reports = evaluate_cost_drift(
        fills,
        committed_path=committed_path,
        relative_threshold=relative_threshold,
        absolute_floor_bps=absolute_floor_bps,
    )
    for report in reports:
        emit_notify(notify, cost_drift_notification(report))
    return reports
