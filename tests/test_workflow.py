import io
import json
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import IncompleteRead
from pathlib import Path
from threading import Event
from unittest.mock import patch
from urllib.error import HTTPError

PLUGIN = Path(__file__).resolve().parents[1] / "plugin"
sys.path.insert(0, str(PLUGIN))
from domestique import execute, options, parser
from engine import batch, usage, workspace
from engine.github import GitHub, update_body
from engine.jira import Jira, JiraError
from engine.project import configure, discover, doctor, git, read_config, validate
from engine.queue import Markdown, github_queue, graph, rows, select
from engine.run import Run
from engine.scorecard import NANOSECONDS
from engine.workspace import branches, worktrees

BACKLOG = """| Ticket | After | Outcome | References | Status |
|---|---|---|---|---|
| XX-01 | — | First change | A | open |
| XX-02 | 01 | Second change | | open |
| XX-03 | — | **Live.** Manual only | | open |
| XX-04 | — | Independent | | open |
"""


JIRA = {"site": "https://example.atlassian.net", "project": "DEMO", "order": "priority",
        "ready_statuses": ["1"], "accepted_statuses": ["2"], "dependency_type": "10000",
        "dependency_direction": "inwardIssue", "acceptance_field": "customfield_10001"}


def jira_issue(key, *, status="1", labels=(), after=(), **fields):
    links = [{"type": {"id": "10000"}, "inwardIssue": {"key": dependency}} for dependency in after]
    return {"key": key, "fields": {"status": {"id": status}, "summary": "Synthetic Jira issue",
                                   "labels": list(labels), "assignee": None, "issuelinks": links,
                                   **fields}}


