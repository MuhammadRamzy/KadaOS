#!/usr/bin/env bash
# Memory, so a heavy day slows down one app instead of freezing the laptop:
#   1. compressed swap in RAM (zram) that holds more and is used before the slow SSD swap file (needs a restart the first time)
#   2. when memory really runs out, systemd-oomd stops one app, terminal tab or job before everything stalls
#   3. the desktop itself (Hyprland, bar, launcher) keeps its memory
# Undo: sudo rm /etc/sysctl.d/99-swappiness.conf /etc/systemd/oomd.conf.d/60-myos.conf /etc/systemd/system/{user@.service,user.slice,user-.slice,session-.scope}.d/60-myos-memory.conf
#       sudo mv /etc/default/zramswap.myos-backup /etc/default/zramswap   then restart
set -uo pipefail
. "$(dirname "${BASH_SOURCE[0]}")/lib.sh"
put() { sudo install -d "$(dirname "$1")" && printf '%b' "$2" | sudo tee "$1" >/dev/null || { log "memory tuning: can't write $1"; exit 1; }; }
apt_try zram-tools systemd-oomd
[ -f /etc/default/zramswap ] || { log "zram-tools isn't installed"; exit 1; }
sudo cp -n /etc/default/zramswap /etc/default/zramswap.myos-backup 2>/dev/null || true
# zstd packs ~3:1 (lz4 measured 2.6:1 here); 100% is the uncompressed size, so a full zram costs about a third of RAM
put /etc/default/zramswap 'ALGO=zstd\nPERCENT=100\nPRIORITY=100\n'
# With swap in RAM, moving idle pages early is cheap: the kernel docs suggest >100. page-cluster 0: no read-ahead, zram has no seeks.
put /etc/sysctl.d/99-swappiness.conf 'vm.swappiness=150\nvm.page-cluster=0\nvm.watermark_boost_factor=0\nvm.watermark_scale_factor=125\n'
# Ubuntu's defaults (50% stalled, swap not watched) never fired in the freeze of 2026-12-30: 30% stalled, swap 94% full.
put /etc/systemd/oomd.conf.d/60-myos.conf '[OOM]\nSwapUsedLimit=85%\n'
put /etc/systemd/system/user@.service.d/60-myos-memory.conf '[Service]\nManagedOOMSwap=kill\nManagedOOMMemoryPressure=kill\nManagedOOMMemoryPressureLimit=30%\n'
# Hyprland runs in session-N.scope; protection only counts if the slices above it have it too
put /etc/systemd/system/user.slice.d/60-myos-memory.conf '[Slice]\nMemoryLow=768M\n'
put /etc/systemd/system/user-.slice.d/60-myos-memory.conf '[Slice]\nMemoryLow=768M\n'
put /etc/systemd/system/session-.scope.d/60-myos-memory.conf '[Scope]\nMemoryLow=768M\n'
sudo systemctl daemon-reload && sudo systemctl restart systemd-oomd || { log "memory tuning: systemd-oomd didn't restart"; exit 1; }
if [ "$(cat /sys/block/zram0/disksize 2>/dev/null || echo 0)" -gt $(( $(awk '/MemTotal/{print $2}' /proc/meminfo) * 900 )) ]; then
  log "memory protection is on"
else   # not restarted here: that would push everything in zram back into RAM at once
  log "memory protection is on; restart the laptop for the bigger compressed swap"
fi
