#!/usr/bin/env python3
"""alarm: alarms, timers and reminders in plain words. The assistant, voice and Super+Space all use this.

  alarm wake me at 7            alarm set an alarm for 12.30      alarm timer 10 min tea
  alarm remind me in 20 min to call Ali          alarm every weekday at 7:15 alarm standup
  alarm ls                      what is set
  alarm cancel all|7:00|tea     remove by time, name or ID
  alarm stop · alarm snooze     the one that is ringing now

Each is a systemd user timer, so it survives closing apps, logging out and restarting (one missed while the laptop was off
rings at the next login). A sleeping laptop can't ring: it rings when it wakes up.
"""
import datetime as dt, json, os, re, shutil, signal, subprocess, sys, time, uuid
from pathlib import Path

HOME = Path.home()
DIR = Path(os.environ.get("ALARM_DIR") or HOME / ".local/state/myos/alarms")
UNITS = Path(os.environ.get("ALARM_UNITS") or HOME / ".config/systemd/user")
SOUND = "/usr/share/sounds/freedesktop/stereo/alarm-clock-elapsed.oga"
CHIME = "/usr/share/sounds/freedesktop/stereo/complete.oga"
RING_FOR, SNOOZE = 300, 600
SERVICE = """[Unit]
Description=Ring a KadaOS alarm
[Service]
ExecStart={py} {me} _ring %i
"""
TIMER = """[Unit]
Description=KadaOS {kind} {id}
[Timer]
OnCalendar={when}
AccuracySec=1s
Persistent=true
Unit=myos-alarm@{id}.service
[Install]
WantedBy=timers.target
"""

