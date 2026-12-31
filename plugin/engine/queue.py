"""One queue model for Markdown-only and GitHub-backed projects."""
import re
from dataclasses import dataclass, field, replace
from graphlib import CycleError, TopologicalSorter
from typing import Protocol

from .project import require

KEY = r"[A-Z][A-Z0-9_]*-\d+"
CLOSE = re.compile(r"\b(?:close[sd]?|fix(?:es|ed)?|resolve[sd]?)\s+#(\d+)\b", re.IGNORECASE)


@dataclass
class Ticket:
    key: str
    title: str
    after: list = field(default_factory=list)
    number: int = 0
    manual: bool = False
    done: bool = False
    reason: str = ""
    details: str = ""
    pr: str = ""
    automatic: bool = True
    url: str = ""
    open_pr_urls: list[str] = field(default_factory=list)

    @property
    def branch(self):
        return "aw/" + self.key.replace("#", "issue-").lower()


class Provider(Protocol):
    def snapshot(self) -> dict[str, Ticket]: ...


def rows(text):
    tickets: dict[str, Ticket] = {}
    active = False
    for line in text.splitlines():
        if not line.strip().startswith("|"):
            active = False
            continue
        cells = [s.strip() for s in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
        if cells[:2] == ["Ticket", "After"]:
            active = True
            continue
        if not active or re.fullmatch(r":?-+:?", cells[0]):
            continue
        require(len(cells) >= 3 and re.fullmatch(KEY, cells[0]), f"Invalid ticket row: {line}")
        key, deps, title = cells[:3]
        require(key not in tickets and title, f"Duplicate or empty ticket {key}")
        prefix = key.rsplit("-", 1)[0]
        after = [] if deps in ("", "-", "—", "–") else [d.strip() for d in deps.split(",")]
        after = [prefix + "-" + d if d.isdigit() else d for d in after]
        manual = bool(re.match(r"(?:\*\*)?(?:bench|live|manual)\b", title, re.IGNORECASE))
        status = cells[4].lower() if len(cells) > 4 else ""
        require(status in ("", "open", "done", "blocked", "in progress", "manual"),
                f"Unknown status for {key}")
        tickets[key] = Ticket(key, title, after, manual=manual or status == "manual",
                              done=status == "done", details=cells[3] if len(cells) > 3 else "",
                              reason=status if status in ("blocked", "in progress") else "")
    require(tickets, "Expected a Markdown table starting with Ticket | After")
    return tickets


def graph(tickets):
    for t in tickets.values():
        unknown = set(t.after) - tickets.keys()
        require(not unknown, f"{t.key} has unknown prerequisites {sorted(unknown)}")
    try:
        TopologicalSorter({k: t.after for k, t in tickets.items()}).prepare()
    except CycleError as exc:
        raise ValueError(f"Circular dependency: {exc.args[1]}") from exc
    return tickets


class Markdown:
    def __init__(self, root, cfg):
        self.path = root / cfg["backlog"] if cfg["backlog"] else None

    def snapshot(self):
        return graph(rows(self.path.read_text())) if self.path else {}


def issue_key(issue):
    match = re.match(rf"^\[({KEY})\](?:\s|$)", issue["title"], re.IGNORECASE)
    return match[1].upper() if match else "#" + str(issue["number"])


def matches_pull(pr, ticket, cfg):
    if pr["base"]["ref"] != cfg["base"]:
        return False
    body = pr.get("body") or ""
    if str(ticket.number) in CLOSE.findall(body):
        return True
    if pr["head"]["ref"] == ticket.branch and same_repo(pr, cfg):
        return True
    return bool(re.match(rf"^\[{re.escape(ticket.key)}\]\s", pr.get("title", ""), re.IGNORECASE)
                and re.search(rf"\bRefs\s+#{ticket.number}\b", body, re.IGNORECASE))


def github_queue(tickets, cfg, issues, pulls, landed=None):
    ordered = bool(tickets)
    index = {}
    by_number = {}
    for issue in sorted(issues, key=lambda x: x["number"]):
        if "pull_request" in issue:
            continue
        key = issue_key(issue)
        require(key not in index, f"Duplicate issue for {key}")
        index[key] = issue
        by_number["#" + str(issue["number"])] = key
        t = tickets.setdefault(key, Ticket(key, issue["title"], automatic=not ordered))
        t.number = issue["number"]

    branch_keys: dict[str, str] = {}
    for ticket in tickets.values():
        branch = ticket.branch
        other = branch_keys.get(branch)
        require(other is None, f"Branch collision for {branch}: {other} and {ticket.key}")
        branch_keys[branch] = ticket.key

    for key, issue in index.items():
        t = tickets[key]
        body = issue.get("body") or ""
        t.details = (t.details + "\n" + body).strip()
        deps = re.search(r"^(?:#+\s*)?(?:dependencies|depends on)\s*:\s*([^\n]+)", body, re.IGNORECASE | re.MULTILINE)
        if not deps:
            deps = re.search(r"^##[ \t]+Dependencies[ \t]*\r?\n(.*?)(?=^#{1,6}[ \t]|\Z)",
                             body, re.MULTILINE | re.DOTALL | re.IGNORECASE)
        if deps:
            for dep in re.findall(rf"{KEY}|#\d+", deps[1], re.IGNORECASE):
                dep = by_number.get(dep, dep.upper())
                if dep not in t.after:
                    t.after.append(dep)
        related = [p for p in pulls if matches_pull(p, t, cfg)]
        direct = re.search(r"^Implemented in https://github\.com/" + re.escape(cfg["repository"])
                           + r"/commit/([0-9a-f]{40})\b", body, re.MULTILINE)
        merged = any(p["merged_at"] for p in related)
        if direct and landed and not merged and issue["state"] == "closed":
            merged = landed(direct[1])
        opened = [p for p in related if p["state"] == "open"]
        t.open_pr_urls = sorted(p["html_url"] for p in opened)
        t.done = issue["state"] == "closed" and merged
        if issue["state"] == "closed" and not t.done:
            t.reason = "closed without merge evidence"
        elif issue.get("assignees") and not opened:
            t.reason = "assigned"
        elif opened:
            t.pr = opened[0]["html_url"]
            t.reason = "open PR" if len(opened) == 1 else "conflicting PRs"
        elif any(p["merged_at"] for p in related) and not t.done:
            t.reason = "merged PR with open issue"
    for t in tickets.values():
        if not t.number:
            t.done = False
            t.reason = "missing GitHub issue"
    return graph(tickets)


def same_repo(pr, cfg):
    return (pr["head"].get("repo") or {}).get("full_name", "").lower() == cfg["repository"].lower()


def project_queue(tickets, members, priorities):
    ranks = {option: rank for rank, option in enumerate(priorities)}
    candidates = {number: ranks.get(priority, len(ranks))
                  for number, (status, priority) in members.items() if status == "Todo"}
    ordered = sorted(tickets.values(), key=lambda t: (
        candidates.get(t.number, len(ranks) + 1), t.number))
    return {t.key: replace(t, automatic=t.number in candidates) for t in ordered}


def select(tickets, options, busy, attempted, outside="outside backlog"):
    numbers = {"#" + str(t.number): t.key for t in tickets.values() if t.number}
    asked = [numbers.get(k, k) for k in options["ids"]]
    order = list(dict.fromkeys(asked)) if asked else list(tickets)
    eligible, skipped, unlocks = [], {}, {}
    for key in order:
        t = tickets.get(key)
        if not t:
            skipped[key] = "unknown ticket"
            continue
        missing = [tickets[d] for d in t.after if not tickets[d].done]
        reason = (outside if not asked and not t.automatic else
                  "already attempted" if key in attempted else "done" if t.done else
                  "manual verification" if t.manual else t.reason)
        if not reason and t.branch in busy:
            reason = "existing branch"
        if options["resume"] and reason in ("existing branch", "open PR"):
            reason = ""
        if not reason and missing:
            reason = "needs " + ", ".join(d.key for d in missing)
            if all(d.pr and d.reason == "open PR" and not d.manual for d in missing):
                unlocks[key] = list(dict.fromkeys(d.pr for d in missing))
        if reason:
            skipped[key] = reason
        else:
            eligible.append(key)
    limit = options["limit"]
    return {"eligible": eligible[:max(0, limit - len(attempted))] if limit else eligible,
            "skipped": skipped, "after_merge": unlocks}
