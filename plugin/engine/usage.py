"""Scoped host observations and repository-local empirical usage estimates."""
import hashlib
import json
import re
from collections import defaultdict

from .project import require

LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}")
COUNTERS = {"input", "output", "cached_input", "cache_creation", "cache_read", "reasoning", "total"}


def label(value):
    return isinstance(value, str) and LABEL.fullmatch(value) is not None


def settings(value):
    require(isinstance(value, dict) and value.keys() <= {
        "automatic_preview", "eligible_models", "approval_tokens", "planned_model", "reasoning_effort"
    }, "Invalid usage settings")
    require(type(value.get("automatic_preview", False)) is bool, "automatic_preview must be boolean")
    models = value.get("eligible_models", [])
    require(isinstance(models, list) and all(label(model) for model in models), "Invalid eligible_models")
    for key in ("planned_model", "reasoning_effort"):
        require(key not in value or label(value[key]), "Invalid planned route")
    require("approval_tokens" not in value or
            (type(value["approval_tokens"]) is int and value["approval_tokens"] > 0),
            "approval_tokens must be positive")


def observation(value):
    require(isinstance(value, dict) and value.get("host") in ("codex", "claude")
            and label(value.get("source")) and label(value.get("checkpoint")), "Invalid observation identity")
    common = {"host", "source", "checkpoint", "scope"}
    if value.get("scope") == "account":
        require(value.keys() == common | {"window_minutes", "remaining_percent", "observed_at", "reset_at"}
                and all(type(value[k]) is int for k in ("window_minutes", "observed_at", "reset_at"))
                and value["window_minutes"] > 0 and 0 < value["observed_at"] < value["reset_at"]
                and type(value["remaining_percent"]) in (int, float) and 0 <= value["remaining_percent"] <= 100,
                "Invalid account allowance observation")
    else:
        require(common | {"coverage", "tokens"} <= value.keys() <= common | {
            "coverage", "tokens", "model", "effort", "baseline"} and value["scope"] in ("ticket", "batch", "session")
            and value["coverage"] in ("inclusive", "parent", "worker", "unknown")
            and all(label(value[k]) for k in ("model", "effort") if k in value), "Invalid token observation")
        counts = value["tokens"]
        require(isinstance(counts, dict) and counts and counts.keys() <= COUNTERS
                and all(type(n) is int and n >= 0 for n in counts.values()), "Invalid token counters")
        if "baseline" in value:
            baseline = value["baseline"]
            require(value["scope"] in ("ticket", "batch") and isinstance(baseline, dict)
                    and baseline.keys() == counts.keys()
                    and all(type(v) is int and 0 <= v <= counts[k] for k, v in baseline.items()),
                    "Ticket counter boundaries must match without a reset")
    return value


def record(task, value):
    obs = observation(value)
    rows = task.setdefault("usage_observations", [])
    identity = ("host", "source", "checkpoint", "scope", "coverage")
    for old in rows:
        if all(old.get(k) == obs.get(k) for k in identity):
            require(old == obs, "Conflicting usage checkpoint")
            return
    rows.append(obs)


def actual(task, scope="ticket"):
    # Only one authoritative, end-to-end reading can establish its total.
    rows = [r for r in task.get("usage_observations", [])[task.get("usage_start_index", 0):]
            if r["scope"] == scope and r["coverage"] == "inclusive"]
    if len(rows) != 1:
        return {}
    row = rows[0]
    counts = {k: end - row.get("baseline", {}).get(k, 0) for k, end in row["tokens"].items()}
    if row["host"] == "codex" and "total" not in counts and {"input", "output"} <= counts.keys():
        counts["total"] = counts["input"] + counts["output"]
    return {**row, "tokens": counts}


def profile(ticket, cfg):
    text = ticket.title + " " + ticket.details
    words = len(text.split())
    kind = "documentation" if re.search(r"\b(docs|documentation|readme)\b", ticket.title, re.IGNORECASE) else "implementation"
    checks = hashlib.sha256(json.dumps(cfg["checks"]).encode()).hexdigest()[:16]
    return {"kind": kind, "description_words": "under-100" if words < 100 else "100-plus",
            "has_dependencies": bool(ticket.after), "checks": checks}


