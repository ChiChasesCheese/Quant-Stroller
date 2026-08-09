#!/usr/bin/env bash
# ib_gateway.sh — headless IB Gateway container, managed by us rather than by Nautilus.
#
# WHY NOT nautilus's DockerizedIBGateway
# -------------------------------------
# It hardcodes the container environment (TWS_USERID / TWS_PASSWORD / TRADING_MODE /
# READ_ONLY_API) with no passthrough, and three settings we need are not among them:
#
#   1. EXISTING_SESSION_DETECTED_ACTION — IBKR permits ONE session per username. When another
#      session exists (web portal, mobile, TWS), IBC raises a modal "Existing session detected"
#      dialog and, at its default `manual`, waits forever. The gateway looks up — the login
#      button was clicked, is_logged_in() says yes — but the API port never opens and every
#      client sees a bare "connection refused". Measured on 2026-07-27: exactly this.
#   2. TZ=UTC — the IB docs require the gateway to emit UTC market-data timestamps before
#      connecting NautilusTrader. A container inheriting a local timezone produces bars that
#      are silently shifted, which is the kind of error a backtest cannot see.
#   3. restart_policy — Nautilus sets `always`. On fornax, a borrowed host, a container that
#      resurrects itself after we think we stopped it is exactly the pollution we promised not
#      to leave. We set `--restart no` and stop explicitly.
#
# Also labels the container so the host's watchtower (someone else's, already running on
# fornax) will not pull a new image and restart our gateway mid-session.
#
# ON ERROR 10141 ("Paper trading disclaimer must first be accepted for API connection"):
# it is NOT a checkbox. An earlier version of this comment sent someone to
# Configure -> Settings -> API -> Settings to tick something; the whole page was scrolled and
# no such option exists. The disclaimer is a MODAL raised on the first API connection attempt,
# which a headless container cannot show anyone.
#
# So the sequence is: expose VNC, THEN make a connection, and click the dialog when it appears:
#
#   VNC_PASSWORD=<pick one> scripts/ib_gateway.sh up paper
#   # connect a VNC client to 127.0.0.1:5900 and leave the window OPEN
#   # then, from another shell, attempt any API connection (research/ib_smoke.py will do)
#   # accept the dialog if one appears
#   scripts/ib_gateway.sh down paper     # afterwards run without VNC_PASSWORD as usual
#
# Symptom before acceptance: connections succeed briefly and are then cut, which reads as
# intermittent network trouble rather than a pending dialog. On 2026-07-28 the account had
# already cleared it -- connections succeeded with no dialog at all -- so this may need doing
# once per account, never again.
#
# Usage: scripts/ib_gateway.sh up|down|status|logs [paper|live]
set -euo pipefail

MODE="${2:-paper}"
NAME="quant-ib-gateway-${MODE}"
IMAGE="ghcr.io/gnzsnz/ib-gateway:stable"
case "$MODE" in
  paper) HOST_PORT=4002; INNER_PORT=4004 ;;
  live)  HOST_PORT=4001; INNER_PORT=4003 ;;
  *) echo "mode must be paper|live, got '$MODE'" >&2; exit 2 ;;
esac

_load_env() {
  local envfile="${QUANT_ENV_FILE:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/.env}"
  [ -f "$envfile" ] || { echo "no .env at $envfile — IB credentials live there, never in git" >&2; exit 1; }
  set -a; . "$envfile"; set +a
  : "${TWS_USERNAME:?TWS_USERNAME not set in .env}"
  : "${TWS_PASSWORD:?TWS_PASSWORD not set in .env}"
}

case "${1:-}" in
  up)
    _load_env
    if [ "$MODE" = "live" ]; then
      echo "REFUSING: this script only starts the paper gateway." >&2
      echo "Live goes through quant.execution.live_arming (live_armed + a recorded sandbox" >&2
      echo "smoke for venue 'ib'); a shell script must not be the way real money gets armed." >&2
      exit 3
    fi
    docker rm -f "$NAME" >/dev/null 2>&1 || true
    docker run -d --name "$NAME" \
      --restart no \
      --label com.centurylinklabs.watchtower.enable=false \
      -p "127.0.0.1:${HOST_PORT}:${INNER_PORT}" \
      -e TWS_USERID="$TWS_USERNAME" \
      -e TWS_PASSWORD="$TWS_PASSWORD" \
      -e TRADING_MODE="$MODE" \
      -e READ_ONLY_API="${IB_READ_ONLY_API:-no}" \
      -e EXISTING_SESSION_DETECTED_ACTION=primary \
      -e TZ=UTC \
      -e TWOFA_TIMEOUT_ACTION=restart \
      ${VNC_PASSWORD:+-e VNC_SERVER_PASSWORD="$VNC_PASSWORD" -p 127.0.0.1:5900:5900} \
      "$IMAGE" >/dev/null
    echo "started $NAME (127.0.0.1:${HOST_PORT}); waiting for the API port"
    for _ in $(seq 1 90); do
      if docker exec "$NAME" bash -c "exec 3<>/dev/tcp/127.0.0.1/${HOST_PORT}" 2>/dev/null; then
        echo "API port open on 127.0.0.1:${HOST_PORT} (NOT yet usable — see below)"; exit 0
      fi
      sleep 2
    done
    # AN OPEN PORT IS NOT READINESS. IB's back-end farms connect after the socket does, and a
    # request made in that window hangs ~4 minutes then fails with "Unable to resolve contract
    # details" -- a message about the CONTRACT for a problem about READINESS. The farm-OK
    # signals (2104 usfarm / 2106 ushmds / 2158 secdefil) are delivered to the API CLIENT, not
    # to this container's stdout, so a shell script cannot see them. The real wait therefore
    # lives in IBSource.wait_until_ready(), where every consumer gets it -- not just this
    # script. Measured 2026-07-27.
    echo "API port did not open in 180s — check: scripts/ib_gateway.sh logs $MODE" >&2
    exit 1
    ;;
  down)   docker rm -f "$NAME" >/dev/null 2>&1 && echo "removed $NAME" || echo "$NAME not running" ;;
  status) docker ps -a --filter "name=^${NAME}$" --format '{{.Names}} | {{.Status}} | {{.Ports}}' ;;
  logs)   docker logs --tail "${3:-60}" "$NAME" ;;
  *) echo "usage: $0 up|down|status|logs [paper|live]" >&2; exit 2 ;;
esac
