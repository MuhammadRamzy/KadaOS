#!/usr/bin/env python3
"""agenda: your Google (and other online) calendars in plain words. The calendar panel, bar, launcher and assistant use this.

  agenda                                    the next two weeks        agenda 3        the next 3 days
  agenda add lunch with Ali tomorrow 1pm    agenda add trip on 6 Jan  (no time = all day)
  agenda add review friday 3-4:30pm         agenda add call mom at 6pm for 20 min

It goes through GNOME's Online Accounts (Settings → Online Accounts), so there is no extra sign-in, and changes sync both ways.
"""
import datetime as dt, importlib.util, json, re, subprocess, sys, time, uuid
from pathlib import Path


def _alarm():
    s = importlib.util.spec_from_file_location("alarm", Path(__file__).resolve().with_name("alarm.py"))
    m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
ALARM = _alarm()                                         # it already understands "tomorrow at 3", "half past six", "in 20 min"

# ───────────────────────── understanding "lunch with Ali tomorrow 1pm" (pure, tested) ─────────────────────────
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_MON = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?"
_YEAR = r"(?:,?\s+(20\d\d)\b)?"
_DATES = (re.compile(rf"\b(?:on\s+)?(?:the\s+)?(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?(?P<m>{_MON}){_YEAR}", re.I),
          re.compile(rf"\b(?:on\s+)?(?P<m>{_MON})\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\b(?!\s*(?:[:.]\d|[ap]m)){_YEAR}", re.I))
_T = r"(\d{1,2})(?:[:.](\d{2}))?\s*([ap])?\.?(?:m\b\.?)?"
_RANGE = re.compile(rf"\b(from\s+|at\s+)?{_T}\s*(?:-|–|to|until|till)\s*{_T}(?![\w:])", re.I)
_DAYWORD = re.compile(rf"\b(?:on\s+)?(?:(?:this|next)\s+)?(day after tomorrow|tomorrow|today|{ALARM._DAY})\b", re.I)


def _range(t):
    """'3-4:30pm' → (text with only the start, minutes long). Needs am/pm, minutes or 'from' to count as a time at all."""
    for m in _RANGE.finditer(t):
        pre, h1, m1, a1, h2, m2, a2 = m.groups()
        if not (a1 or a2 or m1 or m2 or pre): continue
        h1, h2, m1, m2 = int(h1), int(h2), int(m1 or 0), int(m2 or 0)
        if h1 > 23 or h2 > 23 or m1 > 59 or m2 > 59: continue
        a1, a2 = (a1 or "").lower(), (a2 or "").lower()
        full = lambda h, a: h % 12 + (12 if a == "p" else 0) if a else h
        if a2 and not a1 and h1 <= 12: a1 = a2 if full(h1, a2) * 60 + m1 < full(h2, a2) * 60 + m2 else "a" if a2 == "p" else "p"
        mins = (full(h2, a2 or a1 if h2 <= 12 else "") * 60 + m2 - full(h1, a1) * 60 - m1) % (720 if not a2 and h2 <= 12 else 1440)
        if not mins: continue
        return t[:m.start()] + f" at {h1}:{m1:02d}{' ' + a1 + 'm' if a1 else ''} " + t[m.end():], mins
    return t, 0


