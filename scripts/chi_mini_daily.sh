#!/usr/bin/env bash
# chi_mini_daily.sh — the execution box's daily dry-run (2026-10-12 topology: fornax = research /
# backtest / data SoT, chi-mini = IBKR execution; fornax's LAN egress cannot reach IB's 4000/4001).
#
#   1. mirror fornax's research-side outputs (~/.quant/papertrack) into ~/.quant/from_fornax/ —
#      the generic channel for anything fornax produces for execution; chi-mini pulls because only
#      chi-mini -> fornax SSH works (fornax cannot reach the Tailscale box)
#   2. bring the IB paper gateway up ONCE, forward-track every IB-fed book against it, take it
#      down — IBKR allows one session per username, so the window stays minutes, not all day
#
# Dry run only: books are replayed on IB bars and written to ~/.quant/papertrack; no orders.
# Scheduled by a LaunchAgent on chi-mini (weekdays 14:30 America/Los_Angeles, after the US close).
#
# Usage: scripts/chi_mini_daily.sh            # all steps
#        SKIP_FORNAX=1 scripts/chi_mini_daily.sh
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FORNAX="${FORNAX_HOST:-chi-chenheng}"
BOOKS=(us_diversified overnight_etf)
cd "$REPO"

echo "== $(date -u +%FT%TZ) chi_mini_daily @ $(git rev-parse --short HEAD)"

if [ -z "${SKIP_FORNAX:-}" ]; then
  mkdir -p "$HOME/.quant/from_fornax/papertrack"
  rsync -az --timeout=120 -e "ssh -o BatchMode=yes -o ConnectTimeout=30" \
    "$FORNAX:.quant/papertrack/" "$HOME/.quant/from_fornax/papertrack/"
  echo "fornax mirror: $(ls "$HOME/.quant/from_fornax/papertrack" | tr '\n' ' ')"
fi

set -a; . "$REPO/.env"; set +a
trap 'scripts/ib_gateway.sh down paper || true' EXIT
scripts/ib_gateway.sh up paper

rc=0
for book in "${BOOKS[@]}"; do
  echo "-- forward track: $book"
  uv run python scripts/us_book_forward_track.py --book "$book" --no-gateway || rc=1
done
exit "$rc"
