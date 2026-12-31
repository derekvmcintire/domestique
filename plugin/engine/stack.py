"""Plan an ordered draft group and reconcile its recorded publication state."""
from dataclasses import replace

from . import workspace as ws
from .project import git, require
from .queue import select


def plan(tickets, options, busy, base):
    numbers = {f"#{t.number}": t.key for t in tickets.values() if t.number}
    simulated = dict(tickets)
    entries = []
    seen = set()
    for requested in options["ids"]:
        key = numbers.get(requested, requested)
        require(key in tickets and key not in seen, f"Unknown or repeated stack ticket {requested}")
        seen.add(key)
        ticket = tickets[key]
        result = select(simulated, {**options, "ids": [key]}, busy, [])
        entry = {"key": key, "head": ticket.branch, "base": base, "blocked": result["skipped"].get(key, "")}
        entries.append(entry)
        if result["eligible"]:
            simulated[key] = replace(ticket, done=True)
        base = ticket.branch
    return entries


def checked_parents(root, delivery, entries, outcomes, tickets):
    """Only this run's intact, fully delivered drafts can satisfy internal dependencies."""
    eligible = dict(tickets)
    members = {entry["key"] for entry in entries}
    confirmed: set[str] = set()
    for prior in outcomes:
        key = prior["key"]
        require(prior["phase"] == "published" and not prior["partial"],
                f"Stack stopped at {key}. Inspect the recorded outcomes and worktree")
        branch = prior["branch"]
        ticket = tickets.get(key)
        require(ticket and ticket.number == prior["number"] and ticket.branch == branch,
                f"Stack parent {key} is missing or its ticket identity changed")
        require(not ticket.manual and not ticket.done and ticket.reason in ("", "open PR"),
                f"Stack parent {key} is no longer eligible")
        for dependency in ticket.after:
            external = tickets.get(dependency)
            require(dependency in confirmed or (dependency not in members and external and external.done),
                    f"Stack parent {key} needs completed prerequisite {dependency}")
        pr = delivery.for_base(prior["base_branch"]).lookup(branch)
        require(pr and pr["html_url"] == prior["url"] and pr["head"]["sha"] == prior["sha"]
                and ws.remote_sha(root, branch) == prior["sha"], f"Stack parent {branch} changed")
        confirmed.add(key)
        eligible[key] = replace(ticket, done=True)
    return eligible


def commit(root, delivery, path, task, title, expected_pr, save):
    """Persist commit intent so even a lost commit or publish response can be reconciled."""
    head = git(path, "rev-parse", "HEAD")
    branch = task["branch"]
    prior = delivery.lookup(branch)
    remote = ws.remote_sha(root, branch)
    require(not expected_pr or (prior and prior["html_url"] == expected_pr), "Different PR now owns ticket")
    if task["phase"] == "verified":
        require(not prior and not remote, "Stack branch or PR already exists. Preserve local work")
        tree = ws.staged_tree(path, task)
        require(tree != git(path, "rev-parse", "HEAD^{tree}"), "No incremental change to publish")
        task.update(phase="publishing", verified_tree=tree)
        save()
    if head == task["start"]:
        require(not prior and not remote and task["fingerprint"] == ws.fingerprint(path),
                "Stack workspace or remote changed before commit")
        sha = ws.commit(path, task, title)
    else:
        require(git(path, "rev-list", "--parents", "-n", "1", head) == f"{head} {task['start']}"
                and git(path, "rev-parse", "HEAD^{tree}") == task["verified_tree"]
                and not git(path, "status", "--porcelain")
                and head == task.get("sha", head), "Stack commit differs from the verified change")
        sha = head
    require(git(path, "rev-parse", sha + "^{tree}") == task["verified_tree"],
            "Stack commit differs from the verified tree")
    require(not remote or remote == sha, "Stack remote branch changed. Preserve local work")
    require(not prior or (prior["head"]["sha"] == remote == sha
                          and prior["html_url"] == task.get("url", prior["html_url"])),
            "Stack PR identity changed. Preserve local work")
    return sha, remote
