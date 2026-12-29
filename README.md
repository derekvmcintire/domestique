# Domestique

Domestique helps a coding agent choose eligible tickets, work in isolated Git worktrees, run project checks and prepare a handoff. Changes stay local by default, even for a batch. Add `--draft` to publish a separate draft pull request per ticket.

This is an early release. Use a disposable project for your first run. Both plugins bundle the same Python engine. The agent reads the ticket, writes code and reviews the result. Running the engine alone prepares workspaces and handles transitions.

## Install

Use Python 3.9 or newer and Git 2.30 or newer. GitHub projects also need a recent authenticated GitHub CLI supporting `gh api --slurp`, plus Git remote access. The runtime uses the Python standard library. No model API key is needed by the engine.

### Codex

Run these commands in a terminal with a recent Codex CLI.

```sh
codex plugin marketplace add derekvmcintire/domestique
codex plugin add domestique@domestique-tools
codex plugin list --marketplace domestique-tools
```

For a local clone, use `codex plugin marketplace add /absolute/path/to/domestique` instead of the first command. Restart the client and select the Domestique skills in the target project.

### Claude Code

Run these commands in a Claude Code session.

```text
/plugin marketplace add derekvmcintire/domestique
/plugin install domestique@domestique-tools
```

For a local clone use `/plugin marketplace add ./domestique` from its parent. Start a fresh session after installation.

## First project

Open a Git project with an initial commit. Invoke `$setup-workflow` in Codex or `/domestique:setup-workflow` in Claude Code. It inspects the project, asks one question at a time and proposes a versioned `.workflow/config.json`. Review the paths, selected base, verification commands and any draft permission. Keep secrets out of this file. Share it with your team through your usual Git process.

Use `$workflow-doctor` or `/domestique:workflow-doctor` to inspect prerequisites. Try a preview before asking for implementation. If multiple skills have the same name, select the one belonging to Domestique.

| Request | What happens |
|---|---|
| `$start-work --plan --until-blocked` | Preview eligible work and exclusions without creating worktrees |
| `$start-work` | Implement the next eligible ticket locally |
| `$start-work #86` | Work on a particular GitHub issue |
| `$start-work APP-01 APP-04` | Check the named tickets in order |
| `$start-work --count 3` | Attempt up to three eligible tickets locally |
| `$start-work --until-blocked --draft` | Publish eligible drafts until the queue is exhausted |
| `$start-work APP-01 --resume --draft` | Verify and deliver earlier local work |
| `$start-work #86 --revise --draft` | Revise an existing Domestique draft |
| `$review-work #86` | Review without posting or editing |

In Claude Code use the same arguments after `/domestique:start-work` or `/domestique:review-work`. Review the reported worktree path for local edits. Your original checkout stays on its current branch. A batch runs one ticket at a time and stops without waiting for merges.

## Pasted tasks

Choose **no backlog** during setup (`provider: "none"`, `backlog: ""`) to work without a tracker. You can also start a pasted task in a project with an existing queue. A local direct task starts at the configured local base branch and runs offline, including in projects that normally use GitHub Issues.

In Codex invoke `$start-work --task`. In Claude Code invoke `/domestique:start-work --task`. Paste instructions on subsequent lines or in the next message when prompted. Put `--plan` or `--draft` on the invocation line to request that mode. The pasted lines are taken as task text, including any issue numbers or flags. Preview checks the local base and returns project context without creating a run or worktree. Each actual start gets a distinct task identity, even when the pasted text is identical.

The engine stores instructions privately under the common Git directory. Normal start and status output includes metadata. Use `status RUN` to continue an active run, `resume-task RUN` to reopen the task in the same workspace, or `task RUN` to explicitly retrieve the stored text for review. Invoke `$review-work RUN` in Codex or `/domestique:review-work RUN` in Claude Code to review the changes. The same project documents, clarification steps and checks apply to direct tasks. Keep raw instructions out of evidence and source files.

GitHub draft delivery works independently of the source. It requires `allow_drafts: true`, `repository` set to `owner/repo` matching the GitHub origin, and `base` set to that repository's default branch. Explicitly request `--draft` at both start or resume and finish. Direct-task drafts use the title “Direct task” and include sanitized review evidence. Domestique adds a GitHub issue reference only for work sourced from GitHub Issues.

## When a ticket needs clarification

If the agent cannot determine what success looks like or needs data only you can supply, it asks one question at a time. Your worktree stays active during the conversation. Answer to continue or ask to skip that ticket. The local run record stores the category of the missing information and leaves the question and reply in chat.

For example, if an import ticket says “handle duplicates” and the project has no established rule, the agent can ask whether the import should skip duplicates or update existing records. It can then turn that answer into a test.

## Queue formats

**Markdown** uses [this table](plugin/templates/backlog.md). Rows require a unique key like APP-01, dependencies and an outcome. Use full keys or comma-separated numbers with the same prefix. The optional fourth and fifth columns hold references and status. Mark accepted prerequisites done in the original checkout. Local completion by itself leaves dependencies blocked.

