import os, subprocess, tempfile, unittest
from pathlib import Path

DRIVE = Path(__file__).resolve().parents[1] / "config/desktop/bin/drive"


class Drive(unittest.TestCase):
    def go(self, *args, mounted=False, tran="usb", dirty=True, busy=False):
        """Run `drive` with every system command stubbed; /dev/null stands in for nothing: a real block path is needed."""
        with tempfile.TemporaryDirectory() as d:
            d = Path(d); b = d / "bin"; b.mkdir(); log = d / "log"
            scripts = d / ".config/hypr/scripts"; scripts.mkdir(parents=True)
            (d / ".config/setup").mkdir(); (d / ".config/setup/hdd-uuid").write_text("X\n")
            def stub(p, body): p.write_text(f'#!/bin/bash\necho "{p.name} $*" >> {log}\n{body}\n'); p.chmod(0o755)
            stub(b / "lsblk", f'case "$2" in FSTYPE) echo ntfs;; PKNAME) echo sdx;; TRAN) echo {tran};; esac')
            stub(b / "findmnt", "echo '/m/Common\\x20Files'" if mounted else "exit 1")
            stub(b / "readlink", f"echo {self.dev}")
            stub(b / "journalctl", f'echo "ntfs3({self.dev[5:]}): {"volume is dirty" if dirty else "ok"}"')
            stub(b / "udisksctl", 'echo busy; exit 1' if busy else "exit 0")
            for n in ("sudo", "sync", "notify-send", "systemctl", "ptyxis", "sleep", "fuser"): stub(b / n, "exit 0")
            stub(b / "ntfsfix", ""); stub(scripts / "notify-action.py", "echo repair")
            r = subprocess.run([str(DRIVE), *args], capture_output=True, text=True, timeout=20,
                               env={"HOME": str(d), "PATH": f"{b}:/usr/bin:/bin", "DRIVE_WAIT": "1"})
            return r, log.read_text() if log.exists() else ""

    def setUp(self):
        devs = [f"/dev/{p.name}" for p in Path("/sys/class/block").iterdir() if Path(f"/dev/{p.name}").is_block_device()]
        if not devs: self.skipTest("no block device here")
        self.dev = devs[0]                    # only its existence is tested; every command that could touch it is a stub

    def test_dirty_drive_offers_repair(self):
        self.assertIn("ptyxis", self.go("event", "device_added", self.dev)[1])

    def test_quiet_when_mounted_clean_internal_or_other_event(self):
        for kw, ev in (({"mounted": True}, "device_added"), ({"dirty": False}, "device_added"),
                       ({"tran": "nvme"}, "device_added"), ({}, "device_removed")):
            self.assertNotIn("notify-action", self.go("event", ev, self.dev, **kw)[1], (kw, ev))

    def test_repair_refuses_internal_and_mounted_disks(self):
        self.assertNotIn("sudo", self.go("repair", self.dev, tran="nvme")[1])
        self.assertNotIn("sudo", self.go("repair", self.dev, mounted=True)[1])
        self.assertIn(f"sudo ntfsfix -d {self.dev}", self.go("repair", self.dev)[1])

    def test_eject_never_says_safe_when_busy(self):
        r, log = self.go("eject", mounted=True, busy=True)
        self.assertEqual(r.returncode, 1); self.assertNotIn("Safe to unplug", r.stdout + log); self.assertNotIn("power-off", log)
        r, log = self.go("eject", mounted=True)
        self.assertIn("Safe to unplug", r.stdout); self.assertIn("power-off", log)


if __name__ == "__main__":
    unittest.main()
