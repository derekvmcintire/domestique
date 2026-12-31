"""Collect read-only Git facts and pair them with revision-bound review notes."""
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import workspace as ws
from .project import require
from .queue import KEY, Ticket
from .report_html import render
from .report_review import has_text, positive_line, relative_path, validate_review

SCHEMA = 1
CRITERIA = {"met", "unmet", "unverified", "out of scope"}
STEP_KINDS = {"new", "changed", "structural", "supporting"}
NOTE_LISTS = ("risks", "untested", "indirect", "generated", "questions")


def ticket_key(value):
    key = "#" + value if value.isascii() and value.isdigit() else value.upper()
    require(re.fullmatch(rf"(?:{KEY}|#[1-9][0-9]*|DIRECT-T[0-9A-F]{{32}})", key),
            "Use a ticket key, issue number, or Domestique run ID")
    return key


def matches(task, key):
    return task["key"] == key or (task["number"] and f"#{task['number']}" == key)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def find_task(store, subject, chosen_ticket):
    if re.fullmatch("[0-9a-f]{32}", subject):
        run = read_json(store / "runs" / (subject + ".json"))
        require(run["id"] == subject, "Run identity changed")
        entries = [*run["outcomes"]]
        if run["active"]:
            if chosen_ticket is None:
                return run["active"]
            entries.append(run["active"])
        if chosen_ticket is not None:
            if run.get("batch"):
                entries = [task for task in entries if task["key"] == chosen_ticket]
                require(len(entries) == 1, "Select one recorded batch item by its exact ID")
            else:
                key = ticket_key(chosen_ticket)
                entries = [task for task in entries if matches(task, key)]
        require(len(entries) == 1, "Select one ticket from this run with --ticket")
        return entries[0]
    require(chosen_ticket is None, "--ticket selects a ticket within a run")
    key = ticket_key(subject)
    record = store / (Ticket(key, "").branch.split("/")[1] + ".json")
    if record.is_file():
        task = read_json(record)
        require(matches(task, key), "Ticket identity changed")
        return task
    require(key.startswith("#"), "No local record for this ticket")
    entries = [read_json(path) for path in store.glob("*.json")]
    entries = [task for task in entries if matches(task, key)]
    require(len(entries) == 1, "No unique local record for this issue number")
    return entries[0]


def resolve(path, ref):
    return ws.read_git(path, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}")


def change_list(path, source, *refs):
    fields = iter(ws.read_git(path, "diff", "--name-status", "-z", "--find-renames",
                           "--no-ext-diff", "--no-textconv", *refs, "--").split("\0"))
    for status in fields:
        if status:
            name = next(fields)
            previous = ""
            if status.startswith(("R", "C")):
                previous, name = name, next(fields)
            yield {"path": name, "previous": previous, "status": status, "source": source}


def collect(root, task=None, *, base_ref=None, head_ref=None):
    path = root
    local_fingerprint = None
    local = bool(task and task["phase"] != "published")
    if task:
        base = resolve(root, task["base"])
        if local:
            record = ws.common(root) / "domestique" / (task["branch"].split("/")[1] + ".json")
            require(read_json(record)["run"] == task["run"],
                    "Another run owns the worktree. Review an immutable revision instead")
            path = ws.check_identity(root, task)
            local_fingerprint = ws.fingerprint(path)
            head = resolve(path, "HEAD")
        else:
            head = resolve(root, task["sha"])
    else:
        base_tip, head = resolve(root, base_ref), resolve(root, head_ref)
        bases = ws.read_git(root, "merge-base", "--all", base_tip, head).splitlines()
        require(len(bases) == 1, "Comparison requires one common base commit")
        base = bases[0]

    changes = list(change_list(path, "Committed", base, head))
    if local:
        changes.extend(change_list(path, "Staged", "--cached", head))
        changes.extend(change_list(path, "Unstaged"))
        for name in ws.read_git(path, "ls-files", "--others", "--exclude-standard", "-z").split("\0"):
            if name:
                changes.append({"path": name, "previous": "", "status": "?", "source": "Untracked"})
        require(local_fingerprint == ws.fingerprint(path), "Worktree changed during inspection. Retry")

    return {"schema": SCHEMA, "ticket": task["key"] if task else None,
            "pull_request": task.get("url") if task and not local else None,
            "basis": {"base": base, "head": head, "fingerprint": local_fingerprint},
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "commit_count": int(ws.read_git(path, "rev-list", "--count", f"{base}..{head}")),
            "file_count": len({change["path"] for change in changes}), "changes": changes}


