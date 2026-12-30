"""Validate structured review evidence and derive a recommendation."""
from pathlib import PurePosixPath

from .project import require

FINDING_GROUPS = {
    "defects": "Confirmed defects",
    "suggestions": "Suggestions",
    "coverage_gaps": "Coverage gaps",
    "unknowns": "Unknowns",
}
SEVERITIES = {"blocker", "high", "medium", "low", "info"}
CHECK_STATUSES = {"passed", "failed", "unavailable"}


def has_text(record, *keys):
    return isinstance(record, dict) and all(
        isinstance(record.get(key), str) and record[key].strip() for key in keys)


def relative_path(value):
    path = PurePosixPath(value)
    return not path.is_absolute() and ".." not in path.parts and str(path) != "."


def positive_line(value):
    return type(value) is int and value >= 1


def validate_review(review):
    require(isinstance(review, dict), "Expected an object for structured review evidence")
    findings = review.get("findings")
    require(isinstance(findings, dict) and findings.keys() <= FINDING_GROUPS.keys(),
            "Group review findings under defects, suggestions, coverage_gaps or unknowns")
    for items in findings.values():
        require(isinstance(items, list), "Each review finding group needs a list")
        for item in items:
            require(has_text(item, "severity", "path", "trigger", "impact", "verification")
                    and item["severity"] in SEVERITIES and relative_path(item["path"]),
                    "Each finding needs a severity, repository-relative path, trigger, impact and verification step")
            require(("line" not in item or positive_line(item["line"]))
                    and ("symbol" not in item or has_text(item, "symbol"))
                    and ("line" in item or "symbol" in item),
                    "Each finding needs a positive line number or a symbol")
    for key, statuses in (("checks", CHECK_STATUSES), ("manual_checks", CHECK_STATUSES | {"pending"})):
        items = review.get(key)
        require(isinstance(items, list) and all(
            has_text(item, "name", "status", "evidence") and item["status"] in statuses
            for item in items), f"Supply {key} as a list of names, statuses and evidence")
    feedback = review.get("feedback", [])
    require(isinstance(feedback, list) and all(isinstance(item, str) and item.strip()
                                             for item in feedback), "Expected a list for reviewer feedback")


def recommendation(notes):
    if notes is None or "review" not in notes:
        return "Recommendation unavailable", ["No structured review was supplied for this comparison."]

    review = notes["review"]
    findings = review["findings"]
    criteria = [item for item in notes.get("criteria", []) if item["status"] != "out of scope"]
    fixes = [f'{item["severity"].capitalize()} defect in {item["path"]}. {item["impact"]}'
             for item in findings.get("defects", []) if item["severity"] in {"blocker", "high"}]
    fixes.extend(f'Unmet criterion — {item["criterion"]}' for item in criteria if item["status"] == "unmet")
    verify = [f'Unverified criterion — {item["criterion"]}'
              for item in criteria if item["status"] == "unverified"]
    if not criteria:
        verify.append("The review needs evidence for in-scope acceptance criteria.")
    if findings.get("coverage_gaps") or findings.get("unknowns"):
        verify.append("The review records coverage gaps or unresolved questions.")
    for check in review["checks"] + review["manual_checks"]:
        if check["status"] == "failed":
            fixes.append(f'Failed check — {check["name"]}')
        elif check["status"] in {"unavailable", "pending"}:
            verify.append(f'{check["status"].capitalize()} check — {check["name"]}')

    if fixes:
        return "Fix first", fixes + verify
    if verify:
        return "Verify further", verify
    return "Ship", [f'Met criterion — {item["criterion"]}' for item in criteria]
