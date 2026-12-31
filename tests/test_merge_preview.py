import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PLUGIN = Path(__file__).resolve().parents[1] / "plugin"
sys.path.insert(0, str(PLUGIN))
from domestique import execute, parser
from engine.github import GitHub
from engine.merge_preview import compare, queue_edges
from engine.project import git
from engine.queue import Ticket


class MergePreview(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name).resolve() / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-b", "main")
        git(self.repo, "config", "user.name", "Example")
        git(self.repo, "config", "user.email", "example@example.org")
        git(self.repo, "config", "commit.gpgsign", "false")
        git(self.repo, "remote", "add", "origin", "https://github.com/example/project.git")
        self.content = "".join(f"Item {i}\n" for i in range(20))
        self.file = self.repo / "shared list"
        self.file.write_text(self.content)
        git(self.repo, "add", self.file.name)
        git(self.repo, "commit", "-m", "Initial")
        self.base = git(self.repo, "rev-parse", "HEAD")
        self.pulls = {}

    def head(self, number, before, replacement, start="main"):
        git(self.repo, "checkout", "-b", f"change-{number}", start)
        self.file.write_text(self.file.read_text().replace(before, replacement))
        git(self.repo, "commit", "-am", f"Change {number}")
        sha = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "update-ref", f"refs/pull/{number}/head", sha)
        self.pulls[number] = {"number": number, "state": "open", "head": {"sha": sha},
                              "base": {"ref": "main", "sha": self.base, "repo": {"full_name": "example/project"}},
                              "html_url": f"https://example.org/pull/{number}"}
        git(self.repo, "checkout", "main")
        return sha

    def run_preview(self, *args):
        def api(path):
            return json.dumps(self.pulls[int(path.rsplit("/", 1)[1])])

        def local_compare(remote, *options):
            self.assertEqual(remote, "https://github.com/example/project.git")
            return compare(str(self.repo), *options)

        with patch.object(Path, "cwd", return_value=self.repo), patch.object(GitHub, "api", side_effect=api), \
                patch("domestique.read_config", return_value={"repository": "", "provider": "markdown"}), \
                patch("engine.merge_preview.compare", side_effect=local_compare):
            return execute(parser().parse_args(["preview-merges", *args]))

    def test_cumulative_preview_leaves_original_checkout_and_refs_intact(self):
        self.head(1, "Item 0\n", "One\n")
        self.head(2, "Item 19\n", "Two\n")
        self.head(3, "Item 9\n", "Three\n", start="change-1")
        self.file.write_text("Personal staged work")
        git(self.repo, "add", self.file.name)
        self.file.write_text("Personal unstaged work")
        (self.repo / "untracked").write_text("keep")

        def state():
            return [git(self.repo, *args) for args in (("show-ref",), ("status", "--porcelain"), ("diff",),
                    ("diff", "--cached"), ("worktree", "list", "--porcelain"), ("symbolic-ref", "HEAD"))]

        before = state()
        result = self.run_preview("3", "2", "1")
        self.assertEqual(result["status"], "clean", result)
        self.assertEqual(len(result["tested"]), 3)
        self.assertIn("Several", result["reason"])
        self.assertEqual(result["prerequisites"][3], [1])
        self.assertEqual(result["base"], self.base)
        self.assertEqual(result["heads"], {n: p["head"]["sha"] for n, p in self.pulls.items()})
        self.assertTrue(result["exhaustive"])
        self.assertEqual(result["integration_tests"], "not run")
        ordered = self.run_preview("3", "2", "1", "--after", "1:2")
        self.assertEqual(ordered["recommended"], (2, 1, 3))
        self.assertEqual(state(), before)
        self.assertEqual((self.repo / "untracked").read_text(), "keep")

    def test_real_conflict_at_third_step_and_unavailable_revisions(self):
        self.head(1, "Item 0\n", "One\n")
        self.head(2, "Item 19\n", "Two\n")
        self.head(3, "Item 0\n", "Other\n")
        result = self.run_preview("1", "2", "3", "--after", "2:1", "--after", "3:2")
        self.assertEqual(result["status"], "conflict", result)
        self.assertIsNone(result["recommended"])
        self.assertEqual(result["tested"], [{"order": (1, 2, 3), "conflicting_pr": 3, "paths": ["shared list"]}])
        self.pulls[1]["head"]["sha"] = self.base
        self.assertIn("moved", self.run_preview("1")["reason"])
        self.pulls[1]["state"] = "closed"
        self.assertEqual(self.run_preview("1")["status"], "unavailable")
        self.pulls[2]["base"]["ref"] = "release"
        self.assertEqual(self.run_preview("2", "3")["status"], "unavailable")

    def test_queue_dependencies_need_selected_or_completed_prerequisites(self):
        pulls = {1: {"html_url": "one"}, 2: {"html_url": "two"}}
        tickets = {"A": Ticket("A", "First", pr="one", reason="open PR"),
                   "B": Ticket("B", "Second", after=["A"], pr="two", reason="open PR")}
        after = {1: set(), 2: set()}
        queue_edges(tickets, pulls, after)
        self.assertEqual(after[2], {1})
        with self.assertRaisesRegex(ValueError, "Unresolved prerequisite"):
            queue_edges(tickets, {2: pulls[2]}, {2: set()})
        tickets["A"].done = True
        queue_edges(tickets, {2: pulls[2]}, {2: set()})
