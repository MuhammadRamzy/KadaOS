#!/usr/bin/env bash
# Top bar (waybar) visibility. Mode is remembered in ~/.config/hypr/bar-mode.
#   bar.sh on | off | auto   set the mode (auto = hidden, shows when the mouse touches the top edge)
#   bar.sh toggle            show/hide (Super+Shift+B)
#   bar.sh start             apply the saved mode (run at login)
# The supervisor restarts Waybar after a crash or a blocked main loop.
MODE_FILE="$HOME/.config/hypr/bar-mode"
RT="${XDG_RUNTIME_DIR:-/tmp}"; AUTO_CFG="$RT/waybar-auto.json"; SUP_PID="$RT/bar-supervisor.pid"; WATCH_PID="$RT/bar-watch.pid"
mode=$(cat "$MODE_FILE" 2>/dev/null || echo on)

stop() {
  for f in "$SUP_PID" "$WATCH_PID"; do kill "$(cat "$f" 2>/dev/null)" 2>/dev/null; rm -f "$f"; done
  pkill -x waybar; pkill -x swaync-client   # its watcher would be orphaned
  for _ in 1 2 3 4 5 6 7 8; do pgrep -x waybar >/dev/null || break; sleep 0.1; done
}

apply() {
  stop
  case $mode in
    off) ;;
    auto)
      # Same bar, but floats over windows (no reserved space) and starts hidden.
      python3 -c 'import json,sys; c=json.load(open(sys.argv[1])); c.update(exclusive=False, layer="overlay", start_hidden=True); json.dump(c, open(sys.argv[2], "w"))' \
        ~/.config/waybar/config.jsonc "$AUTO_CFG"
      setsid -f "$0" supervise -c "$AUTO_CFG" -s ~/.config/waybar/style.css >/dev/null 2>&1
      setsid -f "$0" watch >/dev/null 2>&1 ;;
    *) setsid -f "$0" supervise >/dev/null 2>&1 ;;
  esac
}

case ${1:-start} in
  on|off|auto) mode=$1; echo "$mode" > "$MODE_FILE"; apply
               notify-send -a KadaOS -t 1500 -i view-reveal-symbolic "Top bar" "Mode: $mode" 2>/dev/null ;;
  toggle) if [ "$mode" = on ]; then exec "$0" off; else exec "$0" on; fi ;;
  start) apply ;;
  supervise)
    shift; echo $$ > "$SUP_PID"
    wb='' timer=''
    trap 'kill ${timer:+"$timer"} ${wb:+"$wb"} 2>/dev/null; exit 0' TERM INT
    fails=0
    while :; do
      t0=$SECONDS; waybar "$@" >/dev/null 2>&1 & wb=$!
      blocked_since='' hung=0
      while kill -0 "$wb" 2>/dev/null; do
        sleep 5 & timer=$!
        wait "$timer"; timer=
        { reason=$(<"/proc/$wb/wchan"); } 2>/dev/null || break
        # Waybar's main thread does not normally spend seconds writing to a full pipe.
        if [[ $reason != *pipe_write ]]; then
          blocked_since=
          continue
        fi
        blocked_since=${blocked_since:-$SECONDS}
        if (( SECONDS - blocked_since >= 15 )); then
          if kill -KILL "$wb" 2>/dev/null; then
            hung=1
            logger -t myos-waybar "Restarting Waybar (PID $wb): main thread blocked writing to a pipe"
          fi
          break
        fi
      done
      wait "$wb" 2>/dev/null; wb=
      # Back off after repeated startup failures or freezes soon after launch.
      if (( SECONDS - t0 < 10 || (hung && SECONDS - t0 < 60) )); then
        fails=$((fails + 1))
      else
        fails=0
      fi
      [ "$fails" -ge 5 ] && { notify-send -a KadaOS -u critical "Top bar keeps failing" "Run: waybar  (in a terminal) to see why"; sleep 60; fails=0; }
      sleep 2
    done ;;
  watch)
    echo $$ > "$WATCH_PID"; exec python3 "$(dirname "$0")/bar-watch.py" ;;   # socket-based, no process per poll
  *) echo "usage: bar.sh on|off|auto|toggle|start" >&2; exit 2 ;;
esac
