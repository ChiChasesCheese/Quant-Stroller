"""Generate/refresh the qs-x8s7 golden decision-sequence fixtures.

``research/golden/decisions/<book>.jsonl`` is what ``tests/experiment/test_replay_decisions_golden.py``
CI-guards every registered book against: replay the SAME BookSpec on the SAME
``.baseline_cache`` panel, diff against the committed file, and fail loudly on the first
divergence. This script (re)writes those files by calling into the packaged implementation
(``quant.papertrack.golden_decisions`` — packaged, not here, so ``quant.cli``'s
``replay-decisions --against golden`` can use the exact same window/loading logic without
depending on this repo-only script being on ``sys.path``).

**When to run this.** Only after a DELIBERATE, documented change to a book's ``target_weights``
or ``Schedule`` — the base case (retiring a parallel execution abstraction, qs-jao4 / qs-wnok /
qs-df69) must reproduce the existing golden UNCHANGED. If those tickets' work needs a regen, the
refactor moved behavior and the PR must say so explicitly, not silently absorb a diff.

Data: read-only from the local ``.baseline_cache`` (``CsvBarStore()``, zero network — provision
it first with ``uv run pytest -m baseline_data`` or ``ensure_remote_baseline()``).

If this script (or the golden-fixture CI test) blows up with ``PanelFingerprintMismatchError``
and neither side's code actually changed, suspect a COLD ``.baseline_cache`` rebuild before
reaching for a real diff: re-provisioning pulls the vendor's current adjusted price series,
which can shift wholesale on a new split/dividend event and change the panel fingerprint with
zero code diff (see the error message and :mod:`quant.experiment.replay_decisions` for detail).

    uv run python research/gen_golden_decisions.py
"""

from __future__ import annotations

from quant.experiment.replay_decisions import read_jsonl
from quant.papertrack.golden_decisions import generate_all


def main() -> None:
    for path in generate_all():
        seq = read_jsonl(path)
        print(f"wrote {path}  ({len(seq.decisions)} decisions)")


if __name__ == "__main__":
    main()
