"""Discover repository conventions without executing project code."""
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

CONFIG = ".workflow/config.json"
WORKTREE_LIST_ARGS = ("worktree", "list", "--porcelain", "-z")
JIRA_SITE = re.compile(r"https://[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.atlassian\.net")
JIRA_ORDER = {"priority": "priority DESC", "oldest": "created ASC", "newest": "created DESC"}
JIRA_ID = re.compile(r"[1-9][0-9]*")
PROJECT_URL = re.compile(r"https://github\.com/(users|orgs)/([\w.-]+)/projects/([1-9][0-9]*)/?")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def command(cwd, *args, timeout=90, env=None):
    result = subprocess.run(args, cwd=cwd, capture_output=True, timeout=timeout, env=env,
                            check=False, stdin=subprocess.DEVNULL)
    if result.returncode:
        error = result.stderr.decode("utf-8", errors="replace").strip()[-600:]
        raise ValueError(f"{args[0]} {args[1]} failed: {error}")
    return result.stdout.decode("utf-8", errors="surrogateescape").rstrip("\n")


def git(root, *args, env=None):
    return command(root, "git", *args, env=env)


def optional(root, *args):
    try:
        return git(root, *args)
    except ValueError:
        return ""


def identity(url):
    match = re.fullmatch(r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
                         r"([\w.-]+/[\w.-]+?)(?:\.git)?/?", url, re.IGNORECASE)
    return match[1] if match else ""