**GitHub** uses github.com origin and the default branch. Prefix issue titles with `[APP-01]` to match a backlog row. With a backlog, automatic selection follows its order and named issue numbers can also select other issues. Without one, the queue uses ascending issue numbers. Use `Depends on: #12, APP-04` or a `## Dependencies` section. Reference each completed issue with a closing keyword in a merged PR targeting the default branch. A matching bracketed PR title plus an explicit Refs #number also counts on merge. For a direct commit, an issue line beginning with Implemented in followed by its full GitHub commit URL is checked against the local origin base history. Closed issues without merge evidence stay unresolved. The provider reads paginated issue and PR snapshots and does not create issues or change labels.

Bench, Live and Manual prefixes in backlog outcomes or configured manual labels reserve tickets for humans. Closed manual issues require a human-applied `verified` label. Configured blocked labels, existing branches, assigned work and open PRs exclude automatic selection. Resume requires a matching local Domestique record. Unmanaged branches and PRs need manual reconciliation.

**GitHub Projects** uses the GitHub provider with an empty `backlog` and a `github_project` URL such as `https://github.com/users/OWNER/projects/5` or `https://github.com/orgs/OWNER/projects/5`. Automatic selection considers unarchived issues from the configured repository with project Status set to `Todo`. The order of the board's single-select Priority options determines queue order. Unset priorities go last, and ties use ascending issue numbers. Named issues can still be selected directly. Dependency, PR and completion checks use repository evidence, including for prerequisites outside the board. The authenticated `gh` session needs read access to the project. Preview the queue with `start --plan --until-blocked`.

## Configuration example

This example runs the Python test suite of a local project. Use the setup interview to adapt the paths and checks. For GitHub, set provider to `github`, repository to `owner/repo`, and backlog to an empty string if you use only issues. Set `allow_drafts` to true only when you want to permit explicit draft requests.

```json
{
  "schema": 1,
  "provider": "markdown",
  "repository": "",
  "base": "main",
  "backlog": "docs/backlog.md",
  "documents": [],
  "manual_labels": ["manual", "live-verification"],
  "blocked_labels": ["blocked", "in progress"],
  "checks": [["python3", "-m", "unittest", "discover", "-s", "tests"]],
  "allow_drafts": false
}
```

Use trusted repositories. Commands execute as the current user in the ticket worktree. Review project setup and check commands before execution. They receive argument arrays directly. Each check has a 15-minute timeout. A failed check blocks draft delivery. Record unavailable optional evidence with `--partial`. The plugin never merges.

## Inspect or recover a run

From the original checkout, set `DM` to the absolute path of `plugin/domestique.py` in a clone. The skills drive the following interface. These commands are also useful for debugging.

```sh
python3 "$DM" discover
python3 "$DM" configure /path/to/reviewed-config.json
python3 "$DM" doctor
python3 "$DM" start --plan
python3 "$DM" start --task-stdin < /path/to/private-task.txt
python3 "$DM" start '#86' --draft
# Use the returned run ID and edit only the reported worktree.
# Inspect and stage only the intended files for a draft.
python3 "$DM" status "$RUN"
python3 "$DM" verify "$RUN"
# Review the diff and write sanitized evidence outside the worktree.
python3 "$DM" finish "$RUN" --reviewed /path/to/evidence.md --draft
python3 "$DM" next "$RUN"
```

For local work omit both draft flags. Use `skip RUN --reason '...'` to retain blocked work and continue. Recheck unexpected remote outcomes before retrying. Run state lives in the common Git directory under `domestique/runs`, worktrees under `domestique/trees`. A successful draft can release a newly created, completely clean worktree after verifying the PR and remote SHA. Ignored files also prevent cleanup. Preserve local work before removing any worktree manually.

## Updates and development

Use the host marketplace's update command to refresh the Git source and reinstall the plugin. In Codex use `codex plugin marketplace upgrade domestique-tools` then `codex plugin add domestique@domestique-tools`. In Claude Code use `/plugin marketplace update domestique-tools` then `/plugin update domestique@domestique-tools`. To roll back, check out a known-good commit in a local clone and reinstall from that path after removing the old marketplace. Remove the plugin with `codex plugin remove domestique@domestique-tools` or `/plugin uninstall domestique@domestique-tools`. Project configuration and uncommitted work remain separate from the plugin cache.

Run `python3 -m unittest discover -s tests -q` from this repository. Tests use disposable Git repositories, a local bare remote and simulated GitHub responses. See [architecture and release checks](docs/architecture.md).

For optional evaluation, keep one local JSON file per project and workflow version. Record cumulative active human minutes and optional total tokens with `python3 tools/eval.py /tmp/trial.json --ticket APP-01 --outcome first --minutes 5`. Run the command with only the file to report aggregate outcomes. Missing token data stays unknown.
