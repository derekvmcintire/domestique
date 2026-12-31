"""Compare explicitly selected saved attempts. Values and targets belong to the project."""
import json
from collections import Counter
from pathlib import Path

from .project import require

CONTROLS = ("base_revision", "criteria", "fixture", "checks", "effective_model", "effective_effort", "tools")
GUIDANCE = ("configured_guidance", "supplied_guidance")
EVIDENCE = ("revision", "source", "observed", "functional_check", "clarifications", "rework",
            "human_acceptance", "active_review_minutes")
CARD_FIELDS = ("started", "delivered_local", "drafts_published", "ready_prs_published", "skipped", "pending", "items_with_metrics",
               "first_verification", "verification_retries", "clarification_waits", "active_human_seconds")


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def known(value):
    if isinstance(value, list):
        return all(known(item) for item in value)
    if isinstance(value, dict):
        return all(known(item) for item in value.values())
    return value is not None


def outcome_attempt(item, config, run):
    checks = item.get("results")
    require(checks is None or (isinstance(checks, list) and all(isinstance(c, dict) and "command" in c
            for c in checks)), "Invalid saved outcome check results")
    checked = isinstance(checks, list) and bool(checks)
    codes = [c.get("returncode") for c in checks] if checked else []
    functional = None
    if any(type(code) is int and code != 0 for code in codes):
        functional = False
    elif codes and all(type(code) is int and code == 0 for code in codes):
        # Older skipped outcomes may carry a previous attempt's passing results.
        if item.get("verification_passed", item.get("phase") != "skipped") is True:
            functional = True
    return {"ticket": item["key"], "id": item.get("run") or run, "revision": item.get("sha") or item.get("fingerprint"),
            "base_revision": item.get("base"), "configured_guidance": config.get("documents"),
            "checks": [c["command"] for c in checks] if checked else None,
            "functional_check": functional}


def read_group(paths):
    items = []
    cards = []
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        require(isinstance(data, dict), f"Expected an object in {path}")
        if "attempts" in data:
            require(type(data.get("schema")) is int and data["schema"] == 1,
                    "Unsupported saved-attempt schema")
            records = data["attempts"]
            field = "attempts"
        else:
            require(isinstance(data.get("outcomes"), list), "Supply a saved run summary or schema 1 attempts")
            require(isinstance(data.get("config", {}), dict) and all(isinstance(i, dict) for i in data["outcomes"]),
                    "Expected a saved configuration and outcome objects")
            records = [outcome_attempt(item, data.get("config", {}), data.get("id")) for item in data["outcomes"]]
            field = "outcomes"
        require(isinstance(records, list), "Expected an array of attempts")
        for index, record in enumerate(records):
            require(isinstance(record, dict) and all(isinstance(record.get(k), str) and record[k].strip()
                    for k in ("ticket", "id")), "Each attempt needs a ticket and stable id")
            target = record.get("target")
            require(target is None or target == "open" or (isinstance(target, dict) and target and known(target)),
                    "Use an expected observation object, an open target, or null")
            observed = record.get("observed")
            require(observed is None or isinstance(observed, dict), "Expected named observation values")
            for key in GUIDANCE:
                guides = record.get(key)
                require(guides is None or (isinstance(guides, list) and all(
                    isinstance(v, str) and v.strip() for v in guides)), f"Expected guide names for {key}")
            for key in ("clarifications", "rework"):
                entry = record.get(key)
                require(entry is None or (isinstance(entry, dict) and type(entry.get("count")) is int
                        and entry["count"] >= 0 and isinstance(entry.get("topics", []), list)
                        and all(isinstance(t, str) for t in entry.get("topics", []))),
                        f"Expected a count and optional recorded topics for {key}")
            item = {key: record.get(key) for key in ("ticket", "id", "target", *CONTROLS, *GUIDANCE, *EVIDENCE)}
            for key in GUIDANCE:
                if item[key] is not None:
                    item[key] = sorted(set(item[key]))
            item["record"] = f"{path}#/{field}/{index}"
            items.append(item)
        if data.get("scorecard") is not None:
            card = data["scorecard"]
            require(isinstance(card, dict), "Expected a saved batch scorecard")
            cards.append({"record": str(path), "scope": "whole saved batch",
                          **{k: card[k] for k in CARD_FIELDS if k in card}})
    return items, cards


def score(item):
    target = item["target"]
    if target == "open":
        return "open"
    observed = item["observed"]
    if target is None or observed is None:
        return "unknown"
    compared = [encoded(observed[k]) == encoded(v) for k, v in target.items() if known(observed.get(k))]
    if not all(compared):
        return "missed"
    return "met" if len(compared) == len(target) else "unknown"


