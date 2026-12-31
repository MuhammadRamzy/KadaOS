"""Calendar (config/desktop/agenda.py): plain words, time zones, links, reminders. The write test uses a private, empty calendar service."""
import datetime as dt, importlib.util, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
SRC = Path(__file__).resolve().parents[1] / "config/desktop/agenda.py"
spec = importlib.util.spec_from_file_location("agenda", SRC); agenda = importlib.util.module_from_spec(spec); spec.loader.exec_module(agenda)
NOW = dt.datetime(2026, 12, 31, 14, 0)                    # a Thursday
F = lambda ts: dt.datetime.fromtimestamp(ts).strftime("%y-%m-%d %H:%M")

LIVE = '''
import importlib.util, datetime as dt, os, sys
os.environ["TZ"] = "Asia/Kolkata"; import time; time.tzset()
s = importlib.util.spec_from_file_location("agenda", sys.argv[1]); a = importlib.util.module_from_spec(s); s.loader.exec_module(a)
reg, srcs, ECal, ICal = a._eds(); c = a._open(ECal, reg.ref_default_calendar())
def put(x): c.create_object_sync(ICal.Component.new_from_string("BEGIN:VEVENT\\r\\n" + x.replace("|", "\\r\\n") + "\\r\\nEND:VEVENT\\r\\n"), ECal.OperationFlags.NONE, None)
put("UID:1|SUMMARY:Weekly sync|DTSTART;TZID=Asia/Kolkata:20270104T190000|DTEND;TZID=Asia/Kolkata:20270104T193000|ATTENDEE:mailto:x@y.z")
put("UID:2|SUMMARY:Doha|DTSTART;TZID=Asia/Qatar:20270104T100000|DTEND;TZID=Asia/Qatar:20270104T110000")
put("UID:3|SUMMARY:Utc|DTSTART:20270104T040000Z|DTEND:20270104T050000Z")
put("UID:4|SUMMARY:Float|DTSTART:20270104T080000|DTEND:20270104T090000")
put("UID:5|SUMMARY:Fair|DTSTART;VALUE=DATE:20270104|DTEND;VALUE=DATE:20270105")
msg, ok = a.add(a.parse("Tea; with Ali, at 3pm on 4 jan 2027")); assert ok, msg
t = lambda d: dt.datetime(2027, 1, d).timestamp()
evs = a.events(t(4), t(5)); f = lambda x: dt.datetime.fromtimestamp(x).strftime("%d %H:%M")
got = {e["title"]: f(e["at"]) for e in evs}
assert got == {"Fair": "04 00:00", "Float": "04 08:00", "Utc": "04 09:30", "Doha": "04 12:30", "Tea; with Ali": "04 15:00", "Weekly sync": "04 19:00"}, got
by = {e["title"]: e for e in evs}
assert by["Weekly sync"]["invite"] and not a.delete(by["Weekly sync"]["id"])[1], "an invitation must not be deleted"
assert a.delete(by["Tea; with Ali"]["id"])[1] and len(a.events(t(4), t(5))) == 5
print("LIVE OK")
'''


