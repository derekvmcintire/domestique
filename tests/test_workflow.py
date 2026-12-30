import json
import stat
import subprocess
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
        for flags in (["--count", "0"], ["--next"], ["--until-blocked"], ["--resume"], ["--revise"], ["#1"]):
            with self.assertRaisesRegex(ValueError, "direct task or queue options"):
                opts("--task-stdin", *flags)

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

    def test_project_snapshot_filters_and_orders_automatic_work(self):
        def item(number, status="Todo", priority="high", repo="demo/example", archived=False):
            return {"content": {"number": number, "repository": {"nameWithOwner": repo}},
                    "isArchived": archived, "status": {"name": status},
                    "priority": {"optionId": priority} if priority else None}

        def page(nodes, more):
            return {"data": {"owner": {"projectV2": {
                "closed": False, "status": {"options": [{"name": "Todo"}]},
                "priority": {"options": [{"id": "high"}, {"id": "low"}]},
                "items": {"nodes": nodes, "pageInfo": {"hasNextPage": more}}}}}}

        board = [
            page([item(6), item(1, priority="low"), item(2, priority=None),
                  item(3, status="In Progress"), item(4, archived=True)], True),
            page([item(5, repo="demo/other"), item(7), item(8), item(9, status=None),
                  {**item(10), "content": {}}, item(11)], False),
        ]
        issues = [issue(n) for n in range(1, 12)] + [issue(12)]
        issues[6]["body"] = "Depends on: #12"
        issues[10]["body"] = "Depends on: #10"
        issues[9]["state"] = "closed"
        cfg = {**self.cfg, "backlog": "",
               "github_project": "https://github.com/users/demo/projects/7"}
        api = GitHub(None, cfg)
        with patch.object(api, "check_repository"), \
                patch.object(api, "pages", return_value=issues) as pages, \
                patch("engine.github.command", return_value=json.dumps(board)) as command:
            pages.side_effect = [issues, [pull(8), pull(10, True), pull(12)]]
            tickets = api.snapshot()
            self.assertIn("--paginate", command.call_args.args)

        plan = select(tickets, opts("--until-blocked"), set(), [], "outside project queue")
        self.assertEqual(plan["eligible"], ["XX-06", "XX-11", "XX-01", "XX-02"])
        self.assertEqual(plan["skipped"]["XX-07"], "needs XX-12")
        self.assertEqual(plan["after_merge"]["XX-07"], [pull(12)["html_url"]])
        self.assertEqual(plan["skipped"]["XX-08"], "open PR")
        for number in (3, 4, 5, 9, 10, 12):
            self.assertEqual(plan["skipped"][f"XX-{number:02}"], "outside project queue")
        self.assertEqual(select(tickets, opts("#3"), set(), [])["eligible"], ["XX-03"])

        with patch("engine.github.command", return_value=json.dumps(board[:1])), \
                self.assertRaisesRegex(ValueError, "Incomplete GitHub Project pagination"):
            api.project_items()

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

    def test_switch_to_project_preserves_existing_configuration(self):
        git(self.root, "remote", "add", "origin", "https://github.com/demo/example.git")
        cfg = {**self.cfg, "provider": "github", "repository": "demo/example", "backlog": "",
               "github_project": "https://github.com/orgs/demo/projects/7"}
        self.proposal.write_text(json.dumps(cfg))
        self.assertEqual(configure(self.root, self.proposal, True), "configured")
        self.assertEqual(read_config(self.root), cfg)
        self.assertTrue((self.root / self.cfg["backlog"]).is_file())
        for override in ({"backlog": self.cfg["backlog"]}, {"provider": "none"},
                         {"github_project": "https://example.org/users/demo/projects/7"}):
            with self.assertRaises(ValueError):
                validate(self.root, {**cfg, **override})

    def test_plan(self):
        self.assertEqual(self.run.begin(opts("--plan"))["eligible"], ["XX-01"])
        self.assertFalse(self.run.store.exists())
        self.assertEqual(branches(self.root), {"main"})
        with self.assertRaises(ValueError):
            self.run.begin(opts("--draft"))

    def cli(self, *args, input=None):
        return subprocess.run([sys.executable, str(PLUGIN / "domestique.py"), *args],
                              cwd=self.root, input=input, capture_output=True, check=False)

    def no_backlog(self, *, drafts=False):
        cfg = {**self.cfg, "provider": "none", "backlog": "", "allow_drafts": drafts}
        return cfg

    def test_direct_task_cli_offline(self):
        text = "Synthetic instructions\r\n--draft #42 $(touch should-not-exist) `echo hello` '\"\n"
        (self.root / "docs/backlog.md").unlink()
        self.assertEqual(discover(self.root)["suggested"]["provider"], "none")
        cfg = self.no_backlog()
        self.proposal.write_text(json.dumps(cfg))
        configure(self.root, self.proposal, True)
        self.assertEqual(json.loads(self.cli("doctor").stdout)["tickets"], 0)
        git(self.root, "remote", "add", "origin", str(self.root.parent / "unavailable.git"))
        preview = self.cli("start", "--task-stdin", "--plan", input=text.encode())
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertTrue(json.loads(preview.stdout)["direct"])
        self.assertFalse(self.run.store.exists())
        self.assertEqual(branches(self.root), {"main"})
        self.assertEqual(self.cli("start").returncode, 2)
        self.assertEqual(self.cli("start", "--task-stdin", input=b"\n").returncode, 2)

        started = self.cli("start", "--task-stdin", input=text.encode())
        self.assertEqual(started.returncode, 0, started.stderr)
        first = json.loads(started.stdout)
        self.assertFalse(first["draft"])
        self.assertEqual(first["ticket"]["number"], 0)
        self.assertNotIn(b"Synthetic instructions", started.stdout)
        run = first["run"]
        self.assertNotIn(b"Synthetic instructions", self.cli("status", run).stdout)
        self.assertEqual(json.loads(self.cli("task", run).stdout)["instructions"], text)
        task_file, = (self.run.store / "tasks").iterdir()
        self.assertEqual(stat.S_IMODE(task_file.stat().st_mode), 0o600)

        second = json.loads(self.cli("start", "--task-stdin", input=text.encode()).stdout)
        self.assertNotEqual(second["ticket"]["key"], first["ticket"]["key"])
        path = Path(first["workspace"]["path"])
        (path / "change").write_text("keep this edit")
        self.assertFalse((self.root / "should-not-exist").exists())
        self.assertEqual(self.cli("wait", run, "--need", "criteria").returncode, 0)
        resumed = json.loads(self.cli("resume-task", run).stdout)
        self.assertEqual(resumed["workspace"]["path"], str(path))
        self.assertEqual(resumed["ticket"]["key"], first["ticket"]["key"])
        self.assertEqual((path / "change").read_text(), "keep this edit")
        current = resumed["run"]
        self.assertEqual(self.cli("verify", run).returncode, 2)
        self.assertEqual(self.cli("verify", current).returncode, 0)
        evidence = self.root.parent / "evidence.md"
        evidence.write_text("Reviewed")
        self.assertEqual(self.cli("finish", current, "--reviewed", str(evidence)).returncode, 0)
        self.assertTrue(json.loads(self.cli("next", current).stdout)["complete"])

    def test_direct_task_bypasses_configured_github_queue(self):
        cfg = {**self.cfg, "provider": "github"}
        with patch.object(GitHub, "snapshot", side_effect=AssertionError("queue read")):
            runner = Run(self.root, cfg)
            first = runner.begin(opts("--task-stdin"), "Direct task")
        self.assertEqual(first["workspace"]["base"], git(self.root, "rev-parse", "main"))

    def test_direct_task_draft_uses_delivery_without_closing_reference(self):
        remote = self.root.parent / "direct.git"
        git(self.root, "init", "--bare", str(remote))
        git(self.root, "remote", "add", "origin", str(remote))
        git(self.root, "push", "origin", "main")
        with patch.object(GitHub, "check_repository"), patch.object(GitHub, "lookup", return_value=None), \
                patch.object(GitHub, "publish", return_value="https://example.org/pull/1") as publish, \
                patch("engine.workspace.cleanup", return_value="Dry-run cleanup"):
            runner = Run(self.root, self.no_backlog(drafts=True))
            first = runner.begin(opts("--task-stdin", "--draft"), "Private text: --draft #42")
            path = Path(first["workspace"]["path"])
            (path / "change").write_text("hello")
            git(path, "add", "change")
            self.assertTrue(runner.check()["passed"])
            outcome = runner.finish("Reviewed", True, False)
        self.assertEqual(git(remote, "rev-parse", first["workspace"]["branch"]), outcome["sha"])
        self.assertEqual(publish.call_args.args[2], "Direct task")
        body = publish.call_args.args[3]
        self.assertIn("Reviewed", body)
        self.assertNotRegex(body, r"Private text|#42|Closes|Refs")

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

    def test_selected_batch_resumes_revised_list_and_waits_for_dependencies(self):
        cfg = self.no_backlog()
        self.proposal.write_text(json.dumps(cfg))
        configure(self.root, self.proposal, True)
        git(self.root, "remote", "add", "origin", str(self.root.parent / "unavailable.git"))
        first = {"title": "Set up synthetic fixture", "instructions": "Synthetic first instructions",
                 "after": []}
        second = {"id": "SECOND", "title": "Check the fixture", "instructions": "Synthetic second instructions",
                  "after": []}
        third = {"id": "THIRD", "title": "Document the check", "instructions": "Synthetic third instructions",
                 "after": ["SECOND"]}
        payload = json.dumps([first, second, third]).encode()
        preview = json.loads(self.cli("batch", "--plan", input=payload).stdout)
        self.assertEqual(preview["order"], ["ITEM-1", "SECOND", "THIRD"])
        self.assertEqual(preview["next"], "ITEM-1")
        self.assertEqual(preview["skipped"]["THIRD"], "needs SECOND")
        self.assertFalse(self.run.store.exists())
        result = self.cli("batch", input=payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        started = json.loads(result.stdout)
        run = started["run"]
        evidence = self.root.parent / "evidence.md"
        evidence.write_text("Reviewed")
        finish = ("finish", run, "--reviewed", str(evidence))
        self.assertEqual(started["ticket"]["key"], "ITEM-1")
        self.assertEqual(self.cli("verify", run).returncode, 0)
        self.assertEqual(self.cli(*finish).returncode, 0)
        following = json.loads(self.cli("next", run).stdout)
        self.assertEqual(following["ticket"]["key"], "SECOND")
        path = Path(following["workspace"]["path"])
        (path / "change").write_text("Preserve this edit")
        self.assertEqual(self.cli("verify", run).returncode, 0)

        second["instructions"] = "Revised synthetic instructions"
        revised = json.dumps([second, third]).encode()
        review = json.loads(self.cli("batch", "--resume", run, "--plan", input=revised).stdout)
        self.assertEqual(review["changes"]["SECOND"], ["instructions"])
        self.assertTrue(review["active_changed"])
        self.assertEqual(review["skipped"]["THIRD"], "needs SECOND")
        self.assertEqual(self.cli("batch", "--resume", run, input=revised).returncode, 2)
        update = self.cli("batch", "--resume", run, "--accept-active-changes", input=revised)
        self.assertEqual(update.returncode, 0, update.stderr)
        active = json.loads(self.cli("status", run).stdout)["active"]
        self.assertEqual(active["path"], str(path))
        self.assertEqual((path / "change").read_text(), "Preserve this edit")
        self.assertNotIn(b"Revised synthetic instructions", self.cli("status", run).stdout)
        self.assertEqual(json.loads(self.cli("batch-item", run).stdout)["instructions"],
                         second["instructions"])
        self.assertIn(b"Verify the current selected item", self.cli(*finish).stderr)

        self.assertEqual(self.cli("verify", run).returncode, 0)
        self.assertEqual(self.cli(*finish).returncode, 0)
        self.assertEqual(json.loads(self.cli("next", run).stdout)["ticket"]["key"], "THIRD")
        state = json.loads(self.cli("status", run).stdout)
        self.assertEqual(state["attempted"], ["ITEM-1", "SECOND", "THIRD"])
        self.assertEqual([task["key"] for task in state["outcomes"]], ["ITEM-1", "SECOND"])
        self.assertEqual(read_config(self.root), cfg)

    def test_selected_batch_partial_completion_keeps_dependency_blocked(self):
        items = [{"id": "FIRST", "title": "First", "instructions": "Synthetic first", "after": []},
                 {"id": "SECOND", "title": "Second", "instructions": "Synthetic second", "after": ["FIRST"]}]
        started = json.loads(self.cli("batch", input=json.dumps(items).encode()).stdout)
        run = started["run"]
        evidence = self.root.parent / "evidence.md"
        evidence.write_text("Reviewed with one missing criterion")
        self.assertEqual(self.cli("verify", run).returncode, 0)
        self.assertEqual(self.cli("finish", run, "--reviewed", str(evidence), "--partial").returncode, 0)
        result = json.loads(self.cli("next", run).stdout)
        self.assertTrue(result["complete"])
        self.assertEqual(result["skipped"]["SECOND"], "needs FIRST")

    def test_selected_batch_checks_completion_against_current_definition(self):
        items = [{"id": "FIRST", "title": "First", "instructions": "Synthetic first", "after": []},
                 {"id": "SECOND", "title": "Second", "instructions": "Synthetic second", "after": ["FIRST"]},
                 {"id": "THIRD", "title": "Third", "instructions": "Synthetic third", "after": ["SECOND"]}]
        started = json.loads(self.cli("batch", input=json.dumps(items).encode()).stdout)
        run = started["run"]
        evidence = self.root.parent / "evidence.md"
        evidence.write_text("Reviewed")
        self.assertEqual(self.cli("verify", run).returncode, 0)
        self.assertEqual(self.cli("finish", run, "--reviewed", str(evidence)).returncode, 0)
        self.assertEqual(json.loads(self.cli("next", run).stdout)["ticket"]["key"], "SECOND")
        self.assertEqual(self.cli("verify", run).returncode, 0)
        self.assertEqual(self.cli("finish", run, "--reviewed", str(evidence)).returncode, 0)
        reviewed = self.run.store / "batches" / (run + ".json")
        entries = json.loads(reviewed.read_text())
        entries["FIRST"]["instructions"] = "Synthetic revision committed concurrently"
        reviewed.write_text(json.dumps(entries))
        result = json.loads(self.cli("next", run).stdout)
        self.assertTrue(result["complete"])
        self.assertEqual(result["skipped"]["THIRD"], "needs SECOND")

    def test_selected_batch_preview_checks_dependencies_and_identity(self):
        first = {"id": "FIRST", "title": "First fixture", "instructions": "Synthetic first", "after": []}
        second = {"id": "SECOND", "title": "Second fixture", "instructions": "Synthetic second",
                  "after": ["FIRST"]}
        missing = json.dumps([first, {**second, "after": ["UNKNOWN"]}]).encode()
        preview = json.loads(self.cli("batch", "--plan", input=missing).stdout)
        self.assertEqual(preview["next"], "FIRST")
        self.assertEqual(preview["unresolved"], ["UNKNOWN"])
        self.assertEqual(preview["skipped"]["SECOND"], "needs UNKNOWN")
        for payload, message in (
            ([{**first, "after": ["SECOND"]}, second], b"Circular dependency"),
            ([first, {**second, "id": "FIRST"}], b"Duplicate selected identity"),
        ):
            result = self.cli("batch", "--plan", input=json.dumps(payload).encode())
            self.assertEqual(result.returncode, 2)
            self.assertIn(message, result.stderr)
        self.assertFalse(self.run.store.exists())
        started = json.loads(self.cli("batch", input=json.dumps([first, second]).encode()).stdout)
        renamed = [{**first, "id": "OTHER"}, {**second, "after": ["OTHER"]}]
        result = self.cli("batch", "--resume", started["run"], "--plan",
                          input=json.dumps(renamed).encode())
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"Ambiguous selected item", result.stderr)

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
