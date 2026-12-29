"""Run one agent-driven transition at a time. Persist outside the working tree."""
import json
import subprocess
import uuid
from dataclasses import asdict

from . import workspace as ws
from .github import GitHub
from .project import git, require, save
from .queue import Markdown, Provider, select


class Run:
    def __init__(self, root, cfg, provider=None):
        self.root = root
        self.cfg = cfg
        self.store = ws.common(root) / "domestique"
        self.provider: Provider
        self.delivery = None
        if cfg["provider"] == "github":
            self.delivery = provider or GitHub(root, cfg)
            self.provider = self.delivery
        else:
            self.provider = provider or Markdown(root, cfg)

    def begin(self, options):
        require(not options["draft"] or self.cfg["allow_drafts"],
                "Drafts disabled in this project's config")
        self.data: dict = {"config": self.cfg, "options": options, "attempted": [], "outcomes": [],
                     "active": None, "id": uuid.uuid4().hex}
        return self.pick()

    def load(self, run_id):
        self.data = json.loads((self.store / "runs" / (run_id + ".json")).read_text())
        require(self.data["id"] == run_id and self.cfg == self.data["config"],
                "Run or project settings changed. Reconcile before resuming")

    def save(self):
        save(self.store / "runs" / (self.data["id"] + ".json"), self.data)
        task = self.data["active"]
        if task:
            save(self.store / (task["branch"].split("/")[1] + ".json"), task)

    def pick(self):
        data = self.data
        opts = data["options"]
        require(not data["active"], "Finish or skip the current ticket first")
        if self.cfg["provider"] == "github" and not opts["plan"]:
            git(self.root, "fetch", "--no-tags", "origin",
                "refs/heads/*:refs/remotes/origin/*")
        tickets = self.provider.snapshot()
        choices = select(tickets, opts, ws.branches(self.root), data["attempted"])
        if opts["plan"]:
            return choices
        if not choices["eligible"]:
            self.save()
            return {"complete": True, "outcomes": data["outcomes"], **choices}
        ticket = tickets[choices["eligible"][0]]
        record = self.store / (ticket.branch.split("/")[1] + ".json")
        prior = json.loads(record.read_text()) if record.is_file() else None
        require(not opts["revise"] or ticket.pr, "Revision requires an existing open PR")
        if ticket.pr:
            if self.delivery is None:
                raise ValueError("Current provider cannot inspect a PR")
            pr = self.delivery.lookup(ticket.branch)
            require(pr and pr["html_url"] == ticket.pr, "PR does not match this workflow branch")
        task = ws.prepare(self.root, self.cfg, ticket, opts["resume"], prior)
        task["run"] = data["id"]
        data["active"] = task
        data["attempted"].append(ticket.key)
        self.save()
        return {"run": data["id"], "ticket": asdict(ticket), "workspace": task,
                "draft": opts["draft"], "documents": self.cfg["documents"]}

    def current(self):
        task = self.data["active"]
        require(task, "No active ticket")
        record = self.store / (task["branch"].split("/")[1] + ".json")
        require(json.loads(record.read_text())["run"] == self.data["id"],
                "A newer run has taken over this ticket")
        return task, ws.check_identity(self.root, task)

    def wait(self, need):
        """Keep a ticket active across turns without storing the user's question or answer."""
        task, _ = self.current()
        require(task["phase"] in ("working", "verified", "waiting"),
                "Reconcile delivery before requesting input")
        task.update(phase="waiting", need=need)
        task.pop("fingerprint", None)
        task.pop("results", None)
        self.save()
        return {"run": self.data["id"], "key": task["key"], "phase": task["phase"], "need": need}

    def check(self):
        task, path = self.current()
        task.pop("need", None)
        task["phase"] = "working"
        self.save()
        results = ws.verify(path, task, self.cfg["checks"])
        self.save()
        return results

    def conclude(self, reason=""):
        task, _ = self.current()
        if reason:
            task.update(phase="skipped", reason=reason)
        self.save()
        self.data["outcomes"].append(task)
        self.data["active"] = None
        self.save()
        return task

    def finish(self, evidence, draft, partial):
        task, path = self.current()
        require(draft == self.data["options"]["draft"], "Delivery mode differs from start")
        require(evidence.strip(), "Supply acceptance evidence after review")
        require(task["phase"] == "verified" and task["fingerprint"] == ws.fingerprint(path),
                "Verify the current changes first")
        task.update(evidence=evidence, partial=partial)
        if not draft:
            task["phase"] = "local"
            return self.conclude()
        require(self.cfg["allow_drafts"] and self.cfg["provider"] == "github",
                "Publishing is disabled")
        if self.delivery is None:
            raise ValueError("Current provider cannot publish")
        tickets = self.provider.snapshot()
        ticket = tickets[task["key"]]
        require(all(tickets[d].done for d in ticket.after), "Dependencies changed during work")
        require(ticket.number == task["number"] and ticket.number and not ticket.manual
                and not ticket.done and ticket.reason in ("", "open PR"),
                "Issue state changed. Reconcile first")
        branch = task["branch"]
        prior = self.delivery.lookup(branch)
        remote = ws.remote_sha(self.root, branch)
        require(not ticket.pr or (prior and prior["html_url"] == ticket.pr), "Different PR now owns ticket")
        require(not prior or (prior["head"]["sha"] == remote and
                              self.data["options"]["resume"]), "Unexpected PR or remote head")
        require(not remote or self.data["options"]["resume"], "Unexpected remote branch")
        if remote:
            require(remote == task["start"] or (self.data["options"]["resume"] and
                    ws.git(path, "merge-base", remote, task["start"]) == remote),
                    "Remote branch changed")
        title = f"{ticket.key} {ticket.title}".splitlines()[0][:100].strip()
        sha = ws.commit(path, task, title)
        task.update(sha=sha, phase="committed")
        self.save()
        if remote != sha:
            git(path, "push", "origin", f"{sha}:refs/heads/{branch}")
        require(ws.remote_sha(self.root, branch) == sha, "Push unconfirmed. Resume to reconcile")
        link = "Refs" if partial else "Closes"
        body = (f"## Evidence for {sha}\n\n{evidence.strip()}\n\n"
                f"{len(task['results'])} configured checks passed.\n\n{link} #{ticket.number}")
        url = self.delivery.publish(branch, sha, title, body)
        task.update(phase="published", url=url)
        result = self.conclude()
        try:
            result["cleanup"] = ws.cleanup(self.root, task, self.delivery)
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            result["cleanup"] = f"Inspect {path}: {exc}"
        self.save()
        return result
