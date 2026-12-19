"""docsgov — the machine gates for documentation governance, a 4-layer CI enforcement mechanism.

Coupling discipline (enforced by tests/docsgov/test_docsgov_module.py): this package uses only
the stdlib and never imports any other ``quant.*`` module — so it can be developed and tested
independently and lifted out as a whole at any time.
CLI: ``uv run python -m quant.docsgov all``.

4 layers:
- ``inventory``  every page must register an owner + type (type drives the default freshness
                 window) — hard gate
- ``refs``       backticked references (file paths / quant module paths / CLI subcommands) must
                 exist — hard gate
- ``ideas``      every ledger family must have a docs/ideas/ explainer page (existing ones are
                 grandfathered) — hard gate
- ``freshness``  registry + inventory auto-discovery; per-type default windows (concept 60 /
                 reference 45 / deep 90 / idea 365); WARN past the window, FAIL past 2x;
                 auto-touch on merge — hard gate
- ``impact``     code glob -> docs mapping; code changed but docs did not follow -> WARN/FAIL
                 — hard gate
- ``changelog``  changing src/quant code must update the changelog in the same PR (PR link +
                 bullet) — hard gate
- ``preamble``   the changelog title + maintenance-convention preamble must be present (guards
                 against a cherry-pick swallowing the head) + no conflict markers in docs/** +
                 no skip-ci directive in the current branch's commit messages (guards against
                 a squash body leaking one and silently suppressing main CI, qs-4dk / qs-cdk7
                 item 1) — hard gate
- ``narrative``  changelog / research-log narrative advisories (advisory)
"""

from __future__ import annotations
