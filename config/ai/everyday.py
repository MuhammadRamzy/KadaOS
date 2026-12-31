#!/usr/bin/env python3
"""everyday: the things people ask an assistant all day, understood by plain code instead of the model.

route("open chrome") → [("open_app", {"name": "chrome"})]; None means "not one of these, let the model handle it".
Also finds installed apps by the name people use, and plays music (mpv + yt-dlp). Tests: tests/test_everyday.py
"""
import difflib, importlib.util, json, os, re, shlex, shutil, socket, subprocess, time, urllib.parse
from pathlib import Path

HOME = Path.home()


def _alarm():
    for p in (HOME / ".local/share/myos/alarm.py", Path(__file__).resolve().parents[1] / "desktop/alarm.py"):
        if p.exists():
            s = importlib.util.spec_from_file_location("alarm", p); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
ALARM = _alarm()

# ───────────────────────── apps ─────────────────────────
ALIASES = {  # what people say → words of the real app name, or its ID
    "chrome": "google-chrome", "google": "google-chrome", "vs code": "com.microsoft.VSCode", "vscode": "com.microsoft.VSCode",
    "code": "com.microsoft.VSCode", "code editor": "com.microsoft.VSCode", "terminal": "org.gnome.Ptyxis", "console": "org.gnome.Ptyxis",
    "file manager": "org.gnome.Nautilus", "file explorer": "org.gnome.Nautilus", "explorer": "org.gnome.Nautilus", "nautilus": "org.gnome.Nautilus",
    "notepad": "org.gnome.TextEditor", "editor": "org.gnome.TextEditor", "mail": "thunderbird_thunderbird", "email": "thunderbird_thunderbird",
    "task manager": "org.gnome.SystemMonitor", "word": "libreoffice-writer", "excel": "libreoffice-calc", "powerpoint": "libreoffice-impress",
    "music player": "org.gnome.Rhythmbox3", "app store": "snap-store_snap-store", "photos": "org.gnome.Shotwell", "pdf reader": "org.gnome.Papers",
    "ai chat": "org.myos.Chat", "virtual machines": "virt-manager", "zap": "zaproxy_zaproxy", "clock": "org.gnome.clocks"}
TERMINAL_APPS = {"claude code": "claude", "codex": "codex", "lazygit": "lazygit", "lazydocker": "lazydocker"}
WEB = {"youtube": "https://www.youtube.com", "youtube music": "https://music.youtube.com", "gmail": "https://mail.google.com",
       "whatsapp": "https://web.whatsapp.com", "spotify": "https://open.spotify.com", "github": "https://github.com",
       "chatgpt": "https://chatgpt.com", "gemini": "https://gemini.google.com", "google maps": "https://maps.google.com", "maps": "https://maps.google.com",
       "google drive": "https://drive.google.com", "google docs": "https://docs.google.com", "google calendar": "https://calendar.google.com",
       "instagram": "https://www.instagram.com", "linkedin": "https://www.linkedin.com", "twitter": "https://x.com", "reddit": "https://www.reddit.com",
       "netflix": "https://www.netflix.com", "notion": "https://www.notion.so", "teams": "https://teams.microsoft.com", "telegram": "https://web.telegram.org"}
FOLDERS = {"downloads": "Downloads", "documents": "Documents", "pictures": "Pictures", "videos": "Videos", "projects": "Projects", "home": ""}


def _norm(s): return " ".join(re.sub(r"[^a-z0-9+#]+", " ", s.lower()).split())


def installed():
    """[(desktop id, shown name)] of the apps in the launcher."""
    from gi.repository import Gio
    return [(re.sub(r"\.desktop$", "", a.get_id() or ""), a.get_display_name()) for a in Gio.AppInfo.get_all() if a.should_show()]