def discover(root):
    remote = identity(optional(root, "remote", "get-url", "origin"))
    base = optional(root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    base = base.removeprefix("origin/") or optional(root, "branch", "--show-current")
    docs = sorted(str(p.relative_to(root)) for p in root.glob("docs/*.md"))
    files = [p for p in ("AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md", "README.md")
             if (root / p).is_file()] + docs
    backlog = next((p for p in docs if "backlog" in p.lower()), "")
    provider = "github" if remote else ("markdown" if backlog else "none")
    checks: list[list[str]] = []
    if (root / "package.json").is_file():
        scripts = json.loads((root / "package.json").read_text()).get("scripts", {})
        tool = next((name for name, lock in (("pnpm", "pnpm-lock.yaml"), ("yarn", "yarn.lock"))
                     if (root / lock).exists()), "npm")
        checks = [[tool, "run", key] for key in ("test", "typecheck", "lint", "build")
                  if key in scripts]
    elif (root / "tests").is_dir() and list((root / "tests").glob("test*.py")):
        checks = [["python3", "-m", "unittest", "discover", "-s", "tests"]]
    return {"documents": files, "ci": [str(p.relative_to(root)) for p in
                                       root.glob(".github/workflows/*")],
            "manifests": [p for p in ("package.json", "pyproject.toml", "pom.xml",
                                      "Cargo.toml", "go.mod", "Makefile", "build.gradle")
                          if (root / p).exists()],
            "existing": json.loads((root / CONFIG).read_text()) if (root / CONFIG).is_file() else None,
            "suggested": {"schema": 1, "provider": provider,
                          "repository": remote, "base": base, "backlog": backlog,
                          "documents": [p for p in files if p in ("AGENTS.md", "CLAUDE.md")
                                        or "standards" in p],
                          "manual_labels": [],
                          "blocked_labels": [], "checks": checks,
                          "allow_drafts": False, "allow_ready_prs": False}}


def validate_jira(cfg):
    require(isinstance(cfg, dict), "Jira configuration must be an object")
    required = {"site", "order", "ready_statuses", "accepted_statuses",
                "dependency_type", "dependency_direction"}
    require(required <= cfg.keys()
            and cfg.keys() <= required | {"project", "filter", "acceptance_field"},
            "Missing or unknown Jira configuration keys")
    require(isinstance(cfg["site"], str) and JIRA_SITE.fullmatch(cfg["site"]),
            "Use a Jira Cloud site such as https://example.atlassian.net")
    require(("project" in cfg) != ("filter" in cfg), "Configure one Jira project or saved filter")
    if "project" in cfg:
        require(isinstance(cfg["project"], str) and re.fullmatch(r"[A-Z][A-Z0-9_]*", cfg["project"]),
                "Use an uppercase Jira project key")
    else:
        require(isinstance(cfg["filter"], str) and JIRA_ID.fullmatch(cfg["filter"]),
                "Use a numeric Jira filter ID")
    require(isinstance(cfg["order"], str) and cfg["order"] in JIRA_ORDER, "Invalid Jira ordering")
    for name in ("ready_statuses", "accepted_statuses"):
        values = cfg[name]
        require(isinstance(values, list) and values and all(
            isinstance(value, str) and JIRA_ID.fullmatch(value) for value in values),
            f"Provide Jira status IDs for {name}")
    require(not set(cfg["ready_statuses"]) & set(cfg["accepted_statuses"]),
            "Jira ready and accepted statuses must be distinct")
    require(isinstance(cfg["dependency_type"], str) and JIRA_ID.fullmatch(cfg["dependency_type"]),
            "Use a numeric Jira dependency link type ID")
    require(cfg["dependency_direction"] in ("inwardIssue", "outwardIssue"),
            "Jira dependency direction must be inwardIssue or outwardIssue")
    if "acceptance_field" in cfg:
        value = cfg["acceptance_field"]
        require(isinstance(value, str) and re.fullmatch(r"customfield_[1-9][0-9]*", value),
                "Use a Jira acceptance field ID such as customfield_10001")


def validate(root, cfg):
    require(isinstance(cfg, dict), "Configuration must be an object")
    fields = {"schema", "provider", "repository", "base", "backlog", "documents",
              "manual_labels", "blocked_labels", "checks", "allow_drafts"}
    from .usage import settings
    settings(cfg.get("usage", {}))
    actual = set(cfg) - {"github_project", "jira", "allow_ready_prs", "usage", "default_delivery"}
    require(actual == fields, f"Missing or unknown keys: {sorted(fields ^ actual)}")
    require(type(cfg["schema"]) is int and cfg["schema"] == 1, "Unsupported config schema")
    require(cfg["provider"] in ("github", "markdown", "none", "jira"),
            "Use github, markdown, jira or none")
    require(("jira" in cfg) == (cfg["provider"] == "jira"),
            "Jira settings require the jira provider")
    if "jira" in cfg:
        validate_jira(cfg["jira"])
        require(not cfg["backlog"], "Jira requires an empty Markdown backlog path")
    require(type(cfg["allow_drafts"]) is bool, "allow_drafts must be boolean")
    require(type(cfg.get("allow_ready_prs", False)) is bool, "allow_ready_prs must be boolean")
    delivery = cfg.get("default_delivery", "local")
    require(delivery in ("local", "draft"), "default_delivery must be local or draft")
    require(delivery != "draft" or cfg["allow_drafts"], "Draft default_delivery requires allow_drafts")
    for key in ("repository", "base", "backlog"):
        require(isinstance(cfg[key], str), f"{key} must be a string")
    if "github_project" in cfg:
        url = cfg["github_project"]
        require(isinstance(url, str) and PROJECT_URL.fullmatch(url),
                "Use a GitHub Project URL ending in /projects/NUMBER")
        require(cfg["provider"] == "github" and not cfg["backlog"],
                "A GitHub Project requires the github provider and an empty backlog path")
    require(cfg["base"] and not cfg["base"].startswith("-"), "Expected a base branch")
    git(root, "check-ref-format", "refs/heads/" + cfg["base"])
    if cfg["provider"] == "github" or cfg["allow_drafts"] or cfg.get("allow_ready_prs", False):
        require(re.fullmatch(r"[\w.-]+/[\w.-]+", cfg["repository"]), "Use owner/repo")
        for flags in ([], ["--push"]):
            urls = git(root, "remote", "get-url", *flags, "--all", "origin").splitlines()
            require(len(urls) == 1 and identity(urls[0]).lower() == cfg["repository"].lower(),
                    "Expected one origin matching repository for fetch and push")
    if cfg["provider"] == "markdown":
        require(cfg["backlog"], "Markdown needs a backlog")
    if cfg["provider"] == "none":
        require(not cfg["backlog"], "No-backlog mode requires an empty backlog path")
    for key in ("documents", "manual_labels", "blocked_labels"):
        require(isinstance(cfg[key], list) and all(isinstance(v, str) and v.strip()
                                                    for v in cfg[key]), f"Invalid {key}")
    for path in cfg["documents"] + ([cfg["backlog"]] if cfg["backlog"] else []):
        file = root / path
        require(not Path(path).is_absolute() and file.resolve().is_relative_to(root.resolve())
                and file.is_file(), f"Missing or external file: {path}")
    checks = cfg["checks"]
    require(isinstance(checks, list) and checks and all(
        isinstance(c, list) and c and all(isinstance(x, str) and x for x in c)
        for c in checks), "Provide checks as a nonempty array of argument arrays")
    return cfg


def read_config(root):
    path = root / CONFIG
    require(path.is_file(), "Run setup-workflow first")
    return validate(root, json.loads(path.read_text()))


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")
    Path(stream.name).replace(path)


def configure(root, proposal, replace):
    cfg = validate(root, json.loads(proposal.read_text()))
    path = root / CONFIG
    require(path.resolve().is_relative_to(root.resolve()) and not path.is_symlink(),
            "Refusing external configuration path")
    if path.exists():
        if json.loads(path.read_text()) == cfg:
            return "unchanged"
        require(replace, "Existing config differs. Inspect the diff before --replace")
    save(path, cfg)
    return "configured"


def is_executable(root, command):
    if os.path.dirname(command):
        path = root / command
        return path.is_file() and os.access(path, os.X_OK)
    return shutil.which(command) is not None


def doctor(root, cfg):
    tools = {c[0] for c in cfg["checks"]} | {"git"}
    uses_github = cfg["provider"] == "github" or cfg["allow_drafts"] or cfg.get("allow_ready_prs", False)
    if uses_github:
        tools.add("gh")
    missing = sorted(tool for tool in tools if not is_executable(root, tool))
    require(not missing, f"Missing executables: {missing}")
    try:
        git(root, *WORKTREE_LIST_ARGS)
    except ValueError as exc:
        raise ValueError("Doctor could not run git worktree list --porcelain -z. "
                         f"Use Git 2.36 or newer. {exc}") from exc
    if uses_github:
        command(root, "gh", "auth", "status", "--hostname", "github.com")
    if cfg["provider"] != "github":
        git(root, "rev-parse", "--verify", "refs/heads/" + cfg["base"])
    return {"tools": sorted(tools), "configured_checks": len(cfg["checks"])}
