#!/usr/bin/env bash
# healthcheck: is this laptop healthy right now? (desktop-check.sh asks the other question: does the desktop match the repo?)
#   healthcheck            PASS / WARN / FAIL for each check, with the fix. Exit code = number of FAILs.
#   healthcheck --tools    also print each developer tool's version
#   healthcheck --notify   print nothing; one notification when something FAILs (the daily myos-health.timer runs this)
# Read-only: it never changes anything. Fixes that need your password are shown as `! sudo …` for you to run.
set -u
case "${1:-}" in ""|--tools|--notify) ;; *) sed -n '2,6p' "$0" | cut -c3-; exit 2;; esac
mode=${1:-}
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$HOME/.local/share/fnm:$HOME/.bun/bin:$PATH"
fails=0; warns=0; failed=()
say(){ [ "$mode" = --notify ] || printf "$@"; }
pass(){ say '  \e[32mPASS\e[0m %s\n' "$1"; }
info(){ say '  \e[2mINFO\e[0m %s\n' "$1"; }
hint(){ [ -n "${1:-}" ] && say '  \e[2m→ %s\e[0m' "$1"; say '\n'; }
warn(){ warns=$((warns+1)); say '  \e[33mWARN\e[0m %s' "$1"; hint "${2:-}"; }
fail(){ fails=$((fails+1)); failed+=("$1"); say '  \e[31mFAIL\e[0m %s' "$1"; hint "${2:-}"; }
section(){ say '%s\n' "$1"; }
have(){ command -v "$1" >/dev/null; }
hdd="/run/media/$USER/Common Files"

section "System"
f=$(systemctl --failed --no-legend --plain 2>/dev/null | awk '{print $1}' | tr '\n' ' ')
[ -z "$f" ] && pass "no failed system services" || fail "failed system services: $f" "journalctl -b -u NAME"
f=$(systemctl --user --failed --no-legend --plain 2>/dev/null | awk '{print $1}' | tr '\n' ' ')
[ -z "$f" ] && pass "no failed user services" || fail "failed user services: $f" "journalctl --user -b -u NAME"
read -r used avail < <(df --output=pcent,avail -B1G / | tail -1 | tr -d '%')
if [ "$used" -ge 95 ]; then fail "system disk ${used}% full (${avail} GB free)" "disk  (or Super+Space → Storage)"
elif [ "$used" -ge 90 ]; then warn "system disk ${used}% full (${avail} GB free)" "disk"
else pass "system disk ${used}% used (${avail} GB free)"; fi
mem=$(awk '/MemTotal/{t=$2} /MemAvailable/{a=$2} END{print int(a*100/t)}' /proc/meminfo)
[ "$mem" -ge 10 ] && pass "memory: ${mem}% available" || warn "memory: only ${mem}% available" "btop (Ctrl+Shift+Esc)"
oom=$(journalctl -k --since -24h -q -o cat -g 'oom-kill:' 2>/dev/null | grep -v '/job-' | grep -o 'task=[^,]*' | sort -u | tr '\n' ' ')
[ -z "$oom" ] && pass "no out-of-memory kills in 24 h" || warn "out-of-memory kills in 24 h: $oom" "use \`job --mem\` for heavy work"
t=$(for z in /sys/class/thermal/thermal_zone*; do [ "$(cat "$z/type")" = x86_pkg_temp ] && echo $(( $(cat "$z/temp") / 1000 )); done | head -1)
if [ -z "$t" ]; then info "CPU temperature not readable"
elif [ "$t" -ge 95 ]; then fail "CPU at ${t}°C" "check the vents; Super+Shift+P → balanced"
elif [ "$t" -ge 85 ]; then warn "CPU at ${t}°C" "Super+Shift+P → balanced"
else pass "CPU at ${t}°C"; fi
[ "$(timedatectl show -p NTPSynchronized --value 2>/dev/null)" = yes ] && pass "clock synced" || warn "clock not synced" "timedatectl"
g=""; for u in swaync.service waybar.service; do [ -e "/etc/systemd/user/graphical-session.target.wants/$u" ] && g="${g:+$g }$u"; done
# Ubuntu enables these for every user, so the login screen's own session tries them and logs failures each boot.
# Yours run anyway: swaync from your own enable link, Waybar from its supervisor.
[ -z "$g" ] && pass "login screen doesn't start desktop bars" || warn "login screen tries to start $g (boot errors)" "! sudo systemctl --global disable $g"
[ -e /run/reboot-required ] && warn "a reboot is needed to finish updates" "reboot when convenient" || pass "no reboot needed"
systemctl is-enabled --quiet unattended-upgrades 2>/dev/null && pass "security updates install automatically" \
  || warn "automatic security updates are off" "! sudo systemctl enable --now unattended-upgrades"

section "Storage and backup"
if systemctl is-active --quiet smartmontools; then pass "disk health monitor (smartd) running"
else warn "disk health monitor (smartd) not running" "! sudo install -m644 ~/KadaOS/config/health/smartd.conf /etc/smartd.conf && sudo systemctl restart smartmontools"; fi
mountpoint -q "$hdd" && pass "external HDD connected ($(df --output=avail -B1G "$hdd" | tail -1 | tr -d ' ') GB free)" || info "external HDD not plugged in"
dangling=$(find "$HOME/work" "$HOME/Projects" -maxdepth 10 -type l -lname '*/build-cache/*' ! -exec test -e {} \; -print 2>/dev/null | wc -l)
[ "$dangling" = 0 ] || info "$dangling build cache(s) are on the HDD: builds there wait for it (disk hdd)"
if [ ! -f "$HOME/.config/restic/password-backed-up" ]; then
  fail "backup is off" "save ~/.config/restic/password somewhere safe, then: touch ~/.config/restic/password-backed-up"
