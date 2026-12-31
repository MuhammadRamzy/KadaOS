#!/usr/bin/env bash
# Phase 11: Google Antigravity (official apt repo) + the multi-agent workflow (user-level part).
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
log "== phase11 agents start =="
if ! command -v antigravity >/dev/null; then
  sudo mkdir -p /etc/apt/keyrings
  curl -fsSL https://us-central1-apt.pkg.dev/doc/repo-signing-key.gpg | sudo gpg --dearmor --yes -o /etc/apt/keyrings/antigravity-repo-key.gpg
  echo "deb [signed-by=/etc/apt/keyrings/antigravity-repo-key.gpg] https://us-central1-apt.pkg.dev/projects/antigravity-auto-updater-dev/ antigravity-debian main" \
    | sudo tee /etc/apt/sources.list.d/antigravity.list >/dev/null
  sudo apt-get update >>"$LOG" 2>&1
  apt_try antigravity
  log "other packages in the Antigravity repo: $(apt-cache search --names-only antigravity | cut -d' ' -f1 | tr '\n' ' ')"
fi
apt_try tmux
bash "$root/scripts/install-agents.sh" | tee -a "$LOG" || { log "install-agents FAILED"; exit 1; }
log "== phase11 done =="