# ───────────────────────── understanding the request (pure, tested) ─────────────────────────
_WORDS = {w: str(n) for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
_WORDS |= {"fifteen": "15", "twenty": "20", "thirty": "30", "forty": "40", "forty five": "45", "forty-five": "45",
           "fifty": "50", "sixty": "60", "ninety": "90", "an": "1", "a": "1"}
_UNIT = r"(?:seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|hr|h|days?|weeks?)(?![a-z])"
_NUM = r"\d+(?:\.\d+)?"
_DUR = rf"({_NUM})\s*-?\s*({_UNIT})(?:\s*(?:and|,)?\s*({_NUM})\s*({_UNIT}))?"
_DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_DAY = r"(?:mon|tues|wednes|thurs|fri|satur|sun)day"
POLITE = re.compile(r"^(?:(?:hey|hi|ok|okay|please|plz|pls|bro|dude|just|now|so|and|also|(?:can|could|would|will) (?:you|u|ya)|"
                    r"i (?:want|need) (?:you )?to|i(?:'d| would) like (?:you )?to)\b[\s,]*)+", re.I)


def tidy(text):
    """The request without greetings, politeness and closing punctuation."""
    t = POLITE.sub("", " ".join(text.split()))
    return re.sub(r"(?:[\s,]*\b(?:please|plz|pls|for me|thanks|thank you)\b)*[\s.!?]*$", "", t, flags=re.I)


def _numbers(t):
    """Number words and spoken clock times as digits: 'half an hour' → '30 min', 'quarter to 8' → '7:45'."""
    for pat, new in ((r"\b(?:an?|one) hours? and a half\b", "90 min"), (r"\bhalf an? hour\b|\bhalf hour\b", "30 min"),
                     (r"\b(?:a )?quarter of an hour\b", "15 min"), (r"\ba couple of\b", "2"), (r"\ba few\b", "3")):
        t = re.sub(pat, new, t, flags=re.I)
    names = "|".join(sorted(_WORDS, key=len, reverse=True))
    t = re.sub(rf"\b({names})(?=[\s-]+{_UNIT})", lambda m: _WORDS[m[1].lower()], t, flags=re.I)
    names = "|".join(w for w in sorted(_WORDS, key=len, reverse=True) if w not in ("a", "an"))
    t = re.sub(rf"\b(at|for|past|to|by) ({names})\b(?!\s*[-:\w]*\s*(?:people|things|items))", lambda m: f"{m[1]} {_WORDS[m[2].lower()]}", t, flags=re.I)
    t = re.sub(r"(\d+) and a half (hours?|minutes?)", lambda m: f"{m[1]}.5 {m[2]}", t, flags=re.I)
    t = re.sub(r"\bhalf past (\d{1,2})\b", r"\1:30", t, flags=re.I)
    t = re.sub(r"\bquarter past (\d{1,2})\b", r"\1:15", t, flags=re.I)
    t = re.sub(r"\bquarter to (\d{1,2})\b", lambda m: f"{(int(m[1]) - 2) % 12 + 1}:45", t, flags=re.I)
    return re.sub(r"\b(?:at )?(noon|midday|midnight)\b", lambda m: "at 12:00 " + ("am" if m[1].lower() == "midnight" else "pm"), t, flags=re.I)


def _secs(n, unit):
    u = unit.lower()
    return float(n) * (604800 if u[0] == "w" else 86400 if u[0] == "d" else 3600 if u[0] == "h" else 60 if u[0] == "m" else 1)


_CLOCK = re.compile(r"(?:\b(?P<pre>at|for|by)\s+)?(?<![\d.:])(?P<h>\d{1,2})(?:[:.](?P<m>\d{2})|(?P<m4>\d{2}))?(?![\d:])"
                    r"\s*(?P<ap>[ap]\.?m\b\.?|o'?clock\b)?(?!\s*(?:%|" + _UNIT + r"))", re.I)


def _clock(t):
    """First clock time that is clearly one: after at/for/by, with minutes, or with am/pm."""
    for m in _CLOCK.finditer(t):
        mins = int(m["m"] or m["m4"] or 0)
        if int(m["h"]) < 24 and mins < 60 and (m["pre"] or m["m"] or m["ap"]): return m
    return None


def _hours(h, written, ap, kind, t, day):
    """Hours (0-23) the written hour can mean; two when it stays ambiguous (the next one wins)."""
    ap = (ap or "").lower().replace(".", "")
    if ap in ("am", "pm"): return [h % 12 + (12 if ap == "pm" else 0)] if h <= 12 else [h]
    if h == 0 or h > 12 or written.startswith("0"): return [h]
    if re.search(r"\b(?:morning)\b", t, re.I): return [h]
    if re.search(r"\b(?:tonight|night|evening|afternoon)\b", t, re.I): return [h % 12 + (12 if h < 12 else 0)] if h < 12 else [0]
    if day or kind == "alarm" and re.search(r"\bwake\b", t, re.I):          # a named day: alarms mean morning, reminders office hours
        if h == 12: return [12]
        return [h] if kind == "alarm" or h >= 7 else [h + 12]
    return [h % 12, h % 12 + 12]


def parse(text, now=None):
    """What is asked: {"do": "set", kind, at, label, repeat} | {"do": "ls"|"cancel"|"stop"|"snooze", "what"}; None when it isn't
    about alarms or no time is given (the assistant then works it out in conversation)."""
    now = dt.datetime.fromtimestamp(time.time() if now is None else now)
    t = tidy(text); low = t.lower()
    if re.fullmatch(r"snooze(?: (?:it|this|the alarm))?", low): return {"do": "snooze", "what": ""}
    noun = r"(?:alarms?|timers?|reminders?|countdowns?)"
    if re.fullmatch(rf"(?:(?:what|which|show|list|see|check|any|are there|do i have|tell me|how many|how much time)\b.*\b)?(?:my |the )?{noun}"
                    r"(?: (?:are|is|do i have|have i|i have|set|active|left|on|there|running|for (?:today|tomorrow))\b.*)?", low) \
            and not re.search(r"\d|\bwhat(?:'s| is) an?\b", low): return {"do": "ls", "what": ""}
    m = re.match(rf"(?:cancel|delete|remove|clear|turn off|switch off|stop|dismiss|disable|silence)\b(.*\b{noun}\b.*)", low)
    if m:
        what = re.sub(rf"\b(?:{noun}|my|the|an?|for|at|called|named|to|set|of|that|this|it|ringing)\b", " ", m[1])
        return {"do": "cancel", "what": "all" if re.search(r"\b(?:all|every|both)\b", what) else " ".join(what.split())}
    kind = "reminder" if re.search(r"\bremind", low) else "timer" if re.search(r"\b(?:timer|countdown)\b", low) else \
        "alarm" if re.search(r"\balarm\b|\bwake me\b", low) else None
    if not kind or re.match(r"(?:how|why|what|when|where|who|is|are|does|did|explain|tell|write|build|fix|code|design)\b", low): return None
    if kind != "reminder" and re.search(r"\b(?:app|code|script|python|html|css|javascript|function|component|page|program|website|class|button)\b", low):
        return None
    t = _numbers(t)
    every = re.search(rf"\b(?:every ?day|daily|each day|(?:every |on )?week ?days|every week ?day|week ?ends|every (?:morning|night|evening|{_DAY}))\b", t, re.I)
    day = re.search(rf"\b(?:day after tomorrow|tomorrow|today|(?:on |this |next )?{_DAY})\b", t, re.I) if not every else None
    signal_ = re.search(rf"\b(?:in|after)\s+{_DUR}(?:\s+from now)?|{_DUR}\s+(?:from now|later|timer)", t, re.I)
    clock = _clock(t)
    if kind != "reminder" and not signal_: signal_ = re.search(rf"(?:\bfor\s+)?{_DUR}", t, re.I)
    if signal_ and (not clock or signal_.start() <= clock.start()): clock = None
    elif not clock: signal_ = re.search(rf"(?:\bfor\s+)?{_DUR}", t, re.I)
    else: signal_ = None
    repeat = ""
    if signal_:
        g = [x for x in signal_.groups() if x]
        secs = sum(_secs(g[i], g[i + 1]) for i in range(0, len(g), 2))
        if not 1 <= secs <= 366 * 86400: return None
        at, spans = now + dt.timedelta(seconds=secs), [signal_.span()]
    elif clock:
        mins = int(clock["m"] or clock["m4"] or 0)
        named = day and day[0].lower() != "today"
        hours = _hours(int(clock["h"]), clock["h"], clock["ap"], kind, t, bool(named or every))
        base = now.date(); d = day[0].lower() if day else ""
        if d.startswith("day after"): base += dt.timedelta(days=2)
        elif d == "tomorrow": base += dt.timedelta(days=1)
        elif named: base += dt.timedelta(days=(_DAYS.index(d.split()[-1]) - base.weekday()) % 7)
        e = every[0].lower() if every else ""
        allowed = range(5) if re.search(r"week ?day", e) else (5, 6) if "end" in e else \
            [next(i for i, n in enumerate(_DAYS) if n in e)] if re.search(_DAY, e) else range(7)
        if every: repeat = ",".join(_DAYS[i][:3].title() for i in allowed) if len(allowed) < 7 else "daily"
        step = 7 if named and d != "tomorrow" and not d.startswith("day after") else 1
        cands = [dt.datetime.combine(base + dt.timedelta(days=k), dt.time(h, mins)) for k in range(0, 15, step) for h in hours]
        at = next((c for c in sorted(cands) if c > now and c.weekday() in (allowed if every else range(7))), None)
        if at is None: return None
        spans = [clock.span()] + [x.span() for x in (day, every) if x]
    else: return None
    label = t
    for a, b in sorted(spans, reverse=True): label = label[:a] + " " + label[b:]
    label = re.sub(r"\b(?:in the )?(?:morning|evening|afternoon)\b|\btonight\b|\bat night\b", " ", label, flags=re.I)
    label = " ".join(label.split())
    label = re.sub(r"^(?:(?:set|start|create|make|add|put|give me|have|run|begin|new)\b\s*)?(?:up\s+)?(?:(?:an?|the|my|another|one)\s+)?"
                   r"(?:alarm|timer|countdown|reminder|remind me|remind|wake me up|wake me)?\b[\s,:-]*", "", label, flags=re.I)
    label = re.sub(r"^(?:(?:to|that|about|for|at|on|called|named|labell?ed|saying|with|and|up|me|alarm|timer|the label)\b[\s,:]*)+", "", label, flags=re.I)
    label = re.sub(r"[\s,]*\b(?:at|on|for|in|by|an?|the|my|alarm|timer)?$", "", label, flags=re.I).strip(" ,.:-")
    return {"do": "set", "kind": kind, "at": at.timestamp(), "label": label[:120], "repeat": repeat}


def clock_text(ts, now=None):
    d, n = dt.datetime.fromtimestamp(ts), dt.datetime.fromtimestamp(time.time() if now is None else now)
    days = (d.date() - n.date()).days
    day = "today" if days == 0 else "tomorrow" if days == 1 else d.strftime("%A") if 0 < days < 7 else d.strftime("%a %d %b")
    return d.strftime("%I:%M %p" if d.second == 0 or days else "%I:%M:%S %p").lstrip("0") + " " + day


def left_text(secs):
    s = max(0, int(round(secs)))
    if s < 60: return f"{s} s"
    m = round(s / 60)
    return f"{m} min" if m < 60 else f"{m // 60} h" + (f" {m % 60} min" if m % 60 else "") if m < 2880 else f"{m // 1440} days"


def describe(e, now=None):
    """'Alarm: 7:15 AM tomorrow (in 8 h) · standup'"""
    now = time.time() if now is None else now
    rep = f", repeats {e['repeat'] if e['repeat'] == 'daily' else 'every ' + e['repeat'].replace(',', ', ')}" if e.get("repeat") else ""
    return f"{e['kind'].title()}: {clock_text(e['at'], now)} (in {left_text(e['at'] - now)}{rep})" + (f" · {e['label']}" if e["label"] else "")


# ───────────────────────── storage + systemd ─────────────────────────
def ctl(*a): return subprocess.run(["systemctl", "--user", *a], capture_output=True, text=True, stdin=subprocess.DEVNULL)


def next_repeat(e, now=None):
    d = dt.datetime.fromtimestamp(e["at"]); n = dt.datetime.fromtimestamp(time.time() if now is None else now)
    ok = {x[:3].title() for x in _DAYS} if e["repeat"] == "daily" else set(e["repeat"].split(","))
    while d <= n or d.strftime("%a") not in ok: d += dt.timedelta(days=1)
    return d.timestamp()


def entries():
    out = []
    for p in DIR.glob("*.json"):
        try: e = json.loads(p.read_text())
        except (OSError, ValueError): continue
        if e.get("repeat"): e["at"] = next_repeat(e)
        out.append(e)
    return sorted(out, key=lambda e: e["at"])


def add(kind, at, label="", repeat=""):
    """Create it and make sure systemd really has it. Raises RuntimeError when it couldn't be set."""
    e = {"id": uuid.uuid4().hex[:6], "kind": kind, "at": at, "label": label, "repeat": repeat}
    d = dt.datetime.fromtimestamp(at)
    when = d.strftime("%Y-%m-%d %H:%M:%S") if not repeat else ("" if repeat == "daily" else repeat + " ") + d.strftime("*-*-* %H:%M:00")
    DIR.mkdir(parents=True, exist_ok=True); UNITS.mkdir(parents=True, exist_ok=True)
    (UNITS / "myos-alarm@.service").write_text(SERVICE.format(py="/usr/bin/python3", me=Path(__file__).resolve()))
    unit = f"myos-alarm-{e['id']}.timer"
    (UNITS / unit).write_text(TIMER.format(when=when, **{k: e[k] for k in ("kind", "id")}))
    (DIR / f"{e['id']}.json").write_text(json.dumps(e))
    ctl("daemon-reload"); r = ctl("enable", "--now", unit)
    if r.returncode or ctl("is-active", unit).stdout.strip() != "active":
        drop(e["id"]); raise RuntimeError((r.stderr or "systemd did not start the timer").strip())
    return e


def drop(eid):
    unit = f"myos-alarm-{eid}.timer"
    ctl("disable", "--now", unit)
    (UNITS / unit).unlink(missing_ok=True); (DIR / f"{eid}.json").unlink(missing_ok=True)
    (HOME / ".local/share/systemd/timers" / f"stamp-{unit}").unlink(missing_ok=True)
    ctl("daemon-reload")


def ringing():
    return re.findall(r"myos-alarm@(\w+)\.service", ctl("list-units", "--state=active", "--plain", "--no-legend", "myos-alarm@*").stdout)


def matches(what, es):
    """Entries meant by 'all', an ID, a kind, a time ('7:00', '7am') or words from the label."""
    w = what.lower().strip()
    if not w: return es
    if w == "all": return es
    by_id = [e for e in es if e["id"] == w]
    if by_id: return by_id
    m = _clock("at " + w) if re.match(r"\d", w) else None
    if m:
        hs = _hours(int(m["h"]), m["h"], m["ap"], "reminder", w, False); mins = int(m["m"] or m["m4"] or 0)
        return [e for e in es if (d := dt.datetime.fromtimestamp(e["at"])).hour in hs and d.minute == mins]
    return [e for e in es if all(x in e["label"].lower() for x in w.split())]


def do(text, now=None):
    """Carry out a request in plain words → (message, ok), or None when it isn't one."""
    p = parse(text, now)
    if p is None: return None
    es = entries()
    if p["do"] == "ls":
        return ("\n".join("- " + describe(e) for e in es) if es else "You have no alarms, timers or reminders."), True
    if p["do"] in ("stop", "snooze") or p["do"] == "cancel" and not p["what"] and ringing(): return end_ring(p["do"] == "snooze")
    if p["do"] == "cancel":
        low = text.lower()
        kind = next((k for k in ("alarm", "timer", "reminder") if k in low), "")
        hit = matches(p["what"], es)
        if not p["what"] or p["what"] == "all": hit = [e for e in hit if e["kind"] == kind] or (hit if p["what"] != "all" else [])
        if not hit: return "Nothing like that is set." + ("\n" + "\n".join("- " + describe(e) for e in es) if es else ""), False
        if len(hit) > 1 and p["what"] != "all":
            return "Which one? Say its time or name, or “all”.\n" + "\n".join("- " + describe(e) for e in hit), False
        for e in hit: drop(e["id"])
        return "Cancelled:\n" + "\n".join("- " + describe(e) for e in hit), True
    try: e = add(p["kind"], p["at"], p["label"], p["repeat"])
    except (RuntimeError, OSError) as err: return f"I couldn't set it: {err}", False
    msg = "Set. " + describe(e)
    if e["at"] - time.time() > 900: msg += "\nIt can't ring while the laptop is asleep; it would ring when it wakes up."
    return msg, True


# ───────────────────────── ringing ─────────────────────────
def end_ring(snooze=False):
    ids = ringing()
    if not ids: return "Nothing is ringing.", False
    for i in ids:
        if snooze: ctl("kill", "-s", "USR1", f"myos-alarm@{i}.service")
        else: ctl("stop", f"myos-alarm@{i}.service")
    return ("Snoozed for 10 minutes." if snooze else "Stopped."), True


def _loud():
    """An alarm must be heard: unmute and raise a low volume. Returns the command that puts it back (or None)."""
    sink = "@DEFAULT_AUDIO_SINK@"
    out = subprocess.run(["wpctl", "get-volume", sink], capture_output=True, text=True).stdout
    m = re.search(r"([\d.]+)", out)
    if not m or (float(m[1]) >= 0.4 and "MUTED" not in out): return None
    subprocess.run(["wpctl", "set-mute", sink, "0"]); subprocess.run(["wpctl", "set-volume", sink, "60%"])
    return lambda: (subprocess.run(["wpctl", "set-volume", sink, m[1]]), subprocess.run(["wpctl", "set-mute", sink, "1" if "MUTED" in out else "0"]))


def ring(eid):
    p = DIR / f"{eid}.json"
    try: e = json.loads(p.read_text())
    except (OSError, ValueError): return 1
    late = 0 if e.get("repeat") else time.time() - e["at"]
    if not e.get("repeat"): drop(eid)
    title = {"alarm": "Alarm", "timer": "Time's up", "reminder": "Reminder"}[e["kind"]]
    body = e["label"] or time.strftime("%I:%M %p").lstrip("0")
    if late > 120: title, body = f"Missed {e['kind']}", f"{e['label'] or 'It'} was due at {clock_text(e['at'])}"
    state = {"snooze": False}
    def on(sig, _f):
        state["snooze"] = sig == signal.SIGUSR1; raise SystemExit
    for s in (signal.SIGTERM, signal.SIGUSR1): signal.signal(s, on)
    helper = HOME / ".config/hypr/scripts/notify-action.py"
    note = subprocess.Popen([str(helper), "--critical", "-i", "alarm-symbolic", "-t", str(RING_FOR), title, body, "stop=Stop", "snooze=Snooze 10 min"],
                            stdout=subprocess.PIPE, text=True) if helper.exists() else None
    if note is None: subprocess.run(["notify-send", "-a", "Alarm", "-u", "critical", title, body])
    loop = e["kind"] != "reminder" and late <= 120
    restore = _loud() if loop else None
    end = time.time() + RING_FOR; player = None; plays = 0
    try:
        while time.time() < end and (note is None or note.poll() is None or note.returncode):
            if note and note.returncode:      # no notification service (yet): a plain notification, and keep ringing
                note = None; subprocess.run(["notify-send", "-a", "Alarm", "-u", "critical", title, body])
            if (player is None or player.poll() is not None) and (loop or plays < 2) and shutil.which("pw-play"):
                player = subprocess.Popen(["pw-play", SOUND if loop else CHIME], stderr=subprocess.DEVNULL); plays += 1
            if note is None and not loop and plays >= 2: break
            time.sleep(0.25)
        if note and note.poll() is not None: state["snooze"] = note.stdout.read().strip() == "snooze"
        elif time.time() >= end: subprocess.run(["notify-send", "-a", "Alarm", "-u", "critical", f"Missed {e['kind']}", body])
    except SystemExit: pass
    finally:
        for c in (player, note):
            if c and c.poll() is None: c.terminate()
        if restore: restore()
    if state["snooze"]:
        try: add(e["kind"], time.time() + SNOOZE, e["label"])
        except (RuntimeError, OSError) as err: subprocess.run(["notify-send", "-u", "critical", "Snooze failed", str(err)])
    return 0


def main(argv):
    if not argv or argv[0] in ("-h", "--help"): print(__doc__.strip()); return 0
    if argv[0] == "_ring": return ring(argv[1])
    if argv[0] == "ls":
        if "--json" in argv: print(json.dumps(entries())); return 0
        r = do("list alarms")
    elif argv[0] == "stop": r = end_ring()
    elif argv[0] == "snooze": r = end_ring(True)
    elif argv[0] == "cancel":
        hit = matches(" ".join(argv[1:]) or "-", entries())
        for e in hit: drop(e["id"])
        r = ("Cancelled:\n" + "\n".join("- " + describe(e) for e in hit), True) if hit else ("Nothing like that is set (alarm ls).", False)
    else:
        text = " ".join(argv); r = do(text) or do("alarm " + text)
    if r is None: print("When? For example: alarm wake me at 7 · alarm timer 10 min tea · alarm remind me at 5 pm to call Ali"); return 2
    if "--notify" in os.environ.get("ALARM_FLAGS", ""): subprocess.run(["notify-send", "-a", "Alarm", "-i", "alarm-symbolic", *r[0].split("\n", 1)])
    print(r[0]); return 0 if r[1] else 1


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