def find_app(name, apps, loose=True):
    """The app a person means, as (id, shown name), or None. loose=False: only when there's no doubt."""
    n = re.sub(r"^(?:the|my|an?)\s+|\s+(?:app|application|program|browser)$", "", _norm(name))
    if not n: return None
    want = ALIASES.get(n)
    for a in apps:
        if want and a[0].lower() == want.lower(): return a
    for a in apps:
        if n in (_norm(a[1]), a[0].lower(), _norm(a[0]), _norm(a[0].split(".")[-1])): return a
    hits = [a for a in apps if set(n.split()) <= set(_norm(a[1]).split())]
    if len(hits) == 1 or hits and loose: return min(hits, key=lambda a: len(a[1]))
    if not loose: return None
    close = difflib.get_close_matches(n, [_norm(a[1]) for a in apps], 1, 0.8)
    return next((a for a in apps if close and _norm(a[1]) == close[0]), None)


OPENABLE = {".html", ".htm", ".pdf", ".txt", ".md", ".csv", ".json", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".mp4", ".mkv", ".webm", ".mp3", ".wav", ".ogg",
            ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".py", ".js", ".ts", ".css", ".log"}


def target(name, apps=None, loose=True):
    """What to start for a name: (shown name, argv), or None. Only installed apps, known sites and your own folders: never a command."""
    n = re.sub(r"^(?:the|my)\s+", "", _norm(name))
    site = re.fullmatch(r"(?:https?://)?((?:[a-z0-9-]+\.)+(?:com|org|net|io|in|dev|ai|app|edu|gov|co)(?:/\S*)?)", name.strip().lower())
    if site: return site[1], ["xdg-open", "https://" + site[1]]
    folder = re.sub(r"\s+folder$", "", n)
    if folder in FOLDERS and (HOME / FOLDERS[folder]).is_dir(): return f"your {FOLDERS[folder] or 'home'} folder", ["xdg-open", str(HOME / FOLDERS[folder])]
    path = Path(re.sub(r"^file://", "", name.strip())).expanduser()       # a file of yours; a program or launcher file is never started this way
    if path.is_absolute() and path.exists() and path.resolve().is_relative_to(HOME.resolve()):
        safe = path.is_dir() or path.suffix.lower() in OPENABLE
        return (path.name, ["xdg-open", str(path)]) if safe else None
    if n == "settings" and (HOME / ".config/hypr/scripts/settings.sh").exists(): return "Settings", [str(HOME / ".config/hypr/scripts/settings.sh")]
    if n in ("browser", "web browser", "internet"): return "your browser", ["xdg-open", "https://www.google.com"]
    if n in TERMINAL_APPS and shutil.which(TERMINAL_APPS[n]):
        return n.title() + " in a terminal", ["ptyxis", "--new-window", "--", TERMINAL_APPS[n]]
    a = find_app(name, installed() if apps is None else apps, loose)
    if a: return a[1], ["gtk-launch", a[0]]
    if n in WEB: return f"{name.strip()} in the browser (it isn't installed as an app)", ["xdg-open", WEB[n]]
    return None


def _launch(argv):
    """Start it detached. gtk-launch and xdg-open end at once, so a failure is known; anything still running has started."""
    p = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, start_new_session=True, stdin=subprocess.DEVNULL)
    try: p.wait(3)
    except subprocess.TimeoutExpired: return ""
    return "" if p.returncode == 0 else (p.stderr.read().strip().splitlines() or [f"exit {p.returncode}"])[-1]


def open_app(name, launch=_launch, apps=None):
    """→ (message, ok). Says so when the app isn't installed instead of pretending."""
    apps = installed() if apps is None else apps
    t = target(name, apps)
    if not t:
        near = difflib.get_close_matches(_norm(name), [_norm(a[1]) for a in apps], 3, 0.5)
        names = [a[1] for a in apps if _norm(a[1]) in near]
        return f"“{name}” is not installed." + (f" Similar apps: {', '.join(names)}." if names else ""), False
    try: err = launch(t[1])
    except OSError as e: err = str(e)
    return (f"couldn't open {t[0]}: {err}", False) if err else (f"Opened {t[0]}.", True)


