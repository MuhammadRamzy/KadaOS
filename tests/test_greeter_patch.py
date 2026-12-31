#!/usr/bin/env python3
"""Tests for config/brand/greeter-patch.py: the hook goes in exactly once, a changed GNOME means no patch (stock
login), and the installed GNOME Shell still has the code it hooks."""
import importlib.util, unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("gp", Path(__file__).resolve().parents[1] / "config/brand/greeter-patch.py")
gp = importlib.util.module_from_spec(spec); spec.loader.exec_module(gp)


class GreeterPatch(unittest.TestCase):
    def test_inserts_once(self):
        out = gp.patch("a\n" + gp.ANCHOR + "b\n")
        self.assertEqual(out.count("_onUserListActivated"), 1)
        self.assertTrue(out.startswith("a\n" + gp.ANCHOR) and out.endswith("b\n"))

    def test_changed_code_is_left_alone(self):
        self.assertIsNone(gp.patch("no anchor here"))
        self.assertIsNone(gp.patch(gp.ANCHOR * 2))

    def test_installed_shell_still_matches(self):
        src = gp.stock_source()
        if not src: self.skipTest("no GNOME Shell installed")
        self.assertIsNotNone(gp.patch(src), "GNOME's loginDialog.js changed: update ANCHOR")


if __name__ == "__main__":
    unittest.main()