def parse(text, now=None, day=None):
    """{"title", "at", "end", "all_day"}, or None when no day or time is given. day: the date meant when the words name none."""
    now = dt.datetime.fromtimestamp(time.time() if now is None else now)
    t = ALARM.tidy(text)
    t = re.sub(r"\s+(?:to|on|in|into)\s+(?:my\s+|the\s+)?(?:google\s+)?calendar$", "", t, flags=re.I)
    t = re.sub(r"^(?:(?:add|create|schedule|put|new|set up)\s+(?:(?:an?|the|my)\s+)?|(?:book|make)\s+(?:an?|the|my)\s+)(?:new\s+)?", "", t, flags=re.I)
    t = re.sub(r"^(?:calendar\s+)?event\b[\s:,]*(?:(?:called|named|for)\s+)?", "", t, flags=re.I)
    date = None
    for pat in _DATES:
        if m := pat.search(t):
            y, mon = m.groups()[-1], _MONTHS.index(m["m"][:3].lower()) + 1
            try:
                date = dt.date(int(y or now.year), mon, int(m["d"]))
                if not y and date < now.date(): date = date.replace(year=now.year + 1)
            except ValueError: return None                # 31 Feb
            t = " ".join((t[:m.start()] + " " + t[m.end():]).split()); break
    word = _DAYWORD.search(t)
    if date is None and not word and day: date = day
    length = 0
    if m := re.search(rf"\bfor\s+({ALARM._DUR}|(?:half )?an? (?:half )?hour(?: and a half)?)", t, re.I):
        d = re.fullmatch(ALARM._DUR, ALARM._numbers(m[1]), re.I)
        if d:
            g = [x for x in d.groups() if x]; length = round(sum(ALARM._secs(g[i], g[i + 1]) for i in range(0, len(g), 2)) / 60)
            t = t[:m.start()] + " " + t[m.end():]
    if not length: t, length = _range(t)
    t = " ".join(t.split())
    extra = " in the evening" if re.search(r"\b(?:dinner|supper|party)\b", t, re.I) else ""
    p = ALARM.parse(f"remind me to {t}{' tomorrow' if date else ''}{extra}", now.timestamp())
    if p and p["do"] == "set" and not p["repeat"]:
        at = dt.datetime.fromtimestamp(p["at"])
        exact = re.search(r"\d\s*[ap]\.?m\b|\b(?:tonight|night|evening|morning|midnight|noon|in|after)\b|\b(?:0\d|1[3-9]|2[0-3])[:.]\d\d", t + extra, re.I)
        if not date and not word and not exact and not 7 <= at.hour <= 20: at += dt.timedelta(hours=12)      # "standup at 10", said at 2 pm
        if date: at = dt.datetime.combine(date, at.time())
        return {"title": p["label"][:1].upper() + p["label"][1:] or "Event", "at": at.timestamp(), "end": at.timestamp() + (length or 60) * 60, "all_day": False}
    if p or not (date or word): return None               # repeating events: make those in Google Calendar
    if not date:
        w = word[1].lower(); ahead = {"today": 0, "tomorrow": 1, "day after tomorrow": 2}.get(w)
        date = now.date() + dt.timedelta(days=ahead if ahead is not None else (ALARM._DAYS.index(w) - now.weekday()) % 7)
        t = t[:word.start()] + " " + t[word.end():]
    title = re.sub(r"(?:^(?:to|for|on)\s+|\s+(?:on|at|for)$)", "", " ".join(t.split()), flags=re.I).strip(" ,.:-")
    if not title: return None
    start = dt.datetime.combine(date, dt.time())
    return {"title": title[:1].upper() + title[1:], "at": start.timestamp(), "end": (start + dt.timedelta(days=1)).timestamp(), "all_day": True}


def hours(e):
    """'7:00 – 7:30 PM', 'All day'"""
    if e["all_day"]: return "All day"
    a, b = dt.datetime.fromtimestamp(e["at"]), dt.datetime.fromtimestamp(e["end"])
    one = lambda d, ap=True: d.strftime("%-I:%M %p" if ap else "%-I:%M")
    return one(a) if a == b else f"{one(a, a.strftime('%p') != b.strftime('%p'))} – {one(b)}"


def day_name(ts, now=None):
    d, n = dt.date.fromtimestamp(ts), dt.date.fromtimestamp(time.time() if now is None else now)
    return {0: "Today", 1: "Tomorrow", -1: "Yesterday"}.get((d - n).days) or d.strftime("%A %-d %B" + ("" if d.year == n.year or 0 < (d - n).days < 60 else " %Y"))


# ───────────────────────── reading and writing (Evolution Data Server) ─────────────────────────
_JOIN = re.compile(r"https://(?:teams\.microsoft\.com/(?:meet|l/meetup-join)/|teams\.live\.com/meet/|meet\.google\.com/[a-z]|(?:[\w-]+\.)?zoom\.us/(?:j|my|w)/|[\w-]+\.webex\.com/)[^\s\"<>\\]*")


def join_link(ical):
    m = _JOIN.search(re.sub(r"\r?\n[ \t]", "", ical)); return m[0] if m else ""


def leads(ical):
    """Minutes before the start at which the calendar itself wants to remind you."""
    out = {int(d or 0) * 1440 + int(h or 0) * 60 + int(m or 0) for d, h, m in
           re.findall(r"^TRIGGER[^:\r\n]*:-P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?)?", ical, re.M)}
    return sorted(out - {0}, reverse=True)


def stamp(t):
    """Unix time of a calendar time. The time zone must be passed along: without it 7 PM in India was read as 7 PM UTC, 5½ hours late."""
    if t.is_date(): return dt.datetime(t.get_year(), t.get_month(), t.get_day()).timestamp()
    if not t.is_utc() and t.get_timezone() is None:       # "floating": whatever the clock on the wall says
        return dt.datetime(t.get_year(), t.get_month(), t.get_day(), t.get_hour(), t.get_minute(), t.get_second()).timestamp()
    return t.as_timet_with_zone(t.get_timezone())


