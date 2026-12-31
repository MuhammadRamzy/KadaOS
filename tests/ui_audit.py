#!/usr/bin/env python3
"""Off-screen UI/UX audit of every native KadaOS app (run through tests/run-all.sh).

  python3 tests/ui_audit.py              # driver: builds the sandbox, runs every scenario
  python3 tests/ui_audit.py app NAME OUT # one scenario, in-process (the driver calls this)

Each app starts normally inside a sandbox: throwaway HOME and runtime dir, GTK broadway (no
screen), a private D-Bus that can't auto-start services, portals off, live-session variables
removed, and stub commands first on PATH. Read-only `hyprctl`/`systemctl` queries pass through so
real shortcuts show; anything that changes the system is blocked and reported. Your clipboard is
replaced by sample data. After the app settles, every window is screenshotted and checked.
"""
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
DESKTOP, AI = ROOT / "config/desktop", ROOT / "config/ai"

# name: (entry, argv, stdin, settle seconds, steps). Step: (text to type, must see, must not see)
SCENARIOS = {
    "launcher": ("run", ["run.py"], None, 2.0, [
        ("hydration", ["Hydration: drank water"], []),
        ("pad control", ["Pad control: laptop mouse + keyboard on the tablet"], ["Hydration: drank water"]),
        ("wi-fi", ["Wi-Fi networks"], []),
        ("agent", ["Agent tasks: give Claude or Codex a task"], []),
        ("record", ["Record screen (start / stop)"], []),
        ("trust", ["Network trust: Home / Work / Public"], []),
        ("tidy", ["Downloads: tidy (preview)", "Downloads: tidy now"], []),
        ("bluetoth", ["Bluetooth devices"], []),
        ("volume", ["Settings: Sound"], []),
        ("move window left", ["Move window left", "Keyboard shortcut", "Super", "Shift", "←"], []),
        ("best biryani kochi", ["Search Google for “best biryani kochi”", "Ask the assistant: best biryani kochi"], []),
        ("yt lofi", ["Search YouTube for “lofi”"], []),
        ("help", ["Enter on text that matches nothing searches Google in Chrome"], []),
        ("? why is my disk full", ["Ask the assistant: why is my disk full"], ["Search Google"]),
        ("> htop", ["Run in a terminal: htop"], []),
        ("git status", ["Run in a terminal: git status"], []),
        ("make the screen dimmer", ["Search Google for “make the screen dimmer”"], ["Run in a terminal: make the screen dimmer"]),
        ("volume 30", ["Set volume to 30 %"], []),
        ("timer 10 min tea", ["(in 10 min) · tea"], []),
        ("remind me in 20 min to call Ali", ["(in 20 min) · call Ali"], []),
        ("meeting with Ali tomorrow 3pm", ["Add to calendar: Meeting with Ali", "Tomorrow, 3:00 – 4:00 PM"], []),
        ("kill 3000", ["Stop what's using port 3000"], []),
        ("volume", ["Type a value: volume 30"], []),
        ("nmap", ["Security tool: nmap", "Security recipe: Quick port scan (top 100)"], []),
        ("ocr", ["Read text from the screen (OCR, copies it)"], []),
        ("ros", ["ROS 2 terminal (Lyrical)"], []),
        ("ring my phone", ["Phone: ring it (find my phone)"], []),
        ("ssh", ["Remote: terminal on a device…"], []),
        ("hyprland", ["Edit: Shortcuts and window rules (Hyprland)"], []),
    ]),
    "cheatsheet": ("cheatsheet", ["cheatsheet.py"], None, 2.0, [
        ("zzzz", ["No matching shortcuts"], ["Pad control on/off"]),
        ("pad control", ["Pad control on/off"], ["No matching shortcuts"]),      # the search box is still there to correct it
    ]),
    "picker-list": ("pick", ["pick.py", "--list", "--title", "Sample menu"], "Alpha\tfolder-symbolic\tfirst\nBravo\nCharlie\n", 1.5, [
        ("bra", ["Bravo"], ["Alpha", "Charlie"]),
    ]),
    "picker-grid": ("pick", ["pick.py", "--grid", "--title", "Sample grid"],
                    "".join(f"Tile {i}\tfolder-symbolic\n" for i in range(1, 7)), 1.5, [
        ("tile 4", ["Tile 4"], ["Tile 1"]),
    ]),
    "picker-input": ("pick", ["pick.py", "--input", "--title", "Rename file"], None, 1.5, []),
    "security-lab": ("pick", ["pick.py", "--list", "--title", "Security lab · webshop-audit", "--placeholder", "Search tools, checks and evidence"], "seclab", 2.0, [
        ("tshark", ["tshark"], ["masscan"]),
    ]),
    "panel-control": ("panel", ["panel.py", "control"], None, 3.0, []),
    "panel-control-edit": ("panel", ["panel.py", "control"], None, 3.0, []),
    "panel-control-back": ("panel", ["panel.py", "control"], None, 3.0, []),
    "never-freezes-a": ("panel", ["panel.py", "control"], None, 1.0, []),
    "never-freezes-b": ("panel", ["panel.py", "control"], None, 1.0, []),
    "panel-sound": ("panel", ["panel.py", "sound"], None, 2.5, []),
    "panel-system": ("panel", ["panel.py", "system"], None, 3.0, []),
    "panel-assistant": ("panel", ["panel.py", "assistant"], None, 2.5, []),
    "panel-wifi": ("panel", ["panel.py", "wifi"], None, 2.5, []),
    "panel-bluetooth": ("panel", ["panel.py", "bluetooth"], None, 2.5, []),
    "panel-clipboard": ("panel", ["panel.py", "clipboard"], None, 2.5, [
        ("example", ["https://example.com"], ["Hello from the sandbox clipboard"]),
    ]),
    "panel-calendar": ("panel", ["panel.py", "calendar"], None, 2.5, [
        ("dentist tomorrow 4pm", ["Dentist · Tomorrow, 4:00 – 5:00 PM · Enter adds it"], []),
        ("dentist", ["Say when: tomorrow 3pm · friday 3-4pm · 6 jan"], ["Enter adds it"]),
    ]),
    "panel-inbox": ("panel", ["panel.py", "inbox"], None, 2.5, []),
    "panel-remote": ("panel", ["panel.py", "remote"], None, 3.0, [
        ("pi", ["pi5", "pi-zero"], ["jetson"]),
    ]),
    "panel-remote-empty": ("panel", ["panel.py", "remote"], None, 2.5, []),
    "panel-remote-nearby": ("panel", ["panel.py", "remote"], None, 3.5, []),
    "panel-remote-setup": ("panel", ["panel.py", "remote"], None, 2.5, []),
    "panel-remote-add": ("panel", ["panel.py", "remote"], None, 2.5, []),
    "panel-remote-detail": ("panel", ["panel.py", "remote"], None, 3.5, []),
    "panel-remote-edit": ("panel", ["panel.py", "remote"], None, 3.5, []),
    "panel-phone": ("panel", ["panel.py", "phone"], None, 2.5, []),
    "panel-phone-away": ("panel", ["panel.py", "phone"], None, 2.5, []),
    "panel-phone-setup": ("panel", ["panel.py", "phone"], None, 2.5, []),
    "panel-storage": ("panel", ["panel.py", "storage"], None, 2.5, []),
    "panel-security": ("panel", ["panel.py", "security"], None, 2.5, []),
    "panel-battery": ("panel", ["panel.py", "battery"], None, 2.5, []),
    "panel-projects": ("panel", ["panel.py", "projects"], None, 2.5, []),
    "panel-services": ("panel", ["panel.py", "services"], None, 2.5, []),
    "panel-tasks": ("panel", ["panel.py", "tasks"], None, 2.5, []),
    "file-actions": ("fileactions", ["fileactions.py"], None, 2.0, []),
    "chat": ("chat", ["chat.py"], None, 3.5, [
        ("/la", ["/layout"], []),
    ]),
    "chat-sample-conversation": ("chat", ["chat.py"], None, 3.5, []),
    "hydration": ("hydration_panel", ["hydration.py"], None, 1.5, []),
}
# run only when named (python3 tests/ui_audit.py launcher-live-ai): they use the real local AI, whose answers vary; the long wait is the model loading from disk
SLOW = 1.0            # seconds every tool takes in "never-freezes-*" (two halves of the pages, so they can run side by side)
STALL = 0.6           # the longest the window may stop responding (building a big page off-screen takes up to ~0.4 s)
NO_CLICK = ("wifi", "bluetooth")       # these talk to the real NetworkManager / BlueZ over the system bus: never click there

