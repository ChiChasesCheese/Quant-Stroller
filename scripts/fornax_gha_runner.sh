#!/usr/bin/env bash
# fornax_gha_runner — N GitHub Actions self-hosted runners on fornax (concurrent CI).
#
# GitHub rule: one runner process = one job at a time. Concurrent PRs need N
# runners that share the same labels so the Actions service load-balances
# (docs: "Using self-hosted runners in a workflow"). We do NOT use ARC/K8s —
# fornax is a bare Linux box; N persistent tmux runners is the matching pattern.
#
#   scripts/fornax_gha_runner.sh status
#   scripts/fornax_gha_runner.sh scale 4   # install+start fornax-1..fornax-4
#   scripts/fornax_gha_runner.sh start     # start all 1..N (N from marker or GHA_N)
#   scripts/fornax_gha_runner.sh stop
#   scripts/fornax_gha_runner.sh uninstall # remove all managed runners
#
# Workflows target: runs-on: [self-hosted, linux, X64, fornax]
#
# Env: FORNAX_HOST (chi-chenheng), GHA_REPO, GHA_N (default 3),
#      GHA_RUNNER_LABELS (fornax), GHA_RUNNER_VERSION, GHA_BASE_DIR (actions-runners)
set -euo pipefail

HOST="${FORNAX_HOST:-chi-chenheng}"
REPO="${GHA_REPO:-ChiChasesCheese/Quant-Stroller}"
LABELS="${GHA_RUNNER_LABELS:-fornax}"
VER="${GHA_RUNNER_VERSION:-2.336.0}"
BASE="${GHA_BASE_DIR:-actions-runners}"
LEGACY_DIR="actions-runner"
LEGACY_NAME="fornax"
DEFAULT_N="${GHA_N:-3}"
SSH=(ssh -o ServerAliveInterval=10 -o ServerAliveCountMax=6 -o ConnectTimeout=25 "$HOST")

remote() { "${SSH[@]}" "$@"; }

# Resolve N: CLI arg > remote marker file > DEFAULT_N
resolve_n() {
  local want="${1:-}"
  if [ -n "$want" ]; then
    echo "$want"
    return
  fi
  remote "cat ~/${BASE}/.n 2>/dev/null || echo ${DEFAULT_N}"
}

install_one() {
  local i="$1"
  remote bash -s -- "$BASE" "$i" "$REPO" "$LABELS" "$VER" <<'EOS'
set -euo pipefail
BASE="$1"; i="$2"; REPO="$3"; LABELS="$4"; VER="$5"
NAME="fornax-${i}"
RDIR="${BASE}/${i}"
cd ~
mkdir -p "$RDIR"
cd "$RDIR"
tarball="actions-runner-linux-x64-${VER}.tar.gz"
if [ ! -f "$tarball" ]; then
  mkdir -p ../_pkg
  if [ ! -f "../_pkg/${tarball}" ]; then
    curl -fsSL -o "../_pkg/${tarball}" \
      "https://github.com/actions/runner/releases/download/v${VER}/${tarball}"
  fi
  cp "../_pkg/${tarball}" "$tarball"
fi
if [ ! -x ./run.sh ]; then
  tar xzf "$tarball"
fi
if [ -f .runner ]; then
  echo "gha-runner: ${NAME} already configured"
  exit 0
fi
TOKEN="$(gh api -X POST "repos/${REPO}/actions/runners/registration-token" --jq .token)"
./config.sh --url "https://github.com/${REPO}" --token "$TOKEN" \
  --name "$NAME" --labels "$LABELS" --work "_work" --unattended --replace
echo "gha-runner: registered ${NAME}"
EOS
}