def _eds():
    import gi
    gi.require_version("EDataServer", "1.2"); gi.require_version("ECal", "2.0"); gi.require_version("ICalGLib", "3.0")
    from gi.repository import ECal, EDataServer, ICalGLib
    reg = EDataServer.SourceRegistry.new_sync(None)
    return reg, [s for s in reg.list_sources(EDataServer.SOURCE_EXTENSION_CALENDAR) if s.get_enabled()], ECal, ICalGLib


def _open(ECal, s):
    c = ECal.Client.connect_sync(s, ECal.ClientSourceType.EVENTS, 2, None)
    if zone := ECal.util_get_system_timezone(): c.set_default_timezone(zone)      # for "floating" times, which name no zone
    return c


def events(start, end):
    """[{at, end, title, all_day, cal, color, where, link, invite, readonly, leads, id}] between two times, soonest first.
    Every calendar is asked in parallel with a short wait, so a slow one can't hold up the rest; [] when there are none."""
    from concurrent.futures import ThreadPoolExecutor
    try: _reg, srcs, ECal, _ = _eds()
    except Exception: return []

    def one(s):
        out, name = [], s.get_display_name()
        color = s.get_extension("Calendar").get_color() or "#888888"
        try: c = _open(ECal, s); ro = c.is_readonly()
        except Exception: return out
        def each(comp, a, b, *_):
            try:
                ical = comp.as_ical_string(); flat = re.sub(r"\r?\n[ \t]", "", ical)
                mine = re.search(rf"^ATTENDEE[^\r\n]*{re.escape(name)}", flat, re.M | re.I) if "@" in name else None
                if re.search(r"^STATUS:CANCELLED", flat, re.M) or mine and "PARTSTAT=DECLINED" in mine[0]: return True
                rid = comp.get_recurrenceid(); rid = rid.as_ical_string() if rid and not rid.is_null_time() else ""
                repeats = bool(rid) or "\nRRULE" in flat
                out.append({"at": stamp(a), "end": stamp(b), "title": comp.get_summary() or "(no title)", "all_day": a.is_date(), "cal": name, "color": color,
                            "where": (comp.get_location() or "").strip(), "link": join_link(ical), "invite": "\nATTENDEE" in flat, "repeats": repeats,
                            "readonly": ro, "leads": leads(ical), "id": json.dumps([s.get_uid(), comp.get_uid()])})
            except Exception as e: print(f"agenda: {name}: {e}", file=sys.stderr)
            return True
        # a day wider, then cut exactly: the service compares wall-clock times here and loses evening events on the last day
        try: c.generate_instances_sync(int(start) - 86400, int(end) + 86400, None, each, None)
        except Exception as e: print(f"agenda: {name}: {e}", file=sys.stderr)
        return out

    with ThreadPoolExecutor(8) as ex: found = [e for part in ex.map(one, srcs) for e in part]
    found = [e for e in found if e["at"] < end and max(e["end"], e["at"] + 1) > start]
    seen, out = set(), []
    for e in sorted(found, key=lambda e: (e["at"], not e["all_day"], e["title"])):
        k = (json.loads(e["id"])[1], e["at"])             # the same invitation on two calendars
        if k not in seen: seen.add(k); out.append(e)
    return out


def calendar_events(days=14, limit=25):
    """[(timestamp, title, calendar, all_day)] from today on: the short form for the bar, inbox, briefing and assistant."""
    start = dt.datetime.combine(dt.date.today(), dt.time()).timestamp()
    return [(e["at"], e["title"], e["cal"], e["all_day"]) for e in events(start, start + days * 86400)][:limit]


def refresh():
    """Ask Google for changes now (GNOME only looks every half hour or so)."""
    try: _reg, srcs, ECal, _ = _eds()
    except Exception: return
    for s in srcs:
        if s.get_extension("Calendar").get_backend_name() in ("caldav", "google", "webcal"):
            try: _open(ECal, s).refresh_sync(None)
            except Exception: pass


def home_calendar(srcs, default):
    """Where new events go: the account's own calendar (Google names it after the address), else GNOME's default."""
    online = [s for s in srcs if s.get_extension("Calendar").get_backend_name() in ("caldav", "google")]
    return next((s for s in online if "@" in s.get_display_name()), None) or default


