"""Everyday requests understood without the model (config/ai/everyday.py)."""
import importlib.util, unittest
from pathlib import Path
from unittest.mock import patch
spec = importlib.util.spec_from_file_location("everyday", Path(__file__).resolve().parents[1] / "config/ai/everyday.py")
ev = importlib.util.module_from_spec(spec); spec.loader.exec_module(ev)
APPS = [("google-chrome", "Google Chrome"), ("org.gnome.Nautilus", "Files"), ("org.gnome.Ptyxis", "Terminal"), ("org.gnome.Calculator", "Calculator"),
        ("com.microsoft.VSCode", "Visual Studio Code"), ("org.gnome.TextEditor", "Text Editor"), ("firefox_firefox", "Firefox"), ("nwg-look", "GTK Settings"),
        ("obsidian_obsidian", "Obsidian"), ("libreoffice-calc", "LibreOffice Calc"), ("libreoffice-writer", "LibreOffice Writer")]


class Route(unittest.TestCase):
    def test_requests(self):
        A = lambda *n: [("open_app", {"name": x}) for x in n]
        P = lambda q: [("media", {"action": "play_music", "query": q})]
        M = lambda a: [("media", {"action": a})]
        C = lambda c, v: [("show_control", {"control": c, "value": v})]
        for text, want in {
            "open chrome": A("chrome"), "Can you open VS Code please?": A("VS Code"), "launch the calculator": A("the calculator"),
            "open chrome and files": A("chrome", "files"), "open google chrome browser": A("google chrome browser"), "open youtube": A("youtube"),
            "open github.com": A("github.com"), "start firefox for me": A("firefox"),
            "play music": P(""), "play some music": P(""), "play despacito": P("despacito"), "play some lofi": P("lofi"),
            "play songs by AR Rahman": P("AR Rahman"), "play Blinding Lights on youtube": P("Blinding Lights"), "hey can you play me a song": P(""),
            "pause": M("pause"), "pause the music": M("pause"), "next song": M("next"), "skip": M("next"), "stop the music": M("stop"),
            "resume": M("play"), "what's playing?": M("status"),
            "set volume to 30": C("volume", 30), "volume 45%": C("volume", 45), "set the brightness to 70 percent": C("brightness", 70), "mute": C("volume", "mute"),
            "turn off wifi": C("wifi", False), "turn bluetooth on": C("bluetooth", True), "turn on night light": C("night_light", True),
            "volume up": [("desktop_action", {"action": "volume_up"})], "make it louder": None, "increase the brightness": [("desktop_action", {"action": "brightness_up"})],
            "take a screenshot": [("desktop_action", {"action": "screenshot_full"})], "lock the screen": [("desktop_action", {"action": "lock_screen"})],
            "set an alarm for 7": [("alarm", {"request": "set an alarm for 7"})], "timer 10 min tea": [("alarm", {"request": "timer 10 min tea"})],
        }.items():
            with self.subTest(text): self.assertEqual(ev.route(text, APPS), want)

    def test_laptop_questions_are_instant(self):
        for text, want in {"what needs me?": "needs_me", "show my projects": "projects", "free up space": "disk", "how are my agents doing": "agent_tasks",
                           "what's running": "ports", "security checkup": "security", "battery health": "battery_health", "fan speed": "fans"}.items():
            with self.subTest(text): self.assertEqual(ev.route(text, APPS), [("check", {"what": want})])
        self.assertEqual(ev.route("stop port 3000", APPS), [("manage", {"action": "stop_port", "target": "3000"})])
        self.assertEqual(ev.route("open the storage panel", APPS), [("manage", {"action": "open_panel", "target": "storage"})])
        for t in ("start a project", "clear the table", "stop 5 minutes", "why is my disk slow", "who needs sleep"):
            with self.subTest(t): self.assertIsNone(ev.route(t, APPS))

    def test_actions_are_checked_before_they_run(self):
        repos = [{"name": "web-shop", "path": "/p/web-shop"}, {"name": "web-api", "path": "/p/web-api"}]; disk = {"items": [{"id": "npm", "root": False}, {"id": "apt", "root": True}]}
        A = lambda *a, **k: [str(x) for x in ev.action_argv(*a, repos=repos, disk=disk, **k)][1:]
        self.assertEqual(A("start_agent_task", "web shop", "--fix; rm -rf ~ 'now'", "codex"), ["add", "/p/web-shop", "fix; rm -rf ~ 'now'", "--agent", "codex", "--start"])   # one argument: no shell
        self.assertEqual(A("stop_port", ":3000"), ["stop-port", "3000"]); self.assertEqual(A("free_space", "npm"), ["clean", "npm"])
        for bad in (("start_agent_task", "web", "do something big"), ("start_agent_task", "web-api", ""), ("stop_port", "all"), ("free_space", ""), ("free_space", "npm apt"), ("free_space", "--all-safe"),
                    ("docker_stop", "--all"), ("docker_rm", "x"), ("open_panel", "../x"), ("nope", "")):
            with self.subTest(bad), self.assertRaises(ValueError): A(*bad)

    def test_unfinished_work(self):
        self.assertEqual(ev.unfinished([{"name": "a", "path": "/a", "changed": 1, "ahead": 1, "local": 2}, {"name": "b", "path": "/b"}]), [("a", "1 changed file · 3 commits not pushed", "/a")])

    def test_everything_else_goes_to_the_model(self):
        for t in ("open that html in localhost", "open poweroff", "open /tmp/evil.sh", "run rm -rf ~", "start the server", "play chess with me", "play ~/a.mp4",
                  "why is the volume so low", "how do I open chrome from python", "what is bluetooth", "stop", "run ls", "open settings.json", "next steps for my project"):
            with self.subTest(t): self.assertIsNone(ev.route(t, APPS))


class Apps(unittest.TestCase):
    def test_only_installed_apps_start(self):
        ran = []; go = lambda n: ev.open_app(n, lambda a: ran.append(a) or "", APPS)
        self.assertEqual(go("chrome"), ("Opened Google Chrome.", True)); self.assertEqual(ran.pop(), ["gtk-launch", "google-chrome"])
        for bad in ("poweroff", "/tmp/evil.sh", "bash -c id", "photoshop"):
            msg, ok = go(bad); self.assertFalse(ok); self.assertIn("not installed", msg)
        self.assertEqual(ran, [], "nothing but installed apps ever runs")
        self.assertTrue(go("obsidan")[1], "small typos are fine"); ran.clear()
        self.assertIn("browser", go("spotify")[0]); self.assertEqual(ran.pop()[0], "xdg-open")

    def test_a_failed_start_is_reported(self):
        self.assertEqual(ev.open_app("files", lambda a: "boom", APPS), ("couldn't open Files: boom", False))



class Updates(unittest.TestCase):
    def test_up_to_date_questions_are_answered_directly(self):
        for q in ("oi can you check whether my os is up to date", "is my laptop up to date?", "check for updates", "any updates", "is ubuntu updated"):
            self.assertEqual(ev.route(q), [("check", {"what": "updates"})], q)
        for q in ("update me on the project", "is my resume up to date", "check for updates to the react docs"): self.assertNotEqual(ev.route(q), [("check", {"what": "updates"})], q)

    def test_updates_are_counted(self):
        text = "Listing...\nbash/resolute-security 2 amd64 [upgradable from: 1]\nvim/resolute-updates 2 amd64 [upgradable from: 1]"
        with patch.object(ev, "_out", return_value=(0, text)): out = ev.check("updates")
        self.assertTrue(out.startswith("2 updates waiting, 1 for security: bash, vim."), out)

if __name__ == "__main__": unittest.main()
