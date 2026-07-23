"""battery — the batch strategy harness: a batch of candidates → dual gate → an
UNFORGEABLE confirmed set, with the crown-jewel correctness properties made typeable
(qs-pdt5).

The N hand-written ``research/*_battery.py`` scripts each re-implement a candidate loop,
their own ``n_trials`` bookkeeping, and their own scoreboard. This module composes the
existing deep engines (``run_queue`` for the honest-batch-DSR gate, ``promote`` for the
dual gate, ``realized_beta_gate`` for the qs-d847 beta check) behind one entry, and — the
point — changes the TYPES at the seams so the three disasters the repo already suffered
become states you cannot construct, not lint rules a reviewer must catch:

- **silent DSR under-charge (qs-ctdi)**: the trials count is a branded :data:`HonestTrials`
  minted ONLY by :func:`charge_batch` from the batch size. A gate that takes ``HonestTrials``
  cannot be handed ``n_trials=1`` for a 40-candidate campaign — it is a type error.
- **unreported short-beta (qs-jms / qs-d847)**: a cross-sectional L/S result is a
  :class:`CrossSectionalResult` whose ``realized_beta`` is a REQUIRED field with no default
  and no ``None`` — a L/S Sharpe reported without its (causal) realized beta is unconstructible.
- **fabricated pass**: :class:`Confirmed` / :class:`DryRunReady` are sealed tokens minted only
  by this module's gate chain; a caller cannot build one with ``confirmed=True``.

Honest about Python's limits (say it, don't imply language-level safety):
- :class:`_Seal` is a module-private capability, not a true sealed constructor — a determined
  caller can reach ``battery._SEAL``. The teeth are (a) the runtime ``_seal is _SEAL`` check
  in every ``__post_init__`` and (b) an import-linter contract banning imports of ``_SEAL``
  (the repo already machine-enforces tier contracts) — CI-strength, not compiler-strength.
- :data:`HonestTrials` / :data:`PITVerified` are ``NewType`` — erased at runtime, mypy-only.
  The runtime seal checks are the actual enforcement; the brands are the static belt.
- ``frozen=True`` is accident-resistance, not tamper-proofing (``object.__setattr__`` bypasses).

The senior cut: brand ONLY the scalars where a wrong value silently produces a
plausible-looking result — the DSR count, the realized beta, the confirmed/ready tokens.
Everywhere else branding is ceremony a propshop erodes under deadline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Final, NewType, final

from quant.experiment.gates import GateResult
from quant.experiment.promotion import Candidate, PromotionResult, promote
from quant.vault import current_git_sha

# --------------------------------------------------------------------- the seal

_SEAL_SENTINEL = object()


@final
class _Seal:
    """Module-private mint capability. The one instance is :data:`_SEAL`; it is never
    exported. Every proof-carrying type demands it and refuses construction otherwise.
    See the module docstring on why this is CI-strength (import-linter), not
    compiler-strength."""

    __slots__ = ()

    def __init__(self, _token: object = None) -> None:
        if _token is not _SEAL_SENTINEL:
            raise TypeError(
                "_Seal cannot be instantiated; the single mint capability is battery._SEAL"
            )


_SEAL: Final = _Seal(_SEAL_SENTINEL)


# ------------------------------------------------------- branded scalars (static belt)

HonestTrials = NewType("HonestTrials", int)
"""The batch-size Deflated-Sharpe charge. Minted ONLY by :func:`charge_batch`."""

PITVerified = NewType("PITVerified", str)
"""A data-snapshot id proven lookahead-free. Minted only by a PIT verifier (deferred to a
follow-up that builds the snapshot primitive — see qs-pdt5 sub-tickets)."""


# ----------------------------------------------------------------- provenance


@final
@dataclass(frozen=True, slots=True)
class Provenance:
    """Immutable lineage stamped on every result — the 'which run produced this?' answer.
    Required positional (no default): an anonymous result is unconstructible."""

    family: str
    code_sha: str  # quant.vault.current_git_sha() at run time
    ran_at: str


# ------------------------------------------------------- realized beta (qs-d847 proof)


@final
@dataclass(frozen=True, slots=True)
class RealizedBetaReport:
    """The causal realized-beta proof — minted only by :func:`measure_realized_beta`, which
    wraps the strictly-causal ``realized_beta_gate`` (never a full-sample OLS). Carrying this
    is what makes 美元中性≠beta中性 (the qs-jms disaster) a required field, not a footnote."""

    beta: float
    window: int
    eligible: bool
    severity: str
    _seal: _Seal = field(repr=False)

    def __post_init__(self) -> None:
        if self._seal is not _SEAL:
            raise TypeError(
                "RealizedBetaReport is minted only by measure_realized_beta() "
                "(the causal beta gate) — you cannot fabricate a beta report"
            )


def measure_realized_beta(gate: GateResult) -> RealizedBetaReport:
    """Mint a :class:`RealizedBetaReport` from the causal ``realized_beta_gate`` output.
    The gate stamps the causal rolling beta into ``detail``; this is the ONLY mint, so a
    non-causal (full-sample) beta has no path into a result.

    The ``detail`` keys read here are exactly those ``quant.experiment.gates.realized_beta_gate``
    emits — ``realized_beta`` / ``window`` / ``eligible`` — so a gate handed straight from
    ``promote`` (via ``PromotionResult.research.detail["realized_beta_gate"]``) is consumed
    without any key remapping. ``.get`` defaults keep a malformed gate from crashing the mint,
    but a real gate always carries all three."""
    detail = gate.detail if isinstance(gate.detail, dict) else {}
    return RealizedBetaReport(
        beta=float(detail.get("realized_beta", float("nan"))),
        window=int(detail.get("window", 0)),
        eligible=bool(detail.get("eligible", False)),
        severity=str(getattr(gate.severity, "value", gate.severity)),
        _seal=_SEAL,
    )


# ----------------------------------------------------------------- result shapes


@final
@dataclass(frozen=True, slots=True)
class TimingResult:
    """A single-asset timing book. Structurally has NO realized-beta slot: there is no
    cross-sectional market to be neutral to, so 'missing beta' is not even sayable.

    ``promotion`` is the full DUAL-gate evidence (research AND execution), not a research-only
    ``ExperimentResult`` — a scoreboard row records what both gates said."""

    name: str
    provenance: Provenance
    honest_trials: HonestTrials
    verdict: str  # "PASS" (both gates confirmed) | "REJECT"
    promotion: PromotionResult


@final
@dataclass(frozen=True, slots=True)
class CrossSectionalResult:
    """A cross-sectional long/short book. ``realized_beta`` is REQUIRED — no default, no
    ``None``. A L/S Sharpe object without its realized beta (the qs-jms disaster) is
    unconstructible."""

    name: str
    provenance: Provenance
    honest_trials: HonestTrials
    verdict: str
    promotion: PromotionResult
    realized_beta: RealizedBetaReport  # <-- the single highest-leverage line


StrategyResult = TimingResult | CrossSectionalResult


# ----------------------------------------------------------------- confirmed token


@final
@dataclass(frozen=True, slots=True)
class Confirmed:
    """Both gates PASSED, charged honest batch trials, with provenance. Sealed: minted only
    by :func:`certify_confirmed` inside the gate chain — a caller cannot build one."""

    result: StrategyResult
    _seal: _Seal = field(repr=False)

    def __post_init__(self) -> None:
        if self._seal is not _SEAL:
            raise TypeError("Confirmed is unforgeable; only the battery gate chain mints it")

    @property
    def name(self) -> str:
        return self.result.name


def certify_confirmed(result: StrategyResult) -> Confirmed:
    """The ONLY mint of :class:`Confirmed`. Requires a PASS verdict; a cross-sectional
    result must carry its realized beta (guaranteed by the type) — so a Confirmed L/S book
    always has a causal beta on record."""
    if result.verdict != "PASS":
        raise ValueError(f"cannot confirm {result.name!r}: research verdict is {result.verdict!r}")
    return Confirmed(result=result, _seal=_SEAL)


# ----------------------------------------------------------------- batch + report


@final
@dataclass(frozen=True, slots=True)
class BatchReport:
    """The value :func:`run_batch` returns. ``confirmed`` are minted tokens, not
    constructible flags; ``honest_trials`` is what was charged to the WHOLE batch."""

    family: str
    honest_trials: HonestTrials
    scoreboard: tuple[StrategyResult, ...]
    confirmed: tuple[Confirmed, ...]

    @property
    def rejected(self) -> list[StrategyResult]:  # derived — deletion test: not stored state
        return [s for s in self.scoreboard if s.verdict == "REJECT"]


def charge_batch(
    n_candidates: int, *, direction_search: bool = False, external_search: int = 0
) -> HonestTrials:
    """The ONLY mint of :data:`HonestTrials`. The Deflated-Sharpe charge is DERIVED from the
    campaign size (x2 if the sign is searched both ways) — a caller cannot pass a trials
    count, so a 40-candidate batch can never be laundered as ``n_trials=1`` (qs-ctdi).

    ``external_search`` is an honest OVER-charge for selection that happened UPSTREAM of the
    pool: a distilled pool (e.g. 3 formulaic seeds kept from scanning 30 papers) pays for the
    whole scan, not the 3 survivors. It is a floor the derived count is ``max``'d against —
    it can only RAISE the charge, never lower it, so the anti-under-charge guarantee holds."""
    if n_candidates < 1:
        raise ValueError("an empty batch has nothing to charge DSR against")
    derived = n_candidates * (2 if direction_search else 1)
    return HonestTrials(max(derived, external_search))


# ----------------------------------------------------------------- the orchestrator


def _classify(
    result: PromotionResult, provenance: Provenance, honest: HonestTrials
) -> StrategyResult:
    """Map one dual-gate :class:`PromotionResult` to the correctly-shaped battery result.

    The realized_beta gate (propagated by ``promote`` into ``research.detail`` since qs-kuuy.1)
    decides the SHAPE: an eligible (cross-sectional L/S) book becomes a
    :class:`CrossSectionalResult` carrying a REQUIRED :class:`RealizedBetaReport`; everything
    else is a single-asset :class:`TimingResult` with no beta slot. ``verdict`` reflects the
    DUAL gate (``confirmed``), so ``certify_confirmed`` accepts exactly the confirmed books."""
    verdict = "PASS" if result.confirmed else "REJECT"
    gate = result.research.detail.get("realized_beta_gate")
    eligible = bool(
        gate is not None and isinstance(gate.detail, dict) and gate.detail.get("eligible")
    )
    if eligible and gate is not None:
        return CrossSectionalResult(
            name=result.name,
            provenance=provenance,
            honest_trials=honest,
            verdict=verdict,
            promotion=result,
            realized_beta=measure_realized_beta(gate),
        )
    return TimingResult(
        name=result.name,
        provenance=provenance,
        honest_trials=honest,
        verdict=verdict,
        promotion=result,
    )


def run_batch(
    candidates: list[Candidate],
    *,
    family: str,
    ledger_root: Any,
    direction_search: bool = False,
    **promote_kwargs: Any,
) -> BatchReport:
    """Run a batch of candidates through the dual gate and return an UNFORGEABLE report.

    The one deep entry the N hand-written ``research/*_battery.py`` scripts collapse into. It
    composes the existing engines and — the point — every correctness property is carried by
    the TYPES, not by caller discipline:

    - **honest batch DSR**: the whole campaign is charged ONE :data:`HonestTrials` derived from
      ``len(candidates)`` (x2 if ``direction_search``); it is what ``promote`` charges every
      candidate's Deflated Sharpe. A caller cannot under-charge — there is no ``n_trials`` knob.
    - **causal realized beta per L/S book**: each cross-sectional survivor carries a sealed
      :class:`RealizedBetaReport` minted from the causal gate ``promote`` propagated (qs-kuuy.1);
      a L/S Sharpe without its realized beta is unconstructible.
    - **no fabricated pass**: ``confirmed`` are :class:`Confirmed` tokens minted only here via
      :func:`certify_confirmed`, one per dual-gate survivor.

    ``candidates`` arrive with their bundles already resolved (same grain as ``run_queue``'s
    ``AlphaDef`` list — a declarative manifest → ``Candidate`` layer sits ABOVE this, its own
    ticket). ``promote_kwargs`` forwards the dual-gate knobs (``commission_bps``,
    ``execution_min_sharpe``, ``require_honesty``, book/incubation params, …) verbatim."""
    honest = charge_batch(len(candidates), direction_search=direction_search)
    provenance = Provenance(
        family=family,
        code_sha=current_git_sha(),
        ran_at=datetime.now(UTC).isoformat(),
    )
    results = promote(
        candidates,
        ledger_root=ledger_root,
        n_trials=int(honest),
        family=family,
        **promote_kwargs,
    )
    scoreboard = tuple(_classify(r, provenance, honest) for r in results)
    confirmed = tuple(
        certify_confirmed(s) for s, r in zip(scoreboard, results, strict=True) if r.confirmed
    )
    return BatchReport(
        family=family, honest_trials=honest, scoreboard=scoreboard, confirmed=confirmed
    )
