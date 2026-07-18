#!/usr/bin/env bash
# bd-session-sync.sh — SessionStart hook: ensure `bd` exists, then sync the ticket DB.
#
# Why: beads' open-work SoT is a Dolt DB synced over a dedicated git ref
# (refs/dolt/data on origin, driven by `.beads/config.yaml` sync.remote). Its
# working data never lands in the main file tree, so a fresh clone (cloud /
# fornax / another Mac) sees a STALE ready-list until it pulls. This hook makes
# `bd dolt pull` a hard session-start step and, on hosts without bd (Linux
# cloud containers), installs the matching binary first.
#
# Design rules:
#   - Idempotent + fail-soft: never block a session on a network hiccup (always exit 0).
#   - Local macOS (brew-managed bd already present): pull only, no install.
#   - Version PINNED to match the team DB format — bump BD_VERSION in lockstep
#     with the brew formula / .beads schema, not to "latest".
set -uo pipefail

BD_VERSION="1.1.0"   # keep in lockstep with `brew info beads`; DB format is version-coupled
INSTALL_DIR="${HOME}/.local/bin"

log() { printf '[bd-session-sync] %s\n' "$*" >&2; }

# Portable timeout: GNU `timeout` (Linux), `gtimeout` (macOS+coreutils), else bare.
run_to() {
  local secs="$1"; shift
  if command -v timeout >/dev/null 2>&1; then timeout "${secs}s" "$@"
  elif command -v gtimeout >/dev/null 2>&1; then gtimeout "${secs}s" "$@"
  else "$@"; fi
}

ensure_bd() {
  if command -v bd >/dev/null 2>&1; then return 0; fi

  local os arch asset url
  os="$(uname -s | tr '[:upper:]' '[:lower:]')"   # linux / darwin
  case "$(uname -m)" in
    x86_64|amd64)  arch="amd64" ;;
    aarch64|arm64) arch="arm64" ;;
    *) log "unsupported arch $(uname -m); skipping bd install"; return 1 ;;
  esac
  # Only auto-install on Linux (cloud). On macOS bd is expected via Homebrew.
  if [ "$os" != "linux" ]; then
    log "bd not found and host is $os (expected brew-managed); skipping auto-install"
    return 1
  fi

  asset="beads_${BD_VERSION}_${os}_${arch}.tar.gz"
  url="https://github.com/gastownhall/beads/releases/download/v${BD_VERSION}/${asset}"
  log "installing bd ${BD_VERSION} (${os}/${arch}) -> ${INSTALL_DIR}"
  mkdir -p "${INSTALL_DIR}"
  local tmp; tmp="$(mktemp -d)"
  if curl -fsSL "$url" -o "${tmp}/bd.tgz" 2>/dev/null && tar -xzf "${tmp}/bd.tgz" -C "${tmp}" 2>/dev/null; then
    # release tarball contains a `bd` binary (possibly under a subdir)
    local bin; bin="$(find "${tmp}" -type f -name bd | head -1)"
    if [ -n "$bin" ]; then
      install -m 0755 "$bin" "${INSTALL_DIR}/bd"
      rm -rf "${tmp}"
      log "bd installed; ensure ${INSTALL_DIR} is on PATH"
      export PATH="${INSTALL_DIR}:${PATH}"
      return 0
    fi
  fi
  rm -rf "${tmp}"
  log "bd install failed (network?); ticket sync skipped this session"
  return 1
}

sync_tickets() {
  # Only when this is a bd repo with a configured sync.remote.
  [ -d .beads ] || { log "no .beads/ here; skipping pull"; return 0; }
  command -v bd >/dev/null 2>&1 || return 0
  log "bd dolt pull (sync ticket DB from refs/dolt/data)"
  # 90s: first pull on a cold clone spins up the embedded Dolt server before pulling.
  run_to 90 bd dolt pull >/dev/null 2>&1 || log "bd dolt pull skipped/failed (offline or cold-start timeout); continuing"
  # Code + PR collision avoidance (cheap, fail-soft).
  run_to 20 git fetch --quiet origin >/dev/null 2>&1 || true
}

ensure_bd || true
sync_tickets || true
exit 0
