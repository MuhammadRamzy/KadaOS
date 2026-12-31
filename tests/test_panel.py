"""Offline checks for Quick Settings panel logic (no window, no NetworkManager calls)."""
import os, importlib.util, unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location('panel', Path(__file__).resolve().parents[1] / 'config/desktop/panel.py')
panel = importlib.util.module_from_spec(spec); spec.loader.exec_module(panel)


class RunTool(unittest.TestCase):
    def test_always_says_what_happened(self):
        self.assertEqual(panel.run_tool(["echo", "a\nb"], 5), "b")
        self.assertEqual(panel.run_tool(["true"], 5), "Done")
        self.assertIn("exit 1", panel.run_tool(["false"], 5))
        self.assertIn("too long", panel.run_tool(["sleep", "5"], 0.1))
        self.assertIn("Couldn't run", panel.run_tool(["/nope"], 5))


class Wifi(unittest.TestCase):
    def test_signal_icons(self):
        self.assertTrue(panel.signal_icon(90).endswith('excellent-symbolic'))
        self.assertTrue(panel.signal_icon(10).endswith('weak-symbolic'))

    def test_security_flags(self):
        self.assertFalse(panel.ap_secured(0, 0, 0))
        self.assertTrue(panel.ap_secured(1, 0, 0))
        self.assertTrue(panel.ap_secured(0, 0, 0x100))
        self.assertTrue(panel.ap_enterprise(0, 0x200))
        self.assertFalse(panel.ap_enterprise(0, 0x100))

    def test_one_row_per_ssid_active_first_hidden_dropped(self):
        aps = [{'ssid': 'Home', 'strength': 40}, {'ssid': 'Home', 'strength': 80}, {'ssid': '', 'strength': 99},
               {'ssid': 'Cafe', 'strength': 90}, {'ssid': 'Work', 'strength': 20, 'active': True}]
        nets = panel.best_networks(aps)
        self.assertEqual([n['ssid'] for n in nets], ['Work', 'Cafe', 'Home'])
        self.assertEqual(nets[2]['strength'], 80)
        nets = panel.best_networks([{'ssid': 'Work', 'strength': 90}, {'ssid': 'Work', 'strength': 40, 'active': True}])
        self.assertTrue(nets[0].get('active'), "a stronger access point must not hide the one you're connected to")


class Clipboard(unittest.TestCase):
    def test_parse_marks_images_and_dedupes(self):
        lines = ['9\thello', '8\t[[ binary data 12 KiB png 100x100 ]]', '7\thello', 'garbage', '6\t[[ binary data 1 KiB zip ]]']
        self.assertEqual(panel.parse_cliphist(lines),
                         [('9', 'hello', False), ('8', '[[ binary data 12 KiB png 100x100 ]]', True),
                          ('6', '[[ binary data 1 KiB zip ]]', False)])


