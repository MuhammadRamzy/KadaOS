#!/usr/bin/env bash
# Phase 10: system packages for the AI desktop features (OCR + voice). Everything else is user-level.
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
log "== phase10 AI desktop start =="
apt_try python3-numpy python3-gi curl jq tesseract-ocr tesseract-ocr-eng tesseract-ocr-mal podman mpv whisper.cpp libggml0-backend-vulkan vulkan-tools ffmpeg
# the model server; install-ai.sh runs it as your own service, so the system one stays off
if ! command -v ollama >/dev/null; then curl -fsSL https://ollama.com/install.sh | sh >>"$LOG" 2>&1 || log "FAILED: Ollama"; sudo systemctl disable --now ollama >>"$LOG" 2>&1 || true; fi
bash "$root/scripts/install-ai.sh" | tee -a "$LOG" || { log "install-ai FAILED"; exit 1; }
log "== phase10 done =="
