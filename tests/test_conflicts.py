import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin"))
from domestique import execute, parser
from engine.github import GitHub
from engine.project import git


class ConflictRepair(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.remote = self.root / "origin.git"
        self.file = self.root / "shared file"
        self.cfg = {"repository": "example/project", "allow_drafts": True,
                    "checks": [[sys.executable, "-c", "pass"]]}
        git(self.root, "init", "-b", "main")
        for key, value in [("user.name", "Example"), ("user.email", "test@example.org"),
                           ("commit.gpgsign", "false")]:
            git(self.root, "config", key, value)
        git(self.root, "init", "--bare", str(self.remote))
        git(self.root, "remote", "add", "origin", str(self.remote))
        self.change("initial")
        self.reported_base = git(self.root, "rev-parse", "HEAD")
        git(self.root, "checkout", "-b", "feature")
        self.change("feature")
        git(self.root, "checkout", "main")
        git(self.root, "push", "origin", "main", "feature")
        self.file.write_text("personal changes")
        self.fork = False

    def change(self, text):
        self.file.write_text(text + "\n")
        git(self.root, "add", self.file.name)
        git(self.root, "commit", "-m", text)

    def api(self, endpoint):
        self.assertEqual(endpoint, "/pulls/42")

        def ref(name):
            repo = "fork/project" if self.fork and name == "feature" else self.cfg["repository"]
            sha = self.reported_base if name == "main" else git(self.remote, "rev-parse", name)
            return {"ref": name, "sha": sha, "repo": {"full_name": repo}}

        return json.dumps({"number": 42, "draft": True, "state": "open",
                           "html_url": "https://example.org/pull/42",
                           "base": ref("main"), "head": ref("feature")})

    def invoke(self, *args):
        with patch.object(Path, "cwd", return_value=self.root), patch.object(GitHub, "api", side_effect=self.api), \
                patch("domestique.read_config", return_value=self.cfg), \
                patch("engine.conflicts.read_config", return_value=self.cfg):
            return execute(parser().parse_args(["fix-conflicts", "42", *args]))

    def prepare(self):
        self.change("upstream")
        git(self.root, "push", "origin", "main")
        self.file.write_text("personal changes")
        self.info = self.invoke()
        self.assertEqual(self.info["paths"], [self.file.name])
        self.path = Path(self.info["path"])
        (self.path / self.file.name).write_text("feature and upstream\n")
        git(self.path, "add", self.file.name)
        self.args = ["--publish-reviewed", self.info["id"], git(self.path, "write-tree")]

    def test_updates_only_feature_and_preserves_checkout(self):
        self.prepare()
        self.assertNotEqual(self.info["base"], self.reported_base)
        result = self.invoke(*self.args)
        self.assertEqual(result["status"], "updated")
        self.assertEqual(git(self.remote, "rev-parse", "feature"), result["sha"])
        self.assertEqual(git(self.remote, "show", "-s", "--format=%P", "feature"),
                         self.info["head"] + " " + self.info["base"])
        self.assertEqual(git(self.remote, "rev-parse", "main"), self.info["base"])
        self.assertEqual(self.file.read_text(), "personal changes")
        self.assertIsNone(result["retained"])
        self.assertFalse(self.path.exists())

    def test_clean_and_fork(self):
        before = git(self.remote, "show-ref")
        self.assertEqual(self.invoke()["status"], "clean")
        self.fork = True
        with self.assertRaisesRegex(ValueError, "Both PR branches"):
            self.invoke()
        self.assertEqual(git(self.remote, "show-ref"), before)

    def test_stale_review_and_failed_checks(self):
        self.prepare()
        with self.assertRaisesRegex(ValueError, "review"):
            self.invoke(*self.args[:2], "0" * 40)
        self.cfg["checks"] = [[sys.executable, "-c", "exit(1)"]]
        self.assertFalse(self.invoke(*self.args)["passed"])
        self.assertEqual(git(self.remote, "rev-parse", "feature"), self.info["head"])
        self.assertTrue(self.path.exists())

    def test_branch_changes_during_checks(self):
        self.prepare()
        self.cfg["checks"] = [["git", "-C", str(self.remote), "update-ref", "refs/heads/feature", self.info["base"]]]
        with self.assertRaisesRegex(ValueError, "PR changed"):
            self.invoke(*self.args)
        self.assertEqual(git(self.remote, "rev-parse", "feature"), self.info["base"])
        self.assertNotEqual(git(self.path, "rev-parse", "HEAD"), self.info["head"])

    def test_target_advances_while_api_keeps_reporting_old_base(self):
        self.prepare()
        git(self.root, "checkout", "--detach", self.info["base"])
        self.change("new target")
        new_base = git(self.root, "rev-parse", "HEAD")
        git(self.root, "push", "origin", "HEAD:main")
        with self.assertRaisesRegex(ValueError, "PR changed"):
            self.invoke(*self.args)
        self.assertEqual(git(self.remote, "rev-parse", "main"), new_base)
        self.assertEqual(git(self.remote, "rev-parse", "feature"), self.info["head"])
        self.assertEqual((self.path / self.file.name).read_text(), "feature and upstream\n")

    def test_lost_confirmation_preserves_delivered_commit(self):
        self.prepare()
        original = self.api

        def lose_confirmation(endpoint):
            if git(self.remote, "rev-parse", "feature") != self.info["head"]:
                raise ValueError("GitHub unavailable")
            return original(endpoint)

        message = f"Delivery unconfirmed.*{self.info['id']}"
        with patch.object(self, "api", side_effect=lose_confirmation), self.assertRaisesRegex(ValueError, message):
            self.invoke(*self.args)
        self.assertEqual(git(self.path, "rev-parse", "HEAD"), git(self.remote, "rev-parse", "feature"))
