#!/usr/bin/env bash
# Local SearXNG (free metasearch) for AI web answers. Container is created stopped; the chat starts it on demand.
# Rootless Podman, not Docker: starting it must not need the docker group, which equals root.
#   bash scripts/install-search.sh          create/refresh the container
#   podman rm -f searxng                    remove it (config in ~/.config/searxng)
set -euo pipefail
cfg=~/.config/searxng; mkdir -p "$cfg"
if [ ! -f "$cfg/settings.yml" ]; then
  sed "s/SECRET_KEY_PLACEHOLDER/$(head -c 32 /dev/urandom | od -An -tx1 | tr -d ' \n')/" \
    "$(dirname "$0")/../config/searxng/settings.yml" > "$cfg/settings.yml"; chmod 644 "$cfg/settings.yml"  # container user must read it; key only signs localhost cookies
fi
command -v podman >/dev/null || { echo "Podman is missing: sudo apt install podman" >&2; exit 1; }
podman pull -q docker.io/searxng/searxng:latest >/dev/null
# 127.0.0.1 only: never reachable from the LAN. No --restart: it runs only while used.
# Mount only the settings file read-only: mounting the folder lets the image chown it to its own user.
podman create --replace --name searxng -p 127.0.0.1:8888:8080 -v "$cfg/settings.yml:/etc/searxng/settings.yml:ro" \
  --cap-drop ALL --cap-add CHOWN --cap-add SETGID --cap-add SETUID docker.io/searxng/searxng:latest >/dev/null
echo "searxng container ready (stopped). Test: podman start searxng && curl -s 'http://127.0.0.1:8888/search?q=test&format=json' | head -c 200"
