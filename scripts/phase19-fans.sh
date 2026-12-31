#!/usr/bin/env bash
# Fan switch (System panel, fans.sh): lets you choose automatic or full speed without a password. Asks for your password once.
#   bash scripts/phase19-fans.sh            set it up      bash scripts/phase19-fans.sh remove     undo
set -euo pipefail
[ "$(id -u)" != 0 ] || { echo "Run this as yourself, without sudo: bash scripts/phase19-fans.sh" >&2; exit 1; }
rule=/etc/udev/rules.d/61-myos-fans.rules
f=$(for d in /sys/class/hwmon/hwmon*; do if [ "$(cat "$d/name")" = hp ]; then echo "$d/pwm1_enable"; fi; done)
if [ "${1:-}" = remove ]; then
  if [ -w "$f" ]; then echo 2 > "$f"; fi
  sudo rm -f "$rule"; if [ -e "$f" ]; then sudo chgrp root "$f"; sudo chmod 644 "$f"; fi
  echo "Fan switch removed; the fans are automatic."; exit 0
fi
[ -e "$f" ] || { echo "This laptop doesn't let Linux control its fans." >&2; exit 1; }
sudo tee "$rule" >/dev/null <<'R'
# KadaOS: members of plugdev may switch the HP fans between automatic and full speed (nothing else)
ACTION=="add", SUBSYSTEM=="hwmon", ATTR{name}=="hp", TEST=="pwm1_enable", RUN+="/bin/sh -c 'chgrp plugdev /sys%p/pwm1_enable; chmod g+w /sys%p/pwm1_enable'"
R
sudo udevadm control --reload
sudo chgrp plugdev "$f"; sudo chmod g+w "$f"
[ -w "$f" ] && echo "Done. Switch the fans in the System panel, or: ~/.config/hypr/scripts/fans.sh full | auto"
