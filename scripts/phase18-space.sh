#!/usr/bin/env bash
# Install the Space workspace. --user-only deploys just the desktop integration.
# shellcheck disable=SC2024 # setup.log is owned by the invoking user.
set -euo pipefail
# shellcheck source=scripts/lib.sh
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
bin="$HOME/.local/bin"
data="${XDG_DATA_HOME:-$HOME/.local/share}"
app="$data/myos/space"
packages=(gpredict gnuradio gr-satellites satdump rtl-sdr python3-skyfield stellarium
          python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 libnotify-bin)
case "${1:-}" in
  --user-only|'') ;;
  --packages) printf '%s\n' "${packages[*]}"; exit 0 ;;
  *) printf 'Usage: %s [--user-only|--packages]\n' "$0" >&2; exit 2 ;;
esac

log "== phase18 Space start =="
if [[ "${1:-}" != --user-only ]]; then
    sudo -v
    sudo apt-get update -q >>"$LOG" 2>&1 || log "Space: apt update had problems (continuing)"
    if ! sudo apt-get install --no-install-recommends -y "${packages[@]}" >>"$LOG" 2>&1; then
        log "Space: package group failed, retrying available packages individually"
        for pkg in "${packages[@]}"; do
            sudo apt-get install --no-install-recommends -y "$pkg" >>"$LOG" 2>&1 || log "Space: unavailable $pkg"
        done
    fi
fi

mkdir -p "$app" "$bin"
for f in space.py space_core.py space_ui.py space_gpredict.py ao73.wav ao73-LICENSE; do
    install -m644 "$root/config/space/$f" "$app/$f"
done
install -m755 "$root/config/space/kada-space" "$app/kada-space"
if [[ -d "$app/runtime/usr/bin" ]]; then
    install -Dm755 "$root/config/space/run-packaged" "$app/run-packaged"
    mkdir -p "$app/tool-bin"
    for command in gnuradio-companion gr_satellites rtl_sdr satdump-ui stellarium; do
        if [[ -x "$app/runtime/usr/bin/$command" ]]; then
            ln -sfn ../run-packaged "$app/tool-bin/$command"
        fi
    done
fi
if [[ -e "$bin/kada-space" && ! "$bin/kada-space" -ef "$app/kada-space" ]]; then
    log "Space: $bin/kada-space already exists. Keeping it and using the installed app path."
else
    ln -sfn "$app/kada-space" "$bin/kada-space"
fi
desktop="$data/applications/org.myos.Space.desktop"
mkdir -p "$(dirname "$desktop")"
# A desktop-file Exec field has its own escaping rules. Quote the executable path
# and escape dollars, backticks, backslashes and percent field codes.
python3 - "$root/config/space/org.myos.Space.desktop" "$desktop" "$app/kada-space" <<'PY'
from pathlib import Path
import sys
source, dest, executable = sys.argv[1:]
command = executable.replace("\\", "\\\\\\\\").replace('"', '\\\\"').replace("$", "\\\\$").replace("`", "\\\\`").replace("%", "%%")
Path(dest).write_text(Path(source).read_text().replace("Exec=kada-space", 'Exec="' + command + '"'))
PY
update-desktop-database "$data/applications" 2>/dev/null || true
log "== phase18 Space ready: Super+Space → Space =="
if [[ "${1:-}" != --user-only ]]; then
    missing=()
    for pkg in "${packages[@]}"; do
        [[ "$(dpkg-query -W -f='${db:Status-Status}' "$pkg" 2>/dev/null)" == installed ]] || missing+=("$pkg")
    done
    if (( ${#missing[@]} )); then
        log "Space: packages still missing: ${missing[*]}"
        exit 1
    fi
fi