start_one() {
  local i="$1"
  remote bash -s -- "$BASE" "$i" <<'EOS'
set -euo pipefail
BASE="$1"; i="$2"
SESS="gha-runner-${i}"
RDIR="${BASE}/${i}"
cd ~/"$RDIR"
[ -x ./run.sh ] || { echo "gha-runner: ✗ ${RDIR} missing — run scale/install first" >&2; exit 1; }
if tmux has-session -t "$SESS" 2>/dev/null; then
  echo "gha-runner: ${SESS} already running"
  exit 0
fi
tmux new -d -s "$SESS" "./run.sh"
echo "gha-runner: started ${SESS}"
EOS
}

stop_one() {
  local i="$1"
  remote bash -s -- "$BASE" "$i" <<'EOS'
set -euo pipefail
BASE="$1"; i="$2"
SESS="gha-runner-${i}"
RDIR="${BASE}/${i}"
if tmux has-session -t "$SESS" 2>/dev/null; then
  tmux kill-session -t "$SESS"
  echo "gha-runner: killed ${SESS}"
else
  echo "gha-runner: ${SESS} not running"
fi
pkill -f "$HOME/${RDIR}/bin/Runner.Listener" 2>/dev/null || true
EOS
}

delete_runner_by_name() {
  # Best-effort GitHub API delete (works even if local dir gone). Skips if busy.
  local name="$1"
  remote bash -s -- "$REPO" "$name" <<'EOS'
set -euo pipefail
REPO="$1"; NAME="$2"
RID="$(gh api "repos/${REPO}/actions/runners" \
  | jq -r --arg n "$NAME" '.runners[] | select(.name==$n) | .id' | head -1 || true)"
if [ -z "${RID:-}" ]; then
  echo "gha-runner: ${NAME} not on GitHub"
  exit 0
fi
if gh api -X DELETE "repos/${REPO}/actions/runners/${RID}" >/dev/null 2>/tmp/gha-del.err; then
  echo "gha-runner: deleted GitHub runner ${NAME} (id=${RID})"
else
  echo "gha-runner: ⚠ could not delete ${NAME}: $(cat /tmp/gha-del.err)" >&2
fi
EOS
}

retire_legacy() {
  # Old single-runner layout (~/actions-runner, name=fornax) → remove so scale owns capacity.
  remote bash -s -- "$LEGACY_DIR" <<'EOS'
set -euo pipefail
LDIR="$1"
if tmux has-session -t gha-runner 2>/dev/null; then
  tmux kill-session -t gha-runner
  echo "gha-runner: stopped legacy tmux gha-runner"
fi
pkill -f "$HOME/${LDIR}/bin/Runner.Listener" 2>/dev/null || true
if [ -d ~/"$LDIR" ]; then
  rm -rf ~/"$LDIR"
  echo "gha-runner: wiped legacy ~/$LDIR"
fi
EOS
  delete_runner_by_name "$LEGACY_NAME"
}

scale() {
  local n
  n="$(resolve_n "${1:-}")"
  if ! [[ "$n" =~ ^[1-9][0-9]*$ ]]; then
    echo "gha-runner: ✗ scale needs positive integer, got '$n'" >&2
    exit 2
  fi
  echo "gha-runner: scale → ${n} runners on $HOST (labels=$LABELS)"
  retire_legacy
  remote "mkdir -p ~/${BASE} && echo ${n} > ~/${BASE}/.n"
  local i
  for i in $(seq 1 "$n"); do
    install_one "$i"
    start_one "$i"
  done
  # Tear down extras if shrinking
  remote bash -s -- "$BASE" "$n" "$REPO" <<'EOS'
set -euo pipefail
BASE="$1"; n="$2"; REPO="$3"
cd ~/"$BASE" 2>/dev/null || exit 0
for d in */; do
  i="${d%/}"
  [[ "$i" =~ ^[0-9]+$ ]] || continue
  if [ "$i" -gt "$n" ]; then
    SESS="gha-runner-${i}"
    tmux has-session -t "$SESS" 2>/dev/null && tmux kill-session -t "$SESS" || true
    NAME="fornax-${i}"
    if [ -d "$i" ] && [ -f "$i/.runner" ]; then
      ( cd "$i" && TOKEN="$(gh api -X POST "repos/${REPO}/actions/runners/remove-token" --jq .token)" && \
        ./config.sh remove --token "$TOKEN" ) 2>/dev/null || true
    fi
    RID="$(gh api "repos/${REPO}/actions/runners" \
      | jq -r --arg n "$NAME" '.runners[] | select(.name==$n) | .id' | head -1 || true)"
    [ -n "${RID:-}" ] && gh api -X DELETE "repos/${REPO}/actions/runners/${RID}" >/dev/null || true
    rm -rf "$i"
    echo "gha-runner: removed excess fornax-${i}"
  fi
done
EOS
  status
}

