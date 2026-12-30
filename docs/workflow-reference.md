# Workflow reference

## Queue rules

- **Markdown.** Give each row a unique key, prerequisites and an outcome. Use full dependency keys or comma-separated numbers with the same prefix. References and status are optional. Mark accepted work `done` in the original checkout to unblock its dependents. See the [backlog template](../plugin/templates/backlog.md).
- **GitHub Issues.** Prefix an issue title with a key such as `[APP-01]` to match a Markdown backlog row. When a backlog is configured, its order guides automatic selection. Otherwise, issues are considered by ascending number. You can also request a specific issue by number.
- **GitHub Projects.** Set `provider` to `github`, leave `backlog` empty and set `github_project` to a user or organization board URL ending in `/projects/NUMBER`. Your `gh` session needs read access to the board. Automatic selection takes unarchived repository issues in `Todo`, following the board’s Priority option order. Unset priorities go last, and issue number breaks ties.

### Why a ticket might be skipped

- **Unmet dependency.** For GitHub issues, declare prerequisites with `Depends on: #12, APP-04` or a `## Dependencies` section. Dependency checks include issues outside the board.
- **Missing completion evidence.** A closed prerequisite needs evidence such as a PR merged into the default branch with a closing keyword referencing the issue. A merged PR with the matching bracketed ticket key in its title and an explicit `Refs #number` also counts. For a direct commit, use an issue line beginning with `Implemented in` followed by the full GitHub commit URL. Domestique checks it against the local origin base history.
- **Human verification.** Backlog outcomes prefixed with `Bench`, `Live` or `Manual`, and issues with configured manual labels, reserve work for humans. A closed manual issue needs a human-applied `verified` label.
- **Work already claimed or blocked.** Blocked labels, assignments, existing branches and open PRs can exclude tickets from automatic selection. Resume requires a matching Domestique record. Reconcile unrelated branches or PRs manually.

## Pasted tasks

- Put `--plan` or `--draft` on the `$start-work --task` invocation line. Everything pasted on later lines is task text, including issue numbers and flags.
- To select one item, use `$start-work --item file PATH`, `--item link URL`, or `--item connector REFERENCE`. In Claude Code, use `/domestique:start-work` with those options. [Selected item intake](../plugin/skills/start-work/references/selected-item.md) uses existing authorized access and the same private direct-task workflow. Ordinary pasted text can contain literal URLs and flags.
- A local pasted task starts from the configured local base and works offline, even in a project with a GitHub queue. Each new start gets its own ID. Domestique stores the text privately in the common Git directory.
- Use `$review-work RUN` to review a pasted task by run ID. For a draft, the same repository, branch, review and check requirements apply as for tickets. A pasted task gets the PR title “Direct task”.

## Inspect or recover a run

Run the engine from the original checkout. In these examples, `DM` is the absolute path to the clone’s `plugin/domestique.py`, and `RUN` is the run ID reported by the agent.

| Command | Use it to |
|---|---|
| `python3 "$DM" status "$RUN"` | Find the active ticket, state and worktree after an interruption. |
| `python3 "$DM" resume-task "$RUN"` | Reopen a pasted task in its previous workspace. |
| `python3 "$DM" task "$RUN"` | Retrieve the private task text explicitly. |
| `python3 "$DM" verify "$RUN"` | Run the configured checks against the current worktree. |
| `python3 "$DM" skip "$RUN" --reason '…'` | Retain blocked work so the run can continue. |
| `python3 "$DM" next "$RUN"` | Advance to the next eligible ticket in the run. |

- Checks run as the current user and time out after 15 minutes each. Use trusted projects and review the commands. The agent records deferred evidence with `--partial`.
- The agent requests draft delivery at both start (or resume) and finish. It reviews the diff and supplies sanitized evidence for the PR. Domestique leaves merging to you.
- If publication was interrupted, check the remote branch and PR before retrying. Run records and worktrees live under `domestique/runs` and `domestique/trees` in the common Git directory. A verified draft can release a newly created, clean worktree. Ignored files prevent cleanup. Preserve local edits before removing a worktree manually.

## Plugin maintenance

| Action | Codex | Claude Code |
|---|---|---|
| Install marketplace from a clone | `codex plugin marketplace add /absolute/path/to/domestique` | `/plugin marketplace add ./domestique` from the parent directory |
| Update marketplace | `codex plugin marketplace upgrade domestique-tools` | `/plugin marketplace update domestique-tools` |
| Refresh plugin after marketplace update | `codex plugin add domestique@domestique-tools` | `/plugin update domestique@domestique-tools` |
| Remove plugin | `codex plugin remove domestique@domestique-tools` | `/plugin uninstall domestique@domestique-tools` |

To roll back, check out a known-good commit in a local clone, remove the old marketplace and reinstall from the clone. Project configuration and uncommitted work live outside the plugin cache.

## Development

- Run `python3 -m unittest discover -s tests -q` from this repository. Tests use disposable repositories, a local bare remote and simulated GitHub responses.
- To track evaluation results, use one local JSON file per project and workflow version. For example, run `python3 tools/eval.py /tmp/trial.json --ticket APP-01 --outcome first --minutes 5` to record cumulative active human minutes. Run the command with just the file to see totals. Tokens are optional.
