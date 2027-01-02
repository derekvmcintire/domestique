"""Local workflow measurements keyed by the existing worktree identity."""
import hashlib
import json
from collections import Counter
from statistics import median
from time import time_ns
from uuid import uuid4

from . import usage
from .project import save

NANOSECONDS = 1_000_000_000
END_WAIT = {"resume", "verify", "local", "published", "skipped"}
EVENTS = END_WAIT | {"start", "wait", "passed", "failed"}


def pending_items(tickets, options, attempted):
    ids = set(options["ids"])
    return sum(
        key not in attempted and not ticket.done and not ticket.manual
        and (key in ids or f"#{ticket.number}" in ids if ids else ticket.automatic)
        for key, ticket in tickets.items()
    )


def measure(events):
    starts = [event["at"] for event in events if event["event"] == "start"]
    if not starts:
        return None
    attempts = list(dict.fromkeys(event["attempt"] for event in events if event["event"] == "verify"))
    passed = {event["attempt"]: event["at"] for event in events
              if event["event"] == "passed" and event["attempt"] in attempts}
    elapsed = min(passed.values()) - min(starts) if passed else -1
    waits = waited = 0
    waiting_since = None
    for event in events:
        if event["event"] == "wait" and waiting_since is None:
            waiting_since = event["at"]
            waits += 1
        elif event["event"] in END_WAIT and waiting_since is not None:
            waited += event["at"] - waiting_since
            waiting_since = None
    return {"attempts": len(attempts), "first_passed": bool(attempts and attempts[0] in passed),
            "elapsed": elapsed / NANOSECONDS if elapsed >= 0 else None,
            "waits": waits, "waited": waited / NANOSECONDS if waiting_since is None else None}


class Scorecard:
    def __init__(self, store):
        self.root = store / "metrics"

    def item_directory(self, task):
        initial_run = task.get("metrics_run") or task["run"]
        identity = hashlib.sha256(f'{initial_run}\0{task["branch"]}'.encode()).hexdigest()
        return self.root / identity

    def record(self, task, event, attempt=None):
        path = self.item_directory(task) / (uuid4().hex + ".json")
        try:
            if path.resolve() != path:
                return
            save(path, {"event": event, "at": time_ns(), "attempt": attempt})
        except (OSError, ValueError, RuntimeError):
            # Metrics are advisory. Keep the workflow usable when local storage fails.
            return

    def measurement(self, task):
        try:
            directory = self.item_directory(task)
            if directory.resolve() != directory:
                return None
            events = []
            for path in directory.glob("*.json"):
                if path.is_symlink():
                    return None
                event = json.loads(path.read_text(encoding="utf-8"))
                if (event["event"] not in EVENTS or type(event["at"]) is not int or event["at"] < 0
                        or (event["event"] in {"verify", "passed", "failed"}
                            and not isinstance(event["attempt"], str))):
                    return None
                events.append(event)
            return measure(sorted(events, key=lambda event: event["at"]))
        except (OSError, ValueError, RuntimeError, TypeError, KeyError, OverflowError):
            return None

    def save_usage_result(self, task):
        reading = usage.actual(task)
        path = self.item_directory(task) / "usage" / "result.json"
        try:
            if path.resolve() != path:
                return
            if not reading or "usage_prediction" not in task:
                path.unlink(missing_ok=True)
                return
            save(path, {"profile": task["usage_prediction"]["profile"],
                        "host": reading["host"], "model": reading.get("model"), "effort": reading.get("effort"),
                        "total": reading["tokens"].get("total"),
                        "accepted": task["phase"] in ("local", "published") and not task.get("partial")})
        except (OSError, RuntimeError, ValueError):
            return

    def summarize(self, run, tickets, pull_states):
        attempted = set(run["attempted"])
        outcomes = {task["key"]: task for task in run["outcomes"]}
        delivery = Counter(task["phase"] for task in outcomes.values())
        pr_states = {key: pull_states.get(task.get("url"), "unavailable")
                     for key, task in outcomes.items() if task["phase"] == "published"}
        ready_states = {key: state for key, state in pr_states.items() if outcomes[key].get("ready")}
        draft_states = {key: state for key, state in pr_states.items() if key not in ready_states}
        adoption = Counter(draft_states.values())
        measured = [result for task in outcomes.values() if (result := self.measurement(task)) is not None]
        available = bool(measured) or not attempted
        elapsed = [item["elapsed"] for item in measured if item["elapsed"] is not None]
        waits_complete = available and all(item["waited"] is not None for item in measured)
        return {
            "usage": usage.summary(outcomes.values()),
            "started": len(attempted), "delivered_local": delivery["local"],
            "drafts_published": len(draft_states), "ready_prs_published": len(ready_states),
            "ready_pr_states": ready_states, "skipped": delivery["skipped"],
            "pending": pending_items(tickets, run["options"], attempted),
            "items_with_metrics": len(measured),
            "first_verification": {
                "passed": sum(item["first_passed"] for item in measured),
                "checked": sum(item["attempts"] > 0 for item in measured),
            } if available else None,
            "verification_retries": sum(max(0, item["attempts"] - 1) for item in measured)
            if available else None,
            "clarification_waits": sum(item["waits"] for item in measured) if available else None,
            "clarification_wait_seconds": sum(item["waited"] for item in measured) if waits_complete else None,
            "median_seconds_to_verification": median(elapsed) if elapsed else None,
            "active_human_seconds": None,
            "draft_adoption": {state: adoption[state]
                               for state in ("merged", "open", "closed_unmerged", "unavailable")},
            "draft_states": draft_states,
        }
