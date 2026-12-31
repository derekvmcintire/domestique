"""Inspect selected GitHub heads and simulate merges inside a disposable Git repository."""
import json
import os
import re
import subprocess
import tempfile
from graphlib import TopologicalSorter
from itertools import islice
from pathlib import Path

from .github import GitHub
from .project import git, identity, require

MAX_ORDERS = 24


def orders(numbers, after, prefix=()):
    """Yield dependency-compatible orders, preferring the user's selection order."""
    if len(prefix) == len(numbers):
        yield prefix
        return
    for number in numbers:
        if number not in prefix and after[number].issubset(prefix):
            yield from orders(numbers, after, (*prefix, number))


def queue_edges(tickets, pulls, after):
    selected = {pull["html_url"]: number for number, pull in pulls.items()}
    for ticket in tickets.values():
        urls = ticket.open_pr_urls
        if len(urls) > 1 and selected.keys() & set(urls):
            raise ValueError(f"Ambiguous PR links for {ticket.key}: " + ", ".join(urls))
    for ticket in tickets.values():
        if ticket.pr not in selected:
            continue
        for key in ticket.after:
            dependency = tickets[key]
            if dependency.done:
                continue
            require(dependency.pr in selected and not dependency.manual and dependency.reason == "open PR",
                    f"Unresolved prerequisite {key} for {ticket.key}")
            source, target = selected[dependency.pr], selected[ticket.pr]
            if source != target:
                after[target].add(source)


def simulate(path, base, heads, after, env):
    def scratch_git(*args):
        return git(path, "-c", "core.hooksPath=/dev/null", "-c", "user.name=Domestique",
                   "-c", "user.email=preview@example.org", *args, env=env)

    for number, head in heads.items():
        for prior, other in heads.items():
            if head != other and scratch_git("merge-base", head, other) == other:
                after[number].add(prior)

    TopologicalSorter(after).prepare()
    candidates = orders(tuple(heads), after)
    tested = []
    clean = []
    for order in islice(candidates, MAX_ORDERS):
        scratch_git("checkout", "--detach", "--force", base)
        step = {}
        for number in order:
            try:
                scratch_git("merge", "--no-ff", "--no-edit", "--no-gpg-sign", "-m", "Preview merge", heads[number])
            except ValueError:
                paths = scratch_git("diff", "--name-only", "--diff-filter=U", "-z")
                if not paths:
                    raise
                step = {"conflicting_pr": number, "paths": paths.rstrip("\0").split("\0")}
                scratch_git("reset", "--hard", base)
                break
        if not step:
            clean.append(order)
        tested.append({"order": order, **step})
    require(tested, "No order satisfies the known dependencies")
    if len(clean) > 1:
        reason = "Several tested orders merged cleanly. Prefer the first dependency-compatible clean order."
    elif clean:
        reason = "This dependency-compatible order merged cleanly at every step."
    else:
        reason = "Every tested order encountered a Git conflict."
    return {"status": "clean" if clean else "conflict", "reason": reason, "tested": tested,
            "recommended": clean[0] if clean else None, "exhaustive": next(candidates, None) is None}


def compare(remote, target, base, heads, after):
    with tempfile.TemporaryDirectory(prefix="domestique-merges-") as directory:
        path = Path(directory)
        # Inherited Git routing variables must never redirect writes into the calling checkout.
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        git(path, "init", "--template=", env=env)
        refs = [f"refs/heads/{target}:refs/preview/base",
                *(f"refs/pull/{n}/head:refs/preview/pr-{n}" for n in heads)]
        git(path, "-c", "core.hooksPath=/dev/null", "fetch", "--no-tags", "--no-recurse-submodules",
            remote, *refs, env=env)
        # Use built-in merge behavior without user-defined filters, merge drivers or hooks.
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM="1")
        require(git(path, "rev-parse", "refs/preview/base", env=env) == base, "Target moved during inspection")
        for number, sha in heads.items():
            require(git(path, "rev-parse", f"refs/preview/pr-{number}", env=env) == sha,
                    f"PR #{number} moved during inspection")
        return simulate(path, base, heads, after, env)


def preview(root, cfg, numbers, dependencies):
    require(numbers and len(set(numbers)) == len(numbers) and all(n > 0 for n in numbers),
            "Select distinct positive PR numbers")
    after: dict[int, set[int]] = {number: set() for number in numbers}
    for edge in dependencies:
        require(re.fullmatch(r"[1-9]\d*:[1-9]\d*", edge), "Use --after PR:PREREQUISITE")
        number, prior = map(int, edge.split(":"))
        require(number in after and prior in after and number != prior, "Select both distinct PRs in --after")
        after[number].add(prior)
    result: dict = {"integration_tests": "not run"}
    try:
        remote = git(root, "remote", "get-url", "origin")
        repository = identity(remote)
        require(repository and repository.casefold() == (cfg["repository"] or repository).casefold(),
                "Expected a GitHub origin matching the project")
        api = GitHub(root, {**cfg, "repository": repository})
        pulls = {n: json.loads(api.api(f"/pulls/{n}")) for n in numbers}
        first = pulls[numbers[0]]["base"]
        target, base = first["ref"], first["sha"]
        git(root, "check-ref-format", "refs/heads/" + target)
        heads = {}
        for n, pull in pulls.items():
            require(pull["number"] == n and pull["state"] == "open", f"PR #{n} must be open")
            observed = pull["base"]
            require(observed["repo"]["full_name"].casefold() == repository.casefold()
                    and (observed["ref"], observed["sha"]) == (target, base),
                    "Selected PRs need the same target repository, branch and revision")
            heads[n] = pull["head"]["sha"]
        require(all(re.fullmatch("[0-9a-f]{40}", sha) for sha in [base, *heads.values()]),
                "Incomplete target or head revision")
        result.update(target=target, base=base, heads=heads)
        if cfg["provider"] == "github" and target == cfg["base"]:
            queue_edges(api.snapshot(), pulls, after)
        result.update(compare(remote, target, base, heads, after))
        result["prerequisites"] = {n: sorted(values) for n, values in after.items()}
    except (ValueError, KeyError, TypeError, OSError, subprocess.TimeoutExpired) as error:
        result.update(status="unavailable", reason=str(error))
    return result
