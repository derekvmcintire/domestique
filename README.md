<p align="center">
  <img src="resources/domestique_logo1.png" width="300" alt="">
  <br>
  <img src="resources/domestique-wordmark.svg" width="400" alt="domestique">
</p>
  <p align="center">Save your legs, let domestique turn the headwind into headway.</p>

----
  
**Open-source workflow automation for agentic coding tools.**

Before:
> Fix #86 in a worktree. Follow our coding standards and the validation patterns in the existing forms. Add a regression test, run the project checks, and review the complete diff. Commit the changes and open a draft PR with a summary and test results.

With Domestique:
> `$start-work '#86' --draft`

Before:
> Work through eligible tickets, using a separate worktree for each. Test and review each change, then open a draft PR with the results. Continue until no more work can proceed, preserving anything that’s blocked.

With Domestique:
> `$start-work --until-blocked --draft`

Before:
> Review this run against its acceptance criteria. Inspect the full diff, tests, and boundary cases. Create a local HTML walkthrough with findings, missing evidence, and a recommendation.

With Domestique:
> `$review-work RUN --report --review`

Domestique automates your development workflow. Set up the plugin once per project. For each task, your agent reads your coding standards and follows patterns it finds in your codebase. It makes the change in its own Git worktree, runs your checks, and reviews the diff while you keep coding.

- **Just have a task in mind?** Use `$start-work --task` and paste it into chat.
- **One feature spans three tickets?** `$start-work #87 #88 #89` works through them in order.
- **Want to pull from your backlog?** `$start-work` picks the next ticket that’s ready to go.

Changes stay local by default. For a draft pull request per completed ticket, pass `--draft` or set `"default_delivery": "draft"` in `.workflow/config.json` with `allow_drafts` enabled. Pass `--local` to keep an individual run local.

## Install

- Start with a Git repository that has at least one commit, Python 3.9+ and Git 2.36+. For a first run of this early release, try a disposable project.
- For GitHub queues or PR delivery, you’ll also need Git remote access and an authenticated GitHub CLI (`gh`) that supports `gh api --slurp`.

**Codex** — run in a terminal, then restart the client.

```sh
codex plugin marketplace add derekvmcintire/domestique
codex plugin add domestique@domestique-tools
```

**Claude Code** — run in a Claude Code session, then start a fresh session.

```text
/plugin marketplace add derekvmcintire/domestique
/plugin install domestique@domestique-tools
```

### Update an existing installation

Refresh the marketplace first, then refresh Domestique.

| Host                | Refresh marketplace                                 | Refresh plugin                                 | Load and verify                                                                                                      |
| ------------------- | --------------------------------------------------- | ---------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| Codex terminal      | `codex plugin marketplace upgrade domestique-tools` | `codex plugin add domestique@domestique-tools` | Restart Codex. Run `codex plugin list --marketplace domestique-tools --json` and check that Domestique is installed. |
| Claude Code session | `/plugin marketplace update domestique-tools`       | `/plugin update domestique@domestique-tools`   | Start a fresh session. Check Domestique under **Installed** in `/plugin`.                                            |