start() {
  local n i
  n="$(resolve_n "${1:-}")"
  for i in $(seq 1 "$n"); do start_one "$i"; done
}

stop() {
  local n i
  n="$(resolve_n "${1:-}")"
  for i in $(seq 1 "$n"); do stop_one "$i"; done
}

status() {
  remote bash -s -- "$BASE" "$REPO" "$LABELS" <<'EOS'
set -euo pipefail
BASE="$1"; REPO="$2"; LABELS="$3"
echo "=== local (tmux) ==="
n="$(cat ~/"$BASE"/.n 2>/dev/null || echo '?')"
echo "configured N=${n}  base=~/${BASE}"
tmux ls 2>/dev/null | grep -E '^gha-runner' || echo "(no gha-runner-* sessions)"
echo "=== github (label=${LABELS}) ==="
# gh api --jq does not accept jq --arg; pipe to jq instead.
gh api "repos/${REPO}/actions/runners" \
  | jq --arg lab "$LABELS" '
    [.runners[] | select(any(.labels[]; .name==$lab))]
    | sort_by(.name)
    | .[]
    | {name, status, busy, labels: [.labels[].name]}
  '
online=$(gh api "repos/${REPO}/actions/runners" \
  | jq --arg lab "$LABELS" \
  '[.runners[] | select(any(.labels[]; .name==$lab) and .status=="online")] | length')
busy=$(gh api "repos/${REPO}/actions/runners" \
  | jq --arg lab "$LABELS" \
  '[.runners[] | select(any(.labels[]; .name==$lab) and .busy==true)] | length')
echo "=== summary: online=${online} busy=${busy}  (concurrent capacity ≈ online)"
EOS
}

uninstall() {
  local n i
  n="$(resolve_n "${1:-}")"
  echo "gha-runner: uninstall 1..${n} on $HOST"
  stop "$n" || true
  retire_legacy || true
  for i in $(seq 1 "$n"); do
    remote bash -s -- "$BASE" "$i" "$REPO" <<'EOS'
set -euo pipefail
BASE="$1"; i="$2"; REPO="$3"
NAME="fornax-${i}"
RDIR="${BASE}/${i}"
[ -d ~/"$RDIR" ] || exit 0
cd ~/"$RDIR"
if [ -x ./config.sh ] && [ -f .runner ]; then
  TOKEN="$(gh api -X POST "repos/${REPO}/actions/runners/remove-token" --jq .token)" || true
  ./config.sh remove --token "${TOKEN:-}" 2>/dev/null || true
fi
cd ~
rm -rf "$RDIR"
echo "gha-runner: wiped local ${NAME}"
EOS
    delete_runner_by_name "fornax-${i}"
  done
  remote "rm -f ~/${BASE}/.n; rmdir ~/${BASE} 2>/dev/null || true"
}

cmd="${1:-}"
shift || true
case "$cmd" in
  scale) scale "${1:-}" ;;
  install) scale "${1:-$DEFAULT_N}" ;;  # alias: install [= scale]
  start) start "${1:-}" ;;
  stop) stop "${1:-}" ;;
  status) status ;;
  uninstall) uninstall "${1:-}" ;;
  *)
    echo "usage: $0 {status|scale N|start|stop|uninstall}" >&2
    echo "  one runner = one job; scale N for concurrent PR/CI capacity" >&2
    exit 2
    ;;
esac
