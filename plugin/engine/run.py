"""Run one agent-driven transition at a time. Persist outside the working tree."""
import json
import re
import subprocess
import uuid
from contextlib import contextmanager
from dataclasses import asdict, replace

from . import batch, stack, supporting, usage
from . import workspace as ws
from .github import GitHub
from .jira import Jira
from .project import git, require, save
from .queue import Markdown, Provider, Ticket, select
from .report import validate_notes
from .report_review import recommendation
from .scorecard import Scorecard

IMPLEMENTATION_AGENT = "domestique_implementation"


def ticket_source(config):
    provider = config["provider"]
    if provider == "github":
        source = config["repository"].lower()
    elif provider == "jira":
        source = config["jira"]["site"].lower()
    elif provider == "markdown":
        source = config["backlog"]
    else:
        raise ValueError("No ticket source")
    require(isinstance(source, str) and source, "Missing ticket source")
    return provider, source


class Run:
    def __init__(self, root, cfg, provider=None, delivery=None):
        self.root = root
        self.cfg = cfg
        self.store = ws.common(root) / "domestique"
        self.scorecard = Scorecard(self.store)
        self.provider: Provider
        self.delivery = delivery
        if cfg["provider"] == "github":
            self.provider = provider or GitHub(root, cfg)
            self.delivery = delivery or self.provider
        else:
            self.provider = provider or (Jira(cfg) if cfg["provider"] == "jira" else Markdown(root, cfg))
            if (cfg["allow_drafts"] or cfg.get("allow_ready_prs")) and self.delivery is None:
                self.delivery = GitHub(root, cfg)

    def snapshot(self, keys=()):
        if isinstance(self.provider, Jira):
            return self.provider.snapshot(keys)
        return self.provider.snapshot()

    def estimate(self, tickets):
        profiles = {ticket.key: usage.profile(ticket, self.cfg) for ticket in tickets}
        role = self.root / ".codex" / "agents" / (IMPLEMENTATION_AGENT + ".toml")
        worker = {}
        if role.is_file() and role.resolve() == role:
            # Read only literal top-level settings supported by the project role template.
            try:
                header = role.read_text(encoding="utf-8").split("developer_instructions", 1)[0].split("[", 1)[0]
            except (OSError, UnicodeError):
                header = ""
            for field in ("model", "model_reasoning_effort"):
                match = re.search(rf'^\s*{field}\s*=\s*"([^"\n]+)"\s*$', header, re.MULTILINE)
                if match and usage.label(match[1]):
                    worker[field] = match[1]
        for profile in profiles.values():
            profile["configured_worker"] = worker
        return usage.estimate(profiles, usage.history(self.store), self.cfg.get("usage", {}))

    def preview(self, tickets, options):
        forecast = self.estimate(tickets)
        threshold = self.cfg.get("usage", {}).get("approval_tokens")
        bounds = forecast["token_range"]
        forecast["account_allowance"] = options.get("account_allowance")
        forecast["approval_required"] = bool(threshold and bounds and bounds[1] > threshold
                                             and not options.get("approve_estimate"))
        return forecast

    def record_usage(self, key, observation):
        with self.locked_current() as (task, _):
            require(task["key"] == key, "Observation belongs to a different ticket")
            usage.record(task, observation)
            self.save()
        return {"recorded": True, "ticket": key}

    def begin(self, options, task_text=None, *, task_key=None, reference=None):
        require(not options["draft"] or self.cfg["allow_drafts"],
                "Drafts disabled in this project's config")
        require(not options.get("ready") or self.cfg.get("allow_ready_prs"),
                "Ready PRs disabled in this project's config")
        require(not (options.get("ready") and options["draft"]), "Choose one publication mode")
        if options["revise"] and not options["plan"] and self.cfg["provider"] in ("markdown", "jira"):
            require(self.delivery is not None, "Revision requires GitHub delivery")
        if task_text is not None:
            require(task_text.strip(), "Provide nonempty task instructions")
        if self.cfg["provider"] == "none" and task_text is None and not task_key:
            require(options["plan"] and not options["ids"], "No queue configured. Start a direct task")
        self.data: dict = {"config": self.cfg, "options": options, "attempted": [], "outcomes": [],
                     "active": None, "id": uuid.uuid4().hex}
        if options.get("stacked"):
            require(self.cfg["provider"] != "none" and task_text is None and not task_key,
                    "Stacked work requires a ticket queue")
            tickets = self.snapshot(options["ids"])
            entries = stack.plan(tickets, options, ws.branches(self.root), self.cfg["base"])
            if options["plan"]:
                result: dict = {"stack": entries}
                if options.get("estimate"):
                    result["estimate"] = self.preview([tickets[e["key"]] for e in entries if not e["blocked"]], options)
                return result
            require(options["draft"] and not any(entry["blocked"] for entry in entries),
                    "Stack is blocked. Inspect the ordered --stacked --plan preview")
            self.data["stack"] = entries
        if task_text is not None:
            if options["plan"]:
                git(self.root, "rev-parse", "--verify", "refs/heads/" + self.cfg["base"])
                preview = {"direct": True, "base": self.cfg["base"], "documents": self.cfg["documents"]}
                if options.get("estimate"):
                    preview["estimate"] = self.preview([Ticket("direct", "Direct task", details=task_text)], options)
                return preview
            task_key = "DIRECT-T" + self.data["id"].upper()
        if task_key:
            self.data["task_key"] = task_key
        return self.pick(task_text, reference=reference)

    def load(self, run_id):
        self.data = json.loads((self.store / "runs" / (run_id + ".json")).read_text())
        require(self.data["id"] == run_id and self.cfg == self.data["config"],
                "Run or project settings changed. Reconcile before resuming")

        if self.data.get("batch"):
            self.provider = self.selected_batch()

    def selected_batch(self):
        require(self.data.get("batch"), "Run is not a selected batch")
        return batch.SelectedBatch(self.store / "batches" / (self.data["id"] + ".json"), self.data)

    def prepare_batch(self, items, *, plan, updating, accept_active, estimate=False, approved=False, allowance=None):
        if not updating:
            options = {"ids": [], "draft": False, "plan": False, "revise": False,
                       "resume": False, "limit": None}
            options.update(estimate=estimate, approve_estimate=approved, account_allowance=allowance)
            self.data = {"config": self.cfg, "options": options, "attempted": [], "outcomes": [],
                         "active": None, "id": uuid.uuid4().hex, "batch": True}
        if updating and not plan and self.data["active"]:
            with self.locked_current():
                return self._prepare_batch(items, plan=plan, updating=updating, accept_active=accept_active)
        return self._prepare_batch(items, plan=plan, updating=updating, accept_active=accept_active)

    def _prepare_batch(self, items, *, plan, updating, accept_active):
        batch_source = self.selected_batch()
        previous = batch_source.entries() if updating else {}
        completed = batch_source.completed(previous)
        reviewed = batch.reconcile(items, previous, completed, namespace=self.data["id"], updating=updating)
        changed = batch.changes(previous, reviewed)
        active = self.data["active"]["key"] if self.data["active"] else None
        active_changed = bool(changed.get(active))
        tickets = batch.snapshot(reviewed, completed)
        choices = select(tickets, self.data["options"], ws.branches(self.root),
                         self.data["attempted"], "outside selected list")
        overview = {**choices, "order": [ident for ident in reviewed if reviewed[ident]["selected"]],
                    "added": [ident for ident in reviewed if ident not in previous],
                    "active": active, "active_changed": active_changed, "changes": changed,
                    "unresolved": sorted(tickets.keys() - reviewed.keys()),
                    "run": self.data["id"] if updating else None,
                    "next": choices["eligible"][0] if choices["eligible"] and not active else None}
        if not updating and (self.data["options"].get("estimate") or self.cfg.get("usage")):
            for key in choices["eligible"]:
                tickets[key].title = reviewed[key]["title"]
                tickets[key].details = reviewed[key]["instructions"]
            forecast = self.preview([tickets[key] for key in choices["eligible"]], self.data["options"])
            if plan or forecast["approval_required"]:
                return {**overview, "estimate": forecast}
        if plan:
            return overview
        require(not active_changed or accept_active, "Review and accept the changed active item first")
        if active_changed:
            task = self.data["active"]
            supporting.discard(self.store, task)
            ws.clear_verification(task)
            task.pop("verification_attempt", None)
            if task["phase"] == "verified":
                task["phase"] = "working"
            self.save()
        if not updating:
            git(self.root, "rev-parse", "--verify", "refs/heads/" + self.cfg["base"])
        save(batch_source.path, reviewed)
        self.provider = batch_source
        if updating:
            return overview
        self.save()
        return {**self.pick(), "run": self.data["id"]}

    def batch_item(self, ident=None):
        source = self.selected_batch()
        if ident is None:
            active, _ = self.current()
            ident = active["key"]
        entries = source.entries()
        require(ident in entries, "No selected item with that identity")
        return batch.task_fields(entries[ident])

    def save(self):
        save(self.store / "runs" / (self.data["id"] + ".json"), self.data)
        task = self.data["active"]
        if task:
            save(self.store / (task["branch"].split("/")[1] + ".json"), task)

    def instructions_path(self):
        key = self.data.get("task_key")
        if not key:
            raise ValueError("Run is not a direct task")
        return self.store / "tasks" / (key + ".json")

    def task_record(self):
        return json.loads(self.instructions_path().read_text(encoding="utf-8"))

    def resume_task(self, draft, *, ready=False):
        key = self.data.get("task_key")
        require(self.instructions_path().is_file(), "Missing direct task instructions")
        options = {**self.data["options"], "draft": draft, "ready": ready, "resume": True}
        return self.begin(options, task_key=key)

    def pick(self, task_text=None, *, reference=None):
        data = self.data
        opts = data["options"]
        require(not data["active"], "Finish or skip the current ticket first")
        direct = data.get("task_key")
        if (direct and data["attempted"]) or (data.get("stack") and len(data["outcomes"]) == len(data["stack"])):
            return {"complete": True, "outcomes": data["outcomes"],
                    "scorecard": self.scorecard.summarize(data, {}, {})}
        ordinary_queue = not (direct or data.get("batch"))
        publishing = opts["draft"] or opts.get("ready", False)
        remote_base = publishing or (ordinary_queue and self.cfg["provider"] == "github")
        if remote_base and not opts["plan"]:
            if publishing and (direct or self.cfg["provider"] != "github"):
                self.delivery.check_repository()
            git(self.root, "fetch", "--no-tags", "origin",
                "refs/heads/*:refs/remotes/origin/*")
        entry = None
        parent_sha = None
        if data.get("stack"):
            index = len(data["outcomes"])
            entry = data["stack"][index]
        if direct:
            ticket = Ticket(direct, "Direct task")
            candidates = [replace(ticket, details=task_text or self.task_record()["instructions"])]
        else:
            tickets = self.snapshot(opts["ids"])
            project_queue = "github_project" in self.cfg or self.cfg["provider"] == "jira"
            outside = "outside project queue" if project_queue else "outside backlog"
            selection = opts
            if entry:
                tickets = stack.checked_parents(self.root, self.delivery, data["stack"], data["outcomes"], tickets)
                selection = {**opts, "ids": [entry["key"]]}
                if data["outcomes"]:
                    parent_sha = data["outcomes"][-1]["sha"]
            choices = select(tickets, selection, ws.branches(self.root), data["attempted"], outside)
            if entry:
                require(choices["eligible"], f"Stack stopped before {entry['key']}: {choices['skipped']}")
            candidates = [tickets[key] for key in choices["eligible"]]
            if data.get("batch"):
                entries = self.selected_batch().entries()
                candidates = [replace(t, title=entries[t.key]["title"], details=entries[t.key]["instructions"])
                              for t in candidates]
            if opts["plan"]:
                if opts.get("estimate"):
                    choices["estimate"] = self.preview(candidates, opts)
                return choices
            if not choices["eligible"]:
                self.save()
                pull_states = self.provider.pull_states if isinstance(self.provider, GitHub) else {}
                return {"complete": True, "outcomes": data["outcomes"], **choices,
                        "scorecard": self.scorecard.summarize(data, tickets, pull_states)}
            ticket = tickets[choices["eligible"][0]]
        forecast = self.preview(candidates, opts)
        if not data["attempted"] and forecast["approval_required"]:
            return {"estimate": forecast, "approval_required": True}
        with ws.ticket_lock(self.store, ticket.branch):
            claimed = self._claim(ticket, remote_base, publishing, entry, parent_sha, task_text, reference,
                                  forecast["items"][ticket.key])
        if self.cfg.get("usage", {}).get("automatic_preview"):
            claimed["estimate"] = forecast
        return claimed

    def _claim(self, ticket, remote_base, publishing, entry, parent_sha, task_text, reference, prediction):
        data = self.data
        opts = data["options"]
        direct = data.get("task_key")
        prior = self.resume_record(ticket) if opts["resume"] else None
        recorded_pr = (prior.get("url") or prior.get("expected_pr")) if prior else None
        expected_pr = recorded_pr or ticket.pr
        expected_draft = opts["draft"] if publishing else None
        if opts["revise"] and self.cfg["provider"] in ("markdown", "jira") and not direct:
            if not publishing:
                self.delivery.check_repository()
            existing = self.delivery.lookup(ticket.branch, draft=expected_draft)
            require(existing, "Revision requires an existing open PR")
            require(not recorded_pr or existing["html_url"] == recorded_pr, "Different PR now owns ticket")
            expected_pr = existing["html_url"]
        require(not opts["revise"] or expected_pr, "Revision requires an existing open PR")
        if ticket.pr:
            if self.delivery is None:
                raise ValueError("Current provider cannot inspect a PR")
            pr = self.delivery.lookup(ticket.branch, draft=expected_draft)
            require(pr and pr["html_url"] == ticket.pr, "PR does not match this workflow branch")
            require(not recorded_pr or pr["html_url"] == recorded_pr, "Different PR now owns ticket")
        if remote_base and opts["resume"] and (direct or self.cfg["provider"] != "github"):
            base = "refs/remotes/origin/" + self.cfg["base"]
            require(prior and git(self.root, "merge-base", prior["base"], base) == prior["base"],
                    "Local task base is not in the remote base. Reconcile before publishing")
        require(not (opts["resume"] and prior and prior.get("base_branch")),
                "Resume the recorded stacked run in place")
        task = ws.prepare(self.root, self.cfg, ticket, opts["resume"], prior, remote_base=remote_base,
                          parent_sha=parent_sha)
        if entry:
            task["base_branch"] = entry["base"]
        if opts["resume"] and prior and prior.get("run"):
            supporting.discard(self.store, prior)
        if task_text is not None:
            instructions = {"instructions": task_text}
            if reference is not None:
                instructions["reference"] = reference
            save(self.instructions_path(), instructions)
        if opts["resume"] and prior and prior.get("delegated"):
            task["delegated"] = True
        task["usage_prediction"] = prior.get("usage_prediction", prediction) if prior and not opts["revise"] else prediction
        if prior and prior.get("usage_observations"):
            task["usage_observations"] = prior["usage_observations"]
            task["usage_start_index"] = len(task["usage_observations"])
        task["run"] = data["id"]
        initial_run = prior.get("metrics_run", prior.get("run")) if opts["resume"] and prior else None
        task["metrics_run"] = initial_run or data["id"]
        if expected_pr:
            task["expected_pr"] = expected_pr
        data["active"] = task
        data["attempted"].append(ticket.key)
        self.save()
        self.scorecard.record(task, "resume" if opts["resume"] else "start")
        return {"run": data["id"], "ticket": asdict(ticket), "workspace": task,
                "draft": opts["draft"], "ready": opts.get("ready", False), "documents": self.cfg["documents"]}

    def resume_record(self, ticket):
        name = ticket.branch.split("/")[1]
        path = self.store / "trees" / name
        inspect = f"Inspect retained branch {ticket.branch} and worktree {path}."
        try:
            prior = json.loads((self.store / (name + ".json")).read_text())
            run_id = prior["run"]
            require(re.fullmatch(r"[a-f0-9]{32}", run_id), "Invalid recorded run ID")
            owner = json.loads((self.store / "runs" / (run_id + ".json")).read_text())
            require(owner["id"] == run_id, "Invalid recorded run")
            direct = self.data.get("task_key")
            if direct or owner.get("task_key"):
                same_source = direct == owner.get("task_key") == ticket.key
            else:
                same_source = ticket_source(owner["config"]) == ticket_source(self.cfg)
            key, number = prior["key"], prior["number"]
            require(isinstance(key, str) and type(number) is int, "Invalid recorded ticket identity")
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
            raise ValueError(f"Cannot establish the recorded ticket identity. {inspect}") from exc
        require(same_source, f"Recorded ticket source differs from this request. {inspect}")
        require((key, number) == (ticket.key, ticket.number),
                f"Recorded ticket identity differs from this request. {inspect}")
        return prior

    def context(self, *, temporary=False, discard=False):
        if temporary or discard:
            with self.locked_current() as (task, _):
                if temporary:
                    require(task["phase"] in ("working", "waiting", "verified"),
                            "Reconcile delivery before reading supporting material")
                    return {"path": str(supporting.temporary(self.store, task))}
                supporting.discard(self.store, task)
                return {"discarded": True}
        task, _ = self.current()
        workspace = {key: task[key] for key in ("key", "number", "branch", "path", "base", "start", "phase")}
        if "need" in task:
            workspace["need"] = task["need"]
        return {"run": self.data["id"], "workspace": workspace, "documents": self.cfg["documents"],
                "draft": self.data["options"]["draft"], "ready": self.data["options"].get("ready", False)}

    def current(self):
        task = self.data["active"]
        require(task, "No active ticket")
        record = self.store / (task["branch"].split("/")[1] + ".json")
        require(json.loads(record.read_text())["run"] == self.data["id"],
                "A newer run has taken over this ticket")
        return task, ws.check_identity(self.root, task)

    @contextmanager
    def locked_current(self):
        task = self.data["active"]
        require(task, "No active ticket")
        branch = task["branch"]
        with ws.ticket_lock(self.store, branch):
            self.load(self.data["id"])
            current = self.data["active"]
            require(current and current["branch"] == branch, "The active ticket has changed")
            task.clear()
            task.update(current)
            self.data["active"] = task
            yield self.current()

    def route_implementation(self, risk, worker_available, no_delegate, assign=False):
        task, path = self.current()
        route = {"route": "parent", "key": task["key"], "run": task["run"],
                 "workspace": str(path), "base": task["base"]}
        agent_file = self.root / ".codex" / "agents" / (IMPLEMENTATION_AGENT + ".toml")
        if no_delegate:
            route["reason"] = "The user opted out of delegation."
        elif risk != "routine":
            route["reason"] = "High-risk implementation stays with the parent."
        elif task["phase"] != "working":
            route["reason"] = "The current phase requires the parent."
        elif agent_file.resolve() != agent_file or not agent_file.is_file():
            route["reason"] = "The project implementation agent is unavailable."
        elif not worker_available:
            route["reason"] = "The host could not confirm the configured worker or its worktree access."
        else:
            route.update(route="worker", agent=IMPLEMENTATION_AGENT)
            if assign:
                with self.locked_current() as (current, _):
                    require(current["phase"] == "working", "The current phase requires the parent")
                    current["delegated"] = True
                    self.save()
        return route

    def wait(self, need):
        """Keep a ticket active across turns without storing the user's question or answer."""
        with self.locked_current() as (task, _):
            require(task["phase"] in ("working", "verified", "waiting"),
                    "Reconcile delivery before requesting input")
            already_waiting = task["phase"] == "waiting"
            task.update(phase="waiting", need=need)
            ws.clear_verification(task)
            task.pop("verification_attempt", None)
            self.save()
            if not already_waiting:
                self.scorecard.record(task, "wait")
            return {"run": self.data["id"], "key": task["key"], "phase": task["phase"], "need": need}

    def check(self):
        attempt = uuid.uuid4().hex
        with self.locked_current() as (task, path):
            require(not task.get("base_branch") or task["phase"] in ("working", "waiting", "verified"),
                    "Reconcile the recorded stack publication with finish")
            source = self.selected_batch() if self.data.get("batch") else None
            revision = source.revision(task["key"]) if source else None
            task.pop("need", None)
            if task.get("usage_observations"):
                task["usage_start_index"] = len(task["usage_observations"])
            task.update(phase="working", verification_attempt=attempt)
            ws.clear_verification(task)
            self.save()
            self.scorecard.record(task, "verify", attempt)

        passed = False
        try:
            checked = task.copy()
            options = self.data["options"]
            bind_tree = not task.get("base_branch") and (options["draft"] or options.get("ready", False))
            if bind_tree:
                results = ws.verify(path, checked, self.cfg["checks"], bind_tree=True)
            else:
                results = ws.verify(path, checked, self.cfg["checks"])
            updates = {field: value for field, value in checked.items() if task.get(field) != value}
            with self.locked_current() as (current, _):
                require(current.get("verification_attempt") == attempt,
                        "Verification was superseded. Verify the current changes again")
                if source and results["passed"]:
                    require(revision == source.revision(task["key"]), "Selected item changed during verification")
                    current["batch_revision"] = revision
                current.update(updates, results=results["checks"], verification_passed=results["passed"])
                current.pop("verification_attempt")
                self.save()
                passed = results["passed"]
                return results
        finally:
            self.scorecard.record(task, "passed" if passed else "failed", attempt)

    def conclude(self, reason=""):
        with self.locked_current() as (task, _):
            return self._conclude(task, reason)

    def _conclude(self, task, reason=""):
        if reason:
            require(not task.get("base_branch") or task["phase"] in ("working", "verified", "waiting"),
                    "Reconcile the recorded stack publication before skipping")
            supporting.discard(self.store, task)
            task.update(phase="skipped", reason=reason)
        self.save()
        self.data["outcomes"].append(task)
        self.data["active"] = None
        self.save()
        self.scorecard.record(task, task["phase"])
        self.scorecard.save_usage_result(task)
        return task

    def finish(self, evidence, draft, partial, *, ready=False, review_notes=None):
        with self.locked_current() as (task, path):
            return self._finish(task, path, evidence, draft, partial, ready=ready, review_notes=review_notes)

    def _finish(self, task, path, evidence, draft, partial, *, ready, review_notes):
        options = self.data["options"]
        require(draft == options["draft"] and ready == options.get("ready", False),
                "Delivery mode differs from start")
        require(evidence.strip(), "Supply acceptance evidence after review")
        if self.data.get("batch"):
            revision = self.selected_batch().revision(task["key"])
            require(task.get("batch_revision") == revision, "Verify the current selected item first")
        recovering = task.get("base_branch") and task["phase"] in ("publishing", "committed", "published")
        if recovering:
            require(task["evidence"] == evidence and task["partial"] == partial,
                    "Retry with the evidence and delivery mode recorded for this stack ticket")
        else:
            require(task["phase"] == "verified" and task["fingerprint"] == ws.fingerprint(path),
                    "Verify the current changes first")
            require(not task.get("delegated") or review_notes is not None,
                    "Supply independent review notes for delegated changes")
            if review_notes is not None:
                basis = {"base": task["base"], "head": git(path, "rev-parse", "HEAD"),
                         "fingerprint": task["fingerprint"]}
                validate_notes(review_notes, basis)
                in_scope = any(item["status"] != "out of scope" for item in review_notes.get("criteria", []))
                require("review" in review_notes and in_scope, "Supply independent review and acceptance evidence")
                verdict, _ = recommendation(review_notes)
                require(verdict != "Fix first" and not review_notes["review"]["findings"].get("defects"),
                        "Fix first. Resolve review defects and failed acceptance checks before delivery")
                require(verdict == "Ship" or partial, "Use partial delivery for deferred review evidence")
        supporting.discard(self.store, task)
        task.update(evidence=evidence, partial=partial)
        if not (draft or ready):
            task["phase"] = "local"
            return self._conclude(task)
        require(self.cfg["allow_drafts"] if draft else self.cfg.get("allow_ready_prs"), "Publishing is disabled")
        if self.delivery is None:
            raise ValueError("Current provider cannot publish")
        if self.data.get("task_key"):
            self.delivery.check_repository()
            ticket = Ticket(task["key"], "Direct task")
        else:
            entries = self.data.get("stack")
            keys = [task["key"]]
            if entries:
                keys.extend(prior["key"] for prior in self.data["outcomes"])
            tickets = self.snapshot(keys)
            if entries:
                tickets = stack.checked_parents(self.root, self.delivery, entries, self.data["outcomes"], tickets)
            ticket = tickets[task["key"]]
            require(all(tickets[d].done for d in ticket.after), "Dependencies changed during work")
            require(ticket.number == task["number"] and not ticket.manual and not ticket.done
                    and ticket.reason in ("", "open PR"), "Ticket state changed. Reconcile first")
            if self.cfg["provider"] == "github":
                require(ticket.number, "GitHub issue is missing. Reconcile first")
            else:
                self.delivery.check_repository()
        branch = task["branch"]
        if ticket.url:
            title = ticket.key
        elif self.data.get("task_key"):
            title = ticket.title
        else:
            title = f"{ticket.key} {ticket.title}".splitlines()[0][:100].strip()
        if self.data.get("task_key"):
            subject = "Direct task"
        else:
            identifier = f"#{ticket.number}" if ticket.number else ticket.key
            subject = f"Implement {identifier}"
        delivery = self.delivery
        expected_pr = None
        if task.get("base_branch"):
            delivery = delivery.for_base(task["base_branch"])
            sha, remote = stack.commit(self.root, delivery, path, task, subject, ticket.pr, self.save)
        else:
            prior = self.delivery.lookup(branch, draft=draft)
            remote = ws.remote_sha(self.root, branch)
            for expected in (task.get("expected_pr"), ticket.pr):
                require(not expected or (prior and prior["html_url"] == expected), "Different PR now owns ticket")
            require(not prior or (prior["head"]["sha"] == remote and
                                  self.data["options"]["resume"]), "Unexpected PR or remote head")
            require(not remote or self.data["options"]["resume"], "Unexpected remote branch")
            if remote:
                require(remote == task["start"] or (self.data["options"]["resume"] and
                        ws.git(path, "merge-base", remote, task["start"]) == remote),
                        "Remote branch changed")
            sha = ws.commit(path, task, subject)
            if prior:
                expected_pr = task["expected_pr"] = prior["html_url"]
        task.update(sha=sha, phase="committed")
        self.save()
        if remote != sha:
            git(path, "push", "origin", f"{sha}:refs/heads/{branch}")
        require(ws.remote_sha(self.root, branch) == sha, "Push unconfirmed. Resume to reconcile")
        body = (f"## Evidence for {sha}\n\n{evidence.strip()}\n\n"
                f"{len(task['results'])} configured checks passed.")
        if ticket.number:
            link = "Refs" if partial else "Closes"
            body += f"\n\n{link} #{ticket.number}"
        elif ticket.url:
            body += f"\n\nJira issue [{ticket.key}]({ticket.url})"
        url = delivery.publish(branch, sha, title, body, draft=draft, expected_pr=expected_pr)
        task.update(phase="published", url=url, ready=ready)
        result = self._conclude(task)
        try:
            result["cleanup"] = ws.cleanup(self.root, task, delivery)
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            result["cleanup"] = f"Inspect {path}: {exc}"
        self.save()
        return result