def jira_api(pages=(), issues=None, responses=None):
    pages = iter(pages)
    issues = issues or {}
    data = {"myself": {"active": True, "accountId": "synthetic"},
            "issueLinkType/10000": {"id": "10000"},
            "mypermissions": {"permissions": {"BROWSE_PROJECTS": {"havePermission": True}}},
            "project/DEMO": {"key": "DEMO"}, "filter/123": {"id": "123"},
            "status": [{"id": "1"}, {"id": "2"}], "field": [{"id": "customfield_10001"}]}
    data.update(responses or {})

    def request(endpoint, **params):
        if endpoint == "search/jql":
            result = next(pages)
        elif endpoint.startswith("issue/"):
            result = issues[endpoint.split("/")[1]]
        else:
            result = data[endpoint]
        if isinstance(result, Exception):
            raise result
        return result

    return request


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

    def test_markdown_and_jira_status_exclusions_without_label_filters(self):
        backlog = BACKLOG.replace("| open |", "| blocked |", 1)
        backlog = backlog.replace("| Independent | | open |", "| Independent | | in progress |")
        self.assertEqual(select(rows(backlog), opts("--until-blocked"), set(), [])["eligible"], [])
        jira = Jira({"jira": JIRA, "manual_labels": [], "blocked_labels": []})
        items = [jira_issue("DEMO-1", status="1", labels=["topic"]), jira_issue("DEMO-2", status="3")]
        with patch.object(jira, "api", side_effect=jira_api([{"issues": items, "isLast": True}])):
            queue = jira.snapshot()
        self.assertEqual(select(queue, opts("--until-blocked"), set(), [])["eligible"], ["DEMO-1"])

    def test_worked_breakdown_resolves_prerequisites_for_markdown_and_github(self):
        example = (PLUGIN / "skills/work-breakdown/references/examples.md").read_text()
        source, proposal = example.split("\n## Tracker proposal\n", maxsplit=1)
        for private in ("PRIVATE-PLAN-TITLE", "PRIVATE-PLAN-LINK", "PRIVATE-PLAN-EXCERPT"):
            self.assertIn(private, source)
            self.assertNotIn(private, proposal)
        self.assertIn("Afternoon repair with count 0", proposal)
        self.assertIn("No sessions to export", proposal)
        self.assertIn("Deferred pending maintainer decision", proposal)

        prerequisites = ["EXPORT-01", "EXPORT-02"]
        downstream = "EXPORT-03"
        depends = re.search(r"^Depends on: #\d+, #\d+$", proposal, re.MULTILINE)
        self.assertIsNotNone(depends)
        for completed, expected in (
            ([], prerequisites),
            (prerequisites[:1], prerequisites[1:]),
            (prerequisites[1:], prerequisites[:1]),
            (prerequisites, [downstream]),
        ):
            tickets = graph(rows(proposal))
            closed_numbers = []
            issues = []
            for number, key in enumerate([*prerequisites, downstream], start=101):
                done = key in completed
                tickets[key].done = done
                issues.append(issue(number, title=f"[{key}] Synthetic export work",
                                    body=depends.group() if key == downstream else "",
                                    state="closed" if done else "open"))
                if done:
                    closed_numbers.append(number)
            github = github_queue({}, self.cfg, issues, [pull(number, True) for number in closed_numbers])
            for provider, queue in (("Markdown", tickets), ("GitHub", github)):
                with self.subTest(provider=provider, completed=completed):
                    self.assertEqual(queue[downstream].after, prerequisites)
                    selected = select(queue, opts("--until-blocked"), set(), [])
                    self.assertEqual(selected["eligible"], expected)
                    if completed != prerequisites:
                        missing = [key for key in prerequisites if key not in completed]
                        self.assertEqual(selected["skipped"][downstream], "needs " + ", ".join(missing))

    def test_merge_evidence(self):
        for state, prs, ready in [("open", [pull(1)], False), ("closed", [], False),
                                  ("closed", [pull(1, True)], True)]:
            queue = github_queue(rows(BACKLOG), self.cfg, [issue(1, state=state), issue(2)], prs)
            result = select(queue, opts("#2"), set(), [])
            self.assertEqual(bool(result["eligible"]), ready)
            if state == "open":
                self.assertEqual(result["after_merge"]["XX-02"], [pull(1)["html_url"]])

    def test_github_labels_do_not_change_eligibility_or_completion(self):
        def snapshot(backlog, state, pulls, labels):
            parent = issue(1, state=state, labels=[{"name": name} for name in labels])
            child = issue(2, body="Depends on: #1")
            return github_queue(rows(backlog) if backlog else {}, self.cfg, [parent, child], pulls)

        selection = opts("--until-blocked")
        for backlog in ("", BACKLOG.replace("— | First change", "— | Manual verification")):
            for state, pulls in (("open", []), ("open", [pull(1)]),
                                 ("closed", []), ("closed", [pull(1, True)])):
                plain = snapshot(backlog, state, pulls, [])
                self.assertEqual(plain["XX-01"].manual, bool(backlog))
                self.assertEqual(plain["XX-01"].done, state == "closed" and bool(pulls))
                for labels in (["manual"], ["blocked"], ["verified"], ["live-verification"],
                               ["manual", "blocked", "verified"]):
                    with self.subTest(backlog=bool(backlog), state=state, pulls=pulls, labels=labels):
                        labelled = snapshot(backlog, state, pulls, labels)
                        self.assertEqual(labelled, plain)
                        self.assertEqual(select(labelled, selection, set(), []),
                                         select(plain, selection, set(), []))

    def test_duplicate_github_issue_key(self):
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
        cfg = {**self.cfg, "backlog": "", "manual_labels": [], "blocked_labels": [],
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

    def test_publication_refuses_a_missing_or_replaced_pinned_pr(self):
        api = GitHub(None, self.cfg)
        expected = "https://example.org/pull/1"
        replacement = {"number": 2, "head": {"sha": "abc"}, "body": "text",
                       "html_url": "https://example.org/pull/2"}
        for found in (None, replacement):
            with self.subTest(found=found), patch.object(api, "lookup", return_value=found), \
                    patch.object(api, "api") as write:
                with self.assertRaisesRegex(ValueError, "Expected PR changed or disappeared"):
                    api.publish("branch", "abc", "title", "text", expected_pr=expected)
                write.assert_not_called()

        original = {**replacement, "number": 1, "html_url": expected, "body": ""}
        with patch.object(api, "lookup", side_effect=[original, replacement]), \
                patch.object(api, "api") as write:
            with self.assertRaisesRegex(ValueError, "PR could not be verified"):
                api.publish("branch", "abc", "title", "text", expected_pr=expected)
            self.assertEqual(write.call_args.args[0], "/pulls/1")
            self.assertEqual(write.call_count, 1)

    def test_reconcile_timeout(self):
        api = GitHub(None, self.cfg)
        found = {"head": {"sha": "abc"}, "body": "text", "html_url": "url"}
        with patch.object(api, "lookup", side_effect=[None, found, found]), \
                patch.object(api, "api", side_effect=ValueError("timeout")) as write:
            self.assertEqual(api.publish("branch", "abc", "title", "text"), "url")
            self.assertEqual(write.call_count, 1)


class JiraQueue(unittest.TestCase):
    def setUp(self):
        self.cfg = {"jira": JIRA, "manual_labels": ["manual"], "blocked_labels": ["blocked"]}
        self.jira = Jira(self.cfg)

    def test_pages_read_fresh_external_prerequisites_and_normalize_fields(self):
        adf = {"type": "doc", "content": [{"type": "paragraph", "content": [
            {"type": "text", "text": "Synthetic description",
             "marks": [{"type": "link", "attrs": {"href": "https://example.org/requirement"}}]}
        ]}]}
        dependent = jira_issue("DEMO-1", after=["OTHER-1"], description=adf,
                               customfield_10001="Synthetic acceptance")
        owned = jira_issue("DEMO-2", assignee={"accountId": "synthetic"})
        blocked = jira_issue("DEMO-3", labels=["blocked"])
        first = {"issues": [dependent], "isLast": False, "nextPageToken": "cursor"}
        last = {"issues": [owned, jira_issue("DEMO-4"), blocked], "isLast": True}
        prerequisite = jira_issue("OTHER-1", status="2", labels=["manual", "verified"])
        for reply, eligible in ((prerequisite, ["DEMO-1", "DEMO-4"]),
                                (jira_issue("OTHER-1", status="2", labels=["manual"]), ["DEMO-4"]),
                                (JiraError(403, "denied"), ["DEMO-4"])):
            with self.subTest(eligible=eligible):
                with patch.object(self.jira, "api", side_effect=jira_api(
                        [first, last], {"OTHER-1": reply})) as api:
                    tickets = self.jira.snapshot()
                calls = [call.kwargs for call in api.call_args_list if call.args[0] == "search/jql"]
                self.assertEqual(len(calls), 2)
                self.assertEqual(calls[1]["nextPageToken"], "cursor")
                self.assertIn("ORDER BY priority DESC, key ASC", calls[0]["jql"])
                self.assertEqual(select(tickets, opts("--until-blocked"), set(), [])["eligible"],
                                 eligible)
                self.assertIn("https://example.org/requirement", tickets["DEMO-1"].details)
                self.assertIn("Synthetic acceptance", tickets["DEMO-1"].details)
                self.assertEqual(tickets["DEMO-1"].url, "https://example.atlassian.net/browse/DEMO-1")

    def test_prerequisite_status_is_refreshed_before_unlocking(self):
        dependent = jira_issue("DEMO-1", after=["DEMO-2"])
        stale = jira_issue("DEMO-2", status="2")
        current = jira_issue("DEMO-2", status="1")
        page = {"issues": [dependent, stale], "isLast": True}
        with patch.object(self.jira, "api", side_effect=jira_api([page], {"DEMO-2": current})):
            tickets = self.jira.snapshot()
        self.assertEqual(select(tickets, opts("--until-blocked"), set(), [])["eligible"], ["DEMO-2"])

    def test_named_queue_rejects_cycles_and_unknown_dependency_end(self):
        issue = jira_issue("DEMO-1", after=["OTHER-1"])
        cycle = jira_issue("OTHER-1", after=["DEMO-1"])
        with patch.object(self.jira, "api", side_effect=jira_api(
                issues={"DEMO-1": issue, "OTHER-1": cycle})), \
                self.assertRaisesRegex(ValueError, "Circular dependency"):
            self.jira.snapshot(["DEMO-1"])
        issue["fields"]["issuelinks"][0]["inwardIssue"] = {}
        with patch.object(self.jira, "api", side_effect=jira_api(issues={"DEMO-1": issue})), \
                self.assertRaisesRegex(ValueError, "omitted a dependency key"):
            self.jira.snapshot(["DEMO-1"])

    def test_rejects_partial_duplicate_or_interrupted_pages(self):
        item = jira_issue("DEMO-1")
        first = {"issues": [item], "isLast": False, "nextPageToken": "cursor"}
        for reply, message in (
            ({"issues": [item], "isLast": True}, "Duplicate Jira issue"),
            ({"issues": [], "isLast": False, "nextPageToken": "cursor"}, "incomplete pagination"),
            ({"issues": [], "isLast": False}, "incomplete pagination"),
            (ValueError("interrupted"), "interrupted"),
        ):
            with self.subTest(message=message), \
                    patch.object(self.jira, "api", side_effect=jira_api([first, reply])), \
                    self.assertRaisesRegex(ValueError, message):
                self.jira.snapshot()

    def test_http_failures_do_not_return_credentials_or_error_payloads(self):
        for error, message in (
            (HTTPError("", 401, "", {}, io.BytesIO(b"raw response")), "authentication failed"),
            (HTTPError("", 403, "", {}, io.BytesIO()), "permission denied"),
            (HTTPError("", 429, "", {}, io.BytesIO()), "rate limit"),
            (TimeoutError(), "unavailable"),
            (IncompleteRead(b""), "interrupted"),
        ):
            with self.subTest(message=message):
                with patch.object(self.jira, "authorization", return_value="Basic synthetic"), \
                        patch.object(self.jira.opener, "open", side_effect=error) as request, \
                        self.assertRaisesRegex(ValueError, message) as raised:
                    self.jira.api("myself")
                self.assertNotRegex(str(raised.exception), "synthetic|raw response")
                self.assertEqual(request.call_args.args[0].get_method(), "GET")

    def test_empty_filter_and_stale_configuration(self):
        cfg = {**JIRA, "filter": "123"}
        del cfg["project"]
        jira = Jira({**self.cfg, "jira": cfg})
        with patch.object(jira, "api", side_effect=jira_api([{"issues": [], "isLast": True}])) as api:
            self.assertEqual(jira.snapshot(), {})
            self.assertIn("filter = 123", api.call_args.kwargs["jql"])
        with patch.object(jira, "api", side_effect=jira_api(responses={"status": [{"id": "1"}]})), \
                self.assertRaisesRegex(ValueError, "statuses are missing"):
            jira.snapshot()
        with patch("engine.jira.netrc.netrc", side_effect=FileNotFoundError), \
                self.assertRaisesRegex(ValueError, "Missing Jira email and API token"):
            jira.snapshot()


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
                         {"allow_drafts": True}, {"allow_ready_prs": True}, {"allow_ready_prs": "yes"},
                         {"checks": ["echo one"]}, {"extra": True}):
            with self.assertRaises(ValueError):
                validate(self.root, {**self.cfg, **override})

    def test_default_draft_configuration_and_overrides(self):
        for setting in ("draft", "ready", True, None):
            with self.subTest(setting=setting), self.assertRaisesRegex(ValueError, "default_delivery"):
                validate(self.root, {**self.cfg, "default_delivery": setting})
        git(self.root, "remote", "add", "origin", "https://github.com/demo/example.git")
        git(self.root, "update-ref", "refs/remotes/origin/main", "main")
        cfg = {**self.cfg, "repository": "demo/example", "allow_drafts": True,
               "allow_ready_prs": True, "default_delivery": "draft"}
        self.proposal.write_text(json.dumps(cfg))
        configure(self.root, self.proposal, True)

        def invoke(*args):
            return execute(parser().parse_args(args))

        with patch("domestique.Path.cwd", return_value=self.root), patch.object(GitHub, "check_repository"), \
                patch("engine.run.git", wraps=git) as run_git:
            self.assertIn("eligible", invoke("start", "--plan"))
            self.assertIn("estimate", invoke("start", "--estimate"))
            self.assertFalse(self.run.store.exists())
            local = invoke("start", "XX-01", "--local")
            self.assertFalse(local["draft"])
            self.assertFalse(local["ready"])
            run_git.assert_not_called()
            # Use the prepared tracking ref in place of an external fetch.
            run_git.side_effect = lambda root, *args: "" if args[0] == "fetch" else git(root, *args)
            default = invoke("start", "XX-04")
            self.assertTrue(default["draft"])
            self.assertFalse(default["ready"])
            self.assertTrue(invoke("context", default["run"])["draft"])
            with self.assertRaisesRegex(ValueError, "Delivery mode differs"):
                runner = Run(self.root, read_config(self.root))
                runner.load(default["run"])
                runner.finish("Reviewed", False, False)
            ready = invoke("start", "XX-01", "--resume", "--ready")
            self.assertFalse(ready["draft"])
            self.assertTrue(ready["ready"])

    def test_github_setup_and_rerun_ignore_legacy_filters(self):
        git(self.root, "remote", "add", "origin", "https://github.com/demo/example.git")
        (self.root / ".workflow/config.json").unlink()
        cfg = discover(self.root)["suggested"]
        self.assertEqual(cfg["provider"], "github")
        cfg["checks"] = self.cfg["checks"]
        self.proposal.write_text(json.dumps(cfg))
        self.assertEqual(configure(self.root, self.proposal, False), "configured")
        self.assertEqual((cfg["manual_labels"], cfg["blocked_labels"]), ([], []))
        issues = [issue(1, labels=[{"name": "needs-owner"}]),
                  issue(2, labels=[{"name": "on-hold"}]), issue(3, labels=[{"name": "topic"}]),
                  issue(4, assignees=[{"login": "example"}]), issue(5, body="Depends on: #1")]
        selection = opts("--until-blocked")
        queue = github_queue({}, cfg, issues, [])
        self.assertEqual(select(queue, selection, set(), [])["eligible"], ["XX-01", "XX-02", "XX-03"])

        custom = {**cfg, "manual_labels": ["needs-owner"], "blocked_labels": ["on-hold"]}
        self.proposal.write_text(json.dumps(custom))
        configure(self.root, self.proposal, True)
        saved = discover(self.root)["existing"]
        self.assertEqual(saved, custom)
        queue = github_queue({}, saved, issues, [])
        self.assertEqual(saved, read_config(self.root))
        result = select(queue, selection, set(), [])
        self.assertEqual(result["eligible"], ["XX-01", "XX-02", "XX-03"])
        self.assertEqual(result["skipped"]["XX-05"], "needs XX-01")
        self.assertIn("assigned", result["skipped"]["XX-04"])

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

    def test_starter_previews_match_ci_and_register_only_approved_guidance(self):
        setup = PLUGIN / "skills/setup-workflow"
        self.assertIn("](references/starter-standards.md)", (setup / "SKILL.md").read_text())
        examples = (setup / "references/starter-standards.md").read_text()
        previews = re.findall(r"^```markdown\n(.*?)^```", examples, re.MULTILINE | re.DOTALL)
        self.assertEqual(len(previews), 2)
        workflow = self.root / ".github/workflows/checks.yml"
        workflow.parent.mkdir(parents=True)
        starter = self.root / "docs/engineering-standards.md"
        original = read_config(self.root)
        cases = [[("test", ".", "python -m pytest -q tests", "tests/test_total.py")],
                 [("api", "api", "python -m pytest -q", "api/tests/test_total.py"),
                  ("importer", "importer", "python -m unittest discover -s tests", "importer/tests/test_row.py")]]
        for jobs, preview in zip(cases, previews):
            lines = ["name: Checks", "on: push", "jobs:"]
            for job, directory, command, test_path in jobs:
                lines.extend([f"  {job}:", "    runs-on: ubuntu-latest", "    steps:",
                              f"      - run: {command}", f"        working-directory: {directory}"])
                example_test = self.root / test_path
                example_test.parent.mkdir(exist_ok=True, parents=True)
                if directory == "importer":
                    example_test.write_text("import unittest\n\nclass RowTest(unittest.TestCase):\n"
                                            "    def test_row(self):\n        self.assertEqual(1, 1)\n")
                else:
                    example_test.write_text("def test_total():\n    assert sum([2, 3]) == 5\n")
                self.assertIn(f"`{job}` job", preview)
                self.assertIn(f"`{command}`", preview)
                if directory != ".":
                    rule = next(line for line in preview.splitlines() if f"In `{directory}/`" in line)
                    self.assertIn(command, rule)
                    self.assertIn(test_path, rule)
            workflow.write_text("\n".join(lines) + "\n")
            relative = str(workflow.relative_to(self.root))
            self.assertIn(relative, discover(self.root)["ci"])
            self.assertIn(relative, preview)
            self.assertFalse(starter.exists())
            self.assertEqual(read_config(self.root), original)
        starter.write_text(previews[1])
        approved = {**original, "documents": [*original["documents"], str(starter.relative_to(self.root))]}
        self.proposal.write_text(json.dumps(approved))
        configure(self.root, self.proposal, True)
        self.assertEqual(read_config(self.root), approved)
        self.assertEqual(starter.read_text(), previews[1])

    def seed_guidance_project(self):
        guide = self.root / "services/sync/docs/guide.md"
        guide.parent.mkdir(parents=True)
        guide.write_text("# Sync service\n\nUse descriptive read names and the fake client in tests.\n")
        template = self.root / "docs/decision-template.md"
        template.write_text("# Decision\n")
        (self.root / "AGENTS.md").write_text(
            "Read services/sync/docs/guide.md for sync. Use docs/decision-template.md for decisions.\n")
        inventory = self.root / "docs/guidance.md"
        inventory.write_text("# Guidance\n\nDeferred: which layer owns external reads?\n")
        return guide, template, inventory

    def test_guidance_inventory_preserves_preferences_on_setup_rerun(self):
        guide, template, inventory = self.seed_guidance_project()
        existing = guide.read_text()
        documents = [str(path.relative_to(self.root)) for path in (guide, template, inventory)]
        cfg = {**self.cfg, "documents": documents}
        self.proposal.write_text(json.dumps(cfg))
        self.assertEqual(configure(self.root, self.proposal, True), "configured")
        self.assertEqual(read_config(self.root), cfg)
        self.assertEqual(guide.read_text(), existing)

        rule = "The CLI delegates external reads to the sync adapter.\n"
        guide.write_text(existing + "\n" + rule)
        inventory.write_text("# Guidance\n\nSync I/O boundary: services/sync/docs/guide.md\n")
        self.assertEqual(configure(self.root, self.proposal, False), "unchanged")
        self.assertEqual(read_config(self.root), cfg)
        self.assertEqual(guide.read_text(), existing + "\n" + rule)
        self.assertEqual(template.read_text(), "# Decision\n")

    def test_optional_setup_walkthrough(self):
        example = PLUGIN / "skills/setup-workflow/references/setup-choices.md"
        entry = (example.parent.parent / "SKILL.md").read_text()
        self.assertIn("](references/setup-choices.md)", entry)
        guide = self.root / "docs/standards.md"
        guide.write_text("Use brackets for inventory totals.")
        backlog = self.root / "docs/backlog.md"
        backlog.write_text("| Ticket | After | Outcome |\n|---|---|---|\n| SEED-01 | — | Total the packets |\n")
        (self.root / "tests").mkdir()
        (self.root / "tests/test_stock.py").write_text("import unittest\n")
        (self.root / ".workflow/config.json").unlink()
        recommended = discover(self.root)["suggested"]
        self.assertEqual(recommended["documents"], ["docs/standards.md"])
        self.assertEqual(recommended["checks"], [["python3", "-m", "unittest", "discover", "-s", "tests"]])
        skipped = {**recommended, "provider": "none", "backlog": "", "documents": []}
        self.assertFalse(skipped["allow_drafts"])
        self.proposal.write_text(json.dumps(skipped))
        self.assertEqual(configure(self.root, self.proposal, False), "configured")
        self.assertEqual(json.loads(self.cli("doctor").stdout)["tickets"], 0)
        preview = self.cli("start", "--plan", "--task-stdin", input=b"Total the packets")
        self.assertTrue(json.loads(preview.stdout)["direct"])

        self.proposal.write_text(json.dumps(recommended))
        configure(self.root, self.proposal, True)
        saved = discover(self.root)["existing"]
        self.proposal.write_text(json.dumps(saved))
        self.assertEqual(configure(self.root, self.proposal, False), "unchanged")
        self.assertEqual(read_config(self.root), recommended)
        self.assertEqual(json.loads(self.cli("start", "--plan").stdout)["eligible"], ["SEED-01"])
        self.assertIn("SEED-01", example.read_text())

    def test_setup_both_modes_preview_upgrades_a_draft_only_project(self):
        git(self.root, "remote", "add", "origin", "https://github.com/demo/example.git")
        legacy = {**self.cfg, "repository": "demo/example", "allow_drafts": True}
        legacy.pop("allow_ready_prs")
        self.proposal.write_text(json.dumps(legacy))
        configure(self.root, self.proposal, True)
        existing = discover(self.root)["existing"]
        self.assertEqual(existing, legacy)
        example = (PLUGIN / "skills/setup-workflow/references/setup-choices.md").read_text()
        upgrade = example.split("## Upgrade a draft-only configuration")[1]
        both = json.loads(upgrade.split("```json\n")[1].split("```")[0])
        self.assertEqual(both, {"allow_drafts": True, "allow_ready_prs": True})
        self.proposal.write_text(json.dumps({**existing, **both}))
        self.assertEqual(read_config(self.root), legacy)
        configure(self.root, self.proposal, True)
        self.assertEqual(read_config(self.root), {**legacy, "allow_ready_prs": True})

    def test_doctor_reports_missing_nul_delimited_worktree_listing(self):
        with patch("engine.project.git", side_effect=ValueError("unknown switch z")) as run_git, \
                self.assertRaisesRegex(ValueError, r"worktree list --porcelain -z.*Git 2\.36 or newer"):
            doctor(self.root, self.cfg)
        run_git.assert_called_once_with(self.root, "worktree", "list", "--porcelain", "-z")
        self.assertEqual(worktrees(self.root), {"main": self.root})
        self.assertFalse(self.run.store.exists())

    @unittest.skipUnless(sys.platform != "win32", "requires POSIX executable permission bits")
    def test_doctor_checks_executable_paths_without_running_scripts(self):
        script = self.root / "check.sh"
        script.write_text("#!/bin/sh\ntouch doctor-ran\n")
        (self.root / "directory").mkdir()
        refs = git(self.root, "show-ref")
        registered = worktrees(self.root)
        for mode, command, success in (
            (0o644, ["./check.sh"], False),
            (0o755, ["./check.sh"], True),
            (0o644, ["sh", "./check.sh"], True),
            (0o644, ["./directory"], False),
            (0o644, ["./missing"], False),
        ):
            with self.subTest(mode=mode, command=command):
                script.chmod(mode)
                cfg = {**self.cfg, "checks": [command]}
                self.proposal.write_text(json.dumps(cfg))
                configure(self.root, self.proposal, True)
                before = git(self.root, "status", "--porcelain")
                result = self.cli("doctor")
                if success:
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertIn(command[0], json.loads(result.stdout)["tools"])
                else:
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertIn(command[0].encode(), result.stderr)
                self.assertEqual(git(self.root, "status", "--porcelain"), before)
                self.assertEqual(git(self.root, "show-ref"), refs)
                self.assertEqual(worktrees(self.root), registered)
                self.assertFalse((self.root / "doctor-ran").exists())
                self.assertFalse(self.run.store.exists())

    def test_doctor_remains_read_only_with_deferred_or_settled_guidance(self):
        name = "path with spaces and 'quotes'"
        if sys.platform != "win32":
            name += "\nand a newline"
        extra = self.root.parent / name
        git(self.root, "worktree", "add", "-b", "other", str(extra))
        registered = worktrees(self.root)
        self.assertEqual(registered["other"], extra)
        refs = git(self.root, "show-ref")
        guide, template, inventory = self.seed_guidance_project()
        service = guide.parent.parent
        (service / "cli.py").write_text("def list_rows(client):\n    return client.read_rows()\n")
        (service / "adapter.py").write_text("def read_rows(client):\n    return client.read_rows()\n")
        (self.root / self.cfg["backlog"]).write_text(
            "| Ticket | After | Outcome |\n|---|---|---|\n"
            "| SYNC-01 | — | Add a sync read |\n"
            "| UI-01 | — | Clarify a UI label |\n")
        billing_note = "Billing retry ownership: see the approved external guide (currently unavailable).\n"
        inventory.write_text(inventory.read_text() + "\n" + billing_note)
        docs = ["AGENTS.md", *(str(path.relative_to(self.root)) for path in (guide, template, inventory))]
        cfg = {**self.cfg, "documents": docs,
               "checks": [[sys.executable, "-c", "from pathlib import Path; Path('check-ran').touch()"]]}
        self.proposal.write_text(json.dumps(cfg))
        configure(self.root, self.proposal, True)
        files = [self.root / name for name in git(self.root, "ls-files", "--cached",
                                                 "--others", "--exclude-standard", "-z").split("\0") if name]
        previous_results = None
        for stage in ("deferred boundary", "settled boundary"):
            with self.subTest(stage=stage):
                if stage == "settled boundary":
                    guide.write_text(guide.read_text() +
                                     "\nNew or changed CLI reads go through the sync adapter. "
                                     "The existing direct call is legacy.\n")
                    inventory.write_text("# Guidance\n\nSync I/O boundary: services/sync/docs/guide.md\n\n"
                                         + billing_note)
                before = [file.read_bytes() for file in files]
                before_status = git(self.root, "status", "--porcelain=v1")
                results = []
                for args in (("discover",), ("doctor",), ("start", "--plan", "--until-blocked")):
                    result = self.cli(*args)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    results.append(json.loads(result.stdout))
                discovered, health, queue = results
                self.assertEqual(discovered["existing"]["documents"], docs)
                self.assertEqual(health["configured_checks"], 1)
                self.assertEqual(queue["eligible"], ["SYNC-01", "UI-01"])
                self.assertEqual([file.read_bytes() for file in files], before)
                self.assertEqual(git(self.root, "status", "--porcelain=v1"), before_status)
                self.assertFalse((self.root / "check-ran").exists())
                self.assertFalse(self.run.store.exists())
                self.assertEqual(worktrees(self.root), registered)
                self.assertEqual(git(self.root, "show-ref"), refs)
                if previous_results is not None:
                    self.assertEqual(results, previous_results)
                previous_results = results

    def test_usage_boundaries_replay_and_resume(self):
        receipt = {"host": "codex", "source": "thread-a", "checkpoint": "finish", "scope": "ticket",
                   "coverage": "inclusive", "model": "demo", "effort": "medium",
                   "tokens": {"input": 110, "cached_input": 15, "output": 20},
                   "baseline": {"input": 10, "cached_input": 5, "output": 10}}
        self.run.begin(opts("XX-01"))
        self.run.check()
        self.run.record_usage("XX-01", receipt)
        with self.assertRaises(ValueError):
            self.run.record_usage("XX-04", receipt)
        resumed = Run(self.root, self.cfg)
        resumed.begin(opts("XX-01", "--resume"))
        resumed.check()
        resumed.record_usage("XX-01", receipt)
        self.assertEqual(usage.actual(resumed.data["active"]), {})
        final = {**receipt, "checkpoint": "after-resume", "tokens": {**receipt["tokens"], "output": 30}}
        for reading in (final, final, {**final, "coverage": "worker", "source": "child"},
                        {**final, "scope": "session", "baseline": None}):
            if reading["scope"] == "session":
                reading.pop("baseline")
            resumed.record_usage("XX-01", reading)
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            resumed.record_usage("XX-01", {**final, "model": "other"})
        with self.assertRaises(ValueError):
            resumed.record_usage("XX-01", {**final, "prompt": "private"})
        with self.assertRaisesRegex(ValueError, "reset"):
            resumed.record_usage("XX-01", {**final, "baseline": {**final["tokens"], "input": 999}})
        allowance = {"host": "claude", "source": "weekly", "checkpoint": "a", "scope": "account",
                     "window_minutes": 10080, "observed_at": 1, "reset_at": 20, "remaining_percent": 32}
        resumed.record_usage("XX-01", allowance)
        resumed.finish("Synthetic acceptance", False, False)
        card = resumed.pick()["scorecard"]["usage"]
        self.assertEqual(card["batch_tokens"], 120)
        self.assertEqual(card["account_allowance"], [allowance])
        self.assertEqual(len(card["tickets"]["XX-01"]["observations"]), 4)
        samples = usage.history(resumed.store)
        self.assertEqual([r["total"] for r in samples], [120])
        options = opts("--estimate", "--allowance-json", json.dumps(allowance))
        self.assertIsNone(options["account_allowance"])
        with patch("domestique.time.time", return_value=10):
            self.assertEqual(opts("--estimate", "--allowance-json", json.dumps(allowance))["account_allowance"], allowance)

    def test_batch_usage_and_session_only_measurements(self):
        self.assertFalse(self.run.store.exists())
        entries = [{"title": "Docs", "instructions": "private text", "after": []}]
        plan = self.run.prepare_batch(entries, plan=True, updating=False, accept_active=False, estimate=True)
        self.assertEqual(plan["estimate"]["items"]["ITEM-1"]["profile"]["kind"], "documentation")
        self.assertNotIn("private text", json.dumps(plan))
        self.assertFalse(self.run.store.exists())
        reading = {"host": "claude", "source": "session", "checkpoint": "last",
                   "scope": "session", "coverage": "inclusive", "tokens": {"total": 900}}
        first = {"key": "A", "usage_observations": [reading]}
        last = {"key": "B"}
        self.assertIsNone(usage.summary([first, last])["batch_tokens"])
        usage.record(last, {**reading, "scope": "batch", "baseline": {"total": 400}})
        self.assertEqual(usage.summary([first, last])["batch_tokens"], 500)
        self.assertIsNone(usage.summary([last, first])["batch_tokens"])
        self.assertIsNone(usage.summary([first, last])["tickets"]["B"]["ticket_tokens"])

    def test_usage_estimate_preview_config_and_calibration(self):
        cfg = {**self.cfg, "usage": {"automatic_preview": True, "planned_model": "alpha",
                                     "reasoning_effort": "high", "eligible_models": ["beta"],
                                     "approval_tokens": 250}}
        runner = Run(self.root, validate(self.root, cfg))
        initial = runner.begin(opts("--until-blocked", "--estimate"))["estimate"]
        self.assertFalse(runner.store.exists())
        self.assertEqual(list(initial["items"]), ["XX-01", "XX-04"])
        self.assertIsNone(initial["token_range"])
        profile = initial["items"]["XX-01"]["profile"]
        for i, (model, tokens) in enumerate([("alpha", 90), ("alpha", 100), ("alpha", 150),
                                               ("beta", 18), ("beta", 20), ("beta", 23)]):
            path = runner.store / "metrics" / str(i) / "usage" / "result.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({"profile": profile, "accepted": True, "model": model,
                                        "effort": "high", "host": "claude", "total": tokens}))
        overview = runner.begin(opts("--until-blocked"))["estimate"]
        self.assertTrue(overview["approval_required"])
        self.assertEqual(overview["token_range"], [180, 300])
        self.assertEqual(overview["items"]["XX-01"]["recommended_model"], "beta")
        self.assertEqual(branches(self.root), {"main"})
        started = runner.begin(opts("--until-blocked", "--approve-estimate"))
        self.assertFalse(started["estimate"]["approval_required"])
        runner.check()
        runner.record_usage("XX-01", {"scope": "ticket", "coverage": "inclusive", "host": "claude",
                                      "checkpoint": "done", "source": "thread", "tokens": {"total": 111},
                                      "model": "alpha", "effort": "high"})
        runner.finish("Synthetic acceptance", False, False)
        runner.pick()
        runner.conclude("Synthetic deferral")
        actuals = runner.pick()["scorecard"]["usage"]
        self.assertTrue(actuals["tickets"]["XX-01"]["within_estimate"])
        self.assertIsNone(actuals["batch_tokens"])

    def test_plan(self):
        self.assertEqual(self.run.begin(opts("--plan"))["eligible"], ["XX-01"])
        self.assertFalse(self.run.store.exists())
        self.assertEqual(branches(self.root), {"main"})
        with self.assertRaises(ValueError):
            self.run.begin(opts("--draft"))

    def test_queue_scorecard_counts_retries_waits_and_blocked_items(self):
        times = [100, 110, 111, 120, 140, 150, 160, 170, 180, 190, 200]
        with patch("engine.scorecard.time_ns", side_effect=[time * NANOSECONDS for time in times]):
            first = self.run.begin(opts("--until-blocked"))
            with patch("engine.workspace.verify", return_value={"passed": False, "checks": []}):
                self.assertFalse(self.run.check()["passed"])
            self.run.wait("criteria")
            self.run.wait("data")
            resumed = Run(self.root, self.cfg)
            resumed.load(first["run"])
            self.assertTrue(resumed.check()["passed"])
            resumed.finish("Synthetic evidence", False, False)
            self.assertEqual(resumed.pick()["ticket"]["key"], "XX-04")
            self.assertTrue(resumed.check()["passed"])
            resumed.conclude("Synthetic deferral")
        completed = resumed.pick()
        card = completed["scorecard"]
        self.assertTrue(completed["complete"])
        self.assertEqual(completed["skipped"]["XX-02"], "needs XX-01")
        missing = {"observations": [], "ticket_tokens": None, "estimated_tokens": None, "within_estimate": None}
        self.assertEqual(card, {
            "usage": {"unit": "tokens", "tickets": {"XX-01": missing, "XX-04": missing},
                      "batch_tokens": None, "account_allowance": []},
            "started": 2, "delivered_local": 1, "drafts_published": 0, "ready_prs_published": 0,
            "ready_pr_states": {}, "skipped": 1, "pending": 1,
            "items_with_metrics": 2, "first_verification": {"passed": 1, "checked": 2},
            "verification_retries": 1, "clarification_waits": 1, "clarification_wait_seconds": 20,
            "median_seconds_to_verification": 35, "active_human_seconds": None, "draft_states": {},
            "draft_adoption": {"merged": 0, "open": 0, "closed_unmerged": 0, "unavailable": 0},
        })
        event_files = sorted(resumed.scorecard.root.glob("*/*.json"))
        self.assertEqual(len(event_files), len(times))
        for event in event_files:
            self.assertEqual(json.loads(event.read_text()).keys(), {"event", "at", "attempt"})
        self.assertEqual(resumed.pick()["scorecard"], card)
        self.assertNotIn("scorecard", self.run.begin(opts("--plan", "--until-blocked")))
        self.assertEqual(sorted(resumed.scorecard.root.glob("*/*.json")), event_files)

    def test_failed_retry_replaces_saved_passing_evidence(self):
        script = (
            "from pathlib import Path; "
            "value = Path('input').read_text(); print(value); raise SystemExit(value != 'pass')"
        )
        command = [sys.executable, "-c", script]
        self.cfg["checks"] = [command]
        started = self.run.begin(opts("XX-01"))
        path = Path(started["workspace"]["path"])
        (path / "input").write_text("pass")
        self.assertTrue(self.run.check()["passed"])
        (path / "input").write_text("Synthetic raw check log")
        self.assertFalse(self.run.check()["passed"])
        with self.assertRaisesRegex(ValueError, "Verify the current changes first"):
            self.run.finish("Reviewed", False, False)
        self.run.conclude("Synthetic failed check")

        record = self.run.store / "runs" / (started["run"] + ".json")
        content = record.read_text()
        outcome, = json.loads(content)["outcomes"]
        self.assertNotIn("fingerprint", outcome)
        self.assertNotIn("Synthetic raw check log", content)
        self.assertFalse(outcome["verification_passed"])
        self.assertEqual(outcome["results"], [{"command": command, "returncode": 1}])
        control = self.root.parent / "empty.json"
        control.write_text('{"outcomes": []}')
        compared = self.cli("compare-attempts", "--control", str(control), "--candidate", str(record))
        self.assertEqual(compared.returncode, 0, compared.stderr)
        evidence, = json.loads(compared.stdout)["tickets"]["XX-01"]["candidate"]["evidence"]
        self.assertIs(evidence["functional_check"], False)

    def test_interrupted_and_unavailable_retries_require_fresh_verification(self):
        self.cfg["checks"].append([sys.executable, "-c", "assert True"])
        started = self.run.begin(opts("XX-01"))
        path = Path(started["workspace"]["path"])
        (path / "input").write_text("First revision")
        self.assertTrue(self.run.check()["passed"])
        old = self.run.data["active"]["fingerprint"]
        (path / "input").write_text("New revision")
        record = self.run.store / "runs" / (started["run"] + ".json")
        actual_run = subprocess.run

        def command_runner(error):
            def run_command(args, **kwargs):
                if args == self.cfg["checks"][1]:
                    raise error
                return actual_run(args, **kwargs)
            return run_command

        with patch("engine.workspace.subprocess.run", side_effect=command_runner(KeyboardInterrupt())), \
                self.assertRaises(KeyboardInterrupt):
            self.run.check()
        active = json.loads(record.read_text())["active"]
        for field in ("fingerprint", "results", "verification_passed"):
            self.assertNotIn(field, active)
        with patch("engine.workspace.subprocess.run", side_effect=command_runner(FileNotFoundError("Synthetic launch failure"))):
            self.assertFalse(self.run.check()["passed"])
        content = record.read_text()
        active = json.loads(content)["active"]
        self.assertFalse(active["verification_passed"])
        self.assertEqual([check["returncode"] for check in active["results"]], [0, None])
        self.assertNotIn("Synthetic launch failure", content)
        self.assertNotIn("fingerprint", active)
        with self.assertRaisesRegex(ValueError, "Verify the current changes first"):
            self.run.finish("Reviewed", False, False)

        self.assertTrue(self.run.check()["passed"])
        outcome = self.run.finish("Reviewed", False, False)
        self.assertNotEqual(outcome["fingerprint"], old)
        self.assertTrue(outcome["verification_passed"])
        self.assertEqual([check["returncode"] for check in outcome["results"]], [0, 0])
        card = self.run.pick()["scorecard"]
        self.assertEqual(card["first_verification"], {"passed": 1, "checked": 1})
        self.assertEqual(card["verification_retries"], 3)

    def test_scorecard_keeps_interrupted_attempt_when_a_new_run_resumes(self):
        times = [100, 105, 110, 120, 130, 140]
        with patch("engine.scorecard.time_ns", side_effect=[time * NANOSECONDS for time in times]):
            started = self.run.begin(opts("XX-01"))
            task = started["workspace"]
            self.run.scorecard.record(task, "verify", "interrupted-attempt")
            resumed = Run(self.root, self.cfg)
            self.assertEqual(resumed.begin(opts("XX-01", "--resume"))["workspace"]["path"], task["path"])
            self.assertTrue(resumed.check()["passed"])
            resumed.finish("Synthetic evidence", False, False)
        card = resumed.pick()["scorecard"]
        self.assertEqual(card["started"], 1)
        self.assertEqual(card["delivered_local"], 1)
        self.assertEqual(card["first_verification"], {"passed": 0, "checked": 1})
        self.assertEqual(card["verification_retries"], 1)
        self.assertEqual(card["median_seconds_to_verification"], 30)

        next(resumed.scorecard.item_directory(task).glob("*.json")).write_text("unreadable synthetic event")
        corrupt = resumed.pick()["scorecard"]
        self.assertEqual(corrupt["delivered_local"], 1)
        self.assertIsNone(corrupt["first_verification"])
        self.assertIsNone(corrupt["median_seconds_to_verification"])

        git(self.root, "worktree", "remove", task["path"])
        git(self.root, "branch", "-d", task["branch"])
        restarted = Run(self.root, self.cfg)
        restarted.begin(opts("XX-01"))
        self.assertTrue(restarted.check()["passed"])
        restarted.finish("Synthetic fresh review", False, False)
        fresh = restarted.pick()["scorecard"]
        self.assertEqual(fresh["first_verification"], {"passed": 1, "checked": 1})
        self.assertEqual(fresh["verification_retries"], 0)

    def test_scorecard_reuses_pull_states_from_queue_reads(self):
        issues = [issue(number) for number in range(1, 5)]
        pulls = [pull(1, True), pull(2), {**pull(3), "state": "closed"}]
        provider = GitHub(self.root, {**self.cfg, "repository": "demo/example"})
        runner = Run(self.root, self.cfg, provider=provider)
        outcomes = [{"key": f"XX-0{number}", "branch": f"aw/xx-0{number}", "phase": "published",
                     "url": f"https://example.org/pull/{number}"} for number in range(1, 5)]
        runner.data = {"id": "f" * 32, "active": None, "outcomes": outcomes, "options": opts("--until-blocked"),
                       "attempted": [item["key"] for item in outcomes], "config": self.cfg}
        with patch.object(provider, "check_repository"), patch.object(provider, "pages",
                                                                       side_effect=[issues, pulls]) as pages:
            card = runner.pick()["scorecard"]
        self.assertEqual([call.args[0] for call in pages.call_args_list],
                         ["/issues?state=all&per_page=100", "/pulls?state=all&per_page=100"])
        self.assertEqual(card["drafts_published"], 4)
        self.assertEqual(card["draft_adoption"], {"merged": 1, "open": 1, "closed_unmerged": 1, "unavailable": 1})
        self.assertEqual(card["draft_states"], {"XX-01": "merged", "XX-02": "open",
                                                "XX-03": "closed_unmerged", "XX-04": "unavailable"})
        self.assertIsNone(card["first_verification"])
        self.assertIsNone(card["active_human_seconds"])

    def test_scorecard_storage_failure_does_not_stop_work(self):
        with patch("engine.scorecard.save", side_effect=PermissionError("metrics unavailable")):
            self.run.begin(opts("XX-01"))
            self.assertTrue(self.run.check()["passed"])
            self.run.finish("Synthetic evidence", False, False)
        card = self.run.pick()["scorecard"]
        self.assertEqual(card["delivered_local"], 1)
        self.assertEqual(card["items_with_metrics"], 0)
        self.assertIsNone(card["first_verification"])
        self.assertIsNone(card["clarification_wait_seconds"])

    def cli(self, *args, input=None):
        return subprocess.run([sys.executable, str(PLUGIN / "domestique.py"), *args],
                              cwd=self.root, input=input, capture_output=True, check=False)

    def test_implementation_routing_preserves_the_active_item_and_queue(self):
        started = self.run.begin(opts("--until-blocked"))
        run_id, task = started["run"], started["workspace"]
        command = ("route-implementation", run_id)
        before = self.cli("status", run_id).stdout
        role = Path(".codex/agents/domestique_implementation.toml")
        role_file = self.root / role
        role_file.parent.mkdir(parents=True)
        result = self.cli(*command, "--risk", "routine", "--worker-available")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("project implementation agent is unavailable", json.loads(result.stdout)["reason"])
        role_file.write_bytes((PLUGIN.parent / role).read_bytes())

        for flags, route, reason in (
            (("--risk", "routine", "--worker-available"), "worker", None),
            (("--risk", "high", "--worker-available"), "parent", "High-risk implementation"),
            (("--risk", "routine"), "parent", "host could not confirm"),
            (("--risk", "routine", "--worker-available", "--no-delegate"), "parent", "opted out"),
        ):
            with self.subTest(flags=flags):
                result = self.cli(*command, *flags)
                self.assertEqual(result.returncode, 0, result.stderr)
                decision = json.loads(result.stdout)
                self.assertEqual(decision["route"], route)
                self.assertEqual(decision["run"], run_id)
                self.assertEqual(decision["key"], task["key"])
                self.assertEqual(decision["workspace"], task["path"])
                self.assertEqual(decision["base"], task["base"])
                if reason:
                    self.assertIn(reason, decision["reason"])
                    self.assertNotIn("agent", decision)
                else:
                    self.assertEqual(decision["agent"], role.stem)
        self.assertEqual(self.cli("status", run_id).stdout, before)
        self.assertEqual(git(Path(task["path"]), "status", "--short"), "")

        self.assertEqual(self.cli("wait", run_id, "--need", "criteria").returncode, 0)
        result = self.cli(*command, "--risk", "routine", "--worker-available")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["route"], "parent")
        self.assertIn("current phase", json.loads(result.stdout)["reason"])

        record = self.run.store / "xx-01.json"
        newer = {**json.loads(record.read_text()), "run": "new-owner"}
        record.write_text(json.dumps(newer))
        result = self.cli(*command, "--risk", "routine", "--worker-available")
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"newer run has taken over", result.stderr)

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
        self.assertEqual(json.loads(self.cli("task", run).stdout), {"instructions": text})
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

    def test_direct_task_resume_uses_recorded_base(self):
        first = self.run.begin(opts("--task-stdin"), "Synthetic direct task")
        workspace = first["workspace"]
        path = Path(workspace["path"])
        (path / "change").write_text("keep this edit")
        git(self.root, "branch", "-m", "renamed-base")

        resumed = Run(self.root, self.cfg)
        resumed.load(first["run"])
        result = resumed.resume_task(False)

        self.assertEqual(result["workspace"]["base"], workspace["base"])
        self.assertEqual(result["workspace"]["path"], workspace["path"])
        self.assertEqual(result["ticket"]["key"], first["ticket"]["key"])
        self.assertEqual((path / "change").read_text(), "keep this edit")
        self.assertFalse(result["draft"])
        self.assertTrue(resumed.check()["passed"])

    def test_ready_requires_separate_authorization_in_legacy_projects(self):
        legacy = {key: value for key, value in self.cfg.items() if key != "allow_ready_prs"}
        self.assertEqual(validate(self.root, legacy), legacy)
        runner = Run(self.root, {**legacy, "allow_drafts": True})
        with self.assertRaisesRegex(ValueError, "Ready PRs disabled"):
            runner.begin(opts("--ready"))
        self.assertFalse(runner.store.exists())
        for flags in [("start", "--plan", "--ready"), ("start", "--draft", "--ready"),
                      ("resume-task", "run", "--draft", "--ready"),
                      ("finish", "run", "--reviewed", "file", "--draft", "--ready")]:
            self.assertEqual(self.cli(*flags).returncode, 2)
        with self.assertRaisesRegex(ValueError, "Stacked"):
            opts("XX-01", "XX-02", "--stacked", "--ready")

    def test_ready_publication_survives_reload_and_confirms_remote_state(self):
        backlog = self.root / "docs/backlog.md"
        backlog.write_text(BACKLOG.replace("First change", "First change fixes #900"))
        remote = self.root.parent / "ready.git"
        git(self.root, "init", "--bare", str(remote))
        git(self.root, "remote", "add", "origin", str(remote))
        git(self.root, "push", "origin", "main")
        cfg = {**self.cfg, "allow_ready_prs": True, "repository": "demo/example"}
        runner = Run(self.root, cfg)
        pulls = []
        branch = "aw/xx-01"

        def api(endpoint="", *args):
            if not endpoint:
                return json.dumps({"full_name": cfg["repository"], "default_branch": "main"})
            self.assertEqual(endpoint, "/pulls")
            fields = dict(arg.split("=", 1) for arg in args if "=" in arg)
            self.assertEqual((fields["draft"], fields["base"], fields["head"]), ("false", "main", branch))
            pulls.append({"state": "open", "draft": False, "base": {"ref": "main"},
                          "head": {"ref": branch, "sha": git(remote, "rev-parse", branch),
                                   "repo": {"full_name": cfg["repository"]}},
                          "html_url": "https://example.org/pull/1", "body": fields["body"]})
            raise ValueError("Lost create response")

        with patch.object(GitHub, "api", side_effect=api), patch.object(GitHub, "pages", return_value=pulls):
            started = runner.begin(opts("XX-01", "--ready"))
            runner = Run(self.root, cfg)
            runner.load(started["run"])
            self.assertTrue(runner.context()["ready"])
            path = Path(started["workspace"]["path"])
            (path / "change").write_text("Synthetic change")
            git(path, "add", "change")
            with self.assertRaisesRegex(ValueError, "Verify the current changes"):
                runner.finish("Reviewed", False, False, ready=True)
            self.assertTrue(runner.check()["passed"])
            for draft in (False, True):
                with self.assertRaisesRegex(ValueError, "Delivery mode differs"):
                    runner.finish("Reviewed", draft, False)
            self.assertEqual(git(remote, "branch", "--list", branch), "")
            result = runner.finish("Reviewed", False, False, ready=True)
            self.assertEqual(result["url"], pulls[0]["html_url"])
            self.assertEqual(git(remote, "log", "-1", "--format=%B", result["sha"]), "Implement XX-01")
            self.assertNotRegex(pulls[0]["body"], r"#900|Closes|Refs")
            self.assertEqual(len(pulls), 1)
            self.assertFalse(path.exists())
            card = runner.pick()["scorecard"]
            self.assertEqual((card["drafts_published"], card["ready_prs_published"]), (0, 1))
            self.assertEqual(card["ready_pr_states"], {"XX-01": "unavailable"})
            with self.assertRaisesRegex(ValueError, "Conflicting"):
                runner.delivery.lookup(branch, draft=True)
            pulls[0]["draft"] = True
            with self.assertRaisesRegex(ValueError, "Conflicting"):
                runner.delivery.lookup(branch, draft=False)

    def test_markdown_revision_updates_existing_draft_and_ready_prs(self):
        remote = self.root.parent / "markdown.git"
        git(self.root, "init", "--bare", str(remote))
        git(self.root, "remote", "add", "origin", str(remote))
        git(self.root, "push", "origin", "main")
        cfg = {**self.cfg, "allow_drafts": True, "allow_ready_prs": True, "repository": "demo/example"}
        pulls = []
        writes = []

        def pages(endpoint):
            return [{**p, "head": {**p["head"], "sha": git(remote, "rev-parse", p["head"]["ref"])}}
                    for p in pulls]

        def api(endpoint="", *args):
            if not endpoint:
                return json.dumps({"full_name": cfg["repository"], "default_branch": "main"})
            writes.append(endpoint)
            fields = dict(arg.split("=", 1) for arg in args if "=" in arg)
            if endpoint == "/pulls":
                number = len(pulls) + 1
                pulls.append({"number": number, "state": "open", "draft": fields["draft"] == "true",
                              "base": {"ref": fields["base"]},
                              "head": {"ref": fields["head"], "repo": {"full_name": cfg["repository"]}},
                              "html_url": f"https://example.org/pull/{number}", "body": fields["body"]})
            else:
                number = int(endpoint.rsplit("/", 1)[1])
                self.assertIn("PATCH", args)
                pulls[number - 1]["body"] = fields["body"]
            return "{}"

        with patch.object(GitHub, "api", side_effect=api), patch.object(GitHub, "pages", side_effect=pages):
            for ticket, flag, draft in (("XX-01", "--draft", True), ("XX-04", "--ready", False)):
                with self.subTest(flag=flag):
                    runner = Run(self.root, cfg)
                    first = runner.begin(opts(ticket, flag))["workspace"]
                    path = Path(first["path"])
                    branch = first["branch"]
                    (path / "change").write_text("Initial change")
                    if draft:
                        (path / "ignored").write_text("Keep this workspace")
                    git(path, "add", "change")
                    self.assertTrue(runner.check()["passed"])
                    original = runner.finish("Initial evidence", draft, False, ready=not draft)
                    self.assertEqual(path.exists(), draft)

                    pr = pulls[-1]
                    pr["body"] = "Reviewer note\n\n" + pr["body"]
                    known = list(pulls)
                    with self.assertRaisesRegex(ValueError, "Revision requires an existing open PR"):
                        pulls.pop()
                        runner.begin(opts(ticket, "--revise", flag))
                    pulls[:] = known
                    for changes in ({"state": "closed"}, {"base": {"ref": "release"}}, {"draft": not draft}):
                        with self.subTest(changes=changes):
                            pulls[-1] = {**pr, **changes}
                            with self.assertRaisesRegex(ValueError, "Conflicting PR state"):
                                runner.begin(opts(ticket, "--revise", flag))
                    pulls[-1] = pr
                    pulls.append({**pr, "html_url": "https://example.org/pull/999"})
                    with self.assertRaisesRegex(ValueError, "Conflicting PR state"):
                        runner.begin(opts(ticket, "--revise", flag))
                    pulls[:] = known
                    self.assertEqual(git(remote, "rev-parse", branch), original["sha"])
                    self.assertEqual(path.exists(), draft)

                    record = runner.store / (branch.split("/")[1] + ".json")
                    published_record = record.read_bytes()
                    replacement = {**pr, "number": 999, "html_url": "https://example.org/pull/999"}
                    pulls[-1] = replacement
                    with self.assertRaisesRegex(ValueError, "Different PR now owns ticket"):
                        runner.begin(opts(ticket, "--revise", flag))
                    self.assertEqual(record.read_bytes(), published_record)
                    self.assertEqual(git(remote, "rev-parse", branch), original["sha"])
                    self.assertEqual(path.exists(), draft)
                    pulls[-1] = pr

                    revised = runner.begin(opts(ticket, "--revise", flag))["workspace"]
                    self.assertEqual(revised["path"], str(path))
                    self.assertEqual(revised["start"], original["sha"])
                    (path / "change").write_text("Revised change")
                    git(path, "add", "change")
                    self.assertTrue(runner.check()["passed"])
                    url = pr["html_url"]
                    pr["html_url"] = "https://example.org/pull/999"
                    prior_writes = writes.copy()
                    pinned_record = record.read_bytes()
                    with self.assertRaisesRegex(ValueError, "Different PR now owns ticket"):
                        Run(self.root, cfg).begin(opts(ticket, "--revise", flag))
                    self.assertEqual(record.read_bytes(), pinned_record)
                    with self.assertRaisesRegex(ValueError, "Different PR now owns ticket"):
                        runner.finish("Revised evidence", draft, False, ready=not draft)
                    self.assertEqual(git(remote, "rev-parse", branch), original["sha"])
                    self.assertEqual(writes, prior_writes)
                    self.assertEqual(git(path, "show", ":change"), "Revised change")
                    pr["html_url"] = url

                    result = runner.finish("Revised evidence", draft, False, ready=not draft)
                    self.assertEqual(result["url"], original["url"])
                    self.assertEqual(git(remote, "rev-parse", branch), result["sha"])
                    self.assertEqual(git(remote, "rev-parse", result["sha"] + "^"), original["sha"])
                    self.assertIn("Reviewer note", pr["body"])
                    self.assertIn("Revised evidence", pr["body"])
                    self.assertNotIn("Initial evidence", pr["body"])
        self.assertEqual(writes, ["/pulls", "/pulls/1", "/pulls", "/pulls/2"])

    def test_markdown_revision_requires_configured_delivery(self):
        with self.assertRaisesRegex(ValueError, "Revision requires GitHub delivery"):
            self.run.begin(opts("XX-01", "--revise"))
        self.assertFalse(self.run.store.exists())

    def test_publication_refuses_tree_changes_and_preserves_local_work(self):
        remote = self.root.parent / "delivery.git"
        git(self.root, "init", "--bare", str(remote))
        git(self.root, "remote", "add", "origin", str(remote))
        git(self.root, "push", "origin", "main")
        cfg = {**self.cfg, "allow_ready_prs": True, "repository": "demo/example"}
        runner = Run(self.root, cfg)
        with patch.object(GitHub, "check_repository"), \
                patch.object(GitHub, "lookup", return_value=None) as lookup, \
                patch.object(GitHub, "publish") as publish, \
                patch("engine.workspace.cleanup") as cleanup:
            started = runner.begin(opts("XX-01", "--ready"))
            task = started["workspace"]
            path = Path(task["path"])
            change = path / "change"

            def stage(contents):
                change.write_text(contents)
                git(path, "add", "change")

            stage("Verified contents")
            change.write_text("Unstaged contents")
            with self.assertRaisesRegex(ValueError, "Inspect unstaged"):
                runner.check()
            stage("Verified contents")
            self.assertTrue(runner.check()["passed"])
            runner = Run(self.root, cfg)
            runner.load(started["run"])

            def refresh_lookup(branch, *, draft):
                stage("Newly staged contents")

            lookup.side_effect = refresh_lookup
            with self.assertRaisesRegex(ValueError, "Staged tree differs from verification"):
                runner.finish("Reviewed", False, False, ready=True)
            self.assertEqual(git(path, "rev-parse", "HEAD"), task["start"])
            self.assertEqual(git(path, "show", ":change"), "Newly staged contents")
            self.assertEqual(git(remote, "branch", "--list", task["branch"]), "")

            stage("Verified contents")
            lookup.side_effect = None

            def commit_with_changed_tree(root, *args, **kwargs):
                if args[0] == "commit":
                    stage("Different commit contents")
                return git(root, *args, **kwargs)

            with patch("engine.workspace.git", side_effect=commit_with_changed_tree), \
                    self.assertRaisesRegex(ValueError, "Commit tree differs from verification"):
                runner.finish("Reviewed", False, False, ready=True)
            self.assertNotEqual(git(path, "rev-parse", "HEAD"), task["start"])
            self.assertEqual(git(path, "show", "HEAD:change"), "Different commit contents")
            self.assertEqual(git(remote, "branch", "--list", task["branch"]), "")
            publish.assert_not_called()
            cleanup.assert_not_called()

    def test_direct_task_draft_uses_delivery_without_closing_reference(self):
        remote = self.root.parent / "direct.git"
        git(self.root, "init", "--bare", str(remote))
        git(self.root, "remote", "add", "origin", str(remote))
        git(self.root, "push", "origin", "main")
        with patch.object(GitHub, "check_repository"), patch.object(GitHub, "lookup", return_value=None), \
                patch.object(GitHub, "publish", return_value="https://example.org/pull/1") as publish, \
                patch("engine.workspace.cleanup", return_value="Dry-run cleanup"):
            runner = Run(self.root, self.no_backlog(drafts=True))
            first = runner.begin(opts("--item-stdin", "--draft"), "Private text: --draft #42",
                                 reference="Private tracker reference")
            path = Path(first["workspace"]["path"])
            (path / "change").write_text("hello")
            git(path, "add", "change")
            supporting = Path(runner.context(temporary=True)["path"])
            (supporting / "read.txt").write_text("Private supporting material")
            self.assertTrue(runner.check()["passed"])
            outcome = runner.finish("Reviewed", True, False)
        self.assertEqual(git(remote, "rev-parse", first["workspace"]["branch"]), outcome["sha"])
        self.assertEqual(publish.call_args.args[2], "Direct task")
        self.assertEqual(git(remote, "log", "-1", "--format=%B", outcome["sha"]), "Direct task")
        body = publish.call_args.args[3]
        self.assertIn("Reviewed", body)
        self.assertNotRegex(body, r"Private text|Private tracker reference|Private supporting material|#42|Closes|Refs")
        self.assertFalse(supporting.exists())

    def test_delegated_review_requirement_survives_resume_and_accepts_deferred_manual_check(self):
        run_id = self.run.begin(opts("XX-01"))["run"]
        role = Path(".codex/agents/domestique_implementation.toml")
        (self.root / role).parent.mkdir(parents=True)
        (self.root / role).write_bytes((PLUGIN.parent / role).read_bytes())
        result = self.cli("route-implementation", run_id, "--risk", "routine", "--worker-available", "--assign")
        self.assertEqual(json.loads(result.stdout)["route"], "worker")
        resumed = json.loads(self.cli("start", "XX-01", "--resume").stdout)
        current = resumed["run"]
        self.assertTrue(json.loads(self.cli("verify", current).stdout)["passed"])
        evidence = self.root.parent / "evidence.md"
        evidence.write_text("Manual confirmation pending before merge.")
        finish = ("finish", current, "--reviewed", str(evidence))
        self.assertIn(b"independent review notes", self.cli(*finish).stderr)
        notes = self.root.parent / "private.json"
        notes.write_text(json.dumps({
            "schema": 1, "basis": json.loads(self.cli("report", current, "--metadata").stdout)["basis"],
            "purpose": "Review the display", "approach": "Inspect the revised label", "fit": "Matches the spec",
            "criteria": [{"criterion": "Confirm display", "status": "unverified", "evidence": "Awaiting hardware"}],
            "review": {"findings": {}, "checks": [], "manual_checks": [
                {"name": "Inspect the display", "status": "pending", "evidence": "Confirm label before merge"}]},
        }))
        self.assertIn(b"partial", self.cli(*finish, "--review-notes", str(notes)).stderr)
        result = self.cli(*finish, "--review-notes", str(notes), "--partial")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["phase"], "local")

    def test_delegated_review_follows_power_record_into_unchanged_report(self):
        producer = "def record(actual, target):\n    return {'power': actual}\n"
        consumer = "def display(sample):\n    return str(sample['power']) + ' W'\n"
        (self.root / "samples.py").write_text(producer)
        (self.root / "report.py").write_text(consumer)
        git(self.root, "add", "samples.py", "report.py")
        git(self.root, "commit", "-m", "Synthetic report contract")
        remote = self.root.parent / "drafts.git"
        git(self.root, "init", "--bare", str(remote))
        git(self.root, "remote", "add", "origin", str(remote))
        git(self.root, "push", "origin", "main")
        cfg = self.no_backlog(drafts=True)
        with patch.object(GitHub, "check_repository"), patch.object(GitHub, "lookup", return_value=None), \
                patch.object(GitHub, "publish", return_value="https://example.org/pull/1") as publish:
            runner = Run(self.root, cfg)
            first = runner.begin(opts("--task-stdin", "--draft"), "Add target to measured power records")
            task = first["workspace"]
            worktree = Path(task["path"])
            role = self.root / ".codex/agents/domestique_implementation.toml"
            role.parent.mkdir(parents=True)
            role.write_bytes((PLUGIN.parent / role.relative_to(self.root)).read_bytes())
            route = runner.route_implementation("routine", True, False, assign=True)
            self.assertEqual(route["route"], "worker")
            check_report = ("from samples import record; from report import display; "
                            "assert display(record(0, 180)) == '0 W'")

            def review(field, value):
                (worktree / "samples.py").write_text(
                    f"def record(actual, target):\n    return {{{field!r}: {value}, 'target': target}}\n")
                git(worktree, "add", "samples.py")
                self.assertEqual(git(worktree, "diff", "--name-only", "HEAD"), "samples.py")
                superficial = (f"from samples import record; assert record(180, 180)[{field!r}] == 180; "
                               "assert record(0, 180)['target'] == 180")
                subprocess.run([sys.executable, "-B", "-c", superficial], cwd=worktree, check=True)
                self.assertTrue(runner.check()["passed"])
                result = subprocess.run([sys.executable, "-B", "-c", check_report], cwd=worktree,
                                        capture_output=True, check=False)
                if field != "power":
                    self.assertIn(b"KeyError: 'power'", result.stderr)
                elif value != "actual":
                    self.assertIn(b"AssertionError", result.stderr)
                status = "failed" if result.returncode else "passed"
                criterion_status = "unmet" if result.returncode else "met"
                basis = json.loads(self.cli("report", first["run"], "--metadata").stdout)["basis"]
                return {"schema": 1, "basis": basis, "purpose": "Display measured power",
                        "approach": "Pass a zero measurement and a nonzero target into the report",
                        "fit": "Keep the existing display working when adding target power",
                        "criteria": [{"criterion": "Display measured watts", "status": criterion_status,
                                      "evidence": "Expected 0 W"}],
                        "review": {"findings": {}, "manual_checks": [], "checks": [
                            {"name": "Existing report", "status": status, "evidence": "Expected 0 W"}]}}

            for field, value in (("power", "target"), ("watts", "actual")):
                with self.subTest(field=field, value=value):
                    notes = review(field, value)
                    self.assertEqual(notes["review"]["checks"][0]["status"], "failed")
                    with self.assertRaisesRegex(ValueError, "Fix first"):
                        runner.finish("Reviewed report", True, True, review_notes=notes)
                    publish.assert_not_called()
                    self.assertEqual(git(remote, "branch", "--list", task["branch"]), "")
            passing = review("power", "actual")
            with self.assertRaisesRegex(ValueError, "independent review notes"):
                runner.finish("Worker summary", True, False)
            with self.assertRaisesRegex(ValueError, "do not match"):
                runner.finish("Old review", True, False, review_notes=notes)
            self.assertEqual(passing["review"]["checks"][0]["status"], "passed")
            published = runner.finish("Zero measured watts displayed", True, False, review_notes=passing)
            publish.assert_called_once()
            self.assertEqual(git(remote, "rev-parse", task["branch"]), published["sha"])
            self.assertNotIn("nonzero target", publish.call_args.args[3])

    def test_jira_config_local_preview_batch_and_resume(self):
        cfg = {**self.cfg, "provider": "jira", "jira": JIRA, "backlog": ""}
        validate(self.root, cfg)
        for overrides in ({"site": "https://example.org"}, {"filter": "1"},
                          {"accepted_statuses": ["1"]}, {"password": "synthetic"}):
            with self.assertRaises(ValueError):
                validate(self.root, {**cfg, "jira": {**JIRA, **overrides}})
        first, second = jira_issue("DEMO-1"), jira_issue("DEMO-2")
        page = {"issues": [first, second], "isLast": True}
        runner = Run(self.root, cfg)
        with patch.object(Jira, "api", side_effect=jira_api([page] * 4,
                                                           {"DEMO-1": first})):
            self.assertEqual(runner.begin(opts("--plan", "--next"))["eligible"], ["DEMO-1"])
            self.assertFalse(runner.store.exists())
            started = runner.begin(opts("--count", "2"))
            path = Path(started["workspace"]["path"])
            (path / "change").write_text("retain local edit")
            self.assertTrue(runner.check()["passed"])
            self.assertEqual(runner.finish("Reviewed", False, False)["phase"], "local")
            self.assertEqual(runner.pick()["ticket"]["key"], "DEMO-2")
            runner.conclude("deferred")
            self.assertTrue(runner.pick()["complete"])
            resumed = runner.begin(opts("DEMO-1", "--resume"))
        self.assertEqual(resumed["workspace"]["path"], str(path))
        self.assertEqual((path / "change").read_text(), "retain local edit")
        with patch.object(Jira, "api", side_effect=AssertionError("direct task read Jira")):
            direct = runner.begin(opts("--task-stdin"), "Synthetic direct task")
        self.assertEqual(direct["ticket"]["title"], "Direct task")

    def test_jira_draft_links_issue_and_revises_existing_pr(self):
        remote = self.root.parent / "jira-delivery.git"
        git(self.root, "init", "--bare", str(remote))
        git(self.root, "remote", "add", "origin", str(remote))
        git(self.root, "push", "origin", "main")
        cfg = {**self.cfg, "provider": "jira", "jira": JIRA, "backlog": "", "allow_drafts": True}
        issue = jira_issue("DEMO-1", summary="Synthetic Jira issue fixes #900")
        url = "https://example.org/pull/1"
        with patch.object(Jira, "api", side_effect=jira_api(issues={"DEMO-1": issue})), \
                patch.object(GitHub, "check_repository"), patch.object(GitHub, "lookup") as lookup, \
                patch.object(GitHub, "publish", return_value=url) as publish, \
                patch("engine.workspace.cleanup", return_value="Retained for test"):
            lookup.return_value = None
            runner = Run(self.root, cfg)
            first = runner.begin(opts("DEMO-1", "--draft"))
            path = Path(first["workspace"]["path"])
            (path / "change").write_text("initial")
            git(path, "add", "change")
            self.assertTrue(runner.check()["passed"])
            published = runner.finish("Reviewed", True, False)
            self.assertIn("[DEMO-1](https://example.atlassian.net/browse/DEMO-1)",
                          publish.call_args.args[3])
            self.assertEqual(publish.call_args.args[2], "DEMO-1")
            self.assertEqual(git(remote, "log", "-1", "--format=%B", published["sha"]), "Implement DEMO-1")
            self.assertNotRegex(publish.call_args.args[3], "Closes|Refs|Synthetic Jira issue")
            lookup.return_value = {"head": {"sha": published["sha"]}, "html_url": url}
            revised = runner.begin(opts("DEMO-1", "--revise", "--draft"))
            self.assertEqual(revised["workspace"]["path"], str(path))
            (path / "change").write_text("revised")
            git(path, "add", "change")
            self.assertTrue(runner.check()["passed"])
            lookup.return_value["html_url"] = "https://example.org/pull/2"
            with self.assertRaisesRegex(ValueError, "Different PR now owns ticket"):
                runner.finish("Revised", True, False)
            lookup.return_value["html_url"] = url
            successor = runner.finish("Revised", True, False)
            self.assertEqual(publish.call_args.kwargs["expected_pr"], url)
            self.assertEqual(git(remote, "rev-parse", first["workspace"]["branch"]), successor["sha"])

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
        report_args = ("report", first["run"], "--metadata")
        self.assertEqual(self.cli(*report_args).returncode, 2)
        self.assertEqual(json.loads(self.cli(*report_args, "--ticket", "XX-01").stdout)["ticket"],
                         "XX-01")
        self.assertEqual(git(path, "status", "--short"), "?? change")
        self.assertEqual((self.root / "mine").read_text(), "untouched")
        self.assertEqual(git(self.root, "branch", "--show-current"), "main")

    def test_batch_context_reloads_guidance_for_the_current_item_only(self):
        documents = {
            "AGENTS.md": "Common repository rules.",
            "docs/guidance.md": "| Source | Applies to |\n|---|---|\n"
                                "| docs/sync.md | sync |\n| docs/ui.md | UI |\n"
                                "| docs/release.md | release |\n| docs/decision.md | decisions |\n",
            "docs/sync.md": "New sync reads go through the adapter.",
            "docs/ui.md": "Use the existing label mapping.",
            "docs/release.md": "Synthetic release guide.",
            "docs/decision.md": "Synthetic decision template.",
        }
        for name, contents in documents.items():
            (self.root / name).write_text(contents)
        cfg = {**self.no_backlog(), "documents": list(documents)}
        self.proposal.write_text(json.dumps(cfg))
        configure(self.root, self.proposal, True)
        git(self.root, "add", "AGENTS.md", "docs")
        git(self.root, "commit", "-m", "Synthetic common and service guides")

        items = [{"id": "SYNC", "title": "Sync example", "instructions": "First ticket's synthetic example",
                  "after": []},
                 {"id": "UI", "title": "UI label", "instructions": "Change a label", "after": []}]
        started = self.cli("batch", input=json.dumps(items).encode())
        self.assertEqual(started.returncode, 0, started.stderr)
        run = json.loads(started.stdout)["run"]
        workspaces = []
        opened = []
        for key, scope in (("SYNC", "sync"), ("UI", "ui")):
            result = self.cli("context", run)
            self.assertEqual(result.returncode, 0, result.stderr)
            state = json.loads(result.stdout)
            self.assertEqual(state["workspace"]["key"], key)
            self.assertEqual(state["documents"], list(documents))
            path = Path(state["workspace"]["path"])
            workspaces.append(path)
            # Emulate the host's scoped reads from the approved guidance inventory.
            for name in ("AGENTS.md", "docs/guidance.md", f"docs/{scope}.md"):
                self.assertEqual((path / name).read_text(), documents[name])
                opened.append((key, name))

            instructions = self.cli("batch-item", run)
            self.assertIn(items[len(workspaces) - 1]["instructions"].encode(), instructions.stdout)
            transient = Path(json.loads(self.cli("context", run, "--temporary").stdout)["path"])
            self.assertEqual(stat.S_IMODE(transient.stat().st_mode), 0o700)
            (transient / "support.txt").write_text(f"{key} ephemeral material")
            (path / "change").write_text(f"{key} local edit")
            if key == "SYNC":
                self.assertEqual(self.cli("wait", run, "--need", "data").returncode, 0)
                resumed = json.loads(self.cli("context", run).stdout)
                self.assertEqual(resumed["workspace"]["path"], str(path))
                self.assertEqual(resumed["workspace"]["need"], "data")
                self.assertNotIn("SYNC ephemeral material", json.dumps(resumed))
                self.assertEqual(self.cli("context", run, "--discard").returncode, 0)
                self.assertFalse(transient.exists())
                transient = Path(json.loads(self.cli("context", run, "--temporary").stdout)["path"])
                (transient / "resumed.txt").write_text("A freshly read synthetic example")
                self.assertEqual((path / "change").read_text(), "SYNC local edit")
                self.assertEqual(self.cli("verify", run).returncode, 0)
                evidence = self.root.parent / "evidence.md"
                evidence.write_text("Reviewed sync outcome")
                self.assertEqual(self.cli("finish", run, "--reviewed", str(evidence)).returncode, 0)
                self.assertFalse(transient.exists())
                following = self.cli("next", run)
                self.assertEqual(following.returncode, 0, following.stderr)
                self.assertNotIn(b"First ticket's synthetic example", following.stdout)
            else:
                self.assertNotIn(b"First ticket's synthetic example", instructions.stdout)
                self.assertNotIn(b"Reviewed sync outcome", result.stdout)
                self.assertEqual(self.cli("skip", run, "--reason", "Synthetic deferral").returncode, 0)
                self.assertFalse(transient.exists())
        self.assertEqual(opened, [
            ("SYNC", "AGENTS.md"), ("SYNC", "docs/guidance.md"), ("SYNC", "docs/sync.md"),
            ("UI", "AGENTS.md"), ("UI", "docs/guidance.md"), ("UI", "docs/ui.md"),
        ])
        self.assertNotEqual(*workspaces)
        self.assertEqual((workspaces[0] / "change").read_text(), "SYNC local edit")
        self.assertIn(b"Reviewed sync outcome", self.cli("status", run).stdout)
        self.assertIn(b"First ticket's synthetic example", self.cli("batch-item", run, "--id", "SYNC").stdout)

    def test_resume_retires_supporting_copies_when_access_changes(self):
        # Model an authorized source and the scope of its separately approved repository rule.
        restricted = {"title": "Synthetic restricted title", "url": "https://example.invalid/private-guide",
                      "detail": "Synthetic private fixture detail"}
        authorized = {"Alice"}

        def read_restricted(user):
            if user not in authorized:
                raise PermissionError("The sync fixture detail needs an approved source")
            return restricted

        guide = self.root / "docs/sync.md"
        rule = "New sync reads go through the adapter."
        guide.write_text(rule)
        config = {**self.cfg, "documents": ["docs/sync.md"]}
        self.proposal.write_text(json.dumps(config))
        configure(self.root, self.proposal, True)
        git(self.root, "add", "docs/sync.md")
        git(self.root, "commit", "-m", "Approve a shareable synthetic rule")
        alice = json.loads(self.cli("start", "XX-01").stdout)
        first_run = alice["run"]
        workspace = Path(alice["workspace"]["path"])
        transient = Path(json.loads(self.cli("context", first_run, "--temporary").stdout)["path"])
        (transient / "source.json").write_text(json.dumps(read_restricted("Alice")))
        (workspace / "change").write_text("Preserve this edit")

        bob = json.loads(self.cli("start", "XX-04").stdout)
        self.assertEqual((Path(bob["workspace"]["path"]) / "docs/sync.md").read_text(), rule)
        with self.assertRaisesRegex(PermissionError, "sync fixture detail"):
            read_restricted("Bob")
        shared = [self.proposal.read_text(), json.dumps(bob),
                  self.cli("context", bob["run"]).stdout.decode()]
        self.assertEqual(self.cli("verify", bob["run"]).returncode, 0)
        evidence = self.root.parent / "approved-evidence.md"
        evidence.write_text("Checked adapter delegation using the repository guidance.")
        outcome = self.cli("finish", bob["run"], "--reviewed", str(evidence))
        self.assertEqual(outcome.returncode, 0, outcome.stderr)
        shared.append(outcome.stdout.decode())
        for secret in restricted.values():
            self.assertTrue(all(secret not in text for text in shared))

        authorized.remove("Alice")
        resumed = self.cli("start", "XX-01", "--resume")
        self.assertEqual(resumed.returncode, 0, resumed.stderr)
        self.assertEqual(json.loads(resumed.stdout)["workspace"]["path"], str(workspace))
        self.assertFalse(transient.exists())
        with self.assertRaisesRegex(PermissionError, "sync fixture detail"):
            read_restricted("Alice")
        self.assertEqual((workspace / "change").read_text(), "Preserve this edit")
        self.assertIn(b"newer run has taken over", self.cli("context", first_run).stderr)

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
        transient = Path(json.loads(self.cli("context", run, "--temporary").stdout)["path"])
        (transient / "prior-scope.txt").write_text("Synthetic context for the prior scope")
        revised = json.dumps([second, third]).encode()
        review = json.loads(self.cli("batch", "--resume", run, "--plan", input=revised).stdout)
        self.assertEqual(review["changes"]["SECOND"], ["instructions"])
        self.assertTrue(review["active_changed"])
        self.assertEqual(review["skipped"]["THIRD"], "needs SECOND")
        self.assertEqual(self.cli("batch", "--resume", run, input=revised).returncode, 2)
        self.assertTrue(transient.exists())
        update = self.cli("batch", "--resume", run, "--accept-active-changes", input=revised)
        self.assertEqual(update.returncode, 0, update.stderr)
        self.assertFalse(transient.exists())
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

    def test_selected_batch_removal_requires_confirmation_and_preserves_work(self):
        accepted = {"id": "ACCEPTED", "title": "Prior work", "instructions": "Synthetic prior", "after": []}
        first = {"id": "FIRST", "title": "First", "instructions": "Synthetic first", "after": []}
        second = {"id": "SECOND", "title": "Independent", "instructions": "Synthetic second", "after": ["ACCEPTED"]}
        dependent = {"id": "DEPENDENT", "title": "Dependent", "instructions": "Synthetic dependent", "after": ["FIRST"]}

        def payload(*items):
            return json.dumps(items).encode()

        started = json.loads(self.cli("batch", input=payload(accepted, first, second, dependent)).stdout)
        run = started["run"]
        evidence = self.root.parent / "evidence.md"
        evidence.write_text("Reviewed")
        finish = ("finish", run, "--reviewed", str(evidence))
        revise = ("batch", "--resume", run)
        self.assertEqual(self.cli("verify", run).returncode, 0)
        self.assertEqual(self.cli(*finish).returncode, 0)
        active = json.loads(self.cli("next", run).stdout)["workspace"]
        self.assertEqual(active["key"], "FIRST")
        path = Path(active["path"])
        (path / "change").write_text("Preserve this edit")
        self.assertEqual(self.cli("verify", run).returncode, 0)
        batch_file = self.run.store / "batches" / (run + ".json")
        reviewed_before = batch_file.read_bytes()
        status_before = self.cli("status", run).stdout
        refs_before = git(self.root, "show-ref")

        preview = json.loads(self.cli(*revise, "--plan", input=payload(second)).stdout)
        self.assertTrue(preview["active_changed"])
        self.assertEqual(preview["changes"]["FIRST"], ["selected"])
        self.assertEqual(preview["order"], ["SECOND"])
        blocked = self.cli(*revise, input=payload(second))
        self.assertEqual(blocked.returncode, 2, blocked.stderr)
        self.assertIn(b"Review and accept the changed active item", blocked.stderr)
        self.assertEqual(batch_file.read_bytes(), reviewed_before)
        self.assertEqual(self.cli("status", run).stdout, status_before)
        self.assertEqual(git(self.root, "show-ref"), refs_before)

        applied = self.cli(*revise, "--accept-active-changes", input=payload(second))
        self.assertEqual(applied.returncode, 0, applied.stderr)
        for command in (finish, ("verify", run)):
            blocked = self.cli(*command)
            self.assertEqual(blocked.returncode, 2, blocked.stderr)
            self.assertIn(b"FIRST was removed", blocked.stderr)
            self.assertIn(b"Use skip to continue", blocked.stderr)
        restored = self.cli(*revise, "--accept-active-changes", input=payload(first, second, dependent))
        self.assertEqual(restored.returncode, 0, restored.stderr)
        self.assertIn(b"Verify the current selected item", self.cli(*finish).stderr)

        applied = self.cli(*revise, "--accept-active-changes", input=payload(second, dependent))
        self.assertEqual(applied.returncode, 0, applied.stderr)
        skipped = self.cli("skip", run, "--reason", "Removed from reviewed list")
        self.assertEqual(skipped.returncode, 0, skipped.stderr)
        self.assertEqual((path / "change").read_text(), "Preserve this edit")
        self.assertEqual(json.loads(self.cli("next", run).stdout)["ticket"]["key"], "SECOND")
        self.assertEqual(self.cli("verify", run).returncode, 0)
        self.assertEqual(self.cli(*finish).returncode, 0)
        completed = json.loads(self.cli("next", run).stdout)
        self.assertEqual(completed["skipped"]["DEPENDENT"], "needs FIRST")
        self.assertEqual([(item["key"], item["phase"]) for item in completed["outcomes"]],
                         [("ACCEPTED", "local"), ("FIRST", "skipped"), ("SECOND", "local")])

    def batch_removal_fixture(self):
        first = {"id": "FIRST", "title": "First", "instructions": "Synthetic first", "after": []}
        second = {"id": "SECOND", "title": "Second", "instructions": "Synthetic second", "after": []}
        selected = json.dumps([first, second]).encode()
        remaining = json.dumps([second]).encode()
        started = self.cli("batch", input=selected)
        self.assertEqual(started.returncode, 0, started.stderr)
        run = json.loads(started.stdout)["run"]
        self.run.load(run)
        return run, selected, remaining

    def test_selected_batch_restoring_legacy_omission_requires_verification(self):
        run, selected, _ = self.batch_removal_fixture()
        self.assertTrue(self.run.check()["passed"])
        source = self.run.selected_batch()
        entries = source.entries()
        # Older versions persisted the omission while retaining the active verification.
        entries["FIRST"]["selected"] = False
        source.path.write_text(json.dumps(entries), encoding="utf-8")

        restored = self.cli("batch", "--resume", run, "--accept-active-changes", input=selected)
        self.assertEqual(restored.returncode, 0, restored.stderr)
        with self.assertRaisesRegex(ValueError, "Verify the current selected item"):
            self.run.finish("Reviewed", False, False)
        self.assertTrue(self.run.check()["passed"])
        self.assertEqual(self.run.finish("Reviewed", False, False)["phase"], "local")

    def test_selected_batch_removal_supersedes_verification_even_after_restoration(self):
        run, selected, remaining = self.batch_removal_fixture()
        verify = workspace.verify

        def revise_during_verification(*args):
            for payload in (remaining, selected):
                revised = self.cli("batch", "--resume", run, "--accept-active-changes", input=payload)
                self.assertEqual(revised.returncode, 0, revised.stderr)
            return verify(*args)

        paused_verify = patch.object(workspace, "verify", side_effect=revise_during_verification)
        with paused_verify, self.assertRaisesRegex(ValueError, "Verification was superseded"):
            self.run.check()
        with self.assertRaisesRegex(ValueError, "Verify the current selected item"):
            self.run.finish("Reviewed", False, False)
        self.assertTrue(self.run.check()["passed"])
        self.assertEqual(self.run.finish("Reviewed", False, False)["phase"], "local")

    def test_selected_batch_cannot_be_removed_during_finish(self):
        run, _, remaining = self.batch_removal_fixture()
        self.assertTrue(self.run.check()["passed"])
        read_revision = batch.SelectedBatch.revision

        def read_then_attempt_removal(source, key):
            revision = read_revision(source, key)
            blocked = self.cli("batch", "--resume", run, "--accept-active-changes", input=remaining)
            self.assertEqual(blocked.returncode, 2, blocked.stderr)
            self.assertIn(b"Cannot lock", blocked.stderr)
            self.assertTrue(source.entries()["FIRST"]["selected"])
            return revision

        with patch.object(batch.SelectedBatch, "revision", autospec=True,
                          side_effect=read_then_attempt_removal):
            self.assertEqual(self.run.finish("Reviewed", False, False)["phase"], "local")
        revised = self.cli("batch", "--resume", run, input=remaining)
        self.assertEqual(revised.returncode, 0, revised.stderr)
        state = json.loads(self.cli("status", run).stdout)
        self.assertEqual([(item["key"], item["phase"]) for item in state["outcomes"]], [("FIRST", "local")])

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
        self.assertEqual(result["scorecard"]["started"], 1)
        self.assertEqual(result["scorecard"]["delivered_local"], 1)
        self.assertEqual(result["scorecard"]["pending"], 1)
        self.assertEqual(result["scorecard"]["first_verification"], {"passed": 1, "checked": 1})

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

    def test_fully_blocked_selected_batch_returns_a_resumable_run_id(self):
        first = {"id": "FIRST", "title": "First fixture", "instructions": "Synthetic first", "after": []}
        second = {"id": "SECOND", "title": "Second fixture", "instructions": "Synthetic second",
                  "after": ["FIRST"]}
        incomplete = json.dumps([second]).encode()
        planned = self.cli("batch", "--plan", input=incomplete)
        self.assertEqual(planned.returncode, 0, planned.stderr)
        preview = json.loads(planned.stdout)
        self.assertIsNone(preview["run"])
        self.assertEqual(preview["skipped"]["SECOND"], "needs FIRST")
        self.assertFalse(self.run.store.exists())
        self.assertEqual(set(worktrees(self.root)), {"main"})

        started = self.cli("batch", input=incomplete)
        self.assertEqual(started.returncode, 0, started.stderr)
        blocked = json.loads(started.stdout)
        run = blocked["run"]
        self.assertRegex(run, r"^[0-9a-f]{32}$")
        self.assertTrue(blocked["complete"])
        self.assertEqual(blocked["eligible"], [])
        self.assertEqual(blocked["outcomes"], [])
        self.assertEqual(blocked["skipped"]["SECOND"], "needs FIRST")
        self.assertEqual(blocked["scorecard"]["started"], 0)
        self.assertEqual(set(worktrees(self.root)), {"main"})

        result = self.cli("status", run)
        self.assertEqual(result.returncode, 0, result.stderr)
        status = json.loads(result.stdout)
        self.assertEqual(status["id"], run)
        self.assertEqual(status["attempted"], [])
        self.assertIsNone(status["active"])
        revised = self.cli("batch", "--resume", run, input=json.dumps([first, second]).encode())
        self.assertEqual(revised.returncode, 0, revised.stderr)
        self.assertEqual(json.loads(revised.stdout)["next"], "FIRST")
        self.assertEqual(set(worktrees(self.root)), {"main"})
        following = self.cli("next", run)
        self.assertEqual(following.returncode, 0, following.stderr)
        item = json.loads(following.stdout)
        self.assertEqual(item["run"], run)
        self.assertEqual(item["ticket"]["key"], "FIRST")
        self.assertTrue(Path(item["workspace"]["path"]).is_dir())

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

    def test_selected_item_uses_direct_workflow_in_a_github_project(self):
        git(self.root, "remote", "add", "origin", "https://github.com/demo/example.git")
        cfg = {**self.cfg, "provider": "github", "repository": "demo/example", "backlog": ""}
        self.proposal.write_text(json.dumps(cfg))
        configure(self.root, self.proposal, True)
        item = {"instructions": "Synthetic connector instructions. Literal --draft #42.",
                "reference": "Other tracker DEMO-42", "blockers": []}
        payload = json.dumps(item).encode()
        preview = self.cli("start", "--item-stdin", "--plan", input=payload)
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertFalse(self.run.store.exists())
        started = self.cli("start", "--item-stdin", input=payload)
        self.assertEqual(started.returncode, 0, started.stderr)
        first = json.loads(started.stdout)
        self.assertFalse(first["draft"])
        status = self.cli("status", first["run"])
        for field in ("instructions", "reference"):
            self.assertNotIn(item[field].encode(), started.stdout)
            self.assertNotIn(item[field].encode(), status.stdout)
        task = json.loads(self.cli("task", first["run"]).stdout)
        self.assertEqual(task, {"instructions": item["instructions"], "reference": item["reference"]})
        self.assertEqual(read_config(self.root), cfg)

    def test_selected_file_and_approved_paste_work_offline(self):
        self.proposal.write_text(json.dumps(self.no_backlog()))
        configure(self.root, self.proposal, True)
        git(self.root, "remote", "add", "origin", str(self.root.parent / "unavailable.git"))
        source = self.root.parent / "selected.md"
        source.write_text("Synthetic file. See https://example.org/fixture and --item link text.")
        for instructions, reference in ((source.read_text(), "Synthetic selected.md"),
                                        ("Synthetic approved paste", "User-supplied source summary")):
            with self.subTest(reference=reference):
                payload = json.dumps({"instructions": instructions, "reference": reference,
                                      "blockers": []}).encode()
                first = json.loads(self.cli("start", "--item-stdin", input=payload).stdout)
                path = Path(first["workspace"]["path"])
                (path / "change").write_text("retain this edit")
                resumed = json.loads(self.cli("resume-task", first["run"]).stdout)
                self.assertEqual(resumed["workspace"]["path"], str(path))
                self.assertEqual((path / "change").read_text(), "retain this edit")
                self.assertFalse(resumed["draft"])
                task = json.loads(self.cli("task", resumed["run"]).stdout)
                self.assertEqual(task, {"instructions": instructions, "reference": reference})
                self.assertEqual(self.cli("verify", resumed["run"]).returncode, 0)

    def test_selected_item_rejects_blockers_and_incompatible_flags(self):
        item = {"instructions": "Synthetic instructions", "reference": "Synthetic item",
                "blockers": ["Private prerequisite detail"]}
        result = self.cli("start", "--item-stdin", input=json.dumps(item).encode())
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"unresolved prerequisite", result.stderr)
        self.assertNotIn(b"Private prerequisite detail", result.stderr)
        item["blockers"] = []
        for flags in (("--task-stdin",), ("--until-blocked",), ("--count", "2"), ("#1",)):
            blocked = self.cli("start", "--item-stdin", *flags, input=json.dumps(item).encode())
            self.assertEqual(blocked.returncode, 2)
        invalid = self.cli("start", "--item-stdin", input=b"private malformed source")
        self.assertEqual(invalid.returncode, 2)
        self.assertNotIn(b"private malformed source", invalid.stderr)
        self.assertFalse(self.run.store.exists())

    def test_resume_requires_original_github_issue_and_repository(self):
        remote = self.root.parent / "queue.git"
        git(self.root, "init", "--bare", str(remote))
        git(self.root, "remote", "add", "origin", str(remote))
        git(self.root, "push", "origin", "main")
        cfg = {**self.cfg, "provider": "github", "repository": "demo/example"}
        number = 11

        def snapshot():
            tickets = Markdown(self.root, self.cfg).snapshot()
            tickets["XX-01"].number = number
            return tickets

        with patch.object(GitHub, "snapshot", side_effect=snapshot):
            original = Run(self.root, cfg)
            started = original.begin(opts("#11"))
            path = Path(started["workspace"]["path"])
            (path / "change").write_text("Keep the original edit")
            material = Path(original.context(temporary=True)["path"])
            (material / "copy").write_text("Synthetic reference")
            record = original.store / "xx-01.json"
            before = record.read_bytes()
            number = 22
            with self.assertRaisesRegex(ValueError, "Recorded ticket identity differs"):
                Run(self.root, cfg).begin(opts("#22", "--resume"))
            number = 11
            with self.assertRaisesRegex(ValueError, "Recorded ticket source differs"):
                Run(self.root, {**cfg, "repository": "demo/other"}).begin(opts("#11", "--resume"))
            with self.assertRaisesRegex(ValueError, "Recorded ticket source differs"):
                Run(self.root, self.cfg).begin(opts("XX-01", "--resume"))
            owner = original.store / "runs" / (started["run"] + ".json")
            saved = owner.read_bytes()
            owner.unlink()
            with self.assertRaisesRegex(ValueError, "Cannot establish.*Inspect retained branch aw/xx-01"):
                Run(self.root, cfg).begin(opts("#11", "--resume"))
            owner.write_bytes(saved)
            self.assertEqual(record.read_bytes(), before)
            self.assertEqual((path / "change").read_text(), "Keep the original edit")
            self.assertEqual((material / "copy").read_text(), "Synthetic reference")
            self.assertEqual(original.context()["run"], started["run"])

            resumed = Run(self.root, {**cfg, "repository": "Demo/Example"}).begin(opts("#11", "--resume"))
            self.assertEqual(resumed["workspace"]["path"], str(path))
            self.assertEqual(resumed["workspace"]["number"], 11)
            self.assertEqual((path / "change").read_text(), "Keep the original edit")
            self.assertFalse(material.exists())

    def test_resume_requires_original_jira_site(self):
        cfg = {**self.cfg, "provider": "jira", "jira": JIRA, "backlog": ""}
        issue = jira_issue("DEMO-1")
        with patch.object(Jira, "api", side_effect=jira_api(issues={"DEMO-1": issue})):
            original = Run(self.root, cfg)
            started = original.begin(opts("DEMO-1"))
            path = Path(started["workspace"]["path"])
            (path / "change").write_text("Keep the original edit")
            changed = {**cfg, "jira": {**JIRA, "site": "https://other.atlassian.net"}}
            with self.assertRaisesRegex(ValueError, "Recorded ticket source differs"):
                Run(self.root, changed).begin(opts("DEMO-1", "--resume"))
        self.assertEqual(original.context()["run"], started["run"])
        self.assertEqual((path / "change").read_text(), "Keep the original edit")

    def test_resumed_worktree_rejects_an_outdated_verification_result(self):
        started = self.run.begin(opts("XX-01"))
        task = started["workspace"]
        path = Path(task["path"])
        (path / "change").write_text("Preserve this edit")
        entered, release = Event(), Event()
        verify = workspace.verify

        def paused_verify(*args):
            entered.set()
            if not release.wait(20):
                raise RuntimeError("Verification was not released")
            return verify(*args)

        with patch.object(workspace, "verify", side_effect=paused_verify), ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.run.check)
            try:
                self.assertTrue(entered.wait(20))
                successor = self.cli("start", "XX-01", "--resume")
                self.assertEqual(successor.returncode, 0, successor.stderr)
                new_run = json.loads(successor.stdout)["run"]
            finally:
                release.set()
            with self.assertRaisesRegex(ValueError, "A newer run has taken over"):
                future.result(timeout=20)

        prior_status = json.loads(self.cli("status", started["run"]).stdout)
        self.assertEqual(prior_status["active"]["phase"], "working")
        current = self.cli("context", new_run)
        self.assertEqual(current.returncode, 0, current.stderr)
        self.assertEqual(json.loads(current.stdout)["workspace"]["phase"], "working")
        self.assertEqual((path / "change").read_text(), "Preserve this edit")
        verified = self.cli("verify", new_run)
        self.assertEqual(verified.returncode, 0, verified.stderr)

    def test_resume_cannot_take_ownership_during_delivery(self):
        remote = self.root.parent / "delivery.git"
        git(self.root, "init", "--bare", str(remote))
        git(self.root, "remote", "add", "origin", str(remote))
        git(self.root, "push", "origin", "main")
        cfg = {**self.cfg, "allow_drafts": True, "repository": "demo/example"}
        runner = Run(self.root, cfg)
        entered, release = Event(), Event()

        def paused_lookup(branch, *, draft):
            entered.set()
            if not release.wait(20):
                raise RuntimeError("Delivery was not released")
            raise ValueError("Synthetic interrupted lookup")

        with patch.object(GitHub, "check_repository"), \
                patch.object(GitHub, "lookup", side_effect=paused_lookup), \
                patch.object(GitHub, "publish") as publish, \
                patch.object(workspace, "cleanup") as cleanup, ThreadPoolExecutor(1) as pool:
            started = runner.begin(opts("XX-01", "--draft"))
            task = started["workspace"]
            path = Path(task["path"])
            (path / "change").write_text("Preserve this staged edit")
            git(path, "add", "change")
            self.assertTrue(runner.check()["passed"])
            future = pool.submit(runner.finish, "Reviewed", True, False)
            try:
                self.assertTrue(entered.wait(20))
                blocked = self.cli("start", "XX-01", "--resume")
                self.assertEqual(blocked.returncode, 2, blocked.stderr)
                self.assertIn(b"another operation may be in progress", blocked.stderr)
                independent = self.cli("start", "XX-04")
                self.assertEqual(independent.returncode, 0, independent.stderr)
            finally:
                release.set()
            with self.assertRaisesRegex(ValueError, "Synthetic interrupted lookup"):
                future.result(timeout=20)
            successor = self.cli("start", "XX-01", "--resume")
            self.assertEqual(successor.returncode, 0, successor.stderr)
            with self.assertRaisesRegex(ValueError, "A newer run has taken over"):
                runner.finish("Reviewed", True, False)
            self.assertEqual(git(path, "show", ":change"), "Preserve this staged edit")
            self.assertEqual(git(remote, "branch", "--list", task["branch"]), "")
            publish.assert_not_called()
            cleanup.assert_not_called()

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

    def publish(self, ignored=False, *, partial=False):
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
                tickets["XX-01"].title = "Synthetic change fixes #900"
                return tickets

            def lookup(self, branch, *, draft=True):
                return self.pr

            def publish(self, branch, sha, title, body, *, draft=True, expected_pr=None):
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
        outcome = runner.finish("Reviewed", True, partial)
        self.assertEqual(re.findall(r"(?:Closes|Refs) #\d+", fake.pr["body"]),
                         ["Refs #15" if partial else "Closes #15"])
        self.assertNotIn("#900", fake.pr["body"])
        self.assertEqual(git(remote, "rev-parse", "aw/xx-01"), outcome["sha"])
        self.assertEqual(git(remote, "log", "-1", "--format=%B", outcome["sha"]), "Implement #15")
        self.assertEqual(path.exists(), ignored)
        self.assertEqual("aw/xx-01" in worktrees(self.root), ignored)
        self.assertIn("aw/xx-01", branches(self.root))
        facts = json.loads(self.cli("report", "#15", "--metadata").stdout)
        self.assertEqual(facts["basis"]["head"], outcome["sha"])
        self.assertEqual(facts["pull_request"], fake.pr["html_url"])
        self.assertEqual(facts["commit_count"], 1)

    def test_stack_rechecks_published_parent_identity_and_external_prerequisites(self):
        remote = self.root.parent / "stack.git"
        git(self.root, "init", "--bare", str(remote))
        git(self.root, "remote", "add", "origin", str(remote))
        git(self.root, "push", "origin", "main")
        cfg = {**self.cfg, "provider": "github", "backlog": "", "allow_drafts": True,
               "repository": "demo/example"}
        runner = Run(self.root, cfg)
        parent = issue(1)
        child = issue(2, body="Depends on: XX-01")
        external = issue(3)
        issues = [parent, child, external]
        drafts = []

        def pages(endpoint):
            if endpoint.startswith("/issues?"):
                return issues
            return [*drafts, pull(3, merged=True)]

        def api(adapter, endpoint="", *args):
            if not endpoint:
                return json.dumps({"full_name": cfg["repository"], "default_branch": "main"})
            self.assertEqual(endpoint, "/pulls")
            fields = dict(arg.split("=", 1) for arg in args if "=" in arg)
            branch = fields["head"]
            self.assertNotIn(branch, [draft["head"]["ref"] for draft in drafts])
            drafts.append({"number": len(drafts) + 10, "html_url": f"https://example.org/pull/{branch}",
                           "state": "open", "draft": True, "merged_at": None, "base": {"ref": fields["base"]},
                           "head": {"ref": branch, "sha": git(remote, "rev-parse", branch),
                                    "repo": {"full_name": cfg["repository"]}}, "body": fields["body"]})
            return "{}"

        with patch.object(GitHub, "api", api), patch.object(GitHub, "pages", side_effect=pages):
            started = runner.begin(opts("#1", "#2", "--stacked", "--draft"))
            path = Path(started["workspace"]["path"])
            (path / "parent").write_text("Parent change")
            git(path, "add", "parent")
            self.assertTrue(runner.check()["passed"])
            published = runner.finish("Parent reviewed", True, False)

            parent["body"] = "Depends on: #3"
            with self.assertRaisesRegex(ValueError, "Stack parent XX-01 needs completed prerequisite XX-03"):
                runner.pick()
            self.assertNotIn("aw/xx-02", worktrees(self.root))
            self.assertIsNone(runner.data["active"])
            self.assertEqual(len(drafts), 1)

            external["state"] = "closed"
            renamed = issue(4, title="[XX-01] Replacement issue")
            issues[0] = renamed
            with self.assertRaisesRegex(ValueError, "Stack parent XX-01 is missing or its ticket identity changed"):
                runner.pick()
            issues.remove(renamed)
            child["body"] = ""
            with self.assertRaisesRegex(ValueError, "Stack parent XX-01 is missing or its ticket identity changed"):
                runner.pick()
            issues.insert(0, parent)
            child["body"] = "Depends on: XX-01"

            child_work = runner.pick()["workspace"]
            path = Path(child_work["path"])
            (path / "child").write_text("Preserve this change")
            git(path, "add", "child")
            self.assertTrue(runner.check()["passed"])
            external["state"] = "open"
            with self.assertRaisesRegex(ValueError, "Stack parent XX-01 needs completed prerequisite XX-03"):
                runner.finish("Child reviewed", True, False)
            self.assertEqual(git(path, "rev-parse", "HEAD"), published["sha"])
            self.assertEqual(git(path, "show", ":child"), "Preserve this change")
            self.assertEqual(git(remote, "branch", "--list", "aw/xx-02"), "")
            self.assertEqual(len(drafts), 1)

            external["state"] = "closed"
            finished = runner.finish("Child reviewed", True, False)
            self.assertEqual(git(remote, "rev-parse", finished["sha"] + "^"), published["sha"])
            self.assertEqual([draft["head"]["ref"] for draft in drafts], ["aw/xx-01", "aw/xx-02"])
            self.assertEqual(drafts[0]["html_url"], published["url"])

    def test_github_branch_collision_blocks_plans_work_and_stack_before_pr_matching(self):
        remote = self.root.parent / "queue.git"
        git(self.root, "init", "--bare", str(remote))
        git(self.root, "remote", "add", "origin", str(remote))
        git(self.root, "push", "origin", "main")
        cfg = {**self.cfg, "provider": "github", "backlog": "", "repository": "demo/example",
               "allow_drafts": True}
        runner = Run(self.root, cfg)
        issues = [issue(1, title="Unkeyed ticket", state="closed"),
                  issue(2, title="[ISSUE-1] Keyed ticket", state="closed"),
                  issue(3, body="Depends on: #1, #2")]
        merged = {**pull(1, True), "body": "",
                  "head": {"ref": "aw/issue-1", "repo": {"full_name": cfg["repository"]}}}

        def pages(endpoint):
            return issues if endpoint.startswith("/issues?") else [merged]

        with patch.object(GitHub, "check_repository"), patch.object(GitHub, "pages", side_effect=pages), \
                patch("engine.queue.matches_pull") as match, patch.object(GitHub, "publish") as publish:
            for flags in (("#3", "--plan"), ("#3",), ("#1", "#2", "--stacked", "--plan"),
                          ("#1", "#2", "--stacked", "--draft")):
                with self.subTest(flags=flags), self.assertRaisesRegex(
                    ValueError, r"Branch collision for aw/issue-1: #1 and ISSUE-1"
                ):
                    runner.begin(opts(*flags))
            match.assert_not_called()
            publish.assert_not_called()
        self.assertFalse(runner.store.exists())
        self.assertEqual(set(worktrees(self.root)), {"main"})
        self.assertEqual(git(remote, "branch", "--list", "aw/*"), "")

    def test_unambiguous_github_branches_still_resolve_in_plans_and_resumes(self):
        remote = self.root.parent / "queue.git"
        git(self.root, "init", "--bare", str(remote))
        git(self.root, "remote", "add", "origin", str(remote))
        git(self.root, "push", "origin", "main")
        cfg = {**self.cfg, "provider": "github", "backlog": "", "repository": "demo/example"}
        issues = [issue(1, title="Unkeyed ticket"), issue(2, title="[ISSUE-2] Keyed ticket")]

        def pages(endpoint):
            return issues if endpoint.startswith("/issues?") else []

        with patch.object(GitHub, "check_repository"), patch.object(GitHub, "pages", side_effect=pages):
            runner = Run(self.root, cfg)
            plan = runner.begin(opts("#1", "#2", "--stacked", "--plan"))
            self.assertEqual([entry["head"] for entry in plan["stack"]], ["aw/issue-1", "aw/issue-2"])
            for number, key in (("#1", "#1"), ("#2", "ISSUE-2")):
                original = runner.begin(opts(number))["workspace"]
                resumed = runner.begin(opts(key, "--resume"))["workspace"]
                self.assertEqual(original["key"], key)
                self.assertEqual(resumed["branch"], original["branch"])
                self.assertEqual(resumed["path"], original["path"])

    def test_stacked_drafts_are_incremental_and_interrupted_publication_is_idempotent(self):
        (self.root / "docs/backlog.md").write_text(
            "| Ticket | After | Outcome |\n|---|---|---|\n| XX-01 | — | First |\n"
            "| XX-02 | 01 | Second |\n| XX-03 | 02 | Third |\n")
        git(self.root, "commit", "-am", "Three dependent changes")
        initial = git(self.root, "rev-parse", "HEAD")
        remote = self.root.parent / "stack.git"
        git(self.root, "init", "--bare", str(remote))
        git(self.root, "remote", "add", "origin", str(remote))
        git(self.root, "push", "origin", "main")
        cfg = {**self.cfg, "provider": "github", "allow_drafts": True, "repository": "demo/example"}
        ids = ("XX-01", "XX-02", "XX-03")
        local = Markdown(self.root, self.cfg)

        def snapshot():
            tickets = local.snapshot()
            for number, key in enumerate(ids, start=15):
                tickets[key].number = number
                tickets[key].title += " resolves #900"
            return tickets

        provider = GitHub(self.root, cfg)
        mock_snapshot = patch.object(provider, "snapshot", side_effect=snapshot)
        mock_snapshot.start()
        self.addCleanup(mock_snapshot.stop)
        runner = Run(self.root, cfg, provider)
        expected_bases = ["main", "aw/xx-01", "aw/xx-02"]
        heads = [f"aw/{key.lower()}" for key in ids]
        plan = runner.begin(opts(*ids, "--stacked", "--plan"))
        self.assertEqual([e["base"] for e in plan["stack"]], expected_bases)
        self.assertEqual([e["head"] for e in plan["stack"]], heads)
        self.assertFalse(runner.store.exists())
        self.assertEqual(branches(self.root), {"main"})
        bad = runner.begin(opts("XX-02", "XX-01", "--stacked", "--plan"))
        self.assertIn("needs XX-01", bad["stack"][0]["blocked"])
        for flags in ((*ids, "--stacked"), ("--until-blocked", "--stacked", "--draft")):
            with self.assertRaises(ValueError):
                opts(*flags)
        with self.assertRaisesRegex(ValueError, "Drafts disabled"):
            self.run.begin(opts(*ids, "--stacked", "--draft"))

        pulls = {}
        created = []
        def api(adapter, path="", *args):
            if not path:
                return json.dumps({"full_name": cfg["repository"], "default_branch": "main"})
            self.assertEqual(path, "/pulls")
            fields = dict(arg.split("=", 1) for arg in args if "=" in arg)
            branch = fields["head"]
            self.assertNotIn(branch, pulls)
            self.assertEqual(fields["draft"], "true")
            number = len(pulls) + 1
            pulls[branch] = {"number": number, "html_url": f"https://example.org/pull/{number}",
                             "state": "open", "draft": True, "base": {"ref": fields["base"]},
                             "head": {"ref": branch, "sha": git(remote, "rev-parse", branch),
                                      "repo": {"full_name": cfg["repository"]}}, "body": fields["body"]}
            created.append(branch)
            if number == 2:
                raise RuntimeError("Lost publication response")
            return "{}"

        with patch.object(GitHub, "api", api), patch.object(GitHub, "pages", side_effect=lambda _: list(pulls.values())):
            item = runner.begin(opts(*ids, "--stacked", "--draft"))
            run_id = item["run"]
            base = initial
            for index, key in enumerate(ids):
                task = item["workspace"]
                path = Path(task["path"])
                self.assertEqual((task["key"], task["base"], task["base_branch"]), (key, base, expected_bases[index]))
                (path / key).write_text(key)
                git(path, "add", key)
                self.assertTrue(runner.check()["passed"])
                if index == 1:
                    with self.assertRaisesRegex(RuntimeError, "Lost publication response"):
                        runner.finish("Increment verified", True, False)
                    runner = Run(self.root, cfg, provider)
                    runner.load(run_id)
                    self.assertEqual(len(runner.data["outcomes"]), 1)
                    self.assertEqual(runner.data["active"]["phase"], "committed")
                    self.assertTrue(path.is_dir())
                    pulls[task["branch"]]["base"]["ref"] = "main"
                    with self.assertRaisesRegex(ValueError, "Conflicting"):
                        runner.finish("Increment verified", True, False)
                    pulls[task["branch"]]["base"]["ref"] = expected_bases[index]
                partial = index == len(ids) - 1
                outcome = runner.finish("Increment verified", True, partial)
                sha = outcome["sha"]
                self.assertEqual(git(remote, "log", "-1", "--format=%B", sha), f"Implement #{15 + index}")
                body = pulls[task["branch"]]["body"]
                reference = "Refs" if partial else "Closes"
                self.assertEqual(re.findall(r"(?:Closes|Refs) #\d+", body), [f"{reference} #{15 + index}"])
                self.assertNotIn("#900", body)
                self.assertEqual(git(remote, "rev-parse", sha + "^"), base)
                self.assertEqual(git(remote, "diff", "--name-only", base, sha), key)
                self.assertEqual(pulls[task["branch"]]["base"]["ref"], expected_bases[index])
                if index == 0:
                    ordinary = self.run.begin(opts("XX-02", "--plan"))
                    self.assertEqual(ordinary["skipped"]["XX-02"], "needs XX-01")
                base = sha
                item = runner.pick()
        self.assertTrue(item["complete"])
        self.assertEqual(created, heads)
        self.assertEqual([t["url"] for t in item["outcomes"]], [pulls[h]["html_url"] for h in heads])
        self.assertEqual(git(remote, "rev-parse", "main"), initial)

    def test_publish(self):
        self.publish()

    def test_publish_partial(self):
        self.publish(partial=True)

    def test_preserve_ignored(self):
        self.publish(True)

    def test_walkthrough_selects_exact_completed_batch_item_ids(self):
        ids = ("FIRST", "SECOND", "MiXeD/part:3")
        items = [{"id": ident, "title": f"Fixture {i}", "instructions": f"Private synthetic brief {i}", "after": []}
                 for i, ident in enumerate(ids)]
        item = json.loads(self.cli("batch", input=json.dumps(items).encode()).stdout)
        run = item["run"]
        base = git(self.root, "rev-parse", "HEAD")
        reviewed = self.root.parent / "evidence.md"
        reviewed.write_text("Reviewed")
        files = {}
        for i, ident in enumerate(ids):
            workspace = item["workspace"]
            self.assertEqual(workspace["key"], ident)
            path = Path(workspace["path"])
            name = f"change-{i}.txt"
            files[ident] = name
            (path / name).write_text(f"Fixture change {i}")
            self.assertEqual(self.cli("verify", run).returncode, 0)
            self.assertEqual(self.cli("finish", run, "--reviewed", str(reviewed)).returncode, 0)
            item = json.loads(self.cli("next", run).stdout)
        self.assertTrue(item["complete"])

        for outcome in item["outcomes"]:
            ident = outcome["key"]
            with self.subTest(ident=ident):
                args = ("report", run, "--ticket", ident)
                result = self.cli(*args, "--metadata")
                self.assertEqual(result.returncode, 0, result.stderr)
                facts = json.loads(result.stdout)
                self.assertEqual(facts["ticket"], ident)
                self.assertEqual(facts["basis"], {"base": base, "head": base, "fingerprint": outcome["fingerprint"]})
                self.assertEqual([change["path"] for change in facts["changes"]], [files[ident]])
                self.assertNotIn(b"Private synthetic brief", result.stdout)

                result = self.cli(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                report = json.loads(result.stdout)
                self.assertEqual(report["basis"], facts["basis"])
                html = Path(report["path"]).read_text()
                self.assertIn(f"Change walkthrough · {ident}", html)
                self.assertIn(files[ident], html)
                self.assertNotIn("Private synthetic brief", html)
                for other in files.keys() - {ident}:
                    self.assertNotIn(files[other], html)

        for invalid in ("first", "mixed/part:3", "../outside", ""):
            result = self.cli("report", run, "--ticket", invalid, "--metadata")
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn(b"exact ID", result.stderr)
        record = self.run.store / "runs" / (run + ".json")
        state = json.loads(record.read_text())
        state["outcomes"].append(state["outcomes"][0])
        record.write_text(json.dumps(state))
        result = self.cli("report", run, "--ticket", "FIRST", "--metadata")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn(b"exact ID", result.stderr)

    def test_walkthrough_records_local_changes_without_touching_source(self):
        for name in ("rename me", "deleted", "mixed"):
            (self.root / name).write_text(f"private source text for {name}\n")
        git(self.root, "add", "rename me", "deleted", "mixed")
        git(self.root, "commit", "-m", "Synthetic report base")
        first = self.run.begin(opts())
        path = Path(first["workspace"]["path"])
        git(path, "mv", "rename me", "renamed <file>")
        (path / "deleted").unlink()
        (path / "mixed").write_text("staged content")
        git(path, "add", "mixed")
        (path / "mixed").write_text("unstaged content")
        (path / "notes\npart.txt").write_text("untracked content")
        (path / "ignored").write_text("ignored content")
        before = git(path, "status", "--porcelain=v1", "-z")
        store = self.run.store / "reports"
        facts = json.loads(self.cli("report", first["run"], "--metadata").stdout)
        self.assertFalse(store.exists())
        self.assertEqual(facts["file_count"], 4)
        self.assertEqual(facts["commit_count"], 0)
        self.assertRegex(facts["basis"]["fingerprint"], r"^[a-f0-9]{64}$")
        self.assertEqual({(row["source"], row["status"]) for row in facts["changes"]},
                         {("Staged", "R100"), ("Staged", "M"), ("Unstaged", "D"),
                          ("Unstaged", "M"), ("Untracked", "?")})
        created = json.loads(self.cli("report", "XX-01").stdout)
        html_path = Path(created["path"])
        self.assertTrue(html_path.is_relative_to(store))
        self.assertEqual(stat.S_IMODE(html_path.stat().st_mode), 0o600)
        content = html_path.read_text()
        self.assertIn("renamed &lt;file&gt;", content)
        self.assertIn("Review notes are unavailable", content)
        self.assertIn("Recommendation unavailable", content)
        self.assertNotRegex(content, "private source text|untracked content|ignored content")
        self.assertEqual(git(path, "status", "--porcelain=v1", "-z"), before)

    def test_walkthrough_notes_are_linked_escaped_and_bound_to_the_comparison(self):
        first = self.run.begin(opts())
        path = Path(first["workspace"]["path"])
        (path / "page.py").write_text("private source")
        facts = json.loads(self.cli("report", first["run"], "--metadata").stdout)
        notes = self.root.parent / "notes.json"
        notes.write_text(json.dumps({
            "schema": 1, "basis": facts["basis"], "purpose": "<script>fixture</script>",
            "approach": "Synthetic review", "fit": "Matches the ticket",
            "criteria": [{"criterion": status, "status": status, "evidence": "Evidence"}
                         for status in ("met", "unmet", "unverified", "out of scope")],
            "flows": [{"name": "Save a draft", "steps": [
                {"kind": "changed", "path": "page.py", "line": 1,
                 "symbol": "save", "behavior": "Synthetic behavior"},
                {"kind": "supporting", "path": "support.py", "line": 2,
                 "symbol": "load", "behavior": "Synthetic supporting code"}
            ]}],
            "risks": ["<img src='https://example.org/fixture'>"],
            "questions": ["javascript:fixture"],
            "terms": [{"term": "Draft", "meaning": "An unpublished change"}]
        }))
        output = self.root.parent / "review.html"
        command = ("report", first["run"], "--notes", str(notes), "--output", str(output))
        result = self.cli(*command)
        self.assertEqual(result.returncode, 0, result.stderr)
        content = output.read_text()
        self.assertIn("&lt;script&gt;fixture&lt;/script&gt;", content)
        self.assertIn('href="#change-0"', content)
        self.assertLess(content.index("page.py:1"), content.index("support.py:2"))
        self.assertNotIn("private source", content)
        self.assertNotIn("Untested behavior", content)
        self.assertIn("Recommendation unavailable", content)

        targets = re.findall(r' href="([^"]+)"', content)
        anchors = set(re.findall(r' id="([^"]+)"', content))
        self.assertTrue(targets)
        self.assertNotRegex(content, r"(?i)<(?:script|img|iframe)\b")
        self.assertTrue(all(target.startswith("#") and target[1:] in anchors for target in targets))
        self.assertEqual(self.cli(*command).returncode, 2)
        self.assertEqual(output.read_text(), content)
        (path / "page.py").write_text("changed")
        stale = self.cli(*command)
        self.assertEqual(stale.returncode, 2)
        self.assertIn(b"notes do not match", stale.stderr)
        inside = path / "report.html"
        result = self.cli("report", first["run"], "--output", str(inside))
        self.assertIn(b"outside the repository", result.stderr)
        self.assertFalse(inside.exists())

    def test_walkthrough_review_recommendation_follows_current_evidence(self):
        comparison = ("report", "--base", "main", "--head", "HEAD")
        facts = json.loads(self.cli(*comparison, "--metadata").stdout)
        self.assertEqual(facts["file_count"], 0)
        criteria = [{"criterion": "Preserve saved drafts", "status": "met",
                     "evidence": "Saved drafts are identical in both revisions."}]
        passing = {"name": "Draft round trip", "status": "passed", "evidence": "Fixture matched."}
        unavailable = {**passing, "status": "unavailable", "evidence": "CI results are pending."}
        manual = {"name": "Check the confirmation screen", "status": "pending",
                  "evidence": "Expected the saved draft to appear after reload."}
        defect = {"severity": "blocker", "path": "draft.py", "line": 8, "trigger": "Retry a save",
                  "impact": "The draft is lost.", "verification": "Save twice and reload."}
        suggestion = {**defect, "severity": "low", "trigger": "Read the label",
                      "impact": "The label is ambiguous.", "verification": "Read the button copy."}
        gap = {**defect, "severity": "info", "impact": "Recovery coverage is incomplete."}
        unknown = {**gap, "impact": "The fixture omits an older format."}
        notes = self.root.parent / "review-notes.json"
        scenarios = [
            ("clean", criteria, {"suggestions": [suggestion]}, [passing], [],
             "Ship", ("Met criterion", "Suggestions")),
            ("blocker with passing checks", criteria, {"defects": [defect]}, [passing], [manual],
             "Fix first", ("Confirmed defects", "draft.py:8", "Retry a save", "The draft is lost.",
                           "Save twice and reload.", "Pending check", manual["evidence"])),
            ("no acceptance evidence", [], {}, [passing], [],
             "Verify further", ("needs evidence for in-scope acceptance criteria",)),
            ("incomplete acceptance", [{**criteria[0], "status": "unverified"}], {}, [passing], [],
             "Verify further", ("Unverified criterion",)),
            ("unavailable check alongside a pass", criteria, {}, [passing, unavailable], [],
             "Verify further", ("Unavailable check", "CI results are pending.")),
            ("unresolved findings", criteria, {"coverage_gaps": [gap], "unknowns": [unknown]},
             [passing], [], "Verify further", ("Coverage gaps", "Unknowns")),
            ("failed criterion alongside a pass", [*criteria, {**criteria[0], "status": "unmet"}], {},
             [passing], [], "Fix first", ("Unmet criterion",)),
            ("failed manual check", criteria, {}, [passing], [{**manual, "status": "failed"}],
             "Fix first", ("Failed check",)),
        ]
        for case, acceptance, findings, checks, manual_checks, verdict, details in scenarios:
            with self.subTest(case=case):
                notes.write_text(json.dumps({
                    "schema": 1, "basis": facts["basis"], "purpose": "Synthetic review",
                    "approach": "Compare revisions", "fit": "Check the acceptance criteria",
                    "criteria": acceptance, "review": {"findings": findings, "checks": checks,
                                                       "manual_checks": manual_checks},
                }))
                result = self.cli(*comparison, "--notes", str(notes))
                self.assertEqual(result.returncode, 0, result.stderr)
                html = Path(json.loads(result.stdout)["path"]).read_text()
                self.assertRegex(html, f'id="recommendation".*?<strong>{verdict}</strong>')
                for detail in details:
                    self.assertIn(detail, html)

    def test_walkthrough_review_requires_matching_basis_and_escapes_feedback(self):
        first = self.run.begin(opts())
        path = Path(first["workspace"]["path"])
        (path / "draft.py").write_text("synthetic change")
        comparison = ("report", first["run"])
        facts = json.loads(self.cli(*comparison, "--metadata").stdout)
        notes = self.root.parent / "review-notes.json"
        payload = {
            "schema": 1, "basis": facts["basis"], "purpose": "Synthetic review", "approach": "Compare changes",
            "fit": "Review drafts", "review": {
                "findings": {"defects": [{"severity": "blocker", "path": "draft.py", "symbol": "save",
                                          "trigger": "Retry", "impact": "Loses the draft",
                                          "verification": "Save a draft twice."}]},
                "checks": [], "manual_checks": [], "feedback": ["Missed <script>fixture</script>"],
            },
        }
        notes.write_text(json.dumps(payload))
        command = (*comparison, "--notes", str(notes))
        result = self.cli(*command)
        self.assertEqual(result.returncode, 0, result.stderr)
        html = Path(json.loads(result.stdout)["path"]).read_text()
        self.assertIn('href="#change-0"><code>draft.py</code></a> <code>save</code>', html)
        self.assertIn("Missed &lt;script&gt;fixture&lt;/script&gt;", html)
        self.assertNotIn("<script>", html)

        finding = payload["review"]["findings"]["defects"][0]
        for fields, message in (({"symbol": "", "line": True}, b"line number or a symbol"),
                                ({"path": "../draft.py"}, b"repository-relative path")):
            with self.subTest(fields=fields):
                invalid = {**payload["review"], "findings": {"defects": [{**finding, **fields}]}}
                notes.write_text(json.dumps({**payload, "review": invalid}))
                self.assertIn(message, self.cli(*command).stderr)

        output = self.root.parent / "stale-review.html"
        for field in ("base", "head"):
            notes.write_text(json.dumps({**payload, "basis": {**facts["basis"], field: "0" * 40}}))
            self.assertIn(b"notes do not match", self.cli(*command).stderr)
        notes.write_text(json.dumps(payload))
        (path / "draft.py").write_text("new synthetic change")
        changed = json.loads(self.cli(*comparison, "--metadata").stdout)
        self.assertEqual(changed["basis"]["base"], facts["basis"]["base"])
        self.assertEqual(changed["basis"]["head"], facts["basis"]["head"])
        self.assertNotEqual(changed["basis"]["fingerprint"], facts["basis"]["fingerprint"])
        stale = self.cli(*command, "--output", str(output))
        self.assertEqual(stale.returncode, 2)
        self.assertIn(b"notes do not match", stale.stderr)
        self.assertFalse(output.exists())

    def test_walkthrough_compares_locally_available_refs(self):
        clean = json.loads(self.cli("report", "--base", "main", "--head", "HEAD", "--metadata").stdout)
        self.assertEqual(clean["file_count"], 0)
        self.assertIsNone(clean["basis"]["fingerprint"])
        self.assertFalse(self.run.store.exists())
        base = git(self.root, "rev-parse", "main")
        git(self.root, "switch", "-c", "feature")
        (self.root / "change").write_text("synthetic commit")
        git(self.root, "add", "change")
        git(self.root, "commit", "-m", "Synthetic change")
        head = git(self.root, "rev-parse", "HEAD")
        git(self.root, "update-ref", "refs/pull/42/head", head)
        result = self.cli("report", "--base", "main", "--head", "refs/pull/42/head", "--metadata")
        facts = json.loads(result.stdout)
        self.assertEqual(facts["basis"], {"base": base, "head": head, "fingerprint": None})
        self.assertEqual(facts["commit_count"], 1)
        self.assertEqual(facts["changes"], [{"path": "change", "previous": "", "status": "A",
                                            "source": "Committed"}])
        self.assertEqual(git(self.root, "status", "--short"), "")
