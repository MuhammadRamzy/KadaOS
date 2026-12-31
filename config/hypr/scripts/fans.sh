#!/usr/bin/env bash
# Fans.  fans.sh [status|auto|full]
# HP firmware offers two modes only: automatic (2) or full speed (0). Switching needs `bash scripts/phase19-fans.sh` once.
for d in "${FANS_ROOT:-/sys/class/hwmon}"/hwmon*; do [ "$(cat "$d/name" 2>/dev/null)" = hp ] && break; d=; done
f=${d:+$d/pwm1_enable}
[ -e "$f" ] || { echo "This laptop doesn't let Linux control its fans." >&2; exit 1; }
case ${1:-status} in
  status) [ "$(cat "$f")" = 0 ] && m="full speed" || m=automatic; echo "Fans: $m · $(cat "$d"/fan*_input | paste -sd/ | sed 's:/: / :g') rpm";;
  auto|full)
    [ -w "$f" ] || { echo "Set up fan control once: bash ~/KadaOS/scripts/phase19-fans.sh" >&2; exit 1; }
    [ "$1" = full ] && v=0 || v=2; echo "$v" > "$f" || exit 1
    [ "$(cat "$f")" = "$v" ] || { echo "The firmware refused." >&2; exit 1; }
    [ "$1" = full ] && echo "Fans at full speed" || echo "Fans back to automatic";;
  *) echo "usage: fans.sh status|auto|full" >&2; exit 2;;
esac