To verify the setup change itself, open the installed `setup-workflow/SKILL.md` from the host’s skill listing and look for the **Apply proposal** approval choice. [Plugin maintenance](docs/workflow-reference.md#plugin-maintenance)

## What to expect on first setup

Open the project and run **`$setup-workflow`** in Codex or **`/domestique:setup-workflow`** in Claude Code. This starts the project interview.

1. **Domestique reads the project.** It looks at existing instructions, branches, test scripts and CI configuration. Discovery does not run your scripts.
2. **You settle the open choices, one question at a time.** Domestique recommends an answer and explains what it changes. It skips choices your project already settles. If the Codex terminal shows **Queued follow-up inputs**, use the displayed shortcut to open the choices. You can also reply in chat or ask for numbered choices.
   - Where does work come from — GitHub Issues, a GitHub Project, Jira Cloud, a Markdown backlog or tasks you paste into chat?
   - Which branch should work start from, and which project documents should the agent follow?
   - Which queue statuses are eligible? Jira projects can also configure manual and blocking labels.
   - Which commands should pass in a fresh worktree?
   - Should the agent be allowed to open draft PRs, ready-for-review PRs, or both when you ask?
3. **You review the proposed files and commands.** Once you approve, Domestique saves `.workflow/config.json`, checks prerequisites and runs a preview. Setup ends before implementation. You can commit the config to share these choices with your team.

Try both tutorials in a disposable seed library project. [Set up your first local ticket](docs/first-local-ticket.md) walks through setup and local delivery. [Evaluate one setup change](docs/evaluate-one-change.md) compares two runs using the same baseline.

## What to ask for

Use these requests in Codex. In Claude Code, use the corresponding `/domestique:<skill>` command with the same arguments.

| Request                               | What happens                                                                                                                  |
| ------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| `$start-work #86`                     | Work on a specific GitHub issue.                                                                                              |
| `$start-work --task`                  | Paste a task on the following lines or in your next message. Works with or without a backlog.                                 |
| `$project-brief`                      | Turn a project idea or feature notes into a Markdown brief. Use `/domestique:project-brief` in Claude Code.                   |
| `$work-breakdown`                     | Turn a reviewed brief and any existing backlog into a proposed ticket queue. Use `/domestique:work-breakdown` in Claude Code. |
| `$organize-backlog`                   | Suggest milestones/epics and priorities for ungrouped open tickets; apply when requested. Use `/domestique:organize-backlog` in Claude Code. |
| `$start-work --plan --until-blocked`  | Preview the queue and see why tickets are excluded before creating any worktrees.                                             |
| `$start-work`                         | Implement the next eligible ticket locally.                                                                                   |
| `$start-work APP-01 APP-04`           | Check the named tickets in order.                                                                                             |
| `$start-work --count 3`               | Work on up to three eligible tickets, one at a time, locally.                                                                 |
| `$start-work --until-blocked --draft` | Open one draft PR per completed ticket until no more work is eligible.                                                        |
| `$start-work --ready`                 | Open a ready-for-review PR for the next eligible ticket.                                                                      |
| `$start-work APP-01 --resume --draft` | Reopen earlier local work, verify it and publish a draft.                                                                     |
| `$start-work #86 --revise --draft`    | Revise an existing Domestique draft.                                                                                          |
| `$fix-conflicts #86`                  | Resolve conflicts on an open same-repository PR, run checks and push the merge commit to its branch.                          |
| `$review-work #86`                    | Get review findings in chat without posting or editing.                                                                       |
| `$review-work #86 --report`           | Write a self-contained local HTML walkthrough. Add `--review` for a read-only review and recommendation.                      |

If a ticket is ambiguous, the agent asks one focused question and keeps the worktree. Answer to continue in place, or ask to skip the ticket.

In Codex, a configured project agent can implement routine tickets while the parent verifies and delivers them. Add `--no-delegate` for a parent-only run. [Implementation routing](docs/workflow-reference.md#implementation-routing-in-codex)

## Which ticket comes next?

`$start-work` picks the first eligible ticket in your backlog’s order. A blocked ticket keeps its place in that order while Domestique looks for work it can start.

- **GitHub Projects** considers unarchived issues in `Todo` using the board’s `Priority` option order. Lower issue numbers win ties. Issues without a priority come last.
- **GitHub Issues** uses the lowest issue number first, unless a Markdown backlog sets the order. GitHub labels don't affect selection.
- **Markdown** follows rows from top to bottom.
- **Jira** uses `jira.order` (`priority`, `oldest` or `newest`), then issue key.

Preview the order and skipped tickets with `$start-work --plan --until-blocked` in Codex or `/domestique:start-work --plan --until-blocked` in Claude Code. See the [queue rules and worked example](docs/workflow-reference.md#queue-rules) for dependencies and explicit ticket requests.

## What’s in the config?

Setup writes `.workflow/config.json` for you. This example uses a local Markdown backlog and Python tests.

```json
{
  "schema": 1,
  "provider": "markdown",
  "repository": "",
  "base": "main",
  "backlog": "docs/backlog.md",
  "documents": [],
  "manual_labels": [],
  "blocked_labels": [],
  "checks": [["python3", "-m", "unittest", "discover", "-s", "tests"]],
  "allow_drafts": false
}
```

| Setting                           | What it controls                                                                                                                                |
| --------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------- |
| `provider`, `backlog`             | The work source. Use `markdown` with a backlog path, `github` for issues, `jira` for Jira Cloud, or `none` with an empty path for pasted tasks. |
| `jira`                            | [Jira Cloud queue settings](docs/workflow-reference.md#jira-cloud) when `provider` is `jira`.                                                   |
| `github_project`                  | Optional board URL for the `github` provider. Leave `backlog` empty to use the board.                                                           |
| `base`, `repository`              | The starting branch and GitHub `owner/repo`. For GitHub queues or PR delivery, use the default branch and a repository matching `origin`.       |
| `documents`                       | Project files the agent should read, such as coding standards.                                                                                  |
| `manual_labels`, `blocked_labels` | Required lists in schema 1. Use `[]` for each unless filtering Jira tickets. GitHub ignores both lists.                                         |
| `checks`                          | Commands to run in the ticket worktree, each written as a list of arguments. Review them during setup. A failed check blocks PR delivery.       |
| `allow_drafts`                    | Permits draft PR delivery.                                                                          |
| `default_delivery`                | Selects `local` (default) or `draft` for ordinary starts and resumes. Draft delivery requires `allow_drafts`. |
| `allow_ready_prs`                 | Permits an explicit `--ready` request. Defaults to false when omitted.                                                                          |
| `schema`                          | Config format version. Use `1`.                                                                                                                 |

Run `$workflow-doctor` or `/domestique:workflow-doctor` for setup problems, queue health and actionable guidance gaps. For details, see the [queue rules and run recovery guide](docs/workflow-reference.md), [Markdown backlog template](plugin/templates/backlog.md) or [architecture and release checks](docs/architecture.md).

Queue and selected batch runs return an [automatic scorecard](docs/workflow-reference.md#batch-scorecard) covering delivery, verification, clarification waits and observed PR states.
