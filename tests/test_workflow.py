import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

PLUGIN = Path(__file__).resolve().parents[1] / "plugin"
sys.path.insert(0, str(PLUGIN))
from domestique import options, parser
from engine.github import GitHub, update_body
from engine.project import configure, discover, git, read_config, validate
from engine.queue import Markdown, github_queue, graph, rows, select
from engine.run import Run
from engine.workspace import branches, worktrees

BACKLOG = """| Ticket | After | Outcome | References | Status |
|---|---|---|---|---|
| XX-01 | — | First change | A | open |
| XX-02 | 01 | Second change | | open |
| XX-03 | — | **Live.** Manual only | | open |
| XX-04 | — | Independent | | open |
"""


def opts(*args):
    return options(parser().parse_args(["start", *args]))


def issue(n, **extra):
    return {"number": n, "title": f"[XX-{n:02}] Subject", "state": "open",
            "labels": [], "body": "", **extra}


def pull(n, merged=False):
    return {"state": "closed" if merged else "open", "merged_at": "date" if merged else None,
            "head": {"ref": "other"}, "base": {"ref": "main"},
            "html_url": f"https://example.org/pull/{n}", "body": f"Closes #{n}"}


class Queue(unittest.TestCase):
    def setUp(self):
        self.cfg = {"base": "main", "repository": "demo/example", "manual_labels": ["manual"], "blocked_labels": ["blocked"]}

    def test_modes(self):
        for args in ([], ["--until-blocked"], ["--count", "4"], ["XX-01", "#4"]):
            self.assertFalse(opts(*args)["draft"])
        self.assertTrue(opts("--until-blocked", "--draft")["draft"])
        for args in (["--count", "0"], ["--resume"], ["1", "--next"], ["-1"]):
            with self.assertRaises(ValueError):
                opts(*args)

    def test_graph(self):
        for text in (BACKLOG.replace("01 | Second", "99 | Second"),
                     BACKLOG.replace("— | First", "02 | First"), BACKLOG + BACKLOG):
            with self.assertRaises(ValueError):
                graph(rows(text))

    def test_queue(self):
        tickets = rows(BACKLOG)
        result = select(tickets, opts("--until-blocked"), set(), [])
        self.assertEqual(result["eligible"], ["XX-01", "XX-04"])
        self.assertEqual(select(tickets, opts("--count", "2"), set(), ["XX-01"])["eligible"],
                         ["XX-04"])
        self.assertEqual(select(tickets, opts(), {"aw/xx-01"}, [])["eligible"], ["XX-04"])

    def test_merge_evidence(self):
        for state, prs, ready in [("open", [pull(1)], False), ("closed", [], False),
                                  ("closed", [pull(1, True)], True)]:
            queue = github_queue(rows(BACKLOG), self.cfg, [issue(1, state=state), issue(2)], prs)
            result = select(queue, opts("#2"), set(), [])
            self.assertEqual(bool(result["eligible"]), ready)
            if state == "open":
                self.assertEqual(result["after_merge"]["XX-02"], [pull(1)["html_url"]])

    def test_labels_and_conflicts(self):
        for label in ["manual", "blocked"]:
            q = github_queue({}, self.cfg, [issue(1, labels=[{"name": label}])], [])
            self.assertFalse(select(q, opts(), set(), [])["eligible"])
        with self.assertRaises(ValueError):
            github_queue({}, self.cfg, [issue(1), issue(2, title="[XX-01] Duplicate")], [])

    def test_github_only_dependencies(self):
        q = github_queue({}, self.cfg, [issue(2, body="Depends on: #1"), issue(1)], [])
        self.assertEqual(q["XX-02"].after, ["XX-01"])

    def test_heading_dependencies(self):
        body = "## Dependencies\n#1, #3\n## Acceptance\nSee #99"
        q = github_queue({}, self.cfg, [issue(1), issue(2, body=body), issue(3)], [])
        self.assertEqual(q["XX-02"].after, ["XX-01", "XX-03"])

    def test_backlog_limits_automatic_selection(self):
        q = github_queue(rows(BACKLOG), self.cfg, [issue(8)], [])
        self.assertFalse(select(q, opts(), set(), [])["eligible"])
        self.assertEqual(select(q, opts("#8"), set(), [])["eligible"], ["XX-08"])

    def test_explicit_merge_evidence(self):
        closed = issue(1, state="closed")
        ref = {**pull(1, True), "title": "[XX-01] Change", "body": "Refs #1"}
        self.assertTrue(github_queue({}, self.cfg, [closed], [ref])["XX-01"].done)
        ref["title"] = "[XX-02] Related change"
        self.assertFalse(github_queue({}, self.cfg, [closed], [ref])["XX-01"].done)
        closed["body"] = "Implemented in https://github.com/demo/example/commit/" + "a" * 40
        for reachable in (True, False):
            q = github_queue({}, self.cfg, [closed], [], lambda sha, value=reachable: value)
            self.assertEqual(q["XX-01"].done, reachable)

    def test_partial_revision(self):
        previous = update_body("Reviewer notes", "Closes #7") + "\\nFollow-up"
        revised = update_body(previous, "Refs #7")
        self.assertNotIn("Closes", revised)
        self.assertIn("Reviewer notes", revised)
        self.assertIn("Follow-up", revised)
        self.assertEqual(update_body(revised, "Refs #7"), revised)

    def test_reconcile_timeout(self):
        api = GitHub(None, self.cfg)
        found = {"head": {"sha": "abc"}, "body": "text", "html_url": "url"}
        with patch.object(api, "lookup", side_effect=[None, found, found]), \
                patch.object(api, "api", side_effect=ValueError("timeout")) as write:
            self.assertEqual(api.publish("branch", "abc", "title", "text"), "url")
            self.assertEqual(write.call_count, 1)


