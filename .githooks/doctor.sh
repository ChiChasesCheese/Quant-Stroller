#!/bin/sh
# `sh .githooks/doctor.sh` -- answers one question: **are the hooks that actually run on this
# machine this repo's hooks?**
#
# Why it exists (qs-indz): core.hooksPath is repo-level config and can point at three kinds of
# place, two of them broken:
#   1. the relative value `.githooks` -- correct: resolved against the **current worktree**, so
#      each worktree uses its own copy;
#   2. an absolute path `/abs/.../.githooks` -- broken: pinned to the worktree of **one
#      particular checkout**, so every worktree agent runs the hook from whatever commit that
#      checkout **currently sits on**, and the primary checkout is rarely on main. The repo's
#      dispatcher (.githooks/<hook>) rescues this case, but **only if that checkout already
#      has the dispatcher**;
#   3. a **copy** (e.g. `bd hooks install` copies .githooks/* into .beads/hooks/ and points
#      core.hooksPath there) -- worst: it is a **snapshot from install time**, blind to any later
#      change in .githooks, yet looks exactly like "configured". The dispatcher cannot rescue it
#      because git never reads .githooks at all.
#
# These three look much alike in the output of `git config --get core.hooksPath`, so each has to
# be asked about explicitly.
set -e

cd "$(git rev-parse --show-toplevel)"
configured=$(git config --get core.hooksPath || true)
status=0

if [ -z "$configured" ]; then
    echo "✗ core.hooksPath is not set -- the local gates are not running at all."
    echo "    Fix: git config core.hooksPath .githooks"
    exit 1
fi

echo "core.hooksPath = $configured"

case "$configured" in
    /*)
        echo "⚠ It is an **absolute path**: pinned to one checkout's worktree, it does not follow the worktree you are in."
        echo "    The dispatcher redirects back to this worktree at run time (see the top of .githooks/<hook>), but the cleaner fix is:"
        echo "        git config core.hooksPath .githooks     # relative value, resolved per worktree"
        status=1
        ;;
    .githooks)
        echo "✓ It is a relative value -- each worktree uses its own hooks."
        ;;
    *)
        echo "⚠ It is neither .githooks nor an absolute path; check by hand where it points."
        status=1
        ;;
esac

for hook in pre-commit pre-push; do
    effective="$configured/$hook"
    case "$configured" in /*) : ;; *) effective="$(pwd)/$configured/$hook" ;; esac
    if [ ! -x "$effective" ]; then
        echo "✗ $hook: $effective is missing or not executable -- git will **silently skip** it."
        status=1
        continue
    fi
    # Copy detection: the dispatcher execs this worktree's hooks.d/; a copy does not.
    if grep -q "hooks.d/$hook" "$effective" 2>/dev/null; then
        echo "✓ $hook: is a dispatcher; it runs this worktree's .githooks/hooks.d/$hook."
    else
        echo "✗ $hook: **not a dispatcher** -- most likely a copy from install time (bd hooks install does this)."
        echo "    It looks configured, but it cannot see any later change to .githooks/."
        echo "    Fix: reinstall that integration (e.g. bd hooks install), or switch to git config core.hooksPath .githooks"
        status=1
    fi
done

[ "$status" -eq 0 ] && echo "✓ Local hook chain is healthy."
exit "$status"
