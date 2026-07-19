#!/usr/bin/env bash
# PreToolUse: block Edit/Write on the primary git checkout when QUANT_AGENT_ROLE=orchestrator
# (or when cwd is the repo root main worktree and QUANT_AGENT_ALLOW_MAIN_WRITE is unset).
#
# Exit 0 = allow; non-zero = deny (Claude Code treats stderr as the reason).
# Opt-out for intentional main-checkout docs/chores: QUANT_AGENT_ALLOW_MAIN_WRITE=1

set -euo pipefail

if [[ "${QUANT_AGENT_ALLOW_MAIN_WRITE:-}" == "1" ]]; then
  exit 0
fi

# Peer swarm / free-form teams are hard-off unless explicitly re-enabled.
if [[ "${QUANT_AGENT_PEER_SWARM:-off}" == "on" ]]; then
  echo "QUANT_AGENT_PEER_SWARM=on is discouraged (token ~15×); prefer supervisor–worker." >&2
fi

input="$(cat || true)"
cwd="$(pwd -P)"

# Resolve git common dir + this worktree's git-dir.
if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  exit 0
fi

git_dir="$(git rev-parse --git-dir)"
common_dir="$(git rev-parse --git-common-dir)"
# Primary checkout: git-dir == common-dir (linked worktrees use $common/worktrees/<name>).
is_primary=0
if [[ "$(cd "$git_dir" && pwd -P)" == "$(cd "$common_dir" && pwd -P)" ]]; then
  is_primary=1
fi

role="${QUANT_AGENT_ROLE:-}"
# Supervisor/orchestrator must never edit the primary checkout.
if [[ "$is_primary" -eq 1 && ( "$role" == "orchestrator" || "$role" == "supervisor" ) ]]; then
  echo "orchestrator/supervisor cannot write the primary checkout ($cwd); spawn a worktree worker." >&2
  exit 2
fi

# Default workers: if role unset but we are on primary AND env asks for worktree-only, block.
if [[ "$is_primary" -eq 1 && "${QUANT_AGENT_REQUIRE_WORKTREE:-}" == "1" ]]; then
  echo "QUANT_AGENT_REQUIRE_WORKTREE=1: refuse writes on primary checkout; use --worktree / isolation: worktree." >&2
  exit 2
fi

# Quiet allow otherwise (interactive human sessions on main stay usable).
exit 0
