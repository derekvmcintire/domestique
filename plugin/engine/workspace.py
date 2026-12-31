"""Git operations. Preserve work whenever identity or evidence is uncertain."""
import hashlib
import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

if sys.platform == "win32":
    import msvcrt
else:
    import fcntl

from .project import WORKTREE_LIST_ARGS, git, require


def common(root):
    return (root / git(root, "rev-parse", "--git-common-dir")).resolve()


def branches(root):
    refs = git(root, "for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes/origin")
    return {r.removeprefix("refs/heads/").removeprefix("refs/remotes/origin/")
            for r in refs.splitlines()}


def worktrees(root):
    result = {}
    for record in git(root, *WORKTREE_LIST_ARGS).split("\0\0"):
        fields = dict(line.split(" ", 1) for line in record.split("\0") if " " in line)
        if "branch" in fields:
            result[fields["branch"].removeprefix("refs/heads/")] = Path(fields["worktree"])
    return result


@contextmanager
def ticket_lock(store, branch):
    lock = store / "locks" / (branch.split("/")[1] + ".lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    # Keep the lock file in place so every process uses the same file.
    with lock.open("a+b") as stream:
        try:
            if sys.platform == "win32":
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError(f"Cannot lock {branch}; another operation may be in progress: {exc}") from exc
        yield


def check_identity(root, task):
    path = Path(task["path"])
    branch = task["branch"]
    require(worktrees(root).get(branch) == path and common(path) == common(root)
            and git(path, "branch", "--show-current") == branch,
            f"Workspace identity changed. Preserve {path}")
    return path


def prepare(root, cfg, ticket, resume, prior, *, remote_base, parent_sha=None):
    branch = ticket.branch
    path = common(root) / "domestique" / "trees" / branch.split("/")[1]
    registered = worktrees(root).get(branch)
    if resume:
        require(prior and prior["branch"] == branch and Path(prior["path"]) == path,
                "No matching Domestique workspace record. Inspect existing work first")
        if registered:
            check_identity(root, prior)
        else:
            require(not path.exists() and prior["phase"] == "published"
                    and git(root, "rev-parse", "refs/heads/" + branch) == prior["sha"],
                    "Cannot safely reconstruct workspace")
            git(root, "worktree", "add", str(path), branch)
        base_sha = prior["base"]
    else:
        require(not registered and branch not in branches(root) and not path.exists(),
                "Existing work detected. Inspect before resuming")
        namespace = "refs/remotes/origin/" if remote_base else "refs/heads/"
        base_sha = parent_sha or git(root, "rev-parse", "--verify", namespace + cfg["base"])
        git(root, "worktree", "add", "-b", branch, str(path), base_sha)
    return {"key": ticket.key, "number": ticket.number, "branch": branch,
            "path": str(path), "phase": "working", "created": not resume,
            "base": base_sha,
            "start": git(path, "rev-parse", "HEAD")}


def read_git(path, *args):
    environment = {**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": ""}
    return git(path, "--no-optional-locks", "-c", "core.fsmonitor=false", *args, env=environment)


def fingerprint(path):
    """Bind evidence to HEAD, index, tracked edits and all nonignored new files."""
    digest = hashlib.sha256()
    for args in (("rev-parse", "HEAD"), ("ls-files", "--stage", "-z"),
                 ("diff", "--binary", "--no-ext-diff", "--no-textconv", "HEAD", "--")):
        digest.update(read_git(path, *args).encode("utf-8", "surrogateescape"))
    for name in read_git(path, "ls-files", "--others", "--exclude-standard", "-z").split("\0"):
        if name:
            item = path / name
            digest.update(os.fsencode(name) + b"\0")
            digest.update(str(item.lstat().st_mode).encode())
            digest.update(os.fsencode(os.readlink(item)) if item.is_symlink() else item.read_bytes())
    return digest.hexdigest()


def clear_verification(task):
    for field in ("fingerprint", "results", "verification_passed", "batch_revision", "verified_tree"):
        task.pop(field, None)


def verify(path, task, checks, *, bind_tree=False):
    task["phase"] = "working"
    before = fingerprint(path)
    tree = staged_tree(path, task) if bind_tree else None
    results: list[dict] = []
    for args in checks:
        with tempfile.TemporaryFile() as log:
            try:
                code = subprocess.run(args, cwd=path, check=False, stdin=subprocess.DEVNULL, stdout=log,
                                      stderr=subprocess.STDOUT, timeout=900).returncode
            except (OSError, subprocess.TimeoutExpired) as exc:
                results.append({"command": args, "returncode": None})
                return {"passed": False, "checks": results, "failure": str(exc)}
            results.append({"command": args, "returncode": code})
            if code:
                log.seek(max(0, log.tell() - 1600))
                return {"passed": False, "checks": results,
                        "failure": log.read().decode(errors="replace")}
    require(before == fingerprint(path), "Checks changed files. Inspect and rerun verification")
    task.update(phase="verified", fingerprint=before, results=results)
    if tree is not None:
        task["verified_tree"] = tree
    return {"passed": True, "checks": results}


def remote_sha(root, branch):
    refs = git(root, "ls-remote", "--heads", "origin", "refs/heads/" + branch)
    return refs.split()[0] if refs else ""


def staged_tree(path, task):
    require(not git(path, "diff", "--name-only") and
            not git(path, "ls-files", "--others", "--exclude-standard"),
            "Inspect unstaged and untracked files before PR delivery")
    require(git(path, "rev-parse", "HEAD") == task["start"], "Unexpected commit during work")
    git(path, "diff", "--cached", "--check")
    return git(path, "write-tree")


def commit(path, task, title):
    verified_tree = task.get("verified_tree")
    require(verified_tree is not None, "Verify the staged tree before PR delivery")
    require(staged_tree(path, task) == verified_tree,
            "Staged tree differs from verification. Inspect and verify again")
    if git(path, "diff", "--cached", "--name-only"):
        git(path, "commit", "-m", title)
    sha = git(path, "rev-parse", "HEAD")
    require(git(path, "rev-parse", sha + "^{tree}") == verified_tree,
            "Commit tree differs from verification. Preserve the local commit")
    require(sha != task["base"] and not git(path, "status", "--porcelain"),
            "No change or unverified commit")
    return sha


def cleanup(root, task, provider):
    path = check_identity(root, task)
    branch, sha = task["branch"], task["sha"]
    if not task["created"]:
        return f"Retained resumed worktree {path}"
    pr = provider.lookup(branch, draft=not task.get("ready", False))
    require(pr and pr["head"]["sha"] == sha and pr["html_url"] == task["url"]
            and remote_sha(root, branch) == sha, "Published state changed")
    require(git(path, "rev-parse", "HEAD") == sha == git(root, "rev-parse", "refs/heads/" + branch),
            "Local revision changed")
    require(not git(path, "status", "--porcelain=v1", "--untracked-files=all", "--ignored=matching"),
            "Workspace contains tracked, untracked or ignored changes")
    git(root, "worktree", "remove", str(path))
    require(branch not in worktrees(root) and git(root, "rev-parse", "refs/heads/" + branch) == sha,
            "Check worktree registration and branch")
    return f"Released. To check out: git switch {branch}"
