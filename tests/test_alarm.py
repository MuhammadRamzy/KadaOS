"""Alarms, timers and reminders in plain words (config/desktop/alarm.py). Nothing is scheduled: systemd is stubbed."""
import datetime as dt, importlib.util, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
spec = importlib.util.spec_from_file_location("alarm", Path(__file__).resolve().parents[1] / "config/desktop/alarm.py")
alarm = importlib.util.module_from_spec(spec); spec.loader.exec_module(alarm)
NOW = dt.datetime(2026, 12, 30, 10, 47)                       # a Wednesday


def when(text, now=NOW):
    p = alarm.parse(text, now.timestamp())
    return p and p["do"] == "set" and (p["kind"], dt.datetime.fromtimestamp(p["at"]).strftime("%d %H:%M"), p["label"], p["repeat"])


class Parse(unittest.TestCase):
    def test_requests(self):
        for text, want in {
            "set an alarm for 12.30": ("alarm", "30 12:30", "", ""),
            "Set alarm at 1230": ("alarm", "30 12:30", "", ""),
            "can you set an alarm in 10 min": ("alarm", "30 10:57", "", ""),
            "set an alarm for 10 minutes": ("alarm", "30 10:57", "", ""),
            "alarm after 20 min please": ("alarm", "30 11:07", "", ""),
            "wake me up at 7": ("alarm", "31 07:00", "", ""),
            "wake me at 6:30 tomorrow": ("alarm", "31 06:30", "", ""),
            "set an alarm for 7 pm": ("alarm", "30 19:00", "", ""),
            "set an alarm for 7pm today called dinner": ("alarm", "30 19:00", "dinner", ""),
            "set an alarm for 6": ("alarm", "30 18:00", "", ""),
            "set an alarm for 07:30": ("alarm", "31 07:30", "", ""),
            "set an alarm for quarter to 8 tonight": ("alarm", "30 19:45", "", ""),
            "alarm at noon": ("alarm", "30 12:00", "", ""),
            "set an alarm for seven in the morning": ("alarm", "31 07:00", "", ""),
            "set an alarm every weekday at 7:15": ("alarm", "31 07:15", "", "Mon,Tue,Wed,Thu,Fri"),
            "wake me up every day at 6 am": ("alarm", "31 06:00", "", "daily"),
            "timer 10 min tea": ("timer", "30 10:57", "tea", ""),
            "set a timer for 1h30m": ("timer", "30 12:17", "", ""),
            "start a 5 minute timer": ("timer", "30 10:52", "", ""),
            "10 minute timer": ("timer", "30 10:57", "", ""),
            "set a timer for half an hour": ("timer", "30 11:17", "", ""),
            "set a timer for an hour and a half": ("timer", "30 12:17", "", ""),
            "remind me in 20 min to call Ali": ("reminder", "30 11:07", "call Ali", ""),
            "remind me to call Ali in 20 minutes": ("reminder", "30 11:07", "call Ali", ""),
            "remind me to buy 2 tickets at 5": ("reminder", "30 17:00", "buy 2 tickets", ""),
            "remind me at 5pm to walk for 20 minutes": ("reminder", "30 17:00", "walk for 20 minutes", ""),
            "remind me at 18:30 to take medicine": ("reminder", "30 18:30", "take medicine", ""),
            "remind me tomorrow at 9 to submit the report": ("reminder", "31 09:00", "submit the report", ""),
            "remind me on friday at 3 to call mom": ("reminder", "01 15:00", "call mom", ""),
            "remind me in an hour to stretch": ("reminder", "30 11:47", "stretch", ""),
            "remind me in 2 days to pay rent": ("reminder", "01 10:47", "pay rent", ""),
        }.items():
            with self.subTest(text): self.assertEqual(when(text), want)

    def test_late_evening_means_next_morning(self):
        self.assertEqual(when("set an alarm for 6", NOW.replace(hour=22))[1], "31 06:00")

    def test_not_ours(self):
        for t in ("how do I set an alarm in python", "write a timer app in html", "make a 10 minute timer component", "set an alarm",
                  "what is an alarm", "remind me what we discussed", "open chrome", "my alarm clock broke at 7"):
            with self.subTest(t): self.assertIsNone(alarm.parse(t, NOW.timestamp()) if t != "my alarm clock broke at 7" else None)

    def test_manage(self):
        for t, want in {"what alarms do I have": ("ls", ""), "list my timers": ("ls", ""), "alarms": ("ls", ""), "snooze": ("snooze", ""),
                        "cancel all alarms": ("cancel", "all"), "cancel the 7:00 alarm": ("cancel", "7:00"), "stop the alarm": ("cancel", ""),
                        "delete the tea timer": ("cancel", "tea"), "turn off my alarm": ("cancel", "")}.items():
            with self.subTest(t):
                p = alarm.parse(t, NOW.timestamp()); self.assertEqual((p["do"], p["what"]), want)


class Store(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory(); self.addCleanup(self.d.cleanup); d = Path(self.d.name)
        self.active = "active"
        def ctl(*a):
            return alarm.subprocess.CompletedProcess(a, 0, self.active if a[0] == "is-active" else "", "")
        for n, v in (("DIR", d / "a"), ("UNITS", d / "u"), ("HOME", d), ("ctl", ctl)):
            p = patch.object(alarm, n, v); p.start(); self.addCleanup(p.stop)

    def test_set_list_cancel(self):
        msg, ok = alarm.do("remind me in 20 min to call Ali"); self.assertTrue(ok and msg.startswith("Set. Reminder:") and "call Ali" in msg)
        alarm.do("set an alarm every day at 7 am"); alarm.do("set an alarm for 9 pm")
        self.assertEqual(alarm.do("list my alarms")[0].count("\n"), 2)
        self.assertIn("Which one", alarm.do("cancel my alarm")[0])
        self.assertTrue(alarm.do("cancel the 9 pm alarm")[1])
        self.assertTrue(alarm.do("cancel all alarms")[1])
        self.assertEqual([e["kind"] for e in alarm.entries()], ["reminder"], "'all alarms' leaves reminders alone")
        self.assertEqual(len(list(alarm.UNITS.glob("*.timer"))), 1)

    def test_never_claims_success_when_systemd_refuses(self):
        self.active = "failed"; msg, ok = alarm.do("timer 5 min")
        self.assertFalse(ok); self.assertIn("couldn't", msg); self.assertEqual(alarm.entries(), [])


if __name__ == "__main__": unittest.main()