# ───────────────────────── music (mpv in the background; no window) ─────────────────────────
SOCK = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "myos-music.sock"
UNIT = "myos-music"
YTDLP = next((p for p in (HOME / ".local/bin/myos-ytdlp", Path(__file__).resolve().parent / "bin/myos-ytdlp") if p.exists()), "yt-dlp")
AUDIO = {".mp3", ".flac", ".ogg", ".opus", ".m4a", ".wav", ".aac"}


def mpv(*command):
    """One mpv command over its socket → the reply's data (True when there is none), or None when nothing is playing."""
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(3); s.connect(str(SOCK)); s.sendall(json.dumps({"command": list(command), "request_id": 7}).encode() + b"\n")
            buf = b""
            while True:
                chunk = s.recv(65536)
                if not chunk: return None
                buf += chunk
                for line in buf.split(b"\n")[:-1]:
                    j = json.loads(line)
                    if j.get("request_id") == 7: return (True if j.get("data") is None else j["data"]) if j.get("error") == "success" else None
                buf = buf.rsplit(b"\n", 1)[-1]
    except (OSError, ValueError): return None


def local_songs(query, root=None):
    root = Path(root or HOME / "Music"); words = _norm(query).split()
    files = sorted(p for p in root.rglob("*") if p.suffix.lower() in AUDIO) if root.is_dir() else []
    return [str(p) for p in files if all(w in _norm(str(p.relative_to(root))) for w in words)]


def play(query, wait=25):
    """Play a song, artist or mood: your own files in ~/Music first, else YouTube's sound. → (message, ok), ok only once it plays."""
    if not shutil.which("mpv"): return "mpv isn't installed (! sudo apt install mpv yt-dlp)", False
    q = " ".join(query.split())[:150]; files = local_songs(q); note = ""
    if not files and not q: q, note = "popular songs mix", " (you didn't say what, so I picked a popular mix)"
    subprocess.run(["systemctl", "--user", "stop", UNIT], capture_output=True); SOCK.unlink(missing_ok=True)
    extra = shlex.split(os.environ.get("MYOS_MPV_ARGS", ""))                     # tests: --ao=null
    cmd = ["systemd-run", "--user", "--quiet", "--collect", f"--unit={UNIT}", "--expand-environment=no", "mpv", "--no-video", "--no-terminal",
           "--ytdl-format=bestaudio/best", f"--script-opts=ytdl_hook-ytdl_path={YTDLP}", f"--input-ipc-server={SOCK}", *extra, *(["--shuffle"] if files and not query else []),
           "--", *(files[:500] or [f"ytdl://ytsearch5:{q}"])]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode: return f"couldn't start the player: {r.stderr.strip()[:200]}", False
    end = time.time() + wait
    while time.time() < end:
        time.sleep(0.4)
        if isinstance(mpv("get_property", "playback-time"), (int, float)):
            return f"Playing “{mpv('get_property', 'media-title')}”{note}. Say pause, next or stop.", True
        if time.time() > end - wait + 3 and subprocess.run(["systemctl", "--user", "is-active", "--quiet", UNIT]).returncode: break
    subprocess.run(["systemctl", "--user", "stop", UNIT], capture_output=True)
    return f"couldn't play “{q}”: nothing found, or no internet connection", False


def control(action):
    """play_pause/play/pause/next/previous/stop/status for our own player → message, or None when it isn't running."""
    if mpv("get_property", "pid") is None: return None
    if action == "stop":
        mpv("quit"); return "Music stopped."
    before = mpv("get_property", "playlist-pos")
    cmd = {"play_pause": ("cycle", "pause"), "play": ("set_property", "pause", False), "pause": ("set_property", "pause", True),
           "next": ("playlist-next",), "previous": ("playlist-prev",)}.get(action)
    if cmd and mpv(*cmd) is None: return f"There is no {action} song."
    if action in ("next", "previous"):
        for _ in range(40):
            time.sleep(0.3)
            if mpv("get_property", "pid") is None: return "That was the last song."
            if mpv("get_property", "playlist-pos") != before and isinstance(mpv("get_property", "playback-time"), (int, float)): break
        else: return "There was nothing more to play." if mpv("get_property", "pid") is None else "The next song is still loading."
    paused = mpv("get_property", "pause") is True and mpv("get_property", "core-idle") is True
    return f"{'Paused' if paused else 'Playing'}: “{mpv('get_property', 'media-title')}”."