EXTRA_SCENARIOS = {
    "launcher-live-ai": ("run", ["run.py"], None, 22.0, [("make the screen dimmer", ["✦ Brightness down"], ["Run in a terminal: make the screen dimmer"])]),
}
MUST_SEE_ON_OPEN = {
    "panel-control": ["Control center", "Needs you", "1 waiting on you", "Notifications", "3 unread", "Sample Wi-Fi", "Sample headphones", "Microphone", "Muted",
                      "Keep awake", "Profile", "42%", "51%", "Balanced", "Sample Song · Sample Artist", "Screenshot", "Projects", "Storage", "Memory", "Free disk"],
    "panel-sound": ["Output", "Speaker", "Headset", "Microphone", "Built-in mic", "36%", "Muted", "Apps playing", "Chrome · Lofi radio", "Sound settings"],
    "panel-system": ["Processor", "Memory", "Disk", "free of", "Every process"],
    "panel-assistant": ["Open chat", "Dictate", "New agent", "Local model", "Coding agents", "Claude · webshop", "Needs you", "Codex · api-server"],
    "panel-calendar": ["Coming up", "Today", "Sample holiday", "All day", "Sample review", "Room 2", "Join", "Tomorrow", "Lunch with Ali & Sam", "Timers and alarms", "Tea", "5 min"],
    "panel-control-edit": ["Switches", "Shortcuts", "Agent tasks", "Back to the original layout"],
    "panel-control-back": ["Control center", "Storage", "26.8 GB free"],
    "launcher": ["Search anything, or just say what you want", "ESSENTIALS", "Clipboard history", "TIP", "Esc close"],
    "picker-list": ["Sample menu", "Alpha", "Bravo"], "picker-grid": ["Sample grid", "Tile 6"],
    "picker-input": ["Rename file"], "panel-clipboard": ["Hello from the sandbox clipboard", "All", "Links", "Images", "Pinned address"],
    "chat": ["What can I do for you?", "Ask anything", "Claude · webshop is waiting for you", "Explain my screen", "Free up space"], "hydration": ["Reminder service is offline"],
    "chat-sample-conversation": ["Sandbox sample chat", "Show me a table and a command", "rg", "search", "echo hello", "Free all of it", "Open Storage"],
    "file-actions": ["sample.png"],
    "panel-remote": ["Remote", "pi5", "jetson", "pi-zero", "Raspberry Pi 5", "48 °C", "4 devices · 2 online"],
    "panel-remote-empty": ["No devices yet", "Find devices"],
    "panel-remote-nearby": ["Find devices", "Ethernet cable", "Laptop hotspot", "USB cable", "raspberrypi.local", "Add", "no SSH",
                            "no cable in eno1", "Add by name or IP"],
    "panel-remote-setup": ["Set up", "First, your SSH key", "Create key", "Not installed yet"],
    "panel-remote-add": ["Add a device", "Device password", "Add device"],
    "panel-remote-detail": ["pi5", "Raspberry Pi 5", "via USB cable", "48 °C", "Terminal", "VS Code", "Files", "Serial console",
                            "Mount as a folder", "Send a file", "Open a device port", "Edit details", "Reboot", "Remove"],
    "panel-phone": ["Phone", "Pixel 8", "Connected over Wi-Fi · 5G · 64% · charging", "Message or link", "Browse the phone's files", "Send files", "Send clipboard", "Find phone",
                    "Mirror screen", "Received files", "Copy the phone's latest download", "Send alerts", "When the laptop is locked"],
    "panel-phone-away": ["Pixel 8", "Not reachable", "2 waiting for the phone", "report.pdf, Buy milk", "Cancel", "go out when the phone is back", "Open KDE Connect on the phone", "Add devices by IP → 192.168.1.20"],
    "panel-phone-setup": ["Set up your phone", "Set up"],
    "panel-battery": ["Battery", "62%", "Discharging · 10 W · about 4 h 5 min left", "Balanced", "Health 92%", "Good · holds 64.5 of 70.1 Wh it had when new", "Charge cycles", "312",
                      "about 4.1 years until 80 %", "Make it last"],
    "panel-projects": ["Projects", "5 repos · 3 need attention", "49 commits only on this laptop", "Search repos", "Needs attention", "webshop", "main · 3 changed · ↑2 to push · 2 h ago",
                       "api-server", "CI failing", "Up to date", "notes"],
    "panel-services": ["Services", "Listening", ":3000  node", "vite --port 3000", "local only", ":11434  ollama", "local AI models",
                       "Docker", "webshop", "all 2 running", "searxng"],
    "panel-tasks": ["Agent tasks", "New task", "Project", "webshop", "Agent", "claude", "What should it do?", "Start",
                    "Add a dark mode toggle", "Ready to review · claude · webshop · 3 files changed", "Fix the flaky login test",
                    "Working · codex · api-server", "Done", "Rename the config loader"],
    "panel-security": ["Security", "1 thing to fix soon", "10 good · 2 worth fixing · 1 fix soon", "To look at", "Disk encryption",
                       "Admin without a password", "Looking good", "Firewall", "SSH key"],
    "panel-storage": ["Tidy Downloads", "42 files to sort", "30 → Documents", "Undo", "Every day by itself", "Storage", "26.8 GB free", "Free up 13.8 GB", "Docker build cache", "npm download cache",
                      "Chrome's disk cache", "Needs your password", "Downloaded system packages", "Big files in Downloads",
                      "Find duplicate files"],
    "panel-remote-edit": ["Edit pi5", "Address (name.local or IP)", "Project folder on the device", "Save"],
}

BLOCK = ("notify-send wtype ydotool xdg-open gtk-launch gio gnome-control-center nautilus zenity rofi setsid "
         "swaync-client brightnessctl wpctl pactl playerctl pkexec sudo loginctl rfkill nmcli bluetoothctl docker "
         "ollama adb scrcpy tailscale kitty ptyxis code xdg-mime blueman-manager hyprpicker grim slurp swappy "
         "powerprofilesctl wl-copy shutdown reboot poweroff").split()