def history(store):
    samples = []
    for path in store.glob("metrics/*/usage/result.json"):
        try:
            if path.resolve() != path:
                continue
            row = json.loads(path.read_text())
            if (isinstance(row, dict) and isinstance(row.get("profile"), dict)
                    and type(row.get("total")) is int and row["total"] >= 0
                    and label(row.get("model")) and label(row.get("host")) and label(row.get("effort"))
                    and type(row.get("accepted")) is bool):
                samples.append(row)
        except (OSError, ValueError, RuntimeError):
            continue
    return samples


def estimate(profiles, samples, config):
    model, effort = config.get("planned_model"), config.get("reasoning_effort")
    items = {}
    for key, subject in profiles.items():
        groups = defaultdict(list)
        for row in samples:
            if row["profile"] == subject and (not effort or row["effort"] == effort):
                groups[(row["host"], row["model"], row["effort"])].append(row)
        matched = [rows for route, rows in groups.items() if route[1] == model]
        rows = matched[0] if len(matched) == 1 else []
        totals = [r["total"] for r in rows if r["accepted"]]
        bounds = [min(totals), max(totals)] if len(totals) >= 3 else None
        alternatives = []
        for route, other in groups.items():
            if (bounds and route[0] == rows[0]["host"] and route[2] == rows[0]["effort"]
                    and route[1] in config.get("eligible_models", []) and len(other) >= 3
                    and all(r["accepted"] for r in other) and max(r["total"] for r in other) < bounds[0]):
                alternatives.append((max(r["total"] for r in other), route[1]))
        items[key] = {"profile": subject, "completed_samples": len(totals), "token_range": bounds,
                      "confidence": "limited empirical range" if bounds else "sparse or unmatched history",
                      "work": "one implementation, review and verification cycle",
                      "host": rows[0]["host"] if rows else None,
                      "recommended_model": min(alternatives)[1] if alternatives else None,
                      "alternative_evidence": [{"model": alt, "upper_tokens": upper,
                                                "accepted": len(groups[(rows[0]["host"], alt, rows[0]["effort"])])}
                                               for upper, alt in sorted(alternatives)]}
    bounds_list = [item["token_range"] for item in items.values()]
    comparable = len({i["host"] for i in items.values()}) == 1
    return {"items": items, "planned_model": model, "reasoning_effort": effort,
            "token_range": [sum(b[i] for b in bounds_list) for i in (0, 1)]
            if comparable and all(bounds_list) else None,
            "account_allowance": None}


def summary(outcomes):
    items = {}
    hosts = set()
    totals = []
    checkpoints = set()
    allowances: list[dict] = []
    final_task = {}
    for task in outcomes:
        final_task = task
        observations = task.get("usage_observations", [])
        reading = actual(task)
        total = reading.get("tokens", {}).get("total")
        if total is not None:
            hosts.add(reading["host"])
            checkpoints.add((reading["host"], reading["source"], reading["checkpoint"]))
            totals.append(total)
        prediction = task.get("usage_prediction", {})
        bounds = prediction.get("token_range")
        items[task["key"]] = {"observations": [o for o in observations if o["scope"] != "account"],
                              "ticket_tokens": total, "estimated_tokens": bounds,
                              "within_estimate": bounds[0] <= total <= bounds[1]
                              if bounds and total is not None and prediction.get("host") == reading["host"] else None}
        allowances.extend(o for o in observations if o["scope"] == "account")
    combined = None
    if len(hosts) == 1 and len(checkpoints) == len(totals) == len(items):
        combined = sum(totals)
    # A whole-batch receipt must close at the final item. Never add child tickets to it.
    batch = actual(final_task, "batch")
    if batch:
        reported = batch["tokens"].get("total")
        if reported is not None:
            combined = reported if combined in (None, reported) else None
    return {"unit": "tokens", "tickets": items, "batch_tokens": combined,
            "account_allowance": allowances}
