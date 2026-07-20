# local_ready (qs-1yp.2)

**Do not push. Do not open/update PRs.** Supervisor NO_CI / Actions freeze — local deliverable only.

## Status
`local_ready` — AC implemented + hermetic tests green; ticket left **open** with note for supervisor merge when CI quota recovers.

## Title
feat(decay): daily DecayMonitor patrol → notify on threshold breach (qs-1yp.2)

## Summary
- `alert_decay_sink` / `FilteringDecaySink` / `FanoutDecaySink`: all verdicts → `decay_alerts.jsonl` (desk 24h health); `warn`/`fail` → notify (console + optional webhook)
- `daily_flow` patrol **always** runs `promoted-decay` (empty inputs → `ZERO — promoted-decay` heartbeat); shares `webhook_url` with routine alerts
- Aligns with qs-av1 AC surface (decay patrol + threshold alert) **without** reconcile→ledger body
- Docs: changelog + capabilities + DecayMonitor design status

## Test plan
- [x] `.venv/bin/python -m pytest tests/experiment/test_decay_monitor.py tests/scheduler/test_daily_flow.py tests/web/test_desk_api.py -q` → 42 passed
- [x] `ruff check` + `ruff format` on touched paths
- [x] `mypy` on `decay_monitor.py` + `daily.py`
- [ ] CI green on PR (when Actions quota recovers)

## Branch
`agent/qs-1yp.2-decay-notify` @ worktree `.claude/worktrees/qs-1yp.2`

## Non-goals (explicit)
- No `reconcile` → ledger write path (qs-av1)
- No ledger-backed default book provider (follow-up)
- No push / PR under current freeze
