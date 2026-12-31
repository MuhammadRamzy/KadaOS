#!/usr/bin/env python3
"""Tests for `disk` (config/desktop/disk.py): Docker size parsing, big files, duplicates, cleanup bookkeeping and the
report shape. Temp folders and fake cleanup items only: never touches real caches or the real Trash."""
import importlib.util, os, shutil, tempfile, unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("disk", Path(__file__).resolve().parents[1] / "config/desktop/disk.py")
disk = importlib.util.module_from_spec(spec); spec.loader.exec_module(disk)


class Disk(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp(prefix="disk-test-")); self.addCleanup(shutil.rmtree, self.t, True)

    def test_old_logs_and_snaps_have_real_sizes(self):
        j = self.t / "abc"; j.mkdir(); old = j / "system@1.journal"; old.write_bytes(b"x" * 500); os.utime(old, (1, 1))
        (j / "system@2.journal").write_bytes(b"x" * 70); live = j / "system.journal"; live.write_bytes(b"x" * 9); os.utime(live, (1, 1))
        self.assertEqual(disk.old_logs(self.t), 500)                    # not the recent one, not the one in use
        for f, n in (("gimp_1.snap", 300), ("gimp_2.snap", 40)): (self.t / f).write_bytes(b"x" * n)
        text = "Name Version Rev Tracking Publisher Notes\ngimp 1.0 1 latest/stable x** disabled,classic\ngimp 2.0 2 latest/stable x** classic\ngone 1 9 latest/stable x** disabled\n"
        self.assertEqual(disk.old_snaps(text, self.t), 300); self.assertEqual(disk.old_snaps("", self.t), 0)

    def test_docker_sizes(self):
        self.assertEqual(disk.parse_docker_size("9.271GB"), 9271000000)
        self.assertEqual(disk.parse_docker_size("350.1MB (4%)"), 350100000)
        self.assertEqual(disk.parse_docker_size("0B"), 0); self.assertEqual(disk.parse_docker_size(""), 0)

    def test_big_files_and_duplicates(self):
        a = self.t / "Downloads"; (a / "sub").mkdir(parents=True); (self.t / "Documents").mkdir()
        (a / "big.iso").write_bytes(b"x" * 3000); (a / "small.txt").write_bytes(b"x" * 10)
        self.assertEqual([Path(f["path"]).name for f in disk.big_files(a, min_size=1000)], ["big.iso"])
        same = os.urandom(5000)
        (a / "photo.jpg").write_bytes(same); (a / "sub/photo (1).jpg").write_bytes(same); (self.t / "Documents/photo.jpg").write_bytes(same)
        (a / "other.jpg").write_bytes(os.urandom(5000))                       # same size, different content
        (a / ".hidden").mkdir(); (a / ".hidden/photo.jpg").write_bytes(same)    # hidden folders are skipped
        g = disk.duplicates([a, self.t / "Documents"], min_size=1000)
        self.assertEqual(len(g), 1); self.assertEqual(len(g[0]["paths"]), 3)
        self.assertEqual(Path(g[0]["paths"][0]).name, "photo.jpg", "keeps the shortest path first")
        self.assertFalse(any(".hidden" in p for p in g[0]["paths"]))

    def test_same_start_different_end_is_not_a_duplicate(self):
        d = self.t / "D"; d.mkdir(); head = os.urandom(1 << 16)
        (d / "a.bin").write_bytes(head + b"A" * 9000); (d / "b.bin").write_bytes(head + b"B" * 9000)
        (d / "c.bin").write_bytes(head + b"A" * 9000)
        g = disk.duplicates([d], min_size=1000)
        self.assertEqual([sorted(Path(p).name for p in x["paths"]) for x in g], [["a.bin", "c.bin"]])

    def test_wipe_keeps_the_folder(self):
        c = self.t / "cache"; (c / "d").mkdir(parents=True); (c / "f").write_text("x"); (c / "d/g").write_text("y")
        disk.wipe(c); self.assertTrue(c.is_dir()); self.assertEqual(list(c.iterdir()), [])

    def test_clean_bookkeeping(self):
        done = []
        its = [{"id": "a", "title": "A", "why": "", "size": 5, "how": lambda: done.append("a")},
               {"id": "b", "title": "B", "why": "", "size": 5, "how": lambda: (_ for _ in ()).throw(RuntimeError("close Chrome first"))},
               {"id": "r", "title": "R", "why": "", "size": 5, "how": None, "cmd": "sudo apt clean"}]
        res = {i: (ok, m) for i, ok, m in disk.clean(["a", "b", "r", "zz"], its)}
        self.assertEqual(done, ["a"]); self.assertTrue(res["a"][0])
        self.assertEqual(res["b"], (False, "close Chrome first"))
        self.assertIn("! sudo apt clean", res["r"][1], "root items are never run: the command is shown")
        self.assertEqual(res["zz"], (False, "unknown item"))

    def test_failed_command_is_reported_and_flags_are_not_ids(self):
        import io, json, contextlib, subprocess
        bad = lambda: subprocess.CompletedProcess([], 1, "", "permission denied\n")
        its = [{"id": "d", "title": "", "why": "", "size": 1, "how": bad}]
        self.assertEqual(disk.clean(["d"], its), [("d", False, "permission denied")])
        its = [{"id": "k", "title": "", "why": "", "size": 1, "how": lambda: None}]
        with patch.object(disk, "items", return_value=its) as items:
            out = io.StringIO()
            with contextlib.redirect_stdout(out): disk.main(["clean", "k", "--json"])
        items.assert_called_once_with(measure=False)
        self.assertEqual([r[0] for r in json.loads(out.getvalue())], ["k"], "--json is a flag, not an item")

    def test_explicit_cleanup_skips_docker_and_cache_scans(self):
        with patch.object(disk, "HOME", self.t), patch.object(disk, "docker_df") as docker_df, patch.object(disk, "du") as du:
            result = disk.clean(["pip"])
        self.assertTrue(result[0][1])
        docker_df.assert_not_called()
        du.assert_not_called()

    def test_report_shape(self):
        r = disk.report(dock={})
        self.assertEqual(set(r), {"disk", "items", "safe_total"})
        self.assertTrue(all("how" not in i and "root" in i for i in r["items"]), "the report is plain JSON")
        self.assertTrue(any(i["root"] and i["cmd"].startswith("sudo") for i in r["items"]))



