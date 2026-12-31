"""Normalize and reconcile a private, user-selected list of local tasks."""
import hashlib
import json
from dataclasses import dataclass
from graphlib import TopologicalSorter

from .project import require
from .queue import Ticket, graph


@dataclass
class BatchTicket(Ticket):
    workspace_id: str = ""

    @property
    def branch(self):
        return "aw/batch-" + self.workspace_id


def task_fields(item):
    return {key: item[key] for key in ("id", "title", "instructions", "after")}


def reconcile(items, previous, completed, *, namespace, updating):
    require(isinstance(items, list) and items, "Supply a nonempty JSON array of selected items")
    assigned = set(previous)
    for item in items:
        require(isinstance(item, dict) and {"title", "instructions", "after"} <= item.keys()
                and item.keys() <= {"id", "title", "instructions", "after"},
                "Each item needs a title, instructions and dependencies")
        ident = item.get("id")
        if ident is not None:
            require(isinstance(ident, str) and ident and ident.strip() == ident,
                    "Use a nonempty item identity without surrounding whitespace")
            assigned.add(ident)
        else:
            require(not updating, "Use the reviewed identities when updating a selected batch")

    next_identity = 1
    updated: dict[str, dict] = {}
    for item in items:
        ident = item.get("id")
        if ident is None:
            while f"ITEM-{next_identity}" in assigned:
                next_identity += 1
            ident = f"ITEM-{next_identity}"
            assigned.add(ident)
        require(ident not in updated, f"Duplicate selected identity {ident}")
        for field in ("title", "instructions"):
            require(isinstance(item[field], str) and item[field].strip(),
                    f"Selected item {ident} needs nonempty {field}")
        after = item["after"]
        require(isinstance(after, list) and all(isinstance(dep, str) and dep.strip() for dep in after),
                f"Selected item {ident} needs a list of dependency identities")
        workspace_id = hashlib.sha256(f"{namespace}\0{ident}".encode()).hexdigest()[:32]
        entry = {"id": ident, "title": item["title"], "instructions": item["instructions"],
                 "after": list(dict.fromkeys(after)), "workspace_id": workspace_id, "selected": True}
        if ident in completed:
            require(task_fields(entry) == task_fields(previous[ident]),
                    f"Accepted item {ident} changed. Use its reviewed definition or a new follow-up identity")
        updated[ident] = entry

    omitted = previous.keys() - updated.keys()
    for ident, entry in updated.items():
        if ident not in previous:
            require(not any(previous[old]["title"] == entry["title"]
                            or previous[old]["instructions"] == entry["instructions"] for old in omitted),
                    f"Ambiguous selected item {ident}. Confirm its existing or new identity")
    for ident, entry in previous.items():
        if ident not in updated:
            updated[ident] = {**entry, "selected": False}
    return updated


def snapshot(entries, completed):
    tickets: dict[str, Ticket] = {
        ident: BatchTicket(ident, "Selected batch item", entry["after"], done=ident in completed,
                           automatic=entry["selected"], workspace_id=entry["workspace_id"])
        for ident, entry in entries.items()
    }
    unresolved = {dependency for item in entries.values() for dependency in item["after"]} - entries.keys()
    for key in sorted(unresolved):
        tickets[key] = Ticket(key, "Unresolved prerequisite", automatic=False)
    return graph(tickets)


def changes(previous, reviewed):
    changed = {}
    for ident, entry in reviewed.items():
        if ident in previous:
            fields = [key for key in ("title", "instructions", "after", "selected")
                      if previous[ident][key] != entry[key]]
            if fields:
                changed[ident] = fields
    return changed


class SelectedBatch:
    def __init__(self, path, run):
        self.path = path
        self.run = run

    def entries(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def completed(self, entries):
        accepted = {task["key"] for task in self.run["outcomes"]
                    if task["phase"] == "local" and not task.get("partial")
                    and task["key"] in entries
                    and task.get("batch_revision") == definition(entries[task["key"]])}
        prerequisites = {key: entry["after"] for key, entry in entries.items()}
        completed: set[str] = set()
        for key in TopologicalSorter(prerequisites).static_order():
            if key in accepted and all(dep in completed for dep in prerequisites[key]):
                completed.add(key)
        return completed

    def snapshot(self):
        entries = self.entries()
        return snapshot(entries, self.completed(entries))

    def revision(self, key):
        entries = self.entries()
        item = entries[key]
        require(item["selected"], f"Active item {key} was removed from the selected batch. "
                "Use skip to continue, or restore and verify it again")
        completed = self.completed(entries)
        require(all(dep in completed for dep in item["after"]),
                "Selected item's prerequisites require completed verification")
        return definition(item)


def definition(item):
    payload = json.dumps(task_fields(item), sort_keys=True).encode()
    return hashlib.sha256(payload).hexdigest()
