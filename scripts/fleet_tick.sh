#!/usr/bin/env bash
# fleet_tick.sh — one tick of the alpha fleet's PM, run headless on chi-mini.
#
# The PM's instructions live in research/fleet/CHARTER.md (state machine: merge ready pods
# serially, resume running pods, admit + launch new pods, evolve the queue, log). This wrapper
# only does what must not be left to the model: a non-overlapping lock, syncing code / tickets /
# the canonical ledger, and launching Claude with EVERY MCP server disabled — chi-mini's user
# config carries a Robinhood MCP that can place real orders, and the fleet must never see it.
#
#   scripts/fleet_tick.sh            # one tick (LaunchAgent com.quant.alpha-fleet calls this)
#   FLEET_DRY_RUN=1 scripts/fleet_tick.sh   # sync + print the command, do not launch Claude
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOGDIR="$HOME/.quant/logs"
LOCK="$HOME/.quant/fleet.lock"
mkdir -p "$LOGDIR"
cd "$REPO"

if ! mkdir "$LOCK" 2>/dev/null; then
  pid="$(cat "$LOCK/pid" 2>/dev/null || true)"
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    echo "fleet_tick: previous tick (pid $pid) still running — skipping"; exit 0
  fi
  echo "fleet_tick: clearing stale lock (pid ${pid:-?})"; rm -rf "$LOCK"; mkdir "$LOCK"
fi
echo $$ > "$LOCK/pid"
trap 'rm -rf "$LOCK"' EXIT

echo "== $(date -u +%FT%TZ) fleet tick"
git checkout -q main && git pull -q --ff-only origin main
echo "code: $(git rev-parse --short HEAD)"
uv sync -q --extra dev --extra backtest --extra scheduler --extra nautilus --extra web
bd dolt pull >/dev/null 2>&1 && echo "bd: pulled" || echo "bd: pull FAILED"
ledger_status="ok"
scripts/sync_ledger.sh > "$LOGDIR/fleet_ledger_sync.log" 2>&1 || ledger_status="CONFLICT or error (see $LOGDIR/fleet_ledger_sync.log)"
echo "ledger sync: $ledger_status — $(grep -vE '^\s+! ' "$LOGDIR/fleet_ledger_sync.log" | tail -1)"

# Backstop for CHARTER's "never end the turn with subagents running": -p mode otherwise stops
# background tasks 10 min after the last turn (tick 1 lost three pods that way).
export CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS="${CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS:-14400000}"
empty_mcp="$(mktemp)"; echo '{"mcpServers":{}}' > "$empty_mcp"
prompt="$(cat research/fleet/CHARTER.md)

---
Tick context (from fleet_tick.sh): date=$(date -u +%F) code=$(git rev-parse --short HEAD) ledger_sync=$ledger_status
Begin the tick now."

cmd=(claude -p "$prompt"
  --strict-mcp-config --mcp-config "$empty_mcp"
  --permission-mode acceptEdits
  --allowedTools "Bash,Read,Edit,Write,Glob,Grep,Agent,SendMessage,WebSearch,WebFetch,TodoWrite"
  --disallowedTools "Bash(git push --force:*),Bash(git push -f:*),Bash(gh pr merge --admin:*),Bash(*--admin*)")

if [ -n "${FLEET_DRY_RUN:-}" ]; then
  printf 'fleet_tick: dry run — would run:\n  %q' "${cmd[0]}"; printf ' %q' "${cmd[@]:3}"; echo
  exit 0
fi
"${cmd[@]}"
echo "== $(date -u +%FT%TZ) fleet tick done"
