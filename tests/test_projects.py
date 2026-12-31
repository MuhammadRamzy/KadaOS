#!/usr/bin/env python3
"""Tests for `projects` (config/desktop/projects.py) on throwaway git repos: discovery, changes, ahead/behind, summary, CI state.
GitHub is never called."""
import importlib.util, os, shutil, subprocess, tempfile, unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("prj", Path(__file__).resolve().parents[1] / "config/desktop/projects.py")
prj = importlib.util.module_from_spec(spec); spec.loader.exec_module(prj)
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x"}


def git(cwd, *a): subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True, env=ENV, stdin=subprocess.DEVNULL)


class Projects(unittest.TestCase):
    def setUp(self):
        self.t = Path(tempfile.mkdtemp(prefix="prj-test-")); self.addCleanup(shutil.rmtree, self.t, True)
        prj.ROOTS, prj.EXTRA = [self.t / "Projects"], []
        origin = self.t / "origin.git"; git(self.t, "init", "-q", "--bare", str(origin))
        self.repo = self.t / "Projects/app"; self.repo.mkdir(parents=True)
        git(self.repo, "init", "-q", "-b", "main"); (self.repo / "a").write_text("1"); git(self.repo, "add", "a")
        git(self.repo, "commit", "-qm", "first"); git(self.repo, "remote", "add", "origin", str(origin)); git(self.repo, "push", "-qu", "origin", "main")
        (self.t / "Projects/not-a-repo").mkdir()

    def test_discovery_and_info(self):
        self.assertEqual([p.name for p in prj.repos()], ["app"])
        (self.repo / "b").write_text("x"); git(self.repo, "commit", "-qam", "second", "--allow-empty")
        i = prj.info(self.repo)
        self.assertEqual((i["branch"], i["changed"], i["ahead"], i["behind"], i["last_msg"]), ("main", 1, 1, 0, "second"))
        self.assertIn("1 changed", prj.summary(i)); self.assertIn("↑1 to push", prj.summary(i))

    def test_a_branch_that_was_never_pushed_is_not_up_to_date(self):
        self.assertEqual(prj.info(self.repo)["local"], 0)
        git(self.repo, "checkout", "-qb", "idea"); self.assertEqual(prj.info(self.repo)["local"], 0, "nothing new on it yet")
        git(self.repo, "commit", "-qm", "x", "--allow-empty"); i = prj.info(self.repo)
        self.assertEqual((i["ahead"], i["local"]), (None, 1)); self.assertIn("1 commit only on this laptop", prj.summary(i))

    def test_repos_one_folder_deeper_but_not_inside_a_repo(self):
        for d in ("client/api", "app/vendored"): (self.t / "Projects" / d / ".git").mkdir(parents=True)
        self.assertEqual([p.name for p in prj.repos()], ["app", "api"])
        self.assertEqual({prj.web_url(u) for u in ("git@github.com:a/b.git", "https://github.com/a/b", "https://x@github.com/a/b.git")}, {"https://github.com/a/b"})
        self.assertEqual(prj.web_url("git@gitlab.com:a/b.git"), "")

    def test_counts_and_ci(self):
        self.assertEqual(prj.parse_counts("2\t5\n"), (5, 2)); self.assertEqual(prj.parse_counts(""), (None, None))
        self.assertEqual(prj.ci_state({"status": "completed", "conclusion": "failure"}), "fail")
        self.assertEqual(prj.ci_state({"status": "in_progress"}), "running")
        self.assertEqual(prj.ci_state({"status": "completed", "conclusion": "success"}), "pass")
        self.assertIsNone(prj.ci_state(None))

    def test_scan_has_summary_and_open_rejects_quotes(self):
        self.assertTrue(prj.scan()[0]["summary"].startswith("main"))
        self.assertEqual(prj.main(["open", "/tmp/it's"]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