# ───────────────────────── this laptop's own tools: look (never changes anything) and do ─────────────────────────
BIN, HS = HOME / ".local/bin", HOME / ".config/hypr/scripts"
PAGES = ("control", "sound", "system", "assistant", "wifi", "bluetooth", "clipboard", "calendar", "inbox", "remote", "phone", "storage", "security", "battery",
         "projects", "services", "tasks")
CHECKS = {   # what → (what it answers, panel with the details)
    "needs_me": ("agents waiting for an answer, important messages, warnings", "inbox"), "projects": ("git projects with uncommitted or unpushed work", "projects"),
    "ports": ("which program uses which port, Docker containers", "services"), "agent_tasks": ("the coding agents (Claude, Codex) and tasks given to them", "tasks"),
    "disk": ("free space and what can be deleted safely", "storage"), "security": ("this laptop's security checkup", "security"),
    "updates": ("is Ubuntu up to date, waiting software updates", "security"),
    "battery_health": ("battery wear and cycles", "battery"), "tidy": ("how Downloads would be sorted", "storage"), "fans": ("fan speed and mode", "system")}
PROFILES = {"profile_ai": "ai", "profile_battery": "battery", "profile_present": "present", "profile_auto": "auto"}
ACTIONS = ("open_panel", "open_project", "stop_port", "docker_start", "docker_stop", "docker_restart", "free_space", "tidy_downloads", "undo_tidy",
           "start_agent_task", "fans_auto", "fans_full", *PROFILES)
ASK_FIRST = {"stop_port": "Stop what's using port {}?", "docker_stop": "Stop the container {}?", "docker_restart": "Restart the container {}?",
             "free_space": "Free this space?", "tidy_downloads": "Sort the Downloads folder?", "start_agent_task": "Start a coding agent in {}?", "fans_full": "Run the fans at full speed?"}