def vevent(p, uid=None):
    esc = lambda s: re.sub(r"([\\;,])", r"\\\1", s).replace("\n", "\\n").replace("\r", "")
    if p["all_day"]: a, b = (f";VALUE=DATE:{dt.date.fromtimestamp(p[k]):%Y%m%d}" for k in ("at", "end"))
    else: a, b = (f":{dt.datetime.fromtimestamp(p[k], dt.timezone.utc):%Y%m%dT%H%M%SZ}" for k in ("at", "end"))
    now = f"{dt.datetime.now(dt.timezone.utc):%Y%m%dT%H%M%SZ}"
    return "\r\n".join(("BEGIN:VEVENT", f"UID:{uid or uuid.uuid4()}", f"DTSTAMP:{now}", f"DTSTART{a}", f"DTEND{b}", f"SUMMARY:{esc(p['title'])}", "END:VEVENT", ""))


def add(p):
    """Save a parsed event → (message, ok). Says it's saved only after reading it back."""
    try:
        reg, srcs, ECal, ICal = _eds()
        s = home_calendar(srcs, reg.ref_default_calendar()); c = _open(ECal, s)
        if c.is_readonly(): return f"“{s.get_display_name()}” can't be changed from here", False
        _ok, uid = c.create_object_sync(ICal.Component.new_from_string(vevent(p)), ECal.OperationFlags.NONE, None)
        if not c.get_object_sync(uid, None, None)[0]: return "The calendar didn't keep it", False
    except Exception as e: return f"Couldn't add it: {getattr(e, 'message', e)}", False
    return f"Added: {p['title']} · {day_name(p['at'])}, {hours(p)} ({s.get_display_name()})", True


def delete(eid):
    """Remove one event → (message, ok). Invitations and repeating events are refused: that would answer the organiser or take the whole series."""
    try:
        src, uid = json.loads(eid); _reg, srcs, ECal, _ = _eds()
        c = _open(ECal, next(s for s in srcs if s.get_uid() == src))
        ical = c.get_object_sync(uid, None, None)[1].as_ical_string()
        if re.search(r"^(?:ATTENDEE|RRULE|RECURRENCE-ID)", ical, re.M): return "Change invitations and repeating events in Google Calendar", False
        c.remove_object_sync(uid, None, ECal.ObjModType.ALL, ECal.OperationFlags.NONE, None)
    except StopIteration: return "That calendar is gone", False
    except Exception as e: return f"Couldn't delete it: {getattr(e, 'message', e)}", False
    return "Deleted", True


def web(ts): return f"https://calendar.google.com/calendar/r/day/{dt.date.fromtimestamp(ts):%Y/%-m/%-d}"


# ───────────────────────── reminders ─────────────────────────
def due(evs, now, done):
    """Events to remind about now, as the calendar asks (else 10 min before), and 5 min before anything with a join link.
    done: set of keys already shown, updated here. Late (just woke up) → one reminder, not one per missed time."""
    out = []
    for e in evs:
        if e["all_day"] or now >= e["at"] + 120: continue
        hit = [k for m in {*(e["leads"] or [10]), *([5] if e["link"] else [])} if now >= e["at"] - m * 60 and (k := f"{e['id']}|{e['at']:.0f}|{m}") not in done]
        if hit: done.update(hit); out.append(e)
    return out


def main(argv):
    if argv and argv[0] in ("-h", "--help"): print(__doc__.strip()); return 0
    if argv and argv[0] == "add":
        note = "--notify" in argv; text = " ".join(a for a in argv[1:] if a != "--notify"); p = parse(text)
        msg, ok = add(p) if p else ("When? For example: agenda add lunch with Ali tomorrow 1pm", False)
        if note: subprocess.run(["notify-send", "-a", "Calendar", "-i", "x-office-calendar-symbolic", "Calendar", msg])
        print(msg); return 0 if ok else 1
    nums = [a for a in argv if a.isdigit()]
    if [a for a in argv if a not in nums and a != "--json"]: print(__doc__.strip()); return 2
    start = dt.datetime.combine(dt.date.today(), dt.time()).timestamp()
    evs = events(start, start + int(nums[0] if nums else 14) * 86400)
    if "--json" in argv: print(json.dumps(evs)); return 0
    last = ""
    for e in evs:
        if (d := day_name(max(e["at"], start))) != last: print(f"\n{d}" if last else d); last = d
        print(f"  {hours(e):<20} {e['title']}" + (f"  · {e['where']}" if e["where"] else ""))
    if not evs: print("Nothing coming up.")
    return 0


if __name__ == "__main__": sys.exit(main(sys.argv[1:]))