class Repo(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / "repo"
        self.root.mkdir()
        git(self.root, "init", "-b", "main")
        git(self.root, "config", "user.email", "dev@example.org")
        git(self.root, "config", "user.name", "Dev")
        git(self.root, "config", "commit.gpgsign", "false")
        (self.root / "docs").mkdir()
        (self.root / "docs/backlog.md").write_text(BACKLOG)
        (self.root / ".gitignore").write_text("ignored\n")
        cfg = discover(self.root)["suggested"]
        cfg["checks"] = [[sys.executable, "-c", "pass"]]
        self.proposal = self.root.parent / "config.json"
        self.proposal.write_text(json.dumps(cfg))
        configure(self.root, self.proposal, False)
        self.cfg = read_config(self.root)
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "Initial")
        self.run = Run(self.root, self.cfg)

    def test_config(self):
        self.assertEqual(configure(self.root, self.proposal, False), "unchanged")
        for override in ({"schema": 2}, {"documents": ["../config.json"]}, {"checks": []},
                         {"allow_drafts": True}, {"checks": ["echo one"]}, {"extra": True}):
            with self.assertRaises(ValueError):
                validate(self.root, {**self.cfg, **override})

    def test_plan(self):
        self.assertEqual(self.run.begin(opts("--plan"))["eligible"], ["XX-01"])
        self.assertFalse(self.run.store.exists())
        self.assertEqual(branches(self.root), {"main"})
        with self.assertRaises(ValueError):
            self.run.begin(opts("--draft"))

    def test_local_batch(self):
        (self.root / "mine").write_text("untouched")
        first = self.run.begin(opts("--until-blocked"))
        path = Path(first["workspace"]["path"])
        (path / "change").write_text("initial")
        self.assertTrue(self.run.check()["passed"])
        (path / "change").write_text("different")
        with self.assertRaises(ValueError):
            self.run.finish("review", False, False)
        self.run.check()
        with self.assertRaises(ValueError):
            self.run.finish("review", True, False)
        self.run.finish("review", False, False)
        again = Run(self.root, self.cfg)
        again.load(first["run"])
        self.assertEqual(again.pick()["ticket"]["key"], "XX-04")
        again.conclude("missing tool")
        self.assertTrue(again.pick()["complete"])
        self.assertEqual(git(path, "status", "--short"), "?? change")
        self.assertEqual((self.root / "mine").read_text(), "untouched")
        self.assertEqual(git(self.root, "branch", "--show-current"), "main")

    def test_wait_keeps_active_ticket_and_requires_fresh_verification(self):
        first = self.run.begin(opts("--until-blocked"))
        path = Path(first["workspace"]["path"])
        (path / "change").write_text("initial")
        self.run.check()
        self.run.wait("criteria")
        again = Run(self.root, self.cfg)
        again.load(first["run"])
        task, workspace = again.current()
        self.assertEqual(workspace, path)
        self.assertEqual((task["phase"], task["need"]), ("waiting", "criteria"))
        self.assertEqual(again.data["outcomes"], [])
        with self.assertRaises(ValueError):
            again.pick()
        with self.assertRaises(ValueError):
            again.finish("old review", False, False)
        again.wait("data")
        self.assertEqual(task["need"], "data")
        (path / "change").write_text("clarified")
        self.assertTrue(again.check()["passed"])
        self.assertNotIn("need", task)
        again.finish("reviewed after clarification", False, False)
        self.assertEqual(again.pick()["ticket"]["key"], "XX-04")

    def test_failure_and_resume(self):
        self.cfg["checks"] = [[sys.executable, "-c", "exit(1)"]]
        first = self.run.begin(opts())
        self.assertFalse(self.run.check()["passed"])
        with self.assertRaises(ValueError):
            self.run.finish("review", False, False)
        other = Run(self.root, self.cfg)
        resumed = other.begin(opts("XX-01", "--resume"))
        self.assertEqual(resumed["workspace"]["path"], first["workspace"]["path"])
        with self.assertRaises(ValueError):
            self.run.check()

    def publish(self, ignored=False):
        remote = self.root.parent / "fake.git"
        git(self.root, "init", "--bare", str(remote))
        git(self.root, "remote", "add", "origin", str(remote))
        git(self.root, "push", "origin", "main")
        local = Markdown(self.root, self.cfg)
        cfg = {**self.cfg, "provider": "github", "allow_drafts": True}
        class Fake:
            pr = None

            def snapshot(self):
                tickets = local.snapshot()
                tickets["XX-01"].number = 15
                return tickets

            def lookup(self, branch):
                return self.pr

            def publish(self, branch, sha, title, body):
                self.pr = {"head": {"sha": sha}, "html_url": "url", "body": body}
                return "url"
        fake = Fake()
        runner = Run(self.root, cfg, fake)
        result = runner.begin(opts("--draft"))
        path = Path(result["workspace"]["path"])
        (path / "change").write_text("hello")
        git(path, "add", "change")
        if ignored:
            (path / "ignored").write_text("preserve")
        self.assertTrue(runner.check()["passed"])
        outcome = runner.finish("Reviewed", True, False)
        self.assertIn("Closes #15", fake.pr["body"])
        self.assertEqual(git(remote, "rev-parse", "aw/xx-01"), outcome["sha"])
        self.assertEqual(path.exists(), ignored)
        self.assertEqual("aw/xx-01" in worktrees(self.root), ignored)
        self.assertIn("aw/xx-01", branches(self.root))

    def test_publish(self):
        self.publish()

    def test_preserve_ignored(self):
        self.publish(True)