class Offload(unittest.TestCase):
    """HDD offload with a temp folder as the HDD and a temp home: never touches real folders."""
    def setUp(self):
        self.t = Path(tempfile.mkdtemp(prefix="disk-hdd-")); self.addCleanup(shutil.rmtree, self.t, True)
        self.home, self.hdd = self.t / "home", self.t / "hdd"; self.hdd.mkdir()
        (self.home / "Projects/old/sub").mkdir(parents=True)
        (self.home / "Projects/old/a.txt").write_text("a"); (self.home / "Projects/old/sub/b.bin").write_bytes(os.urandom(4000))
        os.symlink("a.txt", self.home / "Projects/old/link")
        for k, v in {"HOME": self.home, "LOCAL_LIST": self.home / "offload.json"}.items():
            p = patch.object(disk, k, v); p.start(); self.addCleanup(p.stop)
        p = patch.dict(os.environ, {"DISK_HDD": str(self.hdd)}); p.start(); self.addCleanup(p.stop)

    def test_offload_and_restore_round_trip(self):
        src = self.home / "Projects/old"; before = (src / "sub/b.bin").read_bytes()
        msg = disk.offload(src)
        self.assertFalse(src.exists()); self.assertIn("moved", msg)
        self.assertEqual([e["path"] for e in disk.offloaded()], [str(src)])
        self.assertTrue((self.hdd / "myos-offload/manifest.json").exists())
        disk.restore("old")
        self.assertEqual((src / "sub/b.bin").read_bytes(), before); self.assertTrue((src / "link").is_symlink())
        self.assertEqual(disk.offloaded(), []); self.assertEqual(list((self.hdd / "myos-offload").glob("*.tar*")), [])

    def test_refusals_keep_the_original(self):
        with self.assertRaises(RuntimeError): disk.offload(self.t / "outside")            # not inside HOME
        with patch.dict(os.environ, {"DISK_HDD": str(self.t / "missing")}):
            with self.assertRaises(RuntimeError): disk.offload(self.home / "Projects/old")  # HDD not connected
        self.assertTrue((self.home / "Projects/old/a.txt").exists())
        with self.assertRaises(RuntimeError): disk.restore("nothing")

    def test_cold_folders(self):
        old = self.home / "Projects/old"
        for f in old.rglob("*"):
            if not f.is_symlink(): os.utime(f, (0, 0))
        self.assertEqual([c["path"] for c in disk.cold_folders([self.home / "Projects"], min_size=1)], [str(old)])
        (old / "new.txt").write_text("x")
        self.assertEqual(disk.cold_folders([self.home / "Projects"], min_size=1), [])

    def test_build_cache_link_and_undo(self):
        proj = self.home / "work/app"; t = proj / "target"; (t / "debug").mkdir(parents=True)
        disk.run("git", "init", "-q", str(proj))
        (t / "CACHEDIR.TAG").write_text("Signature: 8a477f597d28d172789f06886806bc55"); (t / "debug/big").write_bytes(b"x" * 100)
        (t / "debug/sub").mkdir(); (t / "debug/sub/CACHEDIR.TAG").write_text("x")            # nested: listed once
        cm = self.home / "work/qt/build"; cm.mkdir(parents=True); (cm / "CMakeCache.txt").write_text("x")
        self.assertEqual(sorted(c["path"] for c in disk.build_caches([self.home / "work"])[0]), sorted([str(t), str(cm)]))
        disk.cache_to_hdd(cm); self.assertTrue(cm.is_symlink()); disk.cache_local(cm)
        with self.assertRaises(RuntimeError): disk.cache_to_hdd(self.home / "Projects/old")   # own files: never deleted
        self.assertTrue((self.home / "Projects/old/a.txt").exists())
        insrc = self.home / "work/insource"; insrc.mkdir()                                     # cmake run inside the sources
        for n in ("CMakeCache.txt", "CMakeLists.txt", "main.c"): (insrc / n).write_text("x")
        with self.assertRaises(RuntimeError): disk.cache_to_hdd(insrc)
        self.assertTrue((insrc / "main.c").exists())
        self.assertNotIn(str(insrc), [c["path"] for c in disk.build_caches([self.home / "work"])[0]])
        disk.shutil.rmtree(insrc)
        disk.cache_to_hdd(t)
        self.assertTrue(t.is_symlink() and t.resolve() == (self.hdd / "build-cache/work__app__target").resolve())
        self.assertEqual(disk.run("git", "-C", str(proj), "status", "--porcelain").stdout, "")         # link is ignored
        local, linked = disk.build_caches([self.home / "work"])
        self.assertEqual((local, [l["path"] for l in linked]), ([], [str(t)]))   # cm: emptied by cache_local
        with self.assertRaises(RuntimeError): disk.cache_to_hdd(t)                         # already linked
        disk.cache_local(t)
        self.assertTrue(t.is_dir() and not t.is_symlink())
        with self.assertRaises(RuntimeError): disk.cache_local(t)

if __name__ == "__main__":
    unittest.main(verbosity=2)
