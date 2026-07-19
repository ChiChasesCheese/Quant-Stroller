#!/usr/bin/env bash
# Refresh the committed ticket mirror from live bd, and stamp the site-deploy trigger.
#
# The docs board reads bd DIRECTLY at build time (mkdocs_hooks/live_research.py), so on any host
# with bd the page is already live. This script exists for the one host that does not have bd:
# the cloud docs builder. Running it before a deploy guarantees the fallback mirror is itself
# fresh as of the trigger, so the published page matches bd either way.
#
# Usage:  scripts/refresh_ticket_mirror.sh [--deploy]
#           (bare)    refresh the mirror only
#           --deploy  also stamp .cf-deploy-trigger to publish the site
#
# It stages nothing and pushes nothing — commit through the normal PR flow.
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

if ! command -v bd >/dev/null 2>&1; then
  echo "error: bd not on PATH — this host cannot refresh the mirror" >&2
  exit 1
fi

MIRROR="research/backlog/tickets.jsonl"
bd export -o "$MIRROR"
echo "mirror refreshed: $MIRROR ($(wc -l <"$MIRROR" | tr -d ' ') tickets)"

if [[ "${1:-}" == "--deploy" ]]; then
  date -u +"%Y-%m-%dT%H:%M:%SZ · ticket mirror refreshed from live bd" >.cf-deploy-trigger
  echo "deploy trigger stamped: .cf-deploy-trigger"
fi

if git diff --quiet -- "$MIRROR"; then
  echo "no ticket changes since the last mirror commit"
else
  git --no-pager diff --stat -- "$MIRROR"
  echo "commit the mirror through a PR to publish it"
fi
