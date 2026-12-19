#!/usr/bin/env bash
# Cloud-FullNetwork provisioning for the quant repo — idempotent.
#
# Purpose: bring a fresh Claude Code cloud session up to a working state
# WITHOUT a human running `uv sync` by hand each time. Wired two ways:
#   1. SessionStart hook (.claude/settings.json) — runs on every session; the
#      `.venv` guard below makes it a ~50ms no-op once deps are present (so it
#      is harmless on the user's LOCAL Mac, whose .venv already exists), and a
#      full provision only on a genuinely fresh cloud filesystem.
#   2. (optional, faster) The cloud environment's UI "Setup script" can call
#      this same file so `.venv` is baked into the snapshot — then even the
#      first real session's hook finds it ready and skips. See docs/ note in
#      the PR that introduced this file.
#
# Safe to run anywhere: local dev box, CI, cloud. Never prunes an existing venv.
set -euo pipefail

# Repo root = parent of this script's dir (works from any cwd / worktree).
cd "$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# (1) hooks path — cheap, idempotent, wanted everywhere so the pre-commit gate
#     (.githooks/pre-commit) is live. `|| true` so a detached/odd git state
#     never fails the whole hook.
git config core.hooksPath .githooks 2>/dev/null || true

# (2) Deps already present (local dev box, or a warm cloud snapshot)? Done.
if [ -x .venv/bin/python ]; then
  exit 0
fi

# (3) Fresh filesystem (first cloud session, cold snapshot). Provision.
echo "[cloud-bootstrap] no .venv — provisioning quant deps…"

if ! command -v uv >/dev/null 2>&1; then
  echo "[cloud-bootstrap] installing uv…"
  curl -LsSf https://astral.sh/uv/install.sh | sh
  # uv installs to ~/.local/bin (or ~/.cargo/bin on some images).
  export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
fi

# Canonical agent working set: the wrap-up gate (pytest/ruff/mypy = dev),
# backtest engines (backtest + nautilus), web console (web), app/dashboard
# (app), and strict docs build (docs). Heavy/C-lib opt-ins (ta/alphas/ml/
# video/qlib/llm/cloud) stay out — sync them on demand per CLAUDE.md.
uv sync --extra dev --extra backtest --extra scheduler --extra nautilus --extra web --extra docs

echo "[cloud-bootstrap] ✅ .venv ready — $(.venv/bin/python --version 2>&1)"
