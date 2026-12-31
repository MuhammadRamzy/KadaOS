#!/usr/bin/env python3
"""gpu.py: only a laptop with NVIDIA plus an integrated GPU gets the variables, and programs we start never see them."""
import importlib.util, tempfile, unittest
from pathlib import Path
s = importlib.util.spec_from_file_location("gpu", Path(__file__).resolve().parents[1] / "config/desktop/gpu.py"); gpu = importlib.util.module_from_spec(s); s.loader.exec_module(gpu)


class Gpu(unittest.TestCase):
    def env(self, *vendors, icds=("intel_icd.json", "radeon_icd.json", "nvidia_icd.json"), egl=True):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for i, v in enumerate(vendors): (d / f"renderD{128 + i}/device").mkdir(parents=True); (d / f"renderD{128 + i}/device/vendor").write_text(v + "\n")
            for f in icds: (d / f).write_text("{}")
            (d / "egl.json").write_text("{}") if egl else None
            return gpu.env(d, str(d), str(d / "egl.json"))

    def test_only_hybrid_laptops(self):
        self.assertIn("intel_icd", self.env("0x8086", "0x10de")["VK_DRIVER_FILES"]); self.assertIn("radeon_icd", self.env("0x1002", "0x10de")["VK_DRIVER_FILES"])
        for alone in (("0x8086",), ("0x10de",), ("0x1002", "0x8086"), ()): self.assertEqual(self.env(*alone), {}, alone)

    def test_missing_driver_files_change_nothing(self):
        self.assertEqual(self.env("0x8086", "0x10de", icds=("nvidia_icd.json",)), {}); self.assertEqual(self.env("0x8086", "0x10de", egl=False), {})


if __name__ == "__main__": unittest.main()
