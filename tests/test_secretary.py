"""Secretary: notification sorting, inbox, digest, and quiet mode (DND only when we set it; digest when it ends)."""
import importlib.util, subprocess, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Secretary(unittest.TestCase):
    def test_self_check(self):
        r = subprocess.run([sys.executable, str(ROOT / "config/ai/secretary.py"), "test"], capture_output=True, text=True, timeout=20)
        self.assertEqual(r.stdout.strip(), "ok", r.stderr)


class Memory(unittest.TestCase):
    """The laptop froze on 2026-12-30 with 10 % free and swap 94 % full, without one warning."""
    def setUp(self):
        spec = importlib.util.spec_from_file_location("sa3", ROOT / "config/ai/system-adapt.py")
        self.m = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.m)

    def short(self, free, swap_used, stall=0.0):
        return self.m.memory_short(f"MemTotal: 1000 kB\nMemAvailable: {free * 10} kB\nSwapTotal: 1000 kB\nSwapFree: {1000 - swap_used * 10} kB\n",
                                   f"some avg10={stall} avg60=0.00 avg300=0.00 total=1\nfull avg10=0.00 avg60=0.00 avg300=0.00 total=1")

    def test_warns_in_time(self):
        self.assertTrue(self.short(10, 94)); self.assertTrue(self.short(18, 80)); self.assertTrue(self.short(22, 30, 35.0))
        self.assertFalse(self.short(45, 90), "swap in use alone is fine"); self.assertFalse(self.short(15, 20)); self.assertFalse(self.short(60, 0, 40.0))
        self.m.memory_short(Path("/proc/meminfo").read_text(), Path("/proc/pressure/memory").read_text())      # the real files parse

    def test_names_a_terminal_a_job_and_an_app_started_from_a_terminal(self):
        n = self.m.scope_name
        self.assertEqual(n("ptyxis-spawn-1.scope", "/home/me/work/api", "zsh\0"), "the terminal in api"); self.assertEqual(n("job-1.service", "/", "x"), "the job in /")
        self.assertEqual(n("ptyxis-spawn-1.scope", "/proc/12/fdinfo", "/usr/share/code/code --type=renderer"), "code (from a terminal)")

    def test_names_the_biggest_app(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            for unit, anon, swap in (("app-com.google.Chrome-86.scope", 5, 9), ("app-code-7.scope", 10, 1), ("ollama-local.service", 99, 0)):
                d = t / "app.slice" / unit; d.mkdir(parents=True)
                (d / "memory.stat").write_text(f"anon {anon}\nfile 500\n"); (d / "memory.swap.current").write_text(f"{swap}\n"); (d / "cgroup.procs").write_text("")
            self.assertEqual(self.m.biggest_app(t), ("app-com.google.Chrome-86.scope", "Chrome", 14))
            self.assertEqual([a[2] for a in self.m.biggest_apps(t)], [14, 11])
            self.assertIsNone(self.m.biggest_app(t / "none"))


class QuietMode(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("sa", ROOT / "config/ai/system-adapt.py")
        self.m = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.m)
        self.dnd, self.calls = False, []
        m = self

        class R:
            def __init__(self, out=""): self.stdout = out

        def sh(*a, **k):
            m.calls.append(a)
            if a[:2] == ("swaync-client", "-D"): return R("true" if m.dnd else "false")
            if a[:2] == ("swaync-client", "-dn"): m.dnd = True
            if a[:2] == ("swaync-client", "-df"): m.dnd = False
            return R()
        self.m.sh = sh

    def test_on_then_off_with_digest(self):
        self.m.QUIET.update(fullscreen=False, call=True); self.m.reconcile()
        self.assertTrue(self.dnd)
        self.m.QUIET.update(call=False); self.m.reconcile()
        self.assertFalse(self.dnd)

    def test_respects_your_own_dnd(self):
        self.dnd = True                                  # you turned DND on yourself
        self.m.QUIET.update(fullscreen=True, call=False); self.m.reconcile()
        self.m.QUIET.update(fullscreen=False); self.m.reconcile()
        self.assertTrue(self.dnd, "must not switch off DND it didn't switch on")

    def test_you_switching_off_wins(self):
        self.m.QUIET.update(fullscreen=False, call=True); self.m.reconcile(); self.assertTrue(self.dnd)
        self.dnd = False; self.m.reconcile()             # you turned it off during the call
        self.m.reconcile(); self.m.reconcile()           # later checks while the call goes on
        self.assertFalse(self.dnd, "must not force it back on")
        self.m.QUIET.update(call=False); self.m.reconcile()
        self.m.QUIET.update(call=True); self.m.reconcile()   # a new call later: quiet again
        self.assertTrue(self.dnd)



class RefreshRate(unittest.TestCase):
    """system-adapt picks a refresh rate the panel really has (any laptop, not just a 165 Hz one)."""
    def setUp(self):
        spec = importlib.util.spec_from_file_location("sa2", ROOT / "config/ai/system-adapt.py")
        self.m = importlib.util.module_from_spec(spec); spec.loader.exec_module(self.m)

    def test_best_hz(self):
        omen = ["1920x1200@165.00Hz", "1920x1200@60.00Hz"]
        self.assertEqual(self.m.best_hz(omen, 1920, 1200, True), 165)
        self.assertEqual(self.m.best_hz(omen, 1920, 1200, False), 60)
        plain = ["1920x1080@60.01Hz", "1280x720@60.00Hz"]
        self.assertEqual(self.m.best_hz(plain, 1920, 1080, True), 60, "a 60 Hz panel stays at 60")
        self.assertEqual(self.m.best_hz(["2560x1600@120.00Hz", "2560x1600@90.00Hz"], 2560, 1600, False), 90, "lowest >= 60")
        self.assertEqual(self.m.best_hz([], 1920, 1200, True), self.m.CFG["ac_hz"], "no mode list: the configured value")

if __name__ == "__main__":
    unittest.main()
