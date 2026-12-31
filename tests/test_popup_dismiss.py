"""popup-dismiss.sh: a click outside a popup closes it; inside it, on the bar, or with no popup, nothing happens."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "config/hypr/scripts/popup-dismiss.sh"
FAKE = """#!/bin/sh
case "$*" in
  "-j activewindow") printf '{"class":"%s","at":[1510,40],"size":[400,640],"address":"0xabc"}' "$CLS";;
  cursorpos) echo "$POS";;
  "-j layers") echo '{"eDP-1":{"levels":{"2":[{"x":0,"y":0,"w":1920,"h":32,"namespace":"waybar"}]}}}';;
  *) echo "CALLED: $*";;
esac
"""


class PopupDismiss(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bin = tempfile.mkdtemp()
        fake = Path(cls.bin, "hyprctl"); fake.write_text(FAKE); fake.chmod(0o755)

    def closes(self, cls_, pos):
        env = dict(os.environ, CLS=cls_, POS=pos, PATH=f"{self.bin}:{os.environ['PATH']}")
        out = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=10).stdout
        return "closewindow address:0xabc" in out

    def test_cases(self):
        for cls_, pos, want in [("org.myos.Panel", "100, 500", True), ("org.myos.Run", "100, 500", True),
                                ("org.myos.Pick", "100, 500", True), ("org.myos.Panel", "1600, 300", False),
                                ("org.myos.Panel", "1700, 10", False), ("org.myos.Chat", "100, 500", False),
                                ("kitty", "100, 500", False)]:
            with self.subTest(cls_=cls_, pos=pos):
                self.assertEqual(self.closes(cls_, pos), want)


class ClicksOnNotifications(unittest.TestCase):
    """A panel takes every click, even on a notification above it, unless system-adapt.py makes it let go (the alarm that wouldn't stop)."""
    def test_panel_lets_go_while_a_notification_shows(self):
        import importlib.util
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location("adapt", SCRIPT.parents[2] / "ai/system-adapt.py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        showing, calls = False, []
        with patch.object(m, "sh", lambda *a, **k: calls.append(a[-1])):
            for line, want, call in [("openwindow>>a1,1,org.myos.Panel,Quick Settings", False, None), ("openlayer>>waybar", False, None),
                                     ("openlayer>>swaync-notification-window", True, "0"), ("openwindow>>a2,1,kitty,x", True, None),
                                     ("openwindow>>a1,1,org.myos.Panel,Quick Settings", True, "0"), ("closelayer>>swaync-notification-window", False, "unset")]:
                with self.subTest(line):
                    calls.clear(); showing = m.popup_clicks(line, showing); self.assertEqual((showing, calls), (want, [call] if call else []))


if __name__ == "__main__":
    unittest.main()