class Words(unittest.TestCase):
    def test_requests(self):
        for text, want in {
            "lunch with Ali tomorrow 1pm": ("Lunch with Ali", "27-01-01 13:00", 60),
            "review friday 3-4:30pm": ("Review", "27-01-01 15:00", 90),
            "workshop 11-1pm tomorrow": ("Workshop", "27-01-01 11:00", 120),
            "call mom at 6pm for 20 min": ("Call mom", "26-12-31 18:00", 20),
            "add a meeting with Ali tomorrow at 3 to my calendar": ("Meeting with Ali", "27-01-01 15:00", 60),
            "schedule demo on Jan 4 at 7pm for half an hour": ("Demo", "27-01-04 19:00", 30),
            "demo 4 january 7pm": ("Demo", "27-01-04 19:00", 60),
            "dinner tomorrow at 8": ("Dinner", "27-01-01 20:00", 60),
            "book a table tomorrow at 8pm": ("Table", "27-01-01 20:00", 60),
            "standup at 10": ("Standup", "27-01-01 10:00", 60),
            "movie at 22:00": ("Movie", "26-12-31 22:00", 60),
            "flight from 9:15 to 11:45 on 3 feb": ("Flight", "27-02-03 09:15", 150),
        }.items():
            with self.subTest(text):
                p = agenda.parse(text, NOW.timestamp()); self.assertIsNotNone(p)
                self.assertEqual((p["title"], F(p["at"]), round((p["end"] - p["at"]) / 60), p["all_day"]), (*want, False))

    def test_all_day_and_picked_day(self):
        for text, want in {"trip on 6 Jan": ("Trip", "27-01-06 00:00"), "Book fair tomorrow": ("Book fair", "27-01-01 00:00"), "holiday monday": ("Holiday", "27-01-04 00:00")}.items():
            with self.subTest(text):
                p = agenda.parse(text, NOW.timestamp()); self.assertEqual((p["title"], F(p["at"]), p["all_day"]), (*want, True))
        pick = dt.date(2027, 1, 9)
        self.assertEqual(F(agenda.parse("dentist 4pm", NOW.timestamp(), pick)["at"]), "27-01-09 16:00")
        self.assertTrue(agenda.parse("dentist", NOW.timestamp(), pick)["all_day"])
        self.assertEqual(F(agenda.parse("dentist tomorrow 4pm", NOW.timestamp(), pick)["at"]), "27-01-01 16:00", "words win over the picked day")

    def test_not_understood(self):
        for t in ("", "lunch with Ali", "party on 31 feb", "standup every monday at 10", "tomorrow"):
            with self.subTest(t): self.assertIsNone(agenda.parse(t, NOW.timestamp()))


class Reading(unittest.TestCase):
    def test_links_and_leads(self):
        self.assertEqual(agenda.join_link("DESCRIPTION:Join: https:\n //teams.microsoft.com/meet/123?p=ab\\nMeeting"), "https://teams.microsoft.com/meet/123?p=ab")
        self.assertEqual(agenda.join_link("X-GOOGLE-CONFERENCE:https://meet.google.com/abc-defg-hij\r\n"), "https://meet.google.com/abc-defg-hij")
        for bad in ("https://evil.com/zoom.us/j/1", "http://meet.google.com/abc", "https://zoom.us.evil.com/j/1"): self.assertEqual(agenda.join_link(bad), "")
        self.assertEqual(agenda.leads("TRIGGER:-PT30M\nTRIGGER;RELATED=START:-P1D\nTRIGGER:-PT1H\nTRIGGER:PT0S"), [1440, 60, 30])

    def test_reminders(self):
        e = {"id": "x", "at": 10_000, "all_day": False, "leads": [30], "link": "https://meet.google.com/a"}; done = set()
        self.assertEqual(agenda.due([e], 10_000 - 31 * 60, done), [])
        self.assertEqual(agenda.due([e], 10_000 - 30 * 60, done), [e]); self.assertEqual(agenda.due([e], 10_000 - 29 * 60, done), [], "once")
        self.assertEqual(agenda.due([e], 10_000 - 5 * 60, done), [e], "again just before an online meeting")
        self.assertEqual(agenda.due([e], 10_000 - 60, set()), [e], "woke up late: one reminder"); self.assertEqual(agenda.due([e], 10_200, set()), [])
        self.assertEqual(agenda.due([e | {"all_day": True}], 10_000, set()), [])

    @unittest.skipUnless(shutil.which("dbus-run-session") and Path("/usr/share/dbus-1/services/org.gnome.evolution.dataserver.Calendar8.service").exists(), "needs evolution-data-server")
    def test_real_service_time_zones_add_delete(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            os.mkdir(f"{d}/run", 0o700)
            env = {"PATH": "/usr/bin:/bin", "HOME": d, "XDG_RUNTIME_DIR": f"{d}/run", "TZ": "Asia/Kolkata", "LANG": "C.UTF-8", "GSETTINGS_BACKEND": "memory", "GIO_USE_VFS": "local"}
            r = subprocess.run(["dbus-run-session", "--", sys.executable, "-c", LIVE, str(SRC)], env=env, capture_output=True, text=True, timeout=60)
            self.assertIn("LIVE OK", r.stdout, r.stderr[-1500:])


if __name__ == "__main__": unittest.main()