else
  m="$HOME/.local/state/setup/last-backup"
  d=$([ -f "$m" ] && echo $(( ($(date +%s) - $(stat -c %Y "$m")) / 86400 )) || echo never)
  if [ "$d" = never ]; then fail "no backup yet" "plug in the HDD; it runs within the hour (or ~/Scripts/backup.sh)"
  elif [ "$d" -gt 7 ]; then fail "last backup $d days ago" "plug in the HDD"
  elif [ "$d" -gt 2 ]; then warn "last backup $d days ago" "plug in the HDD"
  else pass "last backup $([ "$d" = 0 ] && echo today || echo "$d day(s) ago")"; fi
  systemctl --user is-enabled --quiet myos-backup.timer && pass "automatic backup timer on" \
    || fail "automatic backup timer off" "systemctl --user enable --now myos-backup.timer"
fi

section "Hardware"
if have nvidia-smi; then
  g=$(timeout 10 nvidia-smi --query-gpu=name,temperature.gpu --format=csv,noheader 2>/dev/null) \
    && pass "GPU: $g°C" || fail "NVIDIA driver not answering" "reboot; if it persists: nvidia-smi"
fi
if have battery-health; then
  b=$(timeout 20 battery-health --json 2>/dev/null | python3 -c 'import json,sys; d=json.load(sys.stdin); print(int(d["health"]), d["cycles"])' 2>/dev/null)
  if [ -n "$b" ]; then set -- $b; [ "$1" -ge 80 ] && pass "battery health $1% ($2 cycles)" || warn "battery health $1% ($2 cycles)" "battery-health"; fi
fi

section "Network and security"
getent hosts github.com >/dev/null && pass "internet (DNS) works" || warn "no internet (DNS lookup failed)" "Super+Space → Wi-Fi"
systemctl is-active --quiet ufw && pass "firewall on" || fail "firewall off" "! sudo ufw enable"
# Tailscale is optional (not used here): only reported when installed.
if have tailscale; then tailscale status >/dev/null 2>&1 && pass "Tailscale connected" || info "Tailscale not connected (tailscale up)"; fi
if have security-check; then
  n=$(timeout 60 security-check --json 2>/dev/null | python3 -c 'import json,sys; print(sum(c["state"]=="bad" for c in json.load(sys.stdin)["checks"]))' 2>/dev/null)
  case "$n" in
    0) pass "security checkup: nothing urgent";;
    "") warn "security checkup didn't finish" "security-check";;
    *) warn "security checkup: $n to fix soon" "security-check";;
  esac
fi

section "Services"
# The service, not `docker info`: you're kept out of the root-equivalent docker group on purpose (security-check).
if have docker; then systemctl is-active --quiet docker && pass "Docker running" || warn "Docker not running" "! sudo systemctl start docker"; fi
if systemctl --user is-enabled --quiet ollama-local 2>/dev/null; then
  curl -s --max-time 3 127.0.0.1:11434/api/version >/dev/null && pass "local AI (Ollama) answering" || warn "local AI (Ollama) not answering" "systemctl --user restart ollama-local"
fi
for u in system-adapt.service docs-index.timer myos-health.timer; do
  systemctl --user is-enabled --quiet "$u" 2>/dev/null || continue
  systemctl --user is-active --quiet "$u" && pass "$u active" || fail "$u not active" "systemctl --user restart $u"
done

section "Tools"
miss=(); n=0
for t in git gh zsh tmux starship zoxide fzf eza bat fd rg lazygit lazydocker uv node pnpm bun cargo go java clang docker code ollama restic sops age qemu-system-x86_64 nmap tshark; do
  if ! have "$t"; then miss+=("$t"); continue; fi; n=$((n+1))
  [ "$mode" = --tools ] || continue
  case $t in go) a=version;; tmux) a=-V;; restic) a=version;; *) a=--version;; esac
  say '       %-10s %s\n' "$t" "$(COREPACK_ENABLE_DOWNLOAD_PROMPT=0 timeout 10 "$t" $a 2>&1 | grep -vi 'could not connect' | head -1)"
done
[ ${#miss[@]} = 0 ] && pass "$n developer tools installed" || fail "missing tools: ${miss[*]}" "re-run the matching ./kada component"
[ "$mode" = --tools ] || say '  \e[2m(versions: healthcheck --tools)\e[0m\n'

say '\n%s\n' "$([ $fails = 0 ] && echo "Healthy: no failures, $warns warning(s)." || echo "$fails failure(s), $warns warning(s).")"
if [ "$mode" = --notify ] && [ $fails -gt 0 ] && have notify-send; then
  notify-send -a "Health check" -i dialog-warning "Health check: $fails problem(s)" "$(printf '• %s\n' "${failed[@]}")
Details: healthcheck" || true
fi
exit "$fails"
