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
        self.pulls[number] = {"number": number, "state": "open", "merged_at": None,
                              "head": {"sha": sha, "ref": f"change-{number}"},
                              "base": {"ref": "main", "sha": self.base, "repo": {"full_name": "example/project"}},
                              "html_url": f"https://example.org/pull/{number}"}
        git(self.repo, "checkout", "main")
        return sha

    def run_preview(self, *args, issues=None, queue_pulls=None):
        config = {"repository": "", "provider": "markdown"}
        if issues is not None:
            config.update(provider="github", base="main", backlog="")

        def api(path=""):
            if not path:
                return json.dumps({"full_name": "example/project", "default_branch": "main"})
            return json.dumps(self.pulls[int(path.rsplit("/", 1)[1])])

        def pages(path):
            return issues if path.startswith("/issues?") else queue_pulls

        def local_compare(remote, *options):
            self.assertEqual(remote, "https://github.com/example/project.git")
            return compare(str(self.repo), *options)

        with patch.object(Path, "cwd", return_value=self.repo), patch.object(GitHub, "api", side_effect=api), \
                patch.object(GitHub, "pages", side_effect=pages), \
                patch("domestique.read_config", return_value=config), \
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

    def test_ambiguous_github_ticket_links_only_block_affected_selection(self):
        self.head(1, "Item 0\n", "First child PR\n")
        self.head(2, "Item 6\n", "Second child PR\n")
        self.head(3, "Item 19\n", "Prerequisite\n")
        self.head(4, "Item 12\n", "Independent\n")
        self.pulls[1]["body"] = self.pulls[2]["body"] = "Closes #12"
        self.pulls[3]["body"] = "Closes #11"
        issues = [{"number": 11, "title": "[XX-11] Parent", "state": "open"},
                  {"number": 12, "title": "[XX-12] Child", "state": "open", "body": "Depends on: #11"}]
        pulls = list(self.pulls.values())
        self.file.write_text("Keep local changes")
        refs = git(self.repo, "show-ref")
        reasons = set()
        for response in (pulls, list(reversed(pulls))):
            for selection in (("1",), ("2",), ("1", "2")):
                with self.subTest(selection=selection, first_pr=response[0]["number"]):
                    blocked = self.run_preview(*selection, issues=issues, queue_pulls=response)
                    self.assertEqual(blocked["status"], "unavailable", blocked)
                    self.assertIsNone(blocked.get("recommended"))
                    self.assertIn("Ambiguous PR links for XX-12", blocked["reason"])
                    self.assertIn(self.pulls[1]["html_url"], blocked["reason"])
                    self.assertIn(self.pulls[2]["html_url"], blocked["reason"])
                    reasons.add(blocked["reason"])

        self.assertEqual(len(reasons), 1)
        independent = self.run_preview("4", issues=issues, queue_pulls=pulls)
        self.assertEqual(independent["status"], "clean", independent)
        self.assertEqual(independent["recommended"], (4,))

        self.pulls[2]["body"] = ""
        unresolved = self.run_preview("1", issues=issues, queue_pulls=pulls)
        self.assertIn("Unresolved prerequisite XX-11", unresolved["reason"])
        ordered = self.run_preview("1", "3", issues=issues, queue_pulls=pulls)
        self.assertEqual(ordered["status"], "clean", ordered)
        self.assertEqual(ordered["recommended"], (3, 1))
        self.assertEqual(ordered["prerequisites"][1], [3])
        self.assertEqual(git(self.repo, "show-ref"), refs)
        self.assertEqual(self.file.read_text(), "Keep local changes")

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
