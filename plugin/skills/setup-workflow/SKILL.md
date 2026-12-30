---
name: setup-workflow
description: Configure Domestique for a new or existing Git project through a one-question-at-a-time interview.
---

Use the installed [Domestique CLI](../../domestique.py). Resolve its absolute path relative to this SKILL.md and run `python3 /absolute/path/domestique.py` from the target Git project's original checkout. Below, `dm` means that command.

Run `dm discover` first. Start from existing configuration when present. Read the project's instructions and relevant manifests and CI jobs. Distinguish evidence from guesses. Never run detected commands during discovery.

Ask **one unresolved decision per turn**. Use the host's native selectable choices when available. Otherwise present the same short, numbered choices in chat and accept a number or a written answer. Put the project-supported recommendation first and explain its effect. Label an optional Skip with its outcome. Wait for a selection before acting.

For fresh setup, “Add a backlog?” offers “Set up a backlog” and “Skip and use pasted tasks.” Offer equivalent Skip choices for optional documents, conventions, integrations and draft setup. Skipping a backlog sets `provider: none` and an empty backlog. Skipping additional guidance leaves it unregistered. Skipping draft setup leaves `allow_drafts: false`. Use applicable project instructions throughout. An ordinary Skip settles the step immediately. On a rerun, Skip keeps that step's existing settings and files, including enabled integrations and draft permission. Start proposals from the saved config.

If a chosen integration needs missing information or access, offer “Supply the missing detail” and “Defer this integration.” For deferral, keep an existing usable source or offer a local Markdown queue or pasted tasks, retain applicable checks, and omit incomplete integration settings from the proposal. If the maintainer deliberately defers a consequential convention, offer to save a short condition for revisiting it in approved guidance. An ordinary Skip needs no note or follow-up question. See the [setup walkthroughs](references/setup-choices.md).

Skip settled choices. Prioritize the remaining decisions in this order.

1. Which source defines work? Choose GitHub Issues with optional Markdown ordering and prerequisites, a GitHub Project, Jira Cloud, a local Markdown queue, or no backlog (`provider: none`, with an empty `backlog` path) for pasted tasks. For a Project, use `provider: github`, an empty `backlog`, and set `github_project` to the board URL through `/projects/NUMBER`. Confirm the base branch when origin/HEAD is missing. Keep issue state authoritative for GitHub.

   For Jira Cloud, set `provider: jira`, leave `backlog` empty, and omit `github_project`. Set `jira.site` to the site's HTTPS `atlassian.net` URL and choose either `jira.project` (project key) or `jira.filter` (saved filter ID). Confirm ordering (`priority`, `oldest`, `newest`), the ready and accepted status IDs, the dependency link type ID and direction (`inwardIssue` or `outwardIssue`), and any custom acceptance text field ID. Gather only unresolved choices, one question at a time. Ask the user to put their Atlassian email and unscoped API token in the site's entry in their private `~/.netrc`. Never request the values in chat or put them in project config. The account needs visibility into the queue and its prerequisite issues.
2. Which documents govern implementation? Use existing paths. Offer [templates](../../templates/) for missing material. Create only requested documents and preserve existing content. Avoid inventing product requirements.
3. If using a queue, which labels or markers require human work? Identify exclusions, project-specific risks, and what evidence clears manual dependencies.
4. Which commands verify a change in a fresh worktree? Confirm safe argument arrays and any prerequisites. For a project without a test suite, propose `git diff --check HEAD` as a baseline and ask which manual checks demonstrate acceptance. Never infer permission to deploy, use hardware, or install dependencies from a script name.
5. Ask “Should this project allow --draft to push a branch and open a draft PR for each completed ticket?” Explain that `$start-work --until-blocked` stays local with either setting. Adding `--draft` requests draft PRs when enabled and stops before any ticket is selected when disabled. Draft permission requires the GitHub `repository` in `owner/repo` form, matching origin for both fetch and push, and the repository's default branch as `base`. For a local project without a GitHub queue or draft permission, `repository` can be empty.

For the documentation step, follow the [project guidance steps](references/project-guidance.md) to find standards, resolve or defer concrete choices, and review a short source inventory.

Show the proposed config, exact guidance and audience details, destination files, and commands that will run. After approval, apply the approved document changes, write the JSON proposal to a temporary file and run `dm configure /path/to/proposal.json`. Use --replace only for a reviewed update, preserving other preferences. Run `dm doctor` and `dm start --plan`. Report remaining gaps, including missing CLI access or a missing initial commit. Do not seed issues, commit, or push during setup.