def summarize(items):
    statuses = Counter(score(item) for item in items)
    values = Counter(encoded(item["observed"]) for item in items if item["observed"] is not None)
    incomplete = sum(not known(item["observed"]) or (isinstance(item["target"], dict) and
                     not all(known(item["observed"].get(k)) for k in item["target"])) for item in items)
    summary = {"attempts": len(items), "target": {k: statuses[k] for k in ("met", "missed", "open", "unknown")},
               "observations": [{"value": json.loads(v), "count": n} for v, n in values.items()],
               "missing_observations": incomplete,
               "consistent_observations": len(values) == 1 if items and not incomplete else None,
               "evidence": items}
    for field in ("clarifications", "rework"):
        entries = [item[field] for item in items if item[field] is not None]
        summary[field] = {"recorded_attempts": len(entries), "total": sum(e["count"] for e in entries) if entries else None,
                          "topic_mentions": dict(Counter(t for e in entries for t in e.get("topics", [])))}
    return summary


def compare_ticket(control, candidate):
    groups = [control, candidate]
    differences = {}
    missing = {}
    for field in (*CONTROLS, *GUIDANCE, "target", "revision"):
        missing_ids = [item["record"] for group in groups for item in group if not known(item[field])]
        if missing_ids:
            missing[field] = missing_ids
        if field == "revision":
            continue  # Each observed result has its own revision. Compare starting revisions as controls.
        distinct = [sorted({encoded(item[field]) for item in group if known(item[field])}) for group in groups]
        if len(set(distinct[0] + distinct[1])) > 1:
            differences[field] = {label: [json.loads(v) for v in values]
                                  for label, values in zip(("control", "candidate"), distinct)}
    confounders = sorted(set(differences).intersection(CONTROLS))
    if not control or not candidate:
        interpretation = "This ticket has no corresponding attempts in one group."
    elif all(item["target"] == "open" for group in groups for item in group):
        interpretation = "The target was explicitly left open. Describe the observed variation without judging it."
    elif confounders:
        interpretation = "Other recorded inputs varied: " + ", ".join(confounders) + ". Attribution is unresolved."
    elif missing:
        interpretation = "The records leave comparison evidence unknown: " + ", ".join(missing) + "."
    elif "target" in differences:
        interpretation = "Targets differ. Counts refer to the target declared for each attempt."
    else:
        interpretation = "Compare observed target matches under the recorded inputs."
    return {"interpretation": interpretation, "matched": bool(control and candidate), "control": summarize(control), "candidate": summarize(candidate),
            "differences": differences, "missing": missing}


def intervention_suggestion(ticket, result):
    rows = result["control"]["evidence"] + result["candidate"]["evidence"]
    if not result["matched"] or result["differences"] or result["missing"]:
        return None
    if not all(isinstance(r["target"], dict) for r in rows):
        return None
    for field in ("clarifications", "rework"):
        topics = Counter(t for row in rows if row[field] and row[field]["count"] > 0
                         for t in set(row[field].get("topics", [])))
        if topics:
            topic, attempts = min(topics.items(), key=lambda item: (-item[1], item[0]))
            if attempts >= 2:
                return {"ticket": ticket, "where": "ticket intake",
                        "change": f"Resolve the recorded topic '{topic}' in the implementation handoff.",
                        "hypothesis": f"{attempts} attempts recorded {field} on this topic.",
                        "rerun": f"Repeat with matched inputs and compare recorded {field} and target matches."}
    return None


def suggestion(ticket, result):
    changes = result["differences"]
    if not result["matched"] or result["missing"] or set(changes) - set(GUIDANCE):
        return None
    control, candidate = result["control"], result["candidate"]
    if control["target"]["missed"] != control["attempts"] or candidate["target"]["met"] != candidate["attempts"]:
        return None
    delivery = changes.get("supplied_guidance")
    if not delivery or len(delivery["control"]) != 1 or len(delivery["candidate"]) != 1:
        return None
    before, after = set(delivery["control"][0]), set(delivery["candidate"][0])
    added = sorted(after - before)
    if len(added) != 1 or before - after:
        return None
    guide = added[0]
    configured = changes.get("configured_guidance")
    if configured and (len(configured["control"]) != 1 or len(configured["candidate"]) != 1
                       or set(configured["candidate"][0]) != set(configured["control"][0]) | {guide}):
        return None
    return {"ticket": ticket, "where": "setup and implementation handoff",
            "change": f"Supply {guide} in the implementation handoff. Register it during setup if needed.",
            "hypothesis": "Recorded guide delivery coincided with adherence to the declared target.",
            "rerun": "Hold the other recorded inputs fixed, confirm guide delivery, and measure target matches again."}


def compare_attempts(control_paths: list[Path], candidate_paths: list[Path]):
    control, control_cards = read_group(control_paths)
    candidate, candidate_cards = read_group(candidate_paths)
    keys = [(item["ticket"], item["id"]) for item in [*control, *candidate]]
    require(len(set(keys)) == len(keys), "Repeated ticket/attempt identity across selected records")
    results = {}
    recommendation = None
    for ticket in sorted({key for key, _ in keys}):
        result = compare_ticket([item for item in control if item["ticket"] == ticket],
                                [item for item in candidate if item["ticket"] == ticket])
        results[ticket] = result
        if recommendation is None:
            recommendation = suggestion(ticket, result) or intervention_suggestion(ticket, result)
    return {"tickets": results, "recommendation": recommendation,
            "scorecards": {"control": control_cards, "candidate": candidate_cards}}
