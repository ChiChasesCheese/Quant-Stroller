#!/usr/bin/env bash
# pod_fleet — deploy + run the research-pod fleet on the borrowed fornax box, idempotently.
#
# A "pod" is a self-contained strategy/factor experiment living at
#   research/pods/<pod>/eval.py
# whose eval.py reads ~/dataset (read-only) and writes research/pods/<pod>/results.json
# (gitignored — a reproducible artifact, never committed). Re-running is safe: deploy
# force-syncs the current branch to fornax's `main` working tree (updateInstead), and each
# `run` kills any stale tmux session + truncates the log before relaunching. So a future
# recon just calls `deploy` then `run` again and gets a fresh, deterministic pass.
#
#   scripts/pod_fleet.sh deploy                 # push current branch -> fornax:main (auto-checkout)
#   scripts/pod_fleet.sh run [pod ...]          # launch eval.py per pod in tmux (default: all pods)
#   scripts/pod_fleet.sh status [pod ...]       # tmux sessions + last log lines
#   scripts/pod_fleet.sh wait [pod ...]         # block until every named pod's tmux session ends
#   scripts/pod_fleet.sh collect [pod ...]      # rsync results.json back to the local worktree
#   scripts/pod_fleet.sh all [pod ...]          # deploy -> run -> wait -> collect
#
# Env: FORNAX_HOST (chi-chenheng), FORNAX_GPUS (4,5,6,7), FORNAX_DIR (~/workspace/zc/quant),
#      PY (~/miniconda3/envs/zc/bin/python — fornax has NO uv; call the env python directly).
set -euo pipefail

HOST="${FORNAX_HOST:-chi-chenheng}"
GPUS="${FORNAX_GPUS:-4,5,6,7}"
RDIR="${FORNAX_DIR:-workspace/zc/quant}"
PY="${PY:-~/miniconda3/envs/zc/bin/python}"
SSH=(ssh -o ServerAliveInterval=10 -o ServerAliveCountMax=6 -o ConnectTimeout=25 "$HOST")

here() { cd "$(git rev-parse --show-toplevel)"; }

pods() {  # discover pods (or echo the args), stripping any path noise to the bare pod dir name
  if [ "$#" -gt 0 ]; then printf '%s\n' "$@" | sed 's#.*research/pods/##; s#/.*##'; return; fi
  here; ls -d research/pods/pod*/ 2>/dev/null | sed 's#research/pods/##; s#/##'
}

deploy() {
  here
  local branch; branch="$(git branch --show-current)"
  git diff --quiet && git diff --cached --quiet || {
    echo "pod_fleet: ⚠ uncommitted changes are NOT synced — commit first" >&2; exit 1; }
  echo "pod_fleet: deploy $branch -> $HOST:$RDIR (main, fast-forward only)"
  # No force, no remote reset --hard: fornax's `main` uses receive.denyCurrentBranch=updateInstead,
  # which auto-checks-out on a clean fast-forward. A non-ff or dirty-tree rejection is surfaced,
  # NOT forced over — the box is shared and another session's work must never be clobbered.
  GIT_SSH_COMMAND='ssh -o ServerAliveInterval=10 -o ServerAliveCountMax=6' \
    git push -q fornax "HEAD:main" || {
      echo "pod_fleet: ✗ push rejected (non-ff or dirty fornax tree) — reconcile manually, do NOT force" >&2
      exit 1; }
  "${SSH[@]}" "cd ~/$RDIR && git log --oneline -1"
}

run() {
  local p log sess
  for p in $(pods "$@"); do
    [ -n "$p" ] || continue
    log="research/logs/pod_${p}.log"; sess="pod_${p}"
    echo "pod_fleet: run $p (session=$sess log=$log)"
    "${SSH[@]}" "cd ~/$RDIR && mkdir -p research/logs && tmux kill-session -t $sess 2>/dev/null; \
      tmux new -d -s $sess \"cd ~/$RDIR && CN_DATASET=~/dataset/cn_stock FORNAX_DATASET=~/dataset \
        CUDA_VISIBLE_DEVICES=$GPUS PYTHONPATH=src $PY research/pods/$p/eval.py > $log 2>&1\" && \
      echo '  launched' && tmux ls | grep $sess"
  done
}

status() {
  local p; for p in $(pods "$@"); do
    [ -n "$p" ] || continue
    echo "===== pod_${p} ====="
    "${SSH[@]}" "cd ~/$RDIR && (tmux ls 2>/dev/null | grep pod_${p} || echo 'session ENDED'); \
      echo '--- tail ---'; tail -20 research/logs/pod_${p}.log 2>/dev/null || echo '(no log)'"
  done
}

wait_pods() {
  local p; for p in $(pods "$@"); do
    [ -n "$p" ] || continue
    echo "pod_fleet: waiting on pod_${p} ..."
    "${SSH[@]}" "cd ~/$RDIR && while tmux has-session -t pod_${p} 2>/dev/null; do sleep 20; done; \
      echo 'pod_${p} ENDED'; tail -4 research/logs/pod_${p}.log 2>/dev/null"
  done
}

collect() {
  here; local p; for p in $(pods "$@"); do
    [ -n "$p" ] || continue
    mkdir -p "research/pods/$p"
    if rsync -q "$HOST:$RDIR/research/pods/$p/results.json" "research/pods/$p/results.json" 2>/dev/null; then
      echo "pod_fleet: collected research/pods/$p/results.json"
    else
      echo "pod_fleet: ⚠ no results.json for $p (run failed? check status)" >&2
    fi
  done
}

cmd="${1:-status}"; shift || true
case "$cmd" in
  deploy)  deploy ;;
  run)     run "$@" ;;
  status)  status "$@" ;;
  wait)    wait_pods "$@" ;;
  collect) collect "$@" ;;
  all)     deploy; run "$@"; wait_pods "$@"; collect "$@" ;;
  *) echo "usage: pod_fleet.sh {deploy|run|status|wait|collect|all} [pod ...]" >&2; exit 2 ;;
esac
