#!/usr/bin/env bash
# sync_ledger.sh — replicate the canonical experiment ledger between this machine and fornax.
#
# The canonical ledger lives outside any worktree ($QUANT_LEDGER, ADR-0009) and BOTH machines
# hold one, so the single history the cumulative Deflated-Sharpe charge is derived from is
# really two histories drifting apart. Half-synced == under-charged (qs-ldg, via replication).
#
#   scripts/sync_ledger.sh                     # local <-> fornax, both directions
#   scripts/sync_ledger.sh --dry-run           # report only, write nothing
#   scripts/sync_ledger.sh --peer-dir /path    # sync against a local directory instead of
#                                              # fornax (an rclone/s3 mount, a USB copy, a test)
#
# NOT a bare `rsync --ignore-existing`. Two production paths make the same exp_id differ
# across machines (ledger_scope stamping, search._record_plateau rewriting rows), and where
# they do, --ignore-existing does not avoid a conflict — it silently resolves one by throwing
# a verdict away. The merge decision therefore lives in quant.experiment.ledger_sync, which
# copies rows only one side has, and REPORTS content conflicts while keeping both versions.
# rsync's only job here is transport: pull the peer into a staging dir, push new rows back.
#
# Exit 1 when content conflicts exist, so a cron wrapper fails loudly instead of drifting.
set -euo pipefail

HOST="${FORNAX_HOST:-chi-chenheng}"
# fornax hard rule: we only ever touch ~/workspace/zc on that borrowed machine.
REMOTE_DIR="${FORNAX_LEDGER:-workspace/zc/.quant/ledger}"
LOCAL_DIR="${QUANT_LEDGER:-$HOME/.quant/ledger}"
PEER_DIR=""
DRY=""

while [ $# -gt 0 ]; do
  case "$1" in
    --dry-run) DRY="--dry-run"; shift ;;
    --peer-dir) PEER_DIR="$2"; shift 2 ;;
    --local-dir) LOCAL_DIR="$2"; shift 2 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "sync_ledger: unknown argument $1" >&2; exit 2 ;;
  esac
done

repo_root="$(cd "$(dirname "$0")/.." && pwd)"
mkdir -p "$LOCAL_DIR"

merge() {  # merge <peer-dir>
  if command -v uv >/dev/null 2>&1; then
    uv run --project "$repo_root" python -m quant.experiment.ledger_sync "$LOCAL_DIR" "$1" $DRY
  else  # fornax / any host without uv: the zc env already has pandas+pyarrow
    PYTHONPATH="$repo_root/src${PYTHONPATH:+:$PYTHONPATH}" \
      python3 -m quant.experiment.ledger_sync "$LOCAL_DIR" "$1" $DRY
  fi
}

if [ -n "$PEER_DIR" ]; then
  mkdir -p "$PEER_DIR"
  merge "$PEER_DIR"
  exit $?
fi

staging="$(mktemp -d)"
trap 'rm -rf "$staging"' EXIT
SSH_OPTS='ssh -o ServerAliveInterval=10 -o ServerAliveCountMax=6'

# 1) pull the peer's rows into a staging copy — the remote is never modified in place.
ssh -o ServerAliveInterval=10 "$HOST" "mkdir -p ~/$REMOTE_DIR"
rsync -e "$SSH_OPTS" -a --include='*.parquet' --exclude='*' \
  "$HOST:$REMOTE_DIR/" "$staging/"

# 2) decide in one testable place: merge disjoint rows, quarantine + report conflicts.
status=0
merge "$staging" || status=$?

# 3) push staging (now carrying our rows too) back. --ignore-existing is safe HERE and only
#    here: step 2 already proved every name it would skip is content-identical or quarantined.
if [ -z "$DRY" ]; then
  rsync -e "$SSH_OPTS" -a --ignore-existing --include='*.parquet' --exclude='*' \
    "$staging/" "$HOST:$REMOTE_DIR/"
fi

exit $status
