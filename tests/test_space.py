"""Offline coverage for the Space workspace and interoperability formats."""
from datetime import timedelta
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "config/space"
sys.path.insert(0, str(SOURCE))
import space_core as core
import space_gpredict as gpredict

KOYO = 69916
HAS_SKYFIELD = importlib.util.find_spec("skyfield") is not None


class SpaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        patches = patch.multiple(core, CONFIG=self.root / "config", CACHE=self.root / "cache")
        patches.start()
        self.addCleanup(patches.stop)

    def test_station_roundtrip(self):
        station = core.Station("Local", 8.55, 76.92, 15, 12)
        core.save_station(station)
        self.assertEqual(core.station(), station)
        self.assertEqual((core.CONFIG / "station.json").stat().st_mode & 0o777, 0o600)
        with self.assertRaises(ValueError):
            core.save_station(core.Station("Invalid", 90.1, 0))
        self.assertEqual(core.station(), station)

    def test_refresh_throttles_and_reuses_cache_on_failure(self):
        rows = [{"NORAD_CAT_ID": KOYO, "EPOCH": "2026-12-01T12:04:00"}]
        with patch.object(core, "request_json", return_value=rows) as fetch:
            self.assertEqual(core.elements(str(KOYO)), (rows, "Updated"))
            self.assertEqual(core.elements(str(KOYO)), (rows, "Cached"))
            fetch.assert_called_once_with(core.GP_URL, {"CATNR": str(KOYO), "FORMAT": "JSON"})
        with patch.object(core, "now", return_value=core.now() + timedelta(hours=3)), \
                patch.object(core, "request_json", side_effect=TimeoutError("network unavailable")):
            cached, status = core.elements(str(KOYO))
            self.assertEqual(cached, rows)
            self.assertIn("Using cache", status)

    @unittest.skipUnless(HAS_SKYFIELD, "Skyfield is part of the optional Space packages")
    def test_six_digit_omm_never_truncates_id_and_warns_if_stale(self):
        from sgp4.api import Satrec
        from sgp4.exporter import export_omm

        satrec = Satrec.twoline2rv(*core.DEMO_TLE)
        fields = export_omm(satrec, "Six-digit fixture")
        fields["NORAD_CAT_ID"] = 100321
        with patch.object(core, "request_json", return_value=[fields]):
            passes, status = core.predictions(core.Station(), [100321], clock=core.DEMO_TIME + timedelta(days=8))
        self.assertIn("Updated", status)
        self.assertGreater(len(passes), 0)
        for item in passes:
            self.assertEqual(item.catalog, 100321)
            self.assertTrue(item.stale)
            self.assertLess(item.start, item.peak)
            self.assertLess(item.peak, item.end)
            self.assertEqual(len(item.track), 36)

    @unittest.skipUnless(HAS_SKYFIELD, "Skyfield is part of the optional Space packages")
    def test_historical_demo_computes_passes_without_network(self):
        with patch.object(core, "request_json", side_effect=AssertionError("offline demo")):
            passes, status = core.predictions(core.Station(), demo=True)
        self.assertIn("Historical", status)
        self.assertGreater(len(passes), 0)
        self.assertTrue(all(item.demo and item.catalog == 25544 for item in passes))

    @unittest.skipUnless(HAS_SKYFIELD, "Skyfield is part of the optional Space packages")
    def test_gpredict_uses_matching_koyo_tle_and_preserves_preferences(self):
        row = {"norad_cat_id": KOYO, "tle0": "0 KOYO",
               "tle1": "1 69916U 26156AZ  26335.50310817  .00001454  00000-0  15095-3 0  9992",
               "tle2": "2 69916  97.7415 233.2534 0003603  31.5041 328.6393 14.91448152 21932"}
        root = self.root / "Gpredict"
        root.mkdir()
        settings = root / "gpredict.cfg"
        original = "[GLOBAL]\nOPEN_MODULES=Amateur;My station\nKEEP=1\n"
        settings.write_text(original)
        with patch.object(core, "request_json", return_value=[row]) as fetch:
            gpredict.install(root=root)
            gpredict.install(root=root)
            fetch.assert_called_once()
        gpredict.enable_tab(root)
        gpredict.enable_tab(root)
        self.assertEqual(settings.read_text(), original.replace("My station", "My station;Space"))
        self.assertEqual(settings.with_suffix(".cfg.pre-space").read_text(), original)
        self.assertIn("69916;", (root / gpredict.MODULE).read_text())
        self.assertIn("DOWN_LOW=435400000", (root / "trsp/69916.trsp").read_text())

    def test_capture_writes_interoperable_metadata(self):
        pass_data = {"target": "KOYO", "norad": 69916}

        def record(args, **_):
            self.assertEqual(args[1:9], ["-d", "0", "-f", "435400000", "-s", "2048000", "-n", "2048000"])
            with Path(args[-1]).open("wb") as output:
                output.truncate(4_096_000)
            return subprocess.CompletedProcess(args, 0)

        with patch.object(core, "tool", return_value="/usr/bin/rtl_sdr"), \
                patch.object(core, "rtl_count", return_value=1), \
                patch.object(core.subprocess, "run", side_effect=record):
            path = core.capture(69916, 435400000, 1, root=self.root / "recordings", pass_data=pass_data)
        data = core.read_json(path / "session.json")
        self.assertEqual((data["pass"], data["state"]), (pass_data, "complete"))
        meta = core.read_json(path / "capture.sigmf-meta")
        self.assertEqual(meta["global"]["core:datatype"], "cu8")
        self.assertEqual(meta["captures"][0]["core:frequency"], 435400000)
        self.assertEqual((path / "capture.sigmf-data").stat().st_size, 4_096_000)

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "NumPy is part of the optional Space packages")
    def test_cu8_interleaving_and_signed_conversion(self):
        source, destination = self.root / "cu8", self.root / "ci16"
        source.write_bytes(bytes([0, 255, 128, 127]))
        core.cu8_to_ci16(source, destination)
        self.assertEqual(destination.read_bytes(), bytes.fromhex("0080007f000000ff"))

    def test_sample_decodes_two_frames(self):
        if not core.tool("gr_satellites"):
            self.skipTest("gr-satellites is part of the optional Space packages")
        folder, frames = core.decode(SOURCE / "ao73.wav", 39444, root=self.root, sample=True)
        self.assertEqual(frames, 2)
        self.assertEqual(core.read_json(folder / "session.json")["frames"], 2)


if __name__ == "__main__":
    unittest.main()