def validate_notes(notes, basis):
    require(isinstance(notes, dict) and type(notes.get("schema")) is int and notes["schema"] == SCHEMA,
            "Unsupported walkthrough notes schema")
    require(notes.get("basis") == basis,
            "Walkthrough notes do not match the current comparison. Refresh the notes")
    require(has_text(notes, "purpose", "approach", "fit"), "Supply purpose, approach and ticket fit")
    criteria = notes.get("criteria", [])
    require(isinstance(criteria, list) and all(
        has_text(item, "criterion", "status", "evidence") and item["status"] in CRITERIA
        for item in criteria), "Each criterion needs a status and evidence")
    flows = notes.get("flows", [])
    require(isinstance(flows, list), "Walkthrough flows must be a list")
    for flow in flows:
        require(has_text(flow, "name") and isinstance(flow.get("steps"), list) and flow["steps"],
                "Each flow needs a name and ordered steps")
        for step in flow["steps"]:
            require(has_text(step, "kind", "behavior", "path", "symbol") and step["kind"] in STEP_KINDS,
                    "Each step needs a behavior, kind, file path and symbol")
            require(relative_path(step["path"]) and positive_line(step.get("line")),
                    "Use a repository-relative file path and positive line number for each step")
    for name in NOTE_LISTS:
        values = notes.get(name, [])
        require(isinstance(values, list) and all(isinstance(value, str) and value.strip()
                                                for value in values), f"Expected a list for {name}")
    terms = notes.get("terms", [])
    require(isinstance(terms, list) and all(has_text(term, "term", "meaning") for term in terms),
            "Each term needs a meaning")
    if "review" in notes:
        validate_review(notes["review"])
    return notes


def write_report(root, store, facts, notes, output):
    if output:
        destination = output.resolve()
        sources = {root, *ws.worktrees(root).values(), ws.common(root)}
        require(not any(destination.is_relative_to(path) for path in sources),
                "Choose an output file outside the repository and its worktrees")
        # Both files are on the same filesystem. Linking creates the target exclusively.
        directory = destination.parent
    else:
        directory = store / "reports"
        require(directory.resolve() == directory, "Reports directory must not be a symlink")
        directory.mkdir(parents=True, exist_ok=True)
    body = render(facts, notes)
    with tempfile.NamedTemporaryFile("w", dir=directory, prefix="walkthrough-", suffix=".html",
                                     encoding="utf-8", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(body)
            stream.flush()
            if output:
                os.link(temporary, destination)
        except (OSError, ValueError):
            temporary.unlink()
            raise
    if output:
        temporary.unlink()
        return destination
    return temporary


def report(root, args):
    store = ws.common(root) / "domestique"
    recorded = args.subject is not None
    require(recorded != (args.base is not None and args.head is not None),
            "Supply a ticket or run, or both --base and --head")
    require(not recorded or (args.base is None and args.head is None),
            "--base and --head are for explicit comparisons")
    require(recorded or args.ticket is None, "--ticket selects a ticket within a run")
    require(not args.metadata or args.output is None, "--metadata does not write a report")
    task = find_task(store, args.subject, args.ticket) if recorded else None
    facts = collect(root, task, base_ref=args.base, head_ref=args.head)
    if args.metadata:
        return facts
    notes = validate_notes(read_json(args.notes), facts["basis"]) if args.notes else None
    path = write_report(root, store, facts, notes, args.output)
    return {"path": str(path), "ticket": facts["ticket"], "basis": facts["basis"]}
