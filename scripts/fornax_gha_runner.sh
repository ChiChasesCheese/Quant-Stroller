#!/usr/bin/env bash
# fornax_gha_runner — install / start / stop a GitHub Actions self-hosted runner on fornax.
#
# Why: private-repo Actions minutes are billable; fornax already has Linux + gh auth.
# Runner runs as user (tmux), no root/sudo. Does NOT consume GitHub-hosted minutes.
#
#   scripts/fornax_gha_runner.sh install   # download + register (uses gh on fornax)
#   scripts/fornax_gha_runner.sh start     # tmux session gha-runner
#   scripts/fornax_gha_runner.sh stop
#   scripts/fornax_gha_runner.sh status
#   scripts/fornax_gha_runner.sh uninstall # remove from GitHub + wipe local dir
#
# Env: FORNAX_HOST (chi-chenheng), GHA_RUNNER_DIR (~/actions-runner),
#      GHA_REPO (ChiChasesCheese/Quant-Stroller), GHA_RUNNER_NAME (fornax),
#      GHA_RUNNER_LABELS (fornax)
set -euo pipefail

HOST="${FORNAX_HOST:-chi-chenheng}"
RDIR="${GHA_RUNNER_DIR:-actions-runner}"
REPO="${GHA_REPO:-ChiChasesCheese/Quant-Stroller}"
NAME="${GHA_RUNNER_NAME:-fornax}"
LABELS="${GHA_RUNNER_LABELS:-fornax}"
SESS="gha-runner"
VER="${GHA_RUNNER_VERSION:-2.336.0}"
SSH=(ssh -o ServerAliveInterval=10 -o ServerAliveCountMax=6 -o ConnectTimeout=25 "$HOST")

remote() { "${SSH[@]}" "$@"; }

install() {
  echo "gha-runner: install on $HOST → ~/$RDIR (repo=$REPO name=$NAME labels=$LABELS)"
  remote bash -s -- "$RDIR" "$REPO" "$NAME" "$LABELS" "$VER" <<'EOS'
set -euo pipefail
RDIR="$1"; REPO="$2"; NAME="$3"; LABELS="$4"; VER="$5"
cd ~
if [ -x "$RDIR/run.sh" ] && [ -f "$RDIR/.runner" ]; then
  echo "gha-runner: already configured at ~/$RDIR — start/status only"
  exit 0
fi
mkdir -p "$RDIR"
cd "$RDIR"
tarball="actions-runner-linux-x64-${VER}.tar.gz"
if [ ! -f "$tarball" ]; then
  curl -fsSL -o "$tarball" \
    "https://github.com/actions/runner/releases/download/v${VER}/${tarball}"
fi
# Extract only if not already extracted (run.sh missing).
if [ ! -x ./run.sh ]; then
  tar xzf "$tarball"
fi
TOKEN="$(gh api -X POST "repos/${REPO}/actions/runners/registration-token" --jq .token)"
# --replace: re-register same name if a stale entry exists on GitHub.
./config.sh --url "https://github.com/${REPO}" --token "$TOKEN" \
  --name "$NAME" --labels "$LABELS" --work "_work" --unattended --replace
echo "gha-runner: registered OK"
EOS
}

start() {
  echo "gha-runner: start tmux session $SESS on $HOST"
  remote bash -s -- "$RDIR" "$SESS" <<'EOS'
set -euo pipefail
RDIR="$1"; SESS="$2"
cd ~/"$RDIR"
[ -x ./run.sh ] || { echo "gha-runner: ✗ not installed — run install first" >&2; exit 1; }
if tmux has-session -t "$SESS" 2>/dev/null; then
  echo "gha-runner: already running (tmux $SESS)"
  exit 0
fi
tmux new -d -s "$SESS" "./run.sh"
echo "gha-runner: started (attach: tmux attach -t $SESS)"
EOS
}

stop() {
  echo "gha-runner: stop on $HOST"
  remote bash -s -- "$RDIR" "$SESS" <<'EOS'
set -euo pipefail
RDIR="$1"; SESS="$2"
if tmux has-session -t "$SESS" 2>/dev/null; then
  tmux kill-session -t "$SESS"
  echo "gha-runner: tmux $SESS killed"
else
  echo "gha-runner: tmux $SESS not running"
fi
# Best-effort: stop any orphaned Runner.Listener from a prior crash.
pkill -f "$HOME/$RDIR/bin/Runner.Listener" 2>/dev/null || true
EOS
}

status() {
  remote bash -s -- "$RDIR" "$SESS" "$REPO" <<'EOS'
set -euo pipefail
RDIR="$1"; SESS="$2"; REPO="$3"
echo "=== local ==="
if tmux has-session -t "$SESS" 2>/dev/null; then
  echo "tmux $SESS: running"
else
  echo "tmux $SESS: NOT running"
fi
if [ -f ~/"$RDIR"/.runner ]; then
  echo "config: ~/$RDIR/.runner present"
else
  echo "config: missing (not installed)"
fi
echo "=== github ==="
gh api "repos/${REPO}/actions/runners" --jq \
  '.runners[] | select(.name=="fornax" or (.labels[].name=="fornax")) | {name,status,busy,os,labels:[.labels[].name]}' \
  2>/dev/null || echo "(gh api failed — check auth)"
EOS
}

uninstall() {
  echo "gha-runner: uninstall on $HOST (remove from GitHub + wipe ~/$RDIR)"
  stop || true
  remote bash -s -- "$RDIR" "$REPO" "$NAME" <<'EOS'
set -euo pipefail
RDIR="$1"; REPO="$2"; NAME="$3"
cd ~/"$RDIR" 2>/dev/null || { echo "gha-runner: local dir already gone"; exit 0; }
if [ -x ./config.sh ] && [ -f .runner ]; then
  TOKEN="$(gh api -X POST "repos/${REPO}/actions/runners/remove-token" --jq .token)"
  ./config.sh remove --token "$TOKEN" --unattended || true
fi
# If remove failed (offline), delete by id via API.
RID="$(gh api "repos/${REPO}/actions/runners" --jq \
  --arg n "$NAME" '.runners[] | select(.name==$n) | .id' | head -1)"
if [ -n "${RID:-}" ]; then
  gh api -X DELETE "repos/${REPO}/actions/runners/${RID}" >/dev/null || true
fi
cd ~
rm -rf "$RDIR"
echo "gha-runner: wiped ~/$RDIR"
EOS
}

cmd="${1:-}"
case "$cmd" in
  install) install ;;
  start) start ;;
  stop) stop ;;
  status) status ;;
  uninstall) uninstall ;;
  *)
    echo "usage: $0 {install|start|stop|status|uninstall}" >&2
    exit 2
    ;;
esac
