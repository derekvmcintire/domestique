"""Repair an existing PR in a detached worktree, with revision-bound publication."""
import json
import re
import subprocess
import uuid

from . import workspace as ws
from .github import GitHub
from .project import git, optional, read_config, require, save


def snapshot(root, cfg, number):
    pull = json.loads(GitHub(root, cfg).api(f"/pulls/{number}"))
    require(pull["number"] == number and pull["state"] == "open", "Expected an open PR")
    draft = pull["draft"]
    require(type(draft) is bool and cfg.get("allow_drafts" if draft else "allow_ready_prs"),
            "Project must enable delivery for this PR's draft or ready status")
    repo = cfg["repository"].lower()
    result = {"repository": repo, "number": number, "draft": draft, "url": pull["html_url"]}
    for side in ("base", "head"):
        ref = pull[side]
        require((ref.get("repo") or {}).get("full_name", "").lower() == repo,
                "Both PR branches must belong to the configured repository")
        branch = ref["ref"]
        git(root, "check-ref-format", "refs/heads/" + branch)
        sha = ws.remote_sha(root, branch)
        require(re.fullmatch("[a-f0-9]{40}", sha), f"PR {side} branch is missing")
        # The PR can report a stale base SHA after another PR advances the target.
        # Use the live target tip, but require the head to match the selected PR.
        if side == "head":
            require(ref["sha"] == sha, "PR head moved")
        result[side] = sha
        result[side + "_ref"] = branch
    require(result["head_ref"] != result["base_ref"], "Expected distinct PR branches")
    return result


def fix_conflicts(root, cfg, number, publish=None):
    require(number > 0, "Expected a positive PR number")
    require(cfg["allow_drafts"] or cfg.get("allow_ready_prs"), "PR delivery is disabled")
    info = snapshot(root, cfg, number)
    key = publish[0] if publish else uuid.uuid4().hex
    require(re.fullmatch("[a-f0-9]{32}", key), "Invalid repair ID")
    store = ws.common(root) / "domestique" / "conflicts"
    path = store / key
    record = store / (key + ".json")
    if publish:
        with ws.ticket_lock(store, "repair/" + key):
            require(json.loads(record.read_text()) == info, f"PR changed. Preserve {path}")
            return deliver(root, cfg, info, path, publish[1])

    head, base = info["head"], info["base"]
    git(root, "fetch", "--no-tags", "--no-recurse-submodules", "origin", head, base)
    git(root, "worktree", "add", "--detach", str(path), head)
    try:
        git(path, "-c", "rerere.enabled=false", "merge", "--no-commit", "--no-ff", base)
    except ValueError as error:
        paths = git(path, "diff", "--name-only", "--diff-filter=U", "-z")
        if not paths or optional(path, "rev-parse", "--verify", "MERGE_HEAD") != base:
            raise ValueError(f"Merge failed. Inspect {path}: {error}") from error
        save(record, info)
        return dict(info, status="conflicts", id=key, path=str(path), paths=paths.rstrip("\0").split("\0"))
    if optional(path, "rev-parse", "--verify", "MERGE_HEAD"):
        git(path, "merge", "--abort")
    git(root, "worktree", "remove", str(path))
    return dict(info, status="clean")


def deliver(root, cfg, info, path, tree):
    number, base, head = info["number"], info["base"], info["head"]
    task = {"start": head}

    def check_merge():
        require(ws.common(path) == ws.common(root) and not git(path, "branch", "--show-current")
                and git(path, "rev-parse", "--verify", "MERGE_HEAD") == base,
                "Expected the original detached merge")
        require(not git(path, "ls-files", "-u") and ws.staged_tree(path, task) == tree,
                "Resolve all conflicts and review the current staged tree")

    check_merge()
    checks = ws.verify(path, task, cfg["checks"], bind_tree=True)
    if not checks["passed"]:
        return dict(checks, path=str(path))
    check_merge()
    require(task["verified_tree"] == tree, "Reviewed tree changed")
    git(path, "commit", "-m", f"Resolve merge conflicts for PR #{number}")
    sha = git(path, "rev-parse", "HEAD")
    require(git(path, "show", "-s", "--format=%T %P", sha) == f"{tree} {head} {base}"
            and not git(path, "status", "--porcelain"), "Unexpected merge commit or local changes")
    require(read_config(root) == cfg and snapshot(root, cfg, number) == info,
            f"Project or PR changed. Preserve {sha} in {path}")
    try:
        git(root, "push", "--no-follow-tags", "--recurse-submodules=no", "origin",
            f"{sha}:refs/heads/{info['head_ref']}")
        require(snapshot(root, cfg, number) == dict(info, head=sha), "Unexpected PR state")
    except (ValueError, OSError, KeyError, subprocess.TimeoutExpired) as error:
        raise ValueError(f"Delivery unconfirmed. Compare {sha} in {path} with PR #{number}: {error}") from error
    retained = None
    if git(path, "rev-parse", "HEAD") == sha and not git(path, "status", "--porcelain", "--ignored"):
        git(root, "worktree", "remove", str(path))
    else:
        retained = str(path)
    return dict(checks, status="updated", url=info["url"], sha=sha, retained=retained)