class ControlCenter(unittest.TestCase):
    OUT = dict.fromkeys(panel.CC_QUERIES, "")

    def test_layout_survives_a_damaged_file(self):
        default = panel.cc_layout(None)
        self.assertEqual(default, panel.CC_DEFAULT)
        for bad in ([], "x", {"tiles": 3, "shortcuts": None}): self.assertEqual(panel.cc_layout(bad), default)
        got = panel.cc_layout({"tiles": ["bt", "gone", "wifi", "bt", 4], "shortcuts": []})
        self.assertEqual(got, {"tiles": ["bt", "wifi"], "shortcuts": []})
        default["tiles"].clear()
        self.assertTrue(panel.CC_DEFAULT["tiles"])                  # editing never changes the original layout

    def test_volume(self):
        self.assertEqual(panel.parse_volume("Volume: 0.36\n"), (36, False))
        self.assertEqual(panel.parse_volume("Volume: 1.00 [MUTED]"), (100, True))
        self.assertIsNone(panel.parse_volume(""))

    def test_tiles_say_what_is_connected(self):
        t = panel.cc_tiles_state(self.OUT | {"wifi": "enabled\n", "net": "lo:loopback\nCafe\\:5G:802-11-wireless\n", "bt": "\tPowered: yes",
            "bt_dev": "Device AA:BB WH 1000XM5\n", "mic": "Volume: 0.4 [MUTED]", "profile": '{"name": "ai", "label": "AI work"}'})
        self.assertEqual(t["wifi"], (True, "Cafe:5G")); self.assertEqual(t["bt"], (True, "WH 1000XM5"))
        self.assertEqual(t["mic"], (False, "Muted")); self.assertEqual(t["profile"], (True, "AI work"))

    def test_tiles_when_every_tool_is_missing(self):
        t = panel.cc_tiles_state(self.OUT)
        self.assertFalse(any(on for on, _ in t.values())); self.assertEqual(t["mic"][1], "No microphone")

    def test_sound_devices_and_apps(self):
        def node(i, cls, name, vol, mute=False, **p):
            return {"id": i, "info": {"props": {"media.class": cls, "node.name": name, **p}, "params": {"Props": [{"channelVolumes": [vol, vol], "mute": mute}, {}]}}}
        route = lambda dev, a: {"devices": [dev], "available": a}
        a = panel.parse_audio([
            {"id": 9, "info": {"props": {}, "params": {"EnumRoute": [route(0, "no"), route(3, "unknown")]}}},
            node(1, "Audio/Sink", "hdmi", 1, **{"device.id": 9, "card.profile.device": 0, "node.nick": "HDMI 1"}),
            node(2, "Audio/Sink", "spk", 0.048507, True, **{"device.id": 9, "card.profile.device": 3, "node.nick": "Speaker"}),
            node(3, "Audio/Source", "mic", 1), node(4, "Stream/Output/Audio", "x", 1, **{"application.name": "Chrome", "media.name": "Lofi"}),
            {"id": 5, "metadata": [{"key": "default.audio.sink", "value": {"name": "spk"}}, {"key": "x", "value": 3}]}, {"id": 6, "info": None}])
        self.assertEqual([(d["name"], d["vol"], d["mute"], d["default"]) for d in a["out"]], [("Speaker", 36, True, True)])   # nothing in the HDMI port
        self.assertEqual([d["name"] for d in a["in"] + a["apps"]], ["mic", "Chrome · Lofi"])
        self.assertEqual(panel.parse_audio([]), {"out": [], "in": [], "apps": []})

    def test_a_sleeping_gpu_is_never_woken(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "0000:01:00.0"; (d / "power").mkdir(parents=True)
            for f, v in (("vendor", "0x10de"), ("class", "0x030000"), ("power/runtime_status", "suspended")): (d / f).write_text(v + "\n")
            real, panel.subprocess.run = panel.subprocess.run, lambda *a, **k: self.fail("nvidia-smi was run")
            try: self.assertEqual(panel.gpu_state(Path(t)), (None, "Asleep, saving power"))
            finally: panel.subprocess.run = real
            self.assertIsNone(panel.gpu_state(Path(t) / "none"))

    def test_fans_say_whether_you_may_switch_them(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            t = Path(t); self.assertIsNone(panel.fan_state(t))
            for d, name in (("hwmon1", "acpi_fan"), ("hwmon2", "hp")): (t / d).mkdir(); (t / d / "name").write_text(name + "\n"); (t / d / "fan1_input").write_text("2411\n")
            self.assertEqual(panel.fan_state(t), {"rpm": [2411], "full": False, "switch": False, "can": False})
            (t / "hwmon2/fan2_input").write_text("0"); (t / "hwmon2/pwm1_enable").write_text("0\n")
            self.assertEqual(panel.fan_state(t), {"rpm": [2411, 0], "full": True, "switch": True, "can": True})
            sh = lambda *a: panel.subprocess.run(["bash", str(Path(panel.__file__).resolve().parents[1] / "hypr/scripts/fans.sh"), *a], env={**os.environ, "FANS_ROOT": str(t)}, capture_output=True, text=True)
            self.assertIn("full speed · 2411 / 0 rpm", sh().stdout)
            self.assertEqual(sh("auto").returncode, 0); self.assertEqual((t / "hwmon2/pwm1_enable").read_text().strip(), "2")
            self.assertEqual(sh("50").returncode, 2)

    def test_clipboard_kinds_and_private_pins(self):
        import tempfile
        self.assertEqual([panel.clip_kind(*a) for a in (("https://a.b/c ", False), ("see https://a.b", False), ("[[ binary", True))], ["Links", "Text", "Images"])
        with tempfile.TemporaryDirectory() as t:
            real, panel.PINS = panel.PINS, Path(t) / "x/pins.json"
            try:
                self.assertEqual(panel.load_pins(), []); panel.save_pins(["b", "a", "b"]); self.assertEqual(panel.load_pins(), ["b", "a"])
                self.assertEqual(panel.PINS.stat().st_mode & 0o777, 0o600)
            finally: panel.PINS = real

    def test_battery_line(self):
        now = lambda **k: panel.battery_now({"status": "Charging", "power_w": 40, "now_wh": 30, "full_wh": 60, "hours_left": None} | k)
        self.assertEqual(now(), "Charging · 40 W · full in about 45 min")
        self.assertEqual(now(status="Discharging", power_w=9.8, hours_left=4.1), "Discharging · 10 W · about 4 h 5 min left")
        self.assertIn("full in about 1 h", now(now_wh=20.2)); self.assertNotIn("0 min", now(now_wh=20.2)); self.assertTrue(now(now_wh=0.5, power_w=30).endswith("2 h"))
        self.assertEqual(now(status="Full", power_w=0), "Full")

    def test_model_state(self):
        self.assertEqual(panel.ai_state("", "m")[0], "off"); self.assertEqual(panel.ai_state('{"models":[]}', "m")[0], "asleep")
        self.assertIn("5.2 GB", panel.ai_state('{"models":[{"name":"m","size_vram":5583457484}]}', "m")[1])


class Placement(unittest.TestCase):
    def test_panels_drop_down_top_right_under_the_bar(self):
        x, y = panel.panel_origin({"x": 0, "y": 0, "width": 1920, "height": 1200, "scale": 1.0}, 400)
        self.assertEqual((x, y), (1920 - 400 - 10, 40))

    def test_second_monitor_and_scaling(self):
        x, y = panel.panel_origin({"x": 1920, "y": 0, "width": 2560, "height": 1600, "scale": 1.25}, 400)
        self.assertEqual((x, y), (1920 + 2048 - 400 - 10, 40))


if __name__ == '__main__': unittest.main()