# ───────────────────────────── driver ─────────────────────────────
def build_sandbox(base):
    home, run, stub = base / "home", base / "run", base / "bin"
    for d in (home / ".config", home / ".local/share", home / ".local/bin", stub):
        d.mkdir(parents=True)
    run.mkdir(mode=0o700)
    real = Path.home()
    for name in ("gtk-4.0", "gtk-3.0", "dconf"):  # copies, so nothing can write back to your settings
        if (real / ".config" / name).exists():
            shutil.copytree(real / ".config" / name, home / ".config" / name, dirs_exist_ok=True)
    if (real / ".local/share/fonts").exists():
        (home / ".local/share/fonts").symlink_to(real / ".local/share/fonts")
    shutil.copytree(ROOT / "config/hypr", home / ".config/hypr", ignore=shutil.ignore_patterns("__pycache__"))
    (home / ".config/local-ai").mkdir()
    cfg = real / ".config/local-ai/config.json"
    if cfg.exists():
        shutil.copy(cfg, home / ".config/local-ai/config.json")
    chats = home / ".local/share/local-ai/chats"
    chats.mkdir(parents=True)
    now = time.time()
    (chats / "sample.json").write_text(json.dumps({"id": "sample", "title": "Sandbox sample chat", "created": now - 60,
        "updated": now, "messages": [
            {"role": "user", "content": "Show me a table and a command", "time": now - 50},
            {"role": "assistant", "time": now - 40, "content":
             "| Tool | Use |\n|---|---|\n| rg | search |\n| fd | find |\n\n```sh\necho hello\n```\n\nSee https://example.com"},
            {"role": "user", "content": "Free up space", "time": now - 30},
            {"role": "assistant", "time": now - 20, "steps": [{"tool": "check", "args": {"what": "disk"}, "label": "checking disk", "status": "done", "out": "- npm download cache: 927 MB (`npm`)"}],
             "content": "22.5 GB free of 267.2 GB (86% used). 927 MB can be freed safely (these come back by themselves when needed):\n- npm download cache: 927 MB (`npm`)"}]}))
    (home / ".local/bin/myos-hydration").write_text("#!/bin/sh\nexit 1\n")
    (home / ".local/bin/myos-hydration").chmod(0o755)
    (base / "sample.png").write_bytes(subprocess.run([sys.executable, "-c",
        "import io,PIL.Image as I,sys;b=io.BytesIO();I.new('RGB',(64,64),(40,90,200)).save(b,'PNG');sys.stdout.buffer.write(b.getvalue())"],
        capture_output=True, check=True).stdout)
    log = base / "calls.log"
    real_run = os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    def write(name, body):
        (stub / name).write_text("#!/bin/sh\n" + body)
        (stub / name).chmod(0o755)
    for name in BLOCK:
        write(name, f'echo "BLOCKED {name} $*" >> "{log}"\nexit 0\n')
    # the security catalogue + recipes the launcher lists (read-only)
    (home / ".local/share/security-workbench").mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "config/security/tools.json", home / ".local/share/security-workbench/tools.json")
    write("seclab", f'[ "$1" = recipes ] && exec python3 "{ROOT / "config/security/seclab"}" recipes; echo "BLOCKED seclab $*" >> "{log}"\n')
    (home / ".local/bin/seclab").write_text(f'#!/bin/sh\nexec "{stub}/seclab" "$@"\n'); (home / ".local/bin/seclab").chmod(0o755)
    # read-only state queries the launcher shows ("Do not disturb: on now", "Connected: <Wi-Fi>"): canned, not blocked
    write("swaync-client", f'case " $* " in *" -D "*) echo false;; *" -c "*) echo 3;; *) echo "BLOCKED swaync-client $*" >> "{log}";; esac\n')
    write("nmcli", f'case " $* " in *" con show --active "*) echo "Sample Wi-Fi:802-11-wireless";; " radio wifi ") echo enabled;; *) echo "BLOCKED nmcli $*" >> "{log}";; esac\n')
    # the control center's readings; anything that would change something is still blocked
    for tool, read, says in (("wpctl", "get-volume @DEFAULT_AUDIO_SINK@", "Volume: 0.42"), ("wpctl", "get-volume @DEFAULT_AUDIO_SOURCE@", "Volume: 0.36 [MUTED]"),
                             ("bluetoothctl", "show", "Powered: yes"), ("bluetoothctl", "devices Connected", "Device AA:BB:CC:DD:EE:FF Sample headphones"),
                             ("powerprofilesctl", "get", "balanced"), ("brightnessctl", "-m", "panel,backlight,51,51%,100")):
        old = (stub / tool).read_text().removeprefix("#!/bin/sh\n")
        write(tool, f'[ "$*" = "{read}" ] && {{ echo "{says}"; exit 0; }}\n{old}')
    write("playerctl", f'[ "$1" = metadata ] && printf "Playing\\tSample Song\\tSample Artist\\n" || echo "BLOCKED playerctl $*" >> "{log}"\n')
    node = lambda i, cls, name, vol, mute=False, **p: {"id": i, "info": {"props": {"media.class": cls, "node.name": name, **p}, "params": {"Props": [{"channelVolumes": [vol], "mute": mute}]}}}
    (base / "pw.json").write_text(json.dumps([node(1, "Audio/Sink", "spk", 0.047, **{"node.nick": "Speaker"}), node(2, "Audio/Sink", "hs", 1, **{"node.nick": "Headset"}),
        node(3, "Audio/Source", "mic", 1, True, **{"node.nick": "Built-in mic"}), node(4, "Stream/Output/Audio", "c", 0.5, **{"application.name": "Chrome", "media.name": "Lofi radio"}),
        {"id": 5, "metadata": [{"key": "default.audio.sink", "value": {"name": "spk"}}, {"key": "default.audio.source", "value": {"name": "mic"}}]}]))
    write("pw-dump", f'cat "{base / "pw.json"}"\n')
    (home / ".local/bin/alarm").write_text(f'#!/bin/sh\n[ "$1" = ls ] && echo \'[{{"id": "a1", "kind": "timer", "at": {time.time() + 600}, "label": "Tea", "repeat": ""}}]\' || echo "BLOCKED alarm $*" >> "{log}"\n')
    (home / ".local/bin/alarm").chmod(0o755)
    (run / "myos-agents.json").write_text(json.dumps({"s1": {"agent": "codex", "proj": "api-server", "state": "working", "since": time.time() - 300},
        "s2": {"agent": "claude", "proj": "webshop", "state": "needs", "since": time.time() - 60, "summary": "Run the tests?", "address": "0x1"}}))
    for tool in ("profile", "agent-menu", "myos-hydration", "ai-chat", "ai-search", "ai-dictate", "ai-ocr"):
        f = home / ".local/bin" / tool
        if not f.exists(): f.write_text("#!/bin/sh\nexit 1\n"); f.chmod(0o755)
    write("hyprctl", f'''case " $* " in
  *" dispatch "*|*" keyword "*|*" reload "*|*" kill "*|*" output "*|*" setcursor "*|*" switchxkblayout "*|*" notify "*|*" plugin "*|*" setprop "*|*--batch*)
    echo "BLOCKED hyprctl $*" >> "{log}"; echo ok; exit 0;;
esac
HYPRLAND_INSTANCE_SIGNATURE="{sig}" XDG_RUNTIME_DIR="{real_run}" exec /usr/bin/hyprctl "$@"
''')
    write("systemctl", f'''case " $* " in
  *" is-active "*|*" is-enabled "*|*" status "*|*" show "*|*" list-units "*|*" list-timers "*|*" cat "*)
    XDG_RUNTIME_DIR="{real_run}" exec /usr/bin/systemctl "$@";;
esac
echo "BLOCKED systemctl $*" >> "{log}"; exit 0
''')
    write("cliphist", f'''case "$1" in
  list) printf '3\\tHello from the sandbox clipboard\\n2\\thttps://example.com\\n1\\tsudo apt update\\n';;
  decode) cat >/dev/null; printf 'Hello from the sandbox clipboard';;
  *) echo "BLOCKED cliphist $*" >> "{log}";;
esac
''')
    write("wl-paste", 'printf ""\n')
    # board: canned devices for the Remote panel (BOARD_FAKE=empty → none)
    write("board", f'''[ "$BOARD_FAKE" = empty ] && [ "$2" != links ] && {{ echo '{{}}'; exit 0; }}
case "$1 $2" in
  "json devices") cat <<'J'
{{"pi5": {{"host": "pi5.local", "user": "pi", "kind": "pi", "model": "Raspberry Pi 5 Model B Rev 1.0", "tags": ["lab"]}},
 "jetson": {{"host": "10.0.0.20", "kind": "jetson", "model": "NVIDIA Jetson Orin Nano"}},
 "pi-zero": {{"host": "pi-zero.local", "kind": "pi", "model": "Raspberry Pi Zero 2 W"}},
 "esp-weather": {{"kind": "mcu", "serial": "/dev/serial/by-id/usb-Silicon_Labs_CP2102-if00"}}}}
J
  ;;
  "json status") cat <<'J'
{{"pi5": {{"state": "online", "via": "USB cable", "ms": 2, "temp_c": 48.2, "load": 0.3, "disk_free_kb": 22020096, "disk_total_kb": 30408704,
          "mem_total_kb": 8191000, "mem_avail_kb": 6100000, "uptime_s": 11000, "os": "Debian GNU/Linux 12 (bookworm)", "arch": "aarch64", "throttled": ["under-voltage now"]}},
 "jetson": {{"state": "online", "via": "Wi-Fi", "ms": 6, "temp_c": 51, "load": 1.2, "disk_free_kb": 104857600, "throttled": []}},
 "pi-zero": {{"state": "hostkey"}},
 "esp-weather": {{"state": "serial", "serial_present": false}}}}
J
  ;;
  "json links") if [ "$BOARD_FAKE" = nokey ]; then k=false; else k=true; fi; cat <<J
{{"key": $k, "key_path": "", "missing": ["tio", "sshfs"], "dialout": false,
 "eth": {{"iface": "eno1", "cable": false, "on": false}}, "usb": {{"ready": true, "connected": []}},
 "hotspot": {{"iface": "wlo1", "on": false, "ssid": "omen-lab", "password": ""}}}}
J
  ;;
  "json net") cat <<'J'
[{{"ip": "192.168.1.1", "name": "_gateway", "mac": "c8:4f:86:94:50:38", "vendor": "TP-Link", "role": "router", "ports": [53, 80], "known": "", "new": false, "via": "Wi-Fi"}},
 {{"ip": "192.168.1.23", "name": "raspberrypi.local", "mac": "dc:a6:32:01:02:03", "vendor": "Raspberry Pi", "role": "", "ports": [22], "known": "", "new": true, "via": "Wi-Fi"}},
 {{"ip": "192.168.1.40", "name": "", "mac": "de:ad:be:ef:00:01", "vendor": "random MAC (phone/laptop privacy)", "role": "", "ports": [], "known": "", "new": false, "via": "Wi-Fi"}},
 {{"ip": "192.168.1.50", "name": "pi5.local", "mac": "2c:cf:67:00:00:01", "vendor": "Raspberry Pi", "role": "", "ports": [22], "known": "pi5", "new": false, "via": "Wi-Fi"}}]
J
  ;;
  *) echo "BLOCKED board $*" >> "{log}";;
esac
''')
    # battery-health: canned report for the Battery panel (json.dumps: no hand-escaped braces)
    bat = {"health": 92.0, "verdict": "Good", "full_wh": 64.5, "design_wh": 70.1, "now_wh": 40.0, "power_w": 9.8, "percent": 62,
           "status": "Discharging", "cycles": 312, "maker": "HP", "tech": "Li-ion", "hours_left": 4.1, "years_to_worn": 4.1,
           "trend": {"per_year": 2.9, "per_100_cycles": 2.7, "days": 300},
           "history": [{"day": f"2026-{m:02d}-01", "health": round(100 - (m - 1) * 0.8, 1), "cycles": m * 30} for m in range(1, 12)]}
    (base / "battery.json").write_text(json.dumps(bat))
    write("battery-health", f'cat "{base / "battery.json"}"\n')
    # projects: canned repos for the Projects panel (sample names only)
    prj = [{"name": "webshop", "path": "/tmp/webshop", "branch": "main", "changed": 3, "ahead": 2, "behind": 0, "ci": "pass",
            "summary": "main · 3 changed · ↑2 to push · 2 h ago"},
           {"name": "api-server", "path": "/tmp/api", "branch": "dev", "changed": 0, "ahead": 0, "behind": 0, "ci": "fail",
            "prs": [{"number": 4}], "summary": "dev · CI failing · 1 PR · 1 d ago"},
           {"name": "notes", "path": "/tmp/notes", "branch": "main", "changed": 0, "url": "https://github.com/x/notes", "summary": "main · 1 w ago"},
           {"name": "engine", "path": "/tmp/engine", "branch": "idea", "changed": 0, "local": 49, "summary": "idea · 49 commits only on this laptop · 20 h ago"},
           {"name": "dotfiles", "path": "/tmp/dot", "branch": "main", "changed": 0, "summary": "main · 1 mo ago"}]
    (base / "projects.json").write_text(json.dumps(prj))
    write("projects", f'cat "{base / "projects.json"}"\n')
    # services: canned ports + containers for the Services panel (sample names only)
    web = [{"name": "webshop-db-1", "image": "postgres:16", "state": "running", "status": "Up 2 hours", "ports": "5432/tcp", "project": "webshop",
            "service": "db", "folder": "~/Projects/webshop"},
           {"name": "webshop-web-1", "image": "nginx:alpine", "state": "running", "status": "Up 2 hours", "ports": "0.0.0.0:8080->80/tcp",
            "project": "webshop", "service": "web", "folder": "~/Projects/webshop"}]
    one = [{"name": "searxng", "image": "searxng/searxng", "state": "exited", "status": "Exited (0) 2 weeks ago", "ports": "", "project": "",
            "service": "", "folder": ""}]
    svc = {"ports": [{"port": 3000, "addr": "127.0.0.1", "name": "node", "pid": 4242, "cmd": "node vite --port 3000", "cwd": "~/Projects/webshop",
                      "local": True, "what": "", "protected": False},
                     {"port": 11434, "addr": "127.0.0.1", "name": "ollama", "pid": 99, "cmd": "ollama serve", "cwd": "~", "local": True,
                      "what": "local AI models", "protected": True}],
           "containers": web + one, "stacks": {"webshop": web, "": one}}
    (base / "services.json").write_text(json.dumps(svc))
    write("services", f'[ "$1" = --json ] && cat "{base / "services.json"}" || echo "BLOCKED services $*" >> "{log}"\n')
    # tasks: canned agent tasks for the Agent tasks panel (sample names only)
    tsk = [{"id": "t261126-100000", "task": "Add a dark mode toggle", "agent": "claude", "name": "webshop", "state": "review",
            "stat": "3 files changed", "base": "main", "branch": "agent/claude-add-a-dark-mode-100000"},
           {"id": "t261126-090000", "task": "Fix the flaky login test", "agent": "codex", "name": "api-server", "state": "running"},
           {"id": "t261125-090000", "task": "Rename the config loader", "agent": "claude", "name": "notes", "state": "merged"}]
    (base / "tasks.json").write_text(json.dumps(tsk))
    write("tasks", f'[ "$1 $2" = "ls --json" ] && cat "{base / "tasks.json"}" || echo "BLOCKED tasks $*" >> "{log}"\n')
    # security-check: canned checkup for the Security panel
    write("security-check", '''cat <<'J'
{"summary": {"good": 10, "warn": 2, "bad": 1, "info": 0}, "t": 0, "checks": [
 {"id": "encryption", "title": "Disk encryption", "state": "bad", "detail": "Not encrypted: if the laptop is lost or stolen, every file can be read.", "why": "A login password doesn't protect the disk.", "fix": {"cmd": "", "root": false, "label": "Plan"}},
 {"id": "groups", "title": "Admin without a password", "state": "warn", "detail": "You're in the Docker group.", "why": "Common for developers.", "fix": {"cmd": "sudo gpasswd -d me docker", "root": true, "label": "Remove"}},
 {"id": "secureboot", "title": "Secure Boot", "state": "warn", "detail": "Off.", "why": "A BIOS setting.", "fix": null},
 {"id": "firewall", "title": "Firewall", "state": "ok", "detail": "On: nothing can connect in unless allowed.", "why": "", "fix": null},
 {"id": "ssh-key", "title": "SSH key", "state": "ok", "detail": "Protected by a passphrase.", "why": "", "fix": null}]}
J
''')
    # disk: canned report for the Storage panel
    write("disk", f'''case "$1" in
  --json) cat <<'J'
{{"disk": {{"free": 26800000000, "total": 267200000000, "used_pct": 85}}, "safe_total": 17400000000, "items": [
 {{"id": "docker-build", "title": "Docker build cache", "why": "Rebuilt when you build an image again.", "size": 9300000000, "root": false}},
 {{"id": "chrome-cache", "title": "Chrome's disk cache", "why": "Close Chrome first.", "size": 3600000000, "root": false}},
 {{"id": "npm", "title": "npm download cache", "why": "Downloaded again when needed.", "size": 3500000000, "root": false}},
 {{"id": "pip", "title": "pip cache", "why": "Re-downloaded on the next install.", "size": 1000000000, "root": false}},
 {{"id": "apt", "title": "Downloaded system packages", "why": "Already installed.", "size": 700000000, "root": true, "cmd": "sudo apt clean"}}]}}
J
  ;;
  *) echo "BLOCKED disk $*" >> "{log}";;
esac
''')
    (home / ".local/bin/tidy").write_text(f'#!/bin/sh\n[ "$1" = --json ] && echo \'{{"files": 42, "summary": "30 → Documents, 12 → Images", "enabled": false, "undo": 3}}\' || echo "BLOCKED tidy $*" >> "{log}"\n')
    (home / ".local/bin/tidy").chmod(0o755)
    (home / ".local/share/myos").mkdir(parents=True, exist_ok=True); (home / ".local/share/myos/clipboard-pins.json").write_text('["Pinned address"]')
    # phone: canned status for the Phone panel (PHONE_FAKE = on | away | setup)
    write("phone", f'''case "$1 $2" in
  "status --json") case "$PHONE_FAKE" in
    setup) echo '{{"kdeconnect": true, "phone": null, "battery": null, "charging": null, "cable": null, "alerts": {{"topic": "", "rule": "away", "detail": "short", "queued": 0, "last": {{}}}}, "seen": null}}';;
    away) echo '{{"kdeconnect": true, "waiting": ["report.pdf", "Buy milk"], "phone": {{"name": "Pixel 8", "id": "x1", "paired": true, "reachable": false}}, "battery": null, "charging": null, "cable": null, "alerts": {{"topic": "your-secret-topic", "rule": "away", "detail": "short", "queued": 1, "last": {{}}}}, "seen": 1764150000, "laptop_ip": "192.168.1.20"}}';;
    *) echo '{{"kdeconnect": true, "phone": {{"name": "Pixel 8", "id": "x1", "paired": true, "reachable": true}}, "signal": "5G", "battery": 64, "charging": true, "cable": {{"serial": "d7", "state": "device", "model": "2201117TG"}}, "alerts": {{"topic": "your-secret-topic", "rule": "away", "detail": "short", "queued": 0, "last": {{}}}}, "seen": 1764150000}}';;
  esac;;
  *) echo "BLOCKED phone $*" >> "{log}";;
esac
''')
    (base / "dbus.conf").write_text(f"""<busconfig><type>session</type><listen>unix:dir={run}</listen>
<auth>EXTERNAL</auth><policy context="default"><allow send_destination="*" eavesdrop="true"/>
<allow eavesdrop="true"/><allow own="*"/></policy></busconfig>""")  # no <servicedir>: nothing auto-starts
    return home, run, stub, log


