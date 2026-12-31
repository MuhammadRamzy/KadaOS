#!/usr/bin/env bash
# Control center switches.  cc-toggle.sh <wifi|bt|night|tablet|dnd|mic|sound> [on|off|flip]
# Exit code and message come from the tool itself, so the panel can say why something didn't work.
S=~/.config/hypr/scripts
muted(){ wpctl get-volume "$1" | grep -q MUTED; }
state(){ case $1 in
  wifi)   [ "$(nmcli radio wifi)" = enabled ];;
  bt)     bluetoothctl show | grep -q 'Powered: yes';;
  night)  pgrep -x wlsunset >/dev/null;;
  tablet) [ "$($S/tablet-control.py status)" = on ];;
  dnd)    [ "$(swaync-client -D -sw)" = true ];;
  mic)    ! muted @DEFAULT_AUDIO_SOURCE@;;
  sound)  ! muted @DEFAULT_AUDIO_SINK@;;
  *)      echo "usage: cc-toggle.sh wifi|bt|night|tablet|dnd|mic|sound [on|off|flip]" >&2; exit 2;;
esac; }
want=${2:-flip}
[ "$want" = flip ] && { state "$1" && want=off || want=on; }
[ "$want" = on ] && mute=0 || mute=1
case $1 in
  wifi)   nmcli radio wifi "$want";;
  bt)     rfkill unblock bluetooth 2>/dev/null; bluetoothctl power "$want";;
  night)  trap 'sleep 0.2; pkill -RTMIN+17 waybar' EXIT; if [ "$want" = off ]; then pkill -x wlsunset || true
          else pgrep -x wlsunset >/dev/null || setsid -f wlsunset -t 4000 -T 4001 -S 06:30 -s 19:00 >/dev/null 2>&1; fi;;
  tablet) if [ "$want" = on ]; then $S/tablet-control.py start; else $S/tablet-control.py stop; fi;;
  dnd)    if [ "$want" = on ]; then swaync-client -dn -sw; else swaync-client -df -sw; fi;;
  mic)    wpctl set-mute @DEFAULT_AUDIO_SOURCE@ "$mute";;
  sound)  wpctl set-mute @DEFAULT_AUDIO_SINK@ "$mute";;
  *)      state "$1";;
esac
rc=$?
pkill -RTMIN+8 waybar 2>/dev/null
exit $rc