def _out(*argv, timeout=40):
    r = subprocess.run([str(a) for a in argv], capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
    return r.returncode, (r.stdout.strip() or r.stderr.strip())


def _json(*argv): return json.loads(_out(*argv)[1] or "null")
def _gb(n): return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB"
def _s(n, one, many=None): return f"{n} {one if n == 1 else many or one + 's'}"


def unfinished(repos):
    """[(name, what, path)] for projects with work that isn't committed or isn't on a server."""
    out = []
    for r in repos or []:
        n, m = r.get("changed") or 0, (r.get("ahead") or 0) + (r.get("local") or 0)
        what = ([_s(n, "changed file")] if n else []) + ([_s(m, "commit") + " not pushed"] if m else [])
        if what: out.append((r["name"], " · ".join(what), r["path"]))
    return out


def _secretary():
    p = Path(__file__).with_name("secretary.py")
    s = importlib.util.spec_from_file_location("secretary", p); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m


def check(what):
    """A short Markdown answer about this laptop. Read-only."""
    if what not in CHECKS: return f"unknown check: {what}. Choose from: {', '.join(CHECKS)}"
    try:
        if what == "needs_me":
            box = _secretary().inbox(); names = {"needs": "Waiting for you", "done": "Finished", "messages": "Messages", "warnings": "Warnings"}
            return "\n\n".join(f"**{names[k]}**\n" + "\n".join(f"- {i['title']}" + (f": {i['detail'][:160]}" if i.get("detail") else "") for i in v[:6])
                               for k, v in box.items() if v) or "Nothing is waiting for you."
        if what == "projects":
            repos = _json(BIN / "projects", "--json") or []; todo = unfinished(repos)
            if not todo: return f"All {len(repos)} projects are committed and pushed."
            return f"{len(todo)} of {_s(len(repos), 'project')} {'has' if len(todo) == 1 else 'have'} unfinished work:\n" + "\n".join(f"- **{n}**: {w}" for n, w, _p in todo[:12])
        if what == "ports":
            d = _json(BIN / "services", "--json"); ps, cs = d.get("ports") or [], d.get("containers") or []
            return "\n".join([f"{_s(len(ps), 'port')} in use by your programs:" if ps else "None of your programs is using a port."]
                             + [f"- **{x['port']}**: {x['name']}" + (f", {x['what'] or x['cwd']}" if x.get("what") or x.get("cwd") else "") + ("" if x["local"] else " (open to the network)") for x in ps[:20]]
                             + [f"- Docker **{c['name']}**: {c['state']}" for c in cs[:15]])
        if what == "agent_tasks":
            word = {"needs": "waiting for you", "done": "finished", "seen": "finished", "working": "working", "idle": "idle"}
            rows = [f"- **{str(e.get('agent', 'agent')).title()}** in {e.get('proj') or '?'}: {word.get(e.get('state'), e.get('state'))}" + (f". {e['summary'][:140]}" if e.get("summary") and e.get("state") != "working" else "")      # while it works, the summary is of its last turn
                    for e in _secretary().agents().values()]
            rows += [f"- Task **{t.get('id')}** in {t.get('name')}: {t.get('state')}. {str(t.get('task') or '')[:120]}" for t in (_json(BIN / "tasks", "ls", "--json") or [])[-8:]]
            return "\n".join(rows) or "No coding agent is running, and there are no tasks."
        if what == "disk":
            d = _json(BIN / "disk", "--json"); safe = [i for i in d["items"] if not i.get("root") and i.get("size") and i["id"] != "trash"]      # the Trash doesn't come back: only when named
            return (f"{_gb(d['disk']['free'])} free of {_gb(d['disk']['total'])} ({d['disk']['used_pct']}% used). " + (f"{_gb(sum(i['size'] for i in safe))} can be freed safely (these come back by themselves when needed):\n"
                    + "\n".join(f"- {i['title']}: {_gb(i['size'])} (`{i['id']}`)" for i in safe[:10]) if safe else "There is nothing worth clearing."))
        if what == "security":
            cs = _json(BIN / "security-check", "--json")["checks"]; bad = [c for c in cs if c["state"] in ("bad", "warn")]
            return f"{sum(c['state'] == 'ok' for c in cs)} of {len(cs)} checks are good." + (" Worth fixing:\n" + "\n".join(f"- **{c['title']}**: {c['detail']}" for c in bad) if bad else "")
        if what == "updates":
            code, text = _out("apt", "list", "--upgradable"); pk = [l.split("/")[0] for l in text.splitlines() if "[upgradable from" in l]; sec = sum("-security" in l for l in text.splitlines())
            if code: return "couldn't check for updates."
            stamp = Path("/var/lib/apt/periodic/update-success-stamp"); lists = stamp if stamp.exists() else Path("/var/lib/apt/lists")
            age = int((time.time() - lists.stat().st_mtime) // 86400); fresh = "Ubuntu last looked for updates " + ("today." if age < 1 else f"{_s(age, 'day')} ago.")
            if not pk: return f"Up to date: no package updates are waiting. {fresh}"
            return (f"{_s(len(pk), 'update')} waiting" + (f", {sec} for security" if sec else "") + ": " + ", ".join(pk[:12]) + ("…" if len(pk) > 12 else "") +
                    f".\n\nTo install them, run this in a terminal (Super+Enter): `sudo apt update && sudo apt upgrade`\n\n{fresh}")
        argv = {"battery_health": [BIN / "battery-health"], "tidy": [BIN / "tidy"], "fans": [HS / "fans.sh", "status"]}[what]
        code, text = _out(*argv); lines = text.splitlines()
        return "\n".join(lines[:15] + ([f"…and {len(lines) - 15} more"] if len(lines) > 15 else [])) if code == 0 else f"couldn't check: {text[:300]}"
    except (OSError, ValueError, KeyError, TypeError, StopIteration, subprocess.TimeoutExpired) as e: return f"couldn't check {what.replace('_', ' ')}: {str(e)[:160]}"


def find_project(name, repos):
    n = _norm(name); names = {_norm(r["name"]): r for r in repos}
    hit = names.get(n) or next((r for r in repos if str(Path(name).expanduser()) == r["path"]), None)
    if hit: return hit
    part = [r for k, r in names.items() if n and n in k]
    if len(part) == 1: return part[0]
    near = difflib.get_close_matches(n, names, 1, 0.75); return names[near[0]] if near and not part else None


def action_argv(action, target="", text="", agent="", repos=None, disk=None):
    """The one command an action runs, as a list (never a shell). ValueError says what's missing or not allowed."""
    target, text = str(target or "").strip(), " ".join(str(text or "").split())
    if action == "open_panel":
        page = {"disk": "storage", "ports": "services", "agents": "tasks", "messages": "inbox", "needs": "inbox", "needs me": "inbox"}.get(target.lower(), re.sub(r" (panel|page)$", "", target.lower()))
        if page not in PAGES: raise ValueError(f"no panel called {target!r}. Panels: {', '.join(PAGES)}")
        return [BIN / "myos-panel", page]
    if action in ("open_project", "start_agent_task"):
        repos = _json(BIN / "projects", "--json") if repos is None else repos; r = find_project(target, repos or [])
        if not r: raise ValueError(f"no single project matches {target!r}. Projects: {', '.join(x['name'] for x in (repos or [])[:20])}")
        if action == "open_project": return [BIN / "projects", "open", r["path"]]
        if len(text) < 8: raise ValueError("no task given: say what the agent should do")
        if agent and agent not in ("claude", "codex"): raise ValueError("agent must be claude or codex")
        return [BIN / "tasks", "add", r["path"], text.lstrip("-"), *(["--agent", agent] if agent else []), "--start"]
    if action == "stop_port":
        if not re.fullmatch(r":?\d{2,5}", target): raise ValueError("which port? Give a number")
        return [BIN / "services", "stop-port", target.lstrip(":")]
    if action.startswith("docker_") and action in ACTIONS:
        if not re.fullmatch(r"[A-Za-z0-9][\w.-]{0,100}", target): raise ValueError("which container? Give its name")
        return [BIN / "services", "docker", action[7:], target]
    if action == "free_space":
        safe = {i["id"] for i in (disk or _json(BIN / "disk", "--json"))["items"] if not i.get("root")}; ids = [i for i in re.split(r"[\s,]+", target) if i]
        if not ids or not set(ids) <= safe: raise ValueError(f"name what to clear, from: {', '.join(sorted(safe))}")
        return [BIN / "disk", "clean", *ids]
    if action in PROFILES: return [BIN / "profile", PROFILES[action]]
    fixed = {"tidy_downloads": [BIN / "tidy", "--apply"], "undo_tidy": [BIN / "tidy", "undo"], "fans_auto": [HS / "fans.sh", "auto"], "fans_full": [HS / "fans.sh", "full"]}
    if action not in fixed: raise ValueError(f"unknown action. Choose from: {', '.join(ACTIONS)}")
    return fixed[action]


# Whole messages answered at once, without the model. Order matters only where two could match.
_MY = r"(?:the |my |all my |any )?"
ASKS = [(re.compile(p), w) for p, w in (
    (r"(?:what|who|does anything|does anyone|anything|is there anything)(?:'s| is| that)? ?(?:needs?|need|waiting for|waiting on)(?: for)? (?:me|my attention)(?: right now| now)?|what did i miss|inbox", "needs_me"),
    (rf"(?:show |list |check |how are )?{_MY}(?:git )?(?:projects|repos|repositories)(?: status)?|what(?:'s| is| do i have)? (?:not pushed|unpushed|uncommitted)|(?:show )?{_MY}(?:unpushed|uncommitted|unfinished) (?:work|changes|commits)", "projects"),
    (rf"(?:show |list |check )?{_MY}(?:open |used )?ports(?: in use)?|what(?:'s| is) (?:running|listening)(?: on my ports)?|(?:show |list )?{_MY}(?:docker )?containers", "ports"),
    (rf"(?:show |list |check |how are |what are )?{_MY}(?:coding |ai )?agents(?: doing| status)?|(?:show |list )?{_MY}agent tasks", "agent_tasks"),
    (r"(?:free|clear|clean)(?: up)?(?: some| my| the)? (?:disk )?(?:space|disk|storage)|(?:check |show )?(?:my |the )?(?:disk|storage)(?: space)?|what(?:'s| is) (?:filling|taking up|using) (?:my |the )?(?:disk|space|storage)"
     r"|(?:can )?(?:clean|clear|free)(?: up)? (?:my |the )?(?:disk|laptop|storage|computer) (?:by )?(?:removing|deleting) (?:the )?(?:unn?ecess?ary|unneeded|junk|useless)(?: stuff| files| things)?|(?:remove|delete|clear|clean(?: up)?) (?:the |my )?(?:unn?ecess?ary|unneeded|junk|useless)(?: stuff| files| things)", "disk"),
    (r"(?:oi |hey )?(?:can you )?(?:check )?(?:for )?(?:whether |if )?(?:my |the |this )?(?:os|system|ubuntu|laptop|computer) (?:is )?(?:up ?to ?date|upto date)|is (?:my |the |this )?(?:os|system|ubuntu|laptop|computer) (?:up ?to ?date|updated)|"
     r"(?:check (?:for )?|show |any |are there (?:any )?)(?:my |the )?(?:system |software |ubuntu |os |package )?updates(?: available| waiting)?", "updates"),
    (r"(?:run |do |show )?(?:a |the |my )?security (?:check|checkup|check-up|status)|(?:is|how secure is) (?:my|this) laptop(?: secure| safe)?", "security"),
    (r"(?:check |show )?(?:my |the )?battery (?:health|wear)|how(?:'s| is) (?:my |the )?battery health", "battery_health"),
    (r"(?:check |show )?(?:my |the )?fans?(?: speed| status)?", "fans"))]


# ───────────────────────── which everyday thing is being asked (pure, tested) ─────────────────────────
_LEVEL = r"(volume|sound|brightness|screen brightness)"
_SWITCH = {"wifi": "wifi", "wi-fi": "wifi", "bluetooth": "bluetooth", "night light": "night_light", "do not disturb": "do_not_disturb",
           "dnd": "do_not_disturb"}


def route(text, apps=None):
    """[(tool, args)] when the whole message is one everyday request, else None. Unsure = None: the model gets it."""
    if len(text) > 200 or "\n" in text.strip(): return None
    raw = ALARM.tidy(text) if ALARM else text.strip(" .!?"); t = raw.lower()
    if ALARM and ALARM.parse(text): return [("alarm", {"request": text.strip()})]
    for pat, what in ASKS:
        if pat.fullmatch(t): return [("check", {"what": what})]
    m = re.fullmatch(r"(?:kill|stop|free)(?: (?:the |whatever is |what's |whatever's )?(?:running |using |program )?(?:on |at )?)?(?: ?port)? ?:?(\d{4,5})", t)
    if m: return [("manage", {"action": "stop_port", "target": m[1]})]
    m = re.fullmatch(r"(?:open|show)(?: me)? (?:the |my )?([a-z -]+?) (?:panel|page)", t)
    if m and m[1] in PAGES: return [("manage", {"action": "open_panel", "target": m[1]})]
    if re.fullmatch(r"(?:set |put |turn )?(?:the |my )?fans? (?:back )?(?:to |on )?(?:auto|automatic|normal)", t): return [("manage", {"action": "fans_auto"})]
    # music
    who = r"(?:the |this |my )?(?:music|song|songs|track|playback|video|audio|playing)"
    for act, pat in (("pause", rf"pause(?: {who}| it)?"), ("play", rf"(?:resume|unpause|continue)(?: {who}| playing)?|play"),
                     ("stop", rf"(?:stop|turn off|end)(?: playing)?(?: {who})"), ("next", r"(?:play |skip to )?(?:the )?next(?: song| track| one)?|skip(?: (?:this|the)?(?: ?song| ?track)?)?"),
                     ("previous", r"(?:play |go back to )?(?:the )?(?:previous|last)(?: song| track)"),
                     ("status", r"what(?:'s| is) (?:this song|playing|currently playing|the song|this track)(?: (?:now|right now))?|which song is this")):
        if re.fullmatch(pat, t): return [("media", {"action": act})]
    m = re.fullmatch(r"play\s+(?:me\s+)?(.+)", raw, re.I)
    if m and not re.search(r"\bgames?\b|\bchess\b|\bwith me\b|[/~]|\brole\b|\bvideo\b", m[1], re.I):
        q = re.sub(r"\s+(?:on|from|in|using)\s+(?:youtube|spotify|yt|my laptop|the laptop)(?: music)?$", "", m[1], flags=re.I)
        q = re.sub(r"^(?:(?:some|any|a|the)\s+)?(?:good\s+)?(?:music|songs?|tracks?|something)(?:\s+(?:by|from|of|called|named|like)\b)?\s*$|"
                   r"^(?:(?:some|any|a|the)\s+)?(?:music|songs?|tracks?)\s+(?:by|from|of|called|named|like)\s+|^some\s+", "", q, flags=re.I).strip()
        return [("media", {"action": "play_music", "query": q})]
    # volume, brightness, switches
    m = re.fullmatch(rf"(?:(?:set|change|turn|put|make|keep|increase|decrease|reduce|raise|lower)\s+)?(?:up\s+|down\s+)?(?:the\s+|my\s+)?{_LEVEL}\s*(?:level\s+)?(?:to|at|=)?\s*(\d{{1,3}})\s*(?:%|percent)?", t)
    if m and int(m[2]) <= 100: return [("show_control", {"control": "volume" if m[1] in ("volume", "sound") else "brightness", "value": int(m[2])})]
    m = re.fullmatch(rf"(?:(increase|raise|turn up)|(decrease|reduce|lower|turn down|dim)) (?:the |my )?(?:{_LEVEL}|screen)|(?:turn |put )?(?:the |my )?{_LEVEL} (?:(up)|(down))|(louder)|(quieter)|(brighter)|(dimmer)", t)
    if m:
        up = bool(m[1] or m[5] or m[7] or m[9]); what = m[3] or m[4] or ("volume" if m[7] or m[8] else "brightness")
        return [("desktop_action", {"action": ("volume" if what in ("volume", "sound") else "brightness") + ("_up" if up else "_down")})]
    if re.fullmatch(r"(?:un)?mute(?: (?:the )?(?:sound|volume|audio|laptop|it))?", t): return [("show_control", {"control": "volume", "value": "unmute" if t.startswith("un") else "mute"})]
    names = "|".join(map(re.escape, _SWITCH))
    m = re.fullmatch(rf"(?:turn |switch |put )?(?:(on|off) (?:the |my )?({names})|(?:the |my )?({names}) (on|off))|(enable|disable) (?:the |my )?({names})", t)
    if m: return [("show_control", {"control": _SWITCH[m[2] or m[3] or m[6]], "value": (m[1] or m[4] or m[5]) in ("on", "enable")})]
    if re.fullmatch(r"(?:take |grab |capture )(?:a )?(?:full |full-?screen )?(?:screen ?shot|screen)", t): return [("desktop_action", {"action": "screenshot_full"})]
    if re.fullmatch(r"lock(?: (?:the |my )?(?:screen|laptop|computer|pc))?", t): return [("desktop_action", {"action": "lock_screen"})]
    # apps and sites: only when every name is certain
    m = re.fullmatch(r"(?:open|launch|start|run|go to)(?: up)?\s+(.+)", raw, re.I)
    if m:
        apps = installed() if apps is None else apps
        parts = [m[1]] if target(m[1], apps, loose=False) else [p for p in re.split(r"\s*(?:,|\band\b|&)\s*", m[1]) if p]
        if len(parts) <= 5 and all(target(p, apps, loose=False) for p in parts): return [("open_app", {"name": p.strip()}) for p in parts]
    return None