def wallpaper():
    """The wallpaper Hyprland shows (hyprpaper in image mode), else "" for the plain black default."""
    home = Path.home()
    try:
        if (home / ".config/hypr/wallpaper-mode").read_text().strip() == "image":
            m = re.search(r"path\s*=\s*(\S+)", (home / ".config/hypr/hyprpaper.conf").read_text())
            return os.path.expanduser(m.group(1)) if m else ""
    except OSError:
        pass
    return ""


def driver():
    shots = Path(os.environ.get("UI_SHOTS", Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "myos-ui-shots"))
    shutil.rmtree(shots, ignore_errors=True)
    shots.mkdir(parents=True)
    base = Path(tempfile.mkdtemp(prefix="myos-ui-"))
    failures = total = 0
    broadway = None
    try:
        home, run, stub, log = build_sandbox(base)
        display = f":{40 + os.getpid() % 40}"
        clean = {k: v for k, v in os.environ.items() if k not in (
            "WAYLAND_DISPLAY", "DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE", "DBUS_SESSION_BUS_ADDRESS",
            "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", "XDG_CURRENT_DESKTOP")}
        env = clean | {"HOME": str(home), "XDG_RUNTIME_DIR": str(run), "PATH": f"{stub}:{home}/.local/bin:/usr/bin:/bin",
                       "GDK_BACKEND": "broadway", "BROADWAY_DISPLAY": display, "GDK_DEBUG": "no-portals",
                       "GTK_USE_PORTAL": "0", "MYOS_UI_SANDBOX": str(base), "MYOS_REAL_HOME": str(Path.home()), "UI_SHOTS": str(shots), "NO_AT_BRIDGE": "1",
                       "WALLPAPER": wallpaper()}
        import socket as _socket
        for _try in range(5):                     # wait until it's really listening; another number if this one is taken
            broadway = subprocess.Popen(["gtk4-broadwayd", "--address", "127.0.0.1", display], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _w in range(30):
                if broadway.poll() is not None: break
                try:
                    _socket.create_connection(("127.0.0.1", 8080 + int(display[1:])), timeout=0.2).close(); break
                except OSError: time.sleep(0.1)
            if broadway.poll() is None: break
            display = f":{40 + (int(display[1:]) - 40 + 7) % 40}"; env["BROADWAY_DISPLAY"] = display
        names = sys.argv[1:] or list(SCENARIOS)
        agents = Path(env["XDG_RUNTIME_DIR"]) / "myos-agents.json"; fresh = agents.read_bytes()
        for name in names:
            agents.write_bytes(fresh)             # an earlier scenario may have clicked its agent away
            print(f"\n{name}", flush=True)
            out = base / f"{name}.json"
            calls_before = log.read_text().splitlines() if log.exists() else []
            for attempt in (1, 2):           # a scenario that produced no result at all gets one retry (slow first start)
                p = subprocess.run(["dbus-run-session", f"--config-file={base / 'dbus.conf'}", "--", sys.executable,
                                    str(Path(__file__).resolve()), "app", name, str(out)],
                                   env=env, cwd=base, capture_output=True, text=True, timeout=120)
                if out.exists(): break
            results = json.loads(out.read_text()) if out.exists() else [[f"{name}: app started and was audited", False,
                                                                        (p.stderr or p.stdout)[-600:]]]
            if name.startswith("never-freezes"): blocked = []       # it clicks everything on purpose
            else: blocked = [c for c in (log.read_text().splitlines() if log.exists() else [])[len(calls_before):]
                       if c.startswith("BLOCKED") and not re.search(r"hyprctl dispatch \S+ .*class:\^\(org\\\.myos\\\.", c)]
            # (an app placing its own window, e.g. the panel under the bar, is expected)
            results.append(["opening it changes nothing on the system", not blocked, blocked[:5]])
            tb = [l for l in p.stderr.splitlines() if "Traceback" in l or "Error:" in l and "Gtk-" not in l and "GDBus.Error" not in l]
            results.append(["no Python errors in the log", not tb, "\n".join(p.stderr.splitlines()[-12:]) if tb else ""])
            for check, ok, detail in results:
                total += 1
                failures += not ok
                print(f"  {'PASS' if ok else 'FAIL'} {check}{'' if ok else '  -> ' + str(detail)[:2500]}", flush=True)
    finally:
        if broadway:
            broadway.terminate()
        shutil.rmtree(base, ignore_errors=True)
    print(f"\nUI audit: {total - failures}/{total} passed. Screenshots: {shots}")
    return 1 if failures else 0


def panel_pages():
    import panel
    return panel.PAGES


def slow_tools():
    """Every program takes SLOW seconds and none of them can do anything: PATH holds only fakes (no /usr/bin), and the setup's own
    scripts, which are run by full path, are replaced too. Data comes from the same canned answers as the other scenarios."""
    base, home = Path(os.environ["MYOS_UI_SANDBOX"]), Path.home()
    assert str(home).startswith(str(base)), "sandbox only"
    slow = base / "slow"; slow.mkdir(exist_ok=True)
    keep = {"cat", "sh", "sleep"}
    for t in keep:
        if not (slow / t).exists(): (slow / t).symlink_to(f"/usr/bin/{t}")
    names = {f.name for f in (base / "bin").iterdir()} | set("pkill kill systemd-inhibit systemd-run curl gdbus kdeconnect-cli journalctl nvidia-smi "
             "wf-recorder wlsunset podman gsettings ssh sshfs python3 bash env nice ionice".split())
    for n in names - keep:
        canned = base / "bin" / n
        reads = n in ("cliphist", "disk", "services", "tasks", "projects", "phone", "security-check", "battery-health", "pw-dump", "wpctl", "nmcli",
                      "bluetoothctl", "powerprofilesctl", "brightnessctl", "playerctl", "swaync-client", "board")
        (slow / n).write_text(f"#!/usr/bin/sh\nsleep {SLOW}\n" + (f'exec /usr/bin/sh "{canned}" "$@"\n' if reads and canned.exists() else "exit 0\n")); (slow / n).chmod(0o755)
    for d in (home / ".config/hypr/scripts", home / ".local/bin"):
        for f in d.iterdir():
            if f.is_file() and f.name not in ("alarm", "tidy"): f.write_text(f"#!/usr/bin/sh\nsleep {SLOW}\n"); f.chmod(0o755)
    os.environ["PATH"] = str(slow)


# ───────────────────────────── in-process audit ─────────────────────────────
def app(name, out):
    assert os.environ.get("MYOS_UI_SANDBOX") and os.environ.get("GDK_BACKEND") == "broadway", "sandbox only"
    assert "WAYLAND_DISPLAY" not in os.environ and "HYPRLAND_INSTANCE_SIGNATURE" not in os.environ
    entry, argv, stdin, settle, steps = SCENARIOS.get(name) or EXTRA_SCENARIOS[name]
    if "live-ai" not in name:
        os.environ["MYOS_RUN_NO_AI"] = "1"      # the launcher's local-AI suggestions aren't deterministic; checked live instead
    else:                                        # opt-in: uses the real local models (reuse their cache: no cold start)
        cache = Path(os.environ["MYOS_REAL_HOME"]) / ".cache/myos/run-embed.json" if os.environ.get("MYOS_REAL_HOME") else None
        if cache and cache.exists():
            (Path.home() / ".cache/myos").mkdir(parents=True, exist_ok=True); shutil.copy(cache, Path.home() / ".cache/myos/run-embed.json")
    if name.endswith("-empty"): os.environ["BOARD_FAKE"] = "empty"
    if name.startswith("panel-phone"): os.environ["PHONE_FAKE"] = name.removeprefix("panel-phone").lstrip("-") or "on"
    if name.startswith("panel-remote-") and not name.endswith("-empty"):
        os.environ["MYOS_REMOTE_VIEW"] = name.rsplit("-", 1)[1]
        if name.endswith("-setup"): os.environ["BOARD_FAKE"] = "nokey"
    if name.startswith("never-freezes"): slow_tools()
    sys.path[:0] = [str(DESKTOP), str(AI)]
    sys.argv = argv
    errors = []
    sys.excepthook = lambda t, v, tb: errors.append(f"{t.__name__}: {v}") or sys.__excepthook__(t, v, tb)
    import io
    if stdin == "seclab":                          # the lab's own catalogue, as `seclab menu` lists it
        cat = json.loads((ROOT / "config/security/tools.json").read_text())
        stdin = "".join(f"{t['name']}\tutilities-terminal-symbolic\t{t['description']}\n" for t in cat)
    if stdin is not None:
        sys.stdin = io.StringIO(stdin)
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    gi.require_version("Graphene", "1.0")
    from gi.repository import Adw, GLib, Graphene, Gtk
    shots = Path(os.environ["UI_SHOTS"])
    results = []

    def check(text, ok, detail=""):
        results.append([text, bool(ok), detail if not ok else ""])

    def pump(seconds):
        ctx = GLib.MainContext.default()
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            while ctx.pending():
                ctx.iteration(False)
            time.sleep(0.01)

    def walk(w):
        yield w
        c = w.get_first_child()
        while c:
            yield from walk(c)
            c = c.get_next_sibling()

    def windows():
        return [w for w in Gtk.Window.list_toplevels() if w.get_visible() and w.get_width() > 120]

    def texts():
        found = []
        for win in windows():
            for w in walk(win):
                if not w.get_mapped():
                    continue
                if isinstance(w, Gtk.Label) and w.get_text():
                    found.append(w.get_text())
                elif isinstance(w, Adw.PreferencesRow) and w.get_title():
                    found.append(w.get_title())
                elif isinstance(w, Adw.WindowTitle):
                    found.append(w.get_title())
            found.append(win.get_title() or "")
        return found

    def sees(s):
        return any(s.lower() in t.lower() for t in texts())

    def render(win, path):
        for _ in range(30):
            snap = Gtk.Snapshot()
            Gtk.WidgetPaintable.new(win).snapshot(snap, win.get_width(), win.get_height())
            node = snap.to_node()
            if node:
                tex = win.get_native().get_renderer().render_texture(node, None)
                tex.save_to_png(str(path))
                return path
            pump(0.1)
        return None

    def dark_ratio(path):
        from PIL import Image, ImageFilter
        img = Image.open(path).convert("RGBA")
        alpha = img.getchannel("A")  # interior only: rounded corners are always transparent
        inner = sorted(alpha.getpixel((int(img.width * x / 10), int(img.height * y / 10))) for x in range(1, 10) for y in range(1, 10))
        glass = inner[len(inner) // 2] < 250
        if glass:  # glass window: Hyprland blurs what's behind it
            wall = os.environ.get("WALLPAPER")
            back = Image.new("RGBA", img.size, (0, 0, 0, 255))
            if wall and Path(wall).exists():
                src = Image.open(wall).convert("RGBA")
                scale = max(img.width / src.width, img.height / src.height)
                src = src.resize((int(src.width * scale) + 1, int(src.height * scale) + 1))
                back = src.crop((0, 0, img.width, img.height)).filter(ImageFilter.GaussianBlur(12))
            img = Image.alpha_composite(back, img)
            img.save(path)  # the screenshot now shows what you actually see
        img = img.convert("RGB")
        w, h = img.size
        pts = [img.getpixel((int(w * x / 10), int(h * y / 10))) for x in range(1, 10) for y in range(1, 10)]
        return sum(0.2126 * r + 0.7152 * g + 0.0722 * b < 90 for r, g, b in pts) / len(pts), glass, img

    def lum(rgb):  # WCAG relative luminance
        def c(v):
            v /= 255
            return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
        r, g, b = rgb[:3]
        return 0.2126 * c(r) + 0.7152 * c(g) + 0.0722 * c(b)

    def worst_contrast(win, img):
        """Lowest WCAG contrast of any visible text against what's actually behind it (lightest/darkest glyph core)."""
        rows = []
        for w in walk(win):
            if not (isinstance(w, Gtk.Label) and w.get_mapped() and w.get_text().strip()):
                continue
            if "other-month" in w.get_css_classes():  # calendar days outside this month are dimmed on purpose
                continue
            ok, rect = w.compute_bounds(win)
            if not ok or rect.get_width() < 4 or rect.get_height() < 6:
                continue
            clipped = False  # skip text scrolled out of view (it isn't on screen to read)
            sw = w.get_ancestor(Gtk.ScrolledWindow)
            while sw and not clipped:
                ok2, r2 = w.compute_bounds(sw)
                clipped = not ok2 or r2.get_y() < 0 or r2.get_y() + r2.get_height() > sw.get_height() + 1 \
                    or r2.get_x() < 0 or r2.get_x() + r2.get_width() > sw.get_width() + 1
                sw = sw.get_parent().get_ancestor(Gtk.ScrolledWindow) if sw.get_parent() else None
            if clipped:
                continue
            x, y = int(rect.get_x()), int(rect.get_y())
            box = (max(0, x), max(0, y), min(img.width, x + int(rect.get_width())), min(img.height, y + int(rect.get_height())))
            if box[2] - box[0] < 4 or box[3] - box[1] < 6:
                continue
            crop = img.crop(box)
            ls = sorted(lum(px) for px in crop.getdata())
            bg = ls[len(ls) // 2]                     # most of a label's box is background
            c = w.get_color()                         # the text colour CSS actually resolved to
            alpha = c.alpha
            a = w
            while a is not None and a is not win:     # dim-label etc. fade text via opacity
                alpha *= a.get_opacity()
                a = a.get_parent()
            if alpha < 0.05:                          # fully faded (e.g. Adw.EntryRow's spare title used for its animation)
                continue
            bgpx = sorted(crop.getdata(), key=lum)[len(ls) // 2]
            fg_rgb = [255 * ch * alpha + b * (1 - alpha) for ch, b in zip((c.red, c.green, c.blue), bgpx[:3])]
            fg = lum(fg_rgb)
            ratio = (max(bg, fg) + 0.05) / (min(bg, fg) + 0.05)
            rows.append((round(ratio, 2), w.get_text()[:40], box))
        rows.sort()
        for i, (_, _, box) in enumerate(rows[:3]):  # keep the worst crops so a person can judge
            img.crop(box).save(shots / f"{name}-lowest-contrast-{i}.png")
        return [r[:2] for r in rows]

    def editable():
        for win in windows():
            for w in walk(win):
                if w.get_mapped() and w.get_sensitive() and isinstance(w, (Gtk.Editable, Gtk.TextView)):
                    if isinstance(w, Gtk.Text) and isinstance(w.get_parent(), (Gtk.SearchEntry, Gtk.Entry, Gtk.PasswordEntry)):
                        continue  # use the outer entry
                    return w
        return None

    def never_freezes():
        """Click every button on every page while each tool is slow; time how long the window stops answering."""
        ctx, worst, clicks = GLib.MainContext.default(), {}, 0
        win = Gtk.Window.list_toplevels()[0]
        win = next(w for w in Gtk.Window.list_toplevels() if hasattr(w, "show_page"))
        def timed(what, fn):
            t = time.monotonic(); fn(); worst[what] = max(worst.get(what, 0), time.monotonic() - t)
        def run(what, seconds):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                while ctx.pending(): timed(what, lambda: ctx.iteration(False))
                time.sleep(0.01)
        def label(b): return b.get_tooltip_text() or b.get_label() or next((c.get_text() for c in walk(b) if isinstance(c, Gtk.Label) and c.get_text()), "") or b.get_icon_name() or "?"
        began, late, hidden, asked = time.monotonic(), False, [], 0
        for page in [p for p in sys.modules["__main__"].panel_pages() if p not in NO_CLICK][name.endswith("b")::2]:
            open_ = lambda: (win.hide_panel(), win.show_page(page))
            timed(f"{page}: opening", open_); run(f"{page}: opening", SLOW * 2 + 0.6)
            if page == "remote":                                      # Remove is a row on the device's own page, not a button
                pg = win.pages[page]; pg.devs = {"pi5": {"host": "pi5.local", "user": "pi", "kind": "pi"}}
                timed("remote: device page", lambda: pg.open_detail("pi5")); run("remote: device page", 0.3)
                row = next(w for w in walk(win) if isinstance(w, Adw.ActionRow) and w.get_title() == "Remove")
                timed("remote: Remove", lambda: row.emit("activated")); run("remote: Remove", 0.2); d = win.get_visible_dialog()
                check("Remove device asks inside the panel", isinstance(d, Adw.AlertDialog) and len([w for w in Gtk.Window.list_toplevels() if w.get_visible()]) == 1)
                if d: timed("remote: Remove → yes", lambda: d.emit("response", "ok")); d.force_close(); run("remote: Remove → yes", SLOW + 0.5)
                open_(); run("remote: reopening", 0.3)
            again = lambda b: (b.get_tooltip_text() or "") in ("Check again", "Refresh", "Reconnect")      # last: they grey out the rest
            for b in sorted((w for w in walk(win) if isinstance(w, Gtk.Button) and w.get_mapped() and w.get_sensitive()), key=again):
                late = time.monotonic() - began > 80
                if late: break
                if not win.get_visible() or win.page != page: open_(); run(f"{page}: reopening", 0.05)
                if not (b.get_mapped() and b.get_sensitive()): continue
                what = f"{page}: {label(b)}"; clicks += 1
                timed(what, lambda: b.emit("clicked")); run(what, 0.12)
                d = win.get_visible_dialog()
                for w in Gtk.Window.list_toplevels():                   # a second window lands behind the pinned panel: looks frozen
                    if w is not win and w.get_visible():
                        if win.get_visible(): hidden.append(what)
                        w.destroy()
                asked += bool(d)
                if isinstance(d, Adw.AlertDialog):                      # say yes: the work behind it must not freeze either
                    yes = next((r for r in ("ok", "clear", "yes", "discard") if d.has_response(r)), "")
                    timed(what + " → yes", lambda: d.emit("response", yes)); d.force_close(); run(what + " → yes", 0.2)
                elif d: d.force_close()
        slow = sorted(((round(s, 1), w) for w, s in worst.items() if s > STALL), reverse=True)
        check(f"no button or page freezes the window for more than {STALL} s ({clicks} clicks, every tool {SLOW} s slow)", clicks > 25 and not slow, (clicks, slow[:40]))
        check("clicked everything in time", not late)
        check(f"every question opens inside the panel ({asked} asked)", asked and not hidden, (asked, hidden))
        run("waiting", 6)
        stuck = [n for n, p in win.pages.items() if getattr(p, "_busy", False) and n != win.page] + [n for n, p in win.pages.items() if n == "storage" and not p.free_btn.get_sensitive()]
        check("no page stays stuck on 'busy' afterwards", not stuck, stuck)
        check("no Python exceptions while clicking", not errors, errors[:4])

    def audit():
        try:
            if name.startswith("never-freezes"):
                never_freezes(); Path(out).write_text(json.dumps(results)); sys.stdout.flush(); os._exit(0)
            if name == "chat-sample-conversation":  # open the seeded chat: table, code block, link
                from gi.repository import Gio
                sample = Path.home() / ".local/share/local-ai/chats/sample.json"
                Gio.Application.get_default().win.open_chat(json.loads(sample.read_text()))
                pump(1.5)
                adj = Gio.Application.get_default().win.scroller.get_vadjustment()
                check("a chat opens at its newest message", adj.get_value() + adj.get_page_size() >= adj.get_upper() - 2, (adj.get_value(), adj.get_page_size(), adj.get_upper()))
            if name.startswith("panel-control-"):
                from gi.repository import Gio
                win = Gio.Application.get_default().win
                if name.endswith("-edit"):
                    page = win.pages["control"]; page.edit.set_active(True)
                    page._show("tiles", "tablet", False); page._move("shortcuts", "record"); pump(0.5)
                    saved = json.loads((Path.home() / ".config/myos/control-center.json").read_text())
                    check("hiding and moving items is saved", "tablet" not in saved["tiles"] and saved["shortcuts"][:2] == ["record", "screenshot"], saved)
                    check("the page follows the saved layout", "tablet" not in page.tile and "wifi" in page.tile, list(page.tile))
                else:
                    win.show_page("storage", back="control"); pump(1.5)
                    win.escape(); pump(0.3); check("Esc goes back to the control center", win.page == "control" and win.is_visible(), win.page)
                    win.show_page("storage", back="control"); pump(1.5)
            wins = windows()
            check("opens a window", wins, [w.get_title() for w in Gtk.Window.list_toplevels()])
            for i, win in enumerate(wins):
                tag = f"[{win.get_title() or type(win).__name__}]"
                if os.environ.get("UI_README") and name in ("panel-control", "panel-calendar"): win.set_default_size(400, 864 if name == "panel-control" else 816); pump(0.5)   # its size on a laptop
                shot = render(win, shots / f"{name}-{i}.png")
                check(f"{tag} renders", shot)
                if shot:
                    ratio, glass, img = dark_ratio(shot)
                    if not glass:
                        check(f"{tag} dark Graphite surface", ratio > 0.6, f"only {ratio:.0%} of samples dark")
                    rows = worst_contrast(win, img)
                    weak = [r for r in rows if r[0] < 3.0]
                    check(f"{tag} all text readable{' on the glass over your wallpaper' if glass else ''} (contrast ≥ 3:1)",
                          not weak, weak[:6])
                minimum = win.get_child().measure(Gtk.Orientation.HORIZONTAL, -1)[0] if win.get_child() else 0
                check(f"{tag} content fits the window width", minimum <= win.get_width() + 1, (minimum, win.get_width()))
                bad = []
                for w in walk(win):
                    internal = (w.get_ancestor(Gtk.WindowControls) or w.get_ancestor(Gtk.MenuButton)
                                or w.get_ancestor(Gtk.DropDown) or "back" in w.get_css_classes())
                    if (isinstance(w, Gtk.Button) and w.get_mapped() and not internal
                            and not w.get_tooltip_text() and not (w.get_label() or "").strip()
                            and not any(isinstance(c, Gtk.Label) and c.get_text().strip() for c in walk(w))
                            and w.get_accessible_role() != Gtk.AccessibleRole.SPIN_BUTTON
                            and not (isinstance(w.get_parent(), Gtk.Widget) and type(w.get_parent()).__name__ == "SpinButton")):
                        bad.append(f"{w.get_icon_name() or type(w).__name__} {w.get_css_classes()}")
                check(f"{tag} every icon-only button has a tooltip (name for screen readers)", not bad, bad[:8])
                focusables = [w for w in walk(win) if w.get_mapped() and w.get_sensitive() and w.get_focusable()
                              and isinstance(w, (Gtk.Button, Gtk.Editable, Gtk.Switch, Gtk.CheckButton, Gtk.ListBoxRow, Gtk.TextView))]
                if len(focusables) > 1:
                    win.set_focus(None)
                    seen, stuck, last, repeat = [], False, None, 0
                    for _ in range(40):
                        win.emit("move-focus", Gtk.DirectionType.TAB_FORWARD)
                        pump(0.02)
                        f = win.get_focus()
                        repeat = repeat + 1 if f is last else 0
                        stuck = stuck or (repeat >= 3)
                        last = f
                        if f is not None and f not in seen:
                            seen.append(f)
                    check(f"{tag} Tab moves between controls (no keyboard trap)", not stuck and len(seen) > 1,
                          f"stuck on {type(last).__name__}" if stuck else f"{len(seen)} stops")
            if name == "panel-calendar":               # pick a day, add to it, delete, turn the month (events are made up; nothing is saved)
                import datetime
                pg = next(w for w in Gtk.Window.list_toplevels() if hasattr(w, "pages")).pages["calendar"]; ag = sys.modules["panel"].AGENDA
                saved = []; ag.add = lambda p: (saved.append(p), ("Added", True))[1]; ag.delete = lambda i: (saved.append(i), ("Deleted", True))[1]
                tomorrow = datetime.date.today() + datetime.timedelta(days=1); pg.new.set_text("")
                pg.cal.select_day(GLib.DateTime.new_local(tomorrow.year, tomorrow.month, tomorrow.day, 0, 0, 0)); pump(0.5)
                seen = " | ".join(texts()); check("picking a day shows only that day", "Lunch with Ali & Sam" in seen and "Sample review" not in seen, seen[:600])
                pg.new.set_text("dentist 4pm"); pg.new.emit("activate"); pump(0.5)
                check("adding uses the picked day", bool(saved) and datetime.datetime.fromtimestamp(saved[0]["at"]) == datetime.datetime.combine(tomorrow, datetime.time(16)), saved)
                check("the box is empty after adding", pg.new.get_text() == "", pg.new.get_text())
                pg.back.emit("clicked"); pump(0.5);                 check("Today goes back to everything", pg.day is None and "Sample review" in " | ".join(texts()), texts())
            if name == "panel-control":                # this off-screen display is short, so check the height it gets on the laptop
                page = wins[0].pages["control"]
                body = page.stack.get_visible_child().get_child().get_child().measure(Gtk.Orientation.VERTICAL, 400)[1]
                tall = body + page.get_first_child().measure(Gtk.Orientation.VERTICAL, 400)[1]
                check("everything fits without scrolling, music included (816 px)", tall <= 816, tall)
            for s in [] if os.environ.get("UI_README") else MUST_SEE_ON_OPEN.get(name, []):
                check(f"shows '{s}'", sees(s), texts()[:15])
            for typed, must, mustnt in steps:
                field = editable()
                if not field:
                    check(f"has a text field to type '{typed}'", False)
                    continue
                if isinstance(field, Gtk.TextView):
                    field.get_buffer().set_text(typed)
                else:
                    field.set_text(typed)
                pump(3.0 if "live-ai" in name else 0.8)
                for s in must:
                    check(f"typing '{typed}' shows '{s}'", sees(s), [t for t in texts() if t][:15])
                for s in mustnt:
                    check(f"typing '{typed}' hides '{s}'", not sees(s))
                for i, win in enumerate(windows()):
                    render(win, shots / f"{name}-typed-{typed.strip('/').replace(' ', '_')}-{i}.png")
            check("no Python exceptions while open", not errors, errors[:3])
        except Exception as error:  # an audit crash is a failure, never a hang
            import traceback
            check("audit completed", False, traceback.format_exc()[-600:])
        Path(out).write_text(json.dumps(results))
        sys.stdout.flush()
        os._exit(0)

    # Broadway's frame clock barely ticks with no browser attached, so animations would stall
    # mid-way (half-revealed rows, stale pages). Jump straight to the end state instead.
    if os.environ.get("UI_README"): GLib.get_real_name = lambda: "Asha"      # public pictures greet nobody real
    Gtk.init()
    Gtk.Settings.get_default().set_property("gtk-enable-animations", False)
    GLib.timeout_add(int(settle * 1000), lambda: audit() or False)
    if entry == "panel":
        import panel
        import datetime
        noon = datetime.datetime.combine(datetime.date.today(), datetime.time(12)).timestamp()
        ev = lambda at, mins, title, **k: {"at": at, "end": at + mins * 60, "title": title, "all_day": False, "cal": "me@example.com", "color": "#9fe1e7", "where": "", "link": "",
                                           "invite": False, "repeats": False, "readonly": False, "leads": [], "id": title} | k
        panel.AGENDA.events = lambda a, b: [e for e in (ev(noon - 12 * 3600, 1440, "Sample holiday", all_day=True), ev(time.time() + 600, 30, "Sample review", link="https://meet.google.com/abc", where="Room 2"),
                                            ev(noon + 86400, 60, "Lunch with Ali & Sam")) if a <= e["at"] < b]
        panel.AGENDA.refresh = lambda: None
        panel.App().run(sys.argv)
    elif entry == "pick":
        import pick
        pick.main()
    elif entry == "fileactions":
        import fileactions
        fileactions.run_gui([str(Path(os.environ["MYOS_UI_SANDBOX"]) / "sample.png")])
    elif entry == "hydration_panel":
        import hydration_panel
        hydration_panel.run()
    else:
        __import__(entry).run_app()
    # Some apps exit their loop early (e.g. nothing to show); still report.
    pump(settle)
    audit()


if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "app":
        app(sys.argv[2], sys.argv[3])
    else:
        sys.exit(driver())
