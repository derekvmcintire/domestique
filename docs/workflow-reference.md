# Workflow reference

## Propose a queue from a reviewed brief

Invoke `$work-breakdown` in Codex or `/domestique:work-breakdown` in Claude Code. Supply the reviewed brief and any backlog or ticket references. The skill maps requirements to existing work, new ticket drafts or deferrals. It identifies the first eligible item, independent work and prerequisite unlocks.

Review the proposed Markdown backlog rows, GitHub issue drafts or self-contained task text before filing or starting work. For a dependent GitHub draft, file its prerequisites first and substitute their assigned issue numbers in `Depends on: #NUMBER` before filing it. Use approved, destination-appropriate requirement references when moving from a private brief to a broader tracker. [Worked breakdown](../plugin/skills/work-breakdown/references/examples.md)

## Organize existing tickets into milestones or epics

Invoke `$organize-backlog` in Codex or `/domestique:organize-backlog` in Claude Code. For example: “Suggest milestone groupings and priorities for open issues without a milestone in this repository.” The skill reads all available pages, considers existing groups, and proposes a destination or explicit deferral for each ungrouped ticket. It preserves tickets already grouped unless moving them is requested.

To apply, ask it to create the proposed milestones/epics, assign tickets, and reorder the backlog. An explicit request authorizes those operations without a repeated approval exchange. Available tracker tools determine which writes are possible; Domestique's Jira queue adapter remains read-only. [Tracker details](../plugin/skills/organize-backlog/references/trackers.md)

Group priority and visual board order do not automatically change execution order. GitHub Projects selection uses Priority options and issue-number ties; Jira uses configured `jira.order`. The skill explains any difference and records a recommended ticket sequence when exact tracker ordering is unavailable. Use work-breakdown instead when generating new tickets from a reviewed brief.

## Queue rules

Domestique checks tickets in the order below and picks the first eligible one. To see the current order and why tickets were skipped, run `$start-work --plan --until-blocked` in Codex or `/domestique:start-work --plan --until-blocked` in Claude Code. The preview reflects current dependencies. Domestique checks the queue again before picking the next ticket in a run.

| Work source | Automatic selection order |
|---|---|
| Markdown | Read rows from top to bottom, regardless of ticket number. |
| GitHub Issues | Start with the lowest issue number. |
| GitHub Issues with a populated Markdown backlog | Follow row order. Only rows with a matching GitHub issue can be selected automatically. |
| GitHub Project | Follow the single-select `Priority` field’s option order, then ascending issue number. Unset priorities come last. |
| [Jira Cloud](#jira-cloud) | Use `jira.order` to sort by highest priority, oldest first or newest first. Break ties by ascending issue key. |
| Pasted task (`--task`) | Work directly on the supplied task. There is no queue to sort. |

**Naming tickets** such as `$start-work #42 #17` limits selection to those tickets in the order given. You can request an issue outside the board’s `Todo` column or the Markdown list, or a Jira key outside the saved filter. Domestique still checks prerequisites, manual work, assignments and other eligibility rules. A GitHub board status such as `Blocked` alone won't prevent an explicit request.

### GitHub Project example

Suppose the board’s `Priority` options are ordered `P0`, `P1`, `P2`. To change which priority comes first, reorder the field options. Moving cards up or down within a column has no effect. Assume all issues below are unassigned and have no existing branches or PRs.

| Issue | Status | Priority | Prerequisite |
|---|---|---|---|
| #10 | Todo | P0 | #15 |
| #11 | Todo | P1 | — |
| #12 | Todo | P1 | — |
| #13 | Todo | Unset | — |
| #14 | Blocked | P0 | — |
| #15 | Todo | P2 | — |

The preview lists **#11, #12, #15, #13** as eligible, in that order. #11 wins the P1 tie by issue number. #14 is outside `Todo`. #10 must wait for #15, and #15 keeps its own P2 priority. Once #15 has the [required completion evidence](#why-a-ticket-might-be-skipped), #10 leads the next automatic selection if it’s still eligible.

### Configuring eligibility

Schema 1 requires both `manual_labels` and `blocked_labels`. Only Jira uses them. Set each to `[]` to disable label filtering.

- **Markdown.** Give each row a unique key, prerequisites and an outcome. Use full dependency keys or comma-separated numbers with the same prefix. References and status are optional. Rows marked `blocked`, `in progress` or `manual` stay out of automatic selection. Mark accepted work `done` in the original checkout to unblock its dependents. See the [backlog template](../plugin/templates/backlog.md).
- **GitHub Issues.** Prefix an issue title with a key such as `[APP-01]` to match a Markdown backlog row. When a backlog is configured, its order guides automatic selection. Otherwise, issues are considered by ascending number. Without a Project, the queue uses open/closed state, assignment, dependency and completion evidence, and existing branches and PRs. Issue labels have no effect on eligibility or completion, including when a saved configuration contains label filters. You can also request a specific issue by number.
- **GitHub Projects.** Set `provider` to `github`, leave `backlog` empty and set `github_project` to a user or organization board URL ending in `/projects/NUMBER`. Your `gh` session needs read access to the board. Automatic selection takes unarchived repository issues in `Todo`, following the board’s Priority option order. Unset priorities go last, and issue number breaks ties.

### Why a ticket might be skipped

- **Unmet dependency.** For GitHub issues, declare prerequisites with `Depends on: #12, APP-04` or a `## Dependencies` section. Dependency checks include issues outside the board.
- **Missing completion evidence.** A closed prerequisite needs evidence such as a PR merged into the default branch with a closing keyword referencing the issue. A merged PR with the matching bracketed ticket key in its title and an explicit `Refs #number` also counts. For a direct commit, use an issue line beginning with `Implemented in` followed by the full GitHub commit URL. Domestique checks it against the local origin base history.
- **Human verification.** Backlog outcomes prefixed with `Bench`, `Live` or `Manual` reserve work for humans. When a GitHub issue matches a manual backlog row, its dependents still need the closed issue and completion evidence described above.
- **Work already claimed or blocked.** Assignments, existing branches and open PRs can exclude tickets from automatic selection. Resume requires a matching Domestique record. Reconcile unrelated branches or PRs manually.

## Jira Cloud

Set `provider` to `jira`, leave `backlog` empty, and omit `github_project`. Add the `jira` object to your existing workflow configuration.

```json
{
  "site": "https://example.atlassian.net",
  "project": "DEMO",
  "order": "priority",
  "ready_statuses": ["10001"],
  "accepted_statuses": ["10002"],
  "dependency_type": "10000",
  "dependency_direction": "inwardIssue",
  "acceptance_field": "customfield_10001"
}
```

- Use a Jira Cloud site address. Create a host-specific `machine example.atlassian.net` entry in your private `~/.netrc` with your Atlassian email as `login` and an unscoped Atlassian API token as `password`. Make the file readable only by you. Accounts need permission to see the project or filter, all queue issues, and their prerequisite issues. Jira responses are limited to the account's visibility. [Atlassian API token authentication](https://developer.atlassian.com/cloud/jira/platform/basic-auth-for-rest-apis/)
- Choose a project key or replace `project` with a numeric saved `filter` ID in a string. Automatic selection uses that scope and orders by Jira priority (`priority`) or creation time (`oldest` or `newest`), then by issue key. A named Jira key can be used independently of the filter.
- Supply the Jira IDs for ready and accepted statuses and for the dependency link type. Use the API link end that points to the prerequisite. A standard Blocks link uses `inwardIssue` for “is blocked by.” A prerequisite must reach an accepted status. A manual prerequisite also needs a human-applied `verified` label. Unavailable prerequisites returned by Jira block dependent work. [Jira issue linking](https://developer.atlassian.com/cloud/jira/platform/issue-linking-model/)
- An optional `acceptance_field` selects a Jira text custom field. The queue excludes assigned issues and those with configured manual or blocked labels.
- Use `$start-work DEMO-42` in Codex or `/domestique:start-work DEMO-42` in Claude Code. The same preview, batch, and resume options apply. Set up GitHub delivery separately to use `--draft` or `--ready`. To revise a PR, use `--revise` with the matching delivery flag. PRs use the Jira key as the title and link to the issue. Jira is accessed read-only.

## Pasted tasks

- Put `--plan`, `--draft` or `--ready` on the `$start-work --task` invocation line. Everything pasted on later lines is task text, including issue numbers and flags.
- To select one item, use `$start-work --item file PATH`, `--item link URL`, or `--item connector REFERENCE`. In Claude Code, use `/domestique:start-work` with those options. [Selected item intake](../plugin/skills/start-work/references/selected-item.md) uses existing authorized access and the same private direct-task workflow. Ordinary pasted text can contain literal URLs and flags.
- A local pasted task starts from the configured local base and works offline, even in a project with a GitHub queue. Each new start gets its own ID. Domestique stores the text privately in the common Git directory.
- For a user-selected list, use `$start-work --batch` in Codex or `/domestique:start-work --batch` in Claude Code. Paste the list or use `--batch file PATH`. [Selected batches](../plugin/skills/start-work/references/selected-batches.md) support preview, stable item IDs, dependencies, and review of revised lists in the same local run.
- Use `$review-work RUN` to review a pasted task by run ID. For a PR, the same repository, branch, review and check requirements apply as for tickets. A pasted task gets the PR title “Direct task”.

## Ready-for-review pull requests

Run `$setup-workflow` in the target checkout and enable ready-for-review PRs. This sets `"allow_ready_prs": true` in `.workflow/config.json`. Choose **Both** to allow drafts too.

Run `$start-work --ready` for one eligible ticket. After Domestique verifies and publishes the change, open the returned PR to inspect the diff, review feedback, and CI results. No review app is required. For a follow-up change, use `$start-work ISSUE --revise --ready` with the issue number. The same delivery mode works with `--count` and `--until-blocked`. Ordered stacks use `--stacked --draft`.

**Optional GitHub auto-merge.** Configure the required reviews and CI checks in the ruleset for the target branch. Enable **Settings → General → Pull Requests → Allow auto-merge**, then choose **Enable auto-merge** on an eligible PR to merge it once its requirements pass. [GitHub auto-merge](https://docs.github.com/en/pull-requests/how-tos/merge-and-close-pull-requests/automatically-merging-a-pull-request)

**Using Gitar.** The same `--ready` command works with Gitar. Its free open-source plan requires a public repository with an OSI-approved license and an accepted application. After approval, connect the repository, enable automatic review, then choose **Settings → Configuration → Approvals** to enable repository-scoped auto-approve and auto-merge. GitHub's required checks and approval rules still apply. [Gitar open-source eligibility](https://docs.gitar.ai/account-billing/plans) · [Gitar auto-merge setup](https://docs.gitar.ai/features/code-review/auto-merge)

## Ordered draft stacks

Preview the head and base branches with `$start-work APP-01 APP-02 APP-03 --stacked --plan`. Publish with `--stacked --draft` when draft delivery is enabled. For a project based on `main`, the proposed targets are:

| Head | PR base |
|---|---|
| `aw/app-01` | `main` |
| `aw/app-02` | `aw/app-01` |
| `aw/app-03` | `aw/app-02` |

Each subsequent worktree starts at its parent's recorded published head. Its review and checks cover the incremental change. Within this explicitly ordered group, an earlier fully delivered draft can satisfy an internal dependency. External prerequisites retain their normal completion requirements. A blocked or changed parent stops the chain.

Keep the run ID and reviewed evidence for each item until delivery is confirmed. On interruption inspect `status RUN` for prior draft URLs, base branches, heads and the active worktree. If a commit or push may have succeeded, compare the recorded revisions and retry `finish RUN --reviewed FILE --draft` in the same run with the original evidence. Matching publication is reused. An unexpected head, target or PR stops recovery. Use `next RUN` after each confirmed draft. The maintainer takes over the published stack for any restacking, retargeting or merging.

## Offline walkthroughs

Run `python3 "$DM" report "$RUN"` or pass a ticket key such as `'#42'`. If a finished run contains several tickets, use `report "$RUN" --ticket '#42'`. For a selected batch, use the exact item ID, such as `--ticket 'FIRST'`. For a published run, the report describes its recorded PR revision. For a branch or PR whose refs are already available locally, use `report --base origin/main --head refs/pull/42/head`. Explicit comparisons use the common ancestor. Reports also cover staged, unstaged, and nonignored untracked paths in a recorded local worktree.

The command returns the absolute HTML path. By default it writes a private file under the common Git directory. Use `--output /absolute/path/report.html` for a new file outside the repository. Open it directly in a browser. The report embeds its styles and uses in-page links.

Use `--metadata` to read facts and the `basis` without creating a file. The host or reviewer can supply revision-bound review notes with `--notes /absolute/path/notes.json`. Copy the exact `basis` from metadata, including the fingerprint or its `null` value. Summarize findings in your own words and omit private source text and logs.

```json
{
  "schema": 1,
  "basis": {"base": "<base from metadata>", "head": "<head from metadata>", "fingerprint": null},
  "purpose": "Explain the outcome.",
  "approach": "Summarize the change.",
  "fit": "Explain how it fits the ticket.",
  "criteria": [{"criterion": "Save a draft", "status": "unverified", "evidence": "Needs a browser check."}],
  "flows": [{
    "name": "Save a draft",
    "steps": [{"kind": "changed", "behavior": "Persist the draft.", "path": "app.py", "line": 24, "symbol": "save"}]
  }],
  "risks": ["The storage request may time out."]
}
```

Criterion statuses are `met`, `unmet`, `unverified`, and `out of scope`. Step kinds are `new`, `changed`, `structural`, and `supporting`. Optional `risks`, `untested`, `indirect`, `generated`, and `questions` fields are arrays of text. Optional `terms` is an array of objects with `term` and `meaning`. Without notes, the report includes the comparison facts and indicates that review notes are unavailable.

### Review recommendations

Use `$review-work RUN --report --review` for a fresh read-only review. Add `--save-review FILE` to keep the notes in a new private file outside the checkout. Use `$review-work RUN --report --review-file FILE` to reuse saved notes, or supply the file directly to `report --notes FILE`. Both paths require an exact match on the base, head and local fingerprint. Generate a fresh review after any of those values changes.

Add the optional `review` object to the notes document to include a recommendation. The recommendation uses the same `criteria` entries as the walkthrough.

```json
{
  "findings": {
    "coverage_gaps": [{
      "severity": "medium",
      "path": "app.py",
      "symbol": "save",
      "trigger": "Reload a saved draft.",
      "impact": "Draft restoration still needs evidence.",
      "verification": "Save a draft, reload and confirm the text is restored."
    }]
  },
  "checks": [{"name": "Unit tests", "status": "passed", "evidence": "Draft serialization cases passed."}],
  "manual_checks": [{
    "name": "Draft restoration",
    "status": "pending",
    "evidence": "Reload a saved draft. Confirm its text persists before merging."
  }],
  "feedback": ["Check restoration as well as serialization when reviewing drafts."]
}
```

Finding groups are `defects`, `suggestions`, `coverage_gaps` and `unknowns`. Each finding takes a severity of `blocker`, `high`, `medium`, `low` or `info` and can specify a positive `line` alongside or in place of `symbol`. Checks use `passed`, `failed` or `unavailable`. Manual checks also accept `pending`. Use empty lists when no checks apply and omit `feedback` when no reviewer feedback was requested.

The report recommends **Fix first** for blocker or high-severity confirmed defects, unmet criteria or checks that show a product failure. Otherwise it recommends **Verify further** for missing acceptance evidence, coverage gaps, unknowns or outstanding checks. **Ship** requires evidence that every in-scope criterion was met. A report without structured review evidence shows that a recommendation is unavailable.

## Resolve PR conflicts

Use `$fix-conflicts #86` or `/domestique:fix-conflicts #86` for one open PR in the configured GitHub repository. The number identifies the PR, even when the project uses a different ticket provider. Both branches must belong to that repository. Draft PRs require `allow_drafts` and ready PRs require `allow_ready_prs`. A clean merge leaves the PR unchanged.

The skill runs `python3 "$DM" fix-conflicts 86` and resolves the current remote target tip into the PR head in a detached worktree. GitHub identifies the target branch, and Git supplies its current commit even if the PR metadata still reports an older base SHA. The skill reviews the staged result against both parents and supplies the repair ID and reviewed Git tree to `python3 "$DM" fix-conflicts 86 --publish-reviewed ID TREE`. Configured checks must pass on that tree. The command rechecks the PR and both branch tips before pushing the merge commit to the existing head branch. It leaves the PR open and its description unchanged. Earlier review notes and CI results apply only to their recorded revisions.

If checks fail, keep the same worktree and repeat review after fixing the resolution. If delivery is uncertain, compare the worktree's HEAD with the GitHub PR head before retrying anything. Preserve the local commit if the PR moved. Ignored build outputs can leave a worktree behind even after successful delivery.

## Preview a merge order

Ask `$review-work` to preview a specific list of open PRs against their common target. Or run the following from the configured checkout using the installed CLI path:

```sh
python3 "$DM" preview-merges 12 18 23 --after 18:12
```

This example requires PR 12 before PR 18. The preview reads the selected PRs from the GitHub origin, records the target and head SHAs, and fetches their refs into a disposable repository. Changed or unavailable refs yield an unavailable comparison. Head ancestry and linked tickets in the configured GitHub queue on its base branch supply ordering constraints. For other trackers, PR-body declarations or dependencies known to the maintainer, supply each additional edge with `--after PR:PREREQUISITE`. Resolve outstanding prerequisites outside the selection before using an order.

The tool tests up to 24 dependency-compatible orders, preferring the selection order. For each order it starts at the recorded target and performs cumulative Git merges. A failed merge with unmerged entries records the first conflicting PR and its paths. `recommended` contains the first clean order when one exists. `exhaustive: false` means more orders remain untested. The result describes Git's built-in merge behavior at those revisions. Integration tests, repository-specific merge drivers, merge queues and remote branch protection require separate evidence.

## Inspect or recover a run

Run the engine from the original checkout. In these examples, `DM` is the absolute path to the clone’s `plugin/domestique.py`, and `RUN` is the run ID reported by the agent.

| Command | Use it to |
|---|---|
| `python3 "$DM" status "$RUN"` | Find the active ticket, state and worktree after an interruption. |
| `python3 "$DM" context "$RUN"` | Get the active workspace and configured guidance paths without loading earlier outcomes. |
| `python3 "$DM" resume-task "$RUN"` | Reopen a pasted task in its previous workspace. |
| `python3 "$DM" task "$RUN"` | Retrieve the private task text explicitly. |
| `python3 "$DM" verify "$RUN"` | Run the configured checks against the current worktree. |
| `python3 "$DM" skip "$RUN" --reason '…'` | Retain blocked work so the run can continue. |
| `python3 "$DM" next "$RUN"` | Advance to the next eligible ticket in the run. |

- Checks run as the current user and time out after 15 minutes each. Use trusted projects and review the commands. The agent records deferred evidence with `--partial`.
- The agent passes the recorded PR mode (`--draft` or `--ready`) at finish. Ordinary starts and resumes use the project’s optional `default_delivery` setting when the user omits a mode. Use `--local` for a local override. Selected batches use local delivery and ordered stack publication requires `--stacked --draft`. It reviews the diff and supplies sanitized evidence for the PR. The repository's review and merge settings govern the published PR.
- If publication was interrupted, check the remote branch and PR before retrying. Run records and worktrees live under `domestique/runs` and `domestique/trees` in the common Git directory. A verified PR can release a newly created, clean worktree. Ignored files prevent cleanup. Preserve local edits before removing a worktree manually.

## Workflow doctor advisories

Run `$workflow-doctor` in Codex or `/domestique:workflow-doctor` in Claude Code for a read-only review. It checks configuration, tools and queue health, then reports any concrete implementation choices left open by available project guidance. An advisory identifies the affected component, the evidence and consequence, and a focused question for setup. A documentation advisory leaves queue eligibility in place. Unavailable sources are called out separately from missing guidance, and independent work can proceed. [Worked doctor exercises](../plugin/skills/workflow-doctor/references/guidance-examples.md)

## Implementation routing in Codex

Install the [project agent definition](../.codex/agents/domestique_implementation.toml) at `.codex/agents/domestique_implementation.toml` in the original project checkout and open a Codex session that loads that project's agents. Configure `model` and `model_reasoning_effort` in that file. The supplied definition selects GPT-6.2 Sol with medium reasoning effort. Codex custom roles inherit the parent session's permissions. [Codex subagent configuration](https://learn.chatgpt.com/docs/agent-configuration/subagents)

Run `$start-work --until-blocked --draft` to use the configured agent for eligible routine implementation and publish drafts after parent verification. The same routing applies to local work and individual tickets, such as `$start-work '#42' --draft`. Add `--no-delegate` to keep the whole invocation on the parent. Plan requests stop after preview.

The parent resolves scope, checks ownership, and confirms that the host can start the project role with the configured model and effort in the recorded worktree. The worker edits that worktree and runs focused checks. With `route-implementation --assign`, selecting a worker records the independent review requirement for this worktree. The parent verifies the result and checks the diff, including its effect on unchanged consumers. It supplies revision-bound review JSON with `finish --review-notes FILE` alongside the public evidence. A failed review prevents delivery and the requirement follows the worktree on resume. High-risk work and unresolved decisions stay on the parent. Clients without the project role, configured model or worktree access continue on the parent and report the reason. This includes sandboxes that deny the worker writes under the common Git directory where Domestique keeps its worktrees.

### Implementation handoff examples

The run IDs, base revisions, files, and tests in these examples are synthetic.

### Routine · Clarify a skipped-ticket label

- **Route.** Delegate after confirming the configured project agent is available and the worktree belongs to this run.
- **Work item.** DEMO-1, run `aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa`, worktree `.git/domestique/trees/demo-1`, base `1111111111111111111111111111111111111111`. The copy change uses an established label mapping and has a focused assertion.
- **Acceptance.** The skipped row displays “Skipped” and keeps its existing reason. Completed rows and rows with a missing reason render as before.
- **Scope.** Own `ui/queue_labels.py` and `tests/test_queue_labels.py`. Follow the repository test instructions and the existing completed-row label mapping. Change the displayed string only. Queue state, sorting and transitions are outside this ticket.
- **Verification and escalation.** Run `python3 -m unittest discover -s tests -p test_queue_labels.py -q` and the configured suite. Reassess if the label is also a persisted value or an API contract.

### High risk · Restore a session after reconnect

- **Route.** Keep implementation on the parent.
- **Work item.** DEMO-2, run `bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb`, worktree `.git/domestique/trees/demo-2`, base `2222222222222222222222222222222222222222`. A change crosses persisted session state and trainer control. An incorrect restore can apply a stale target. This is a candidate for a stronger model.
- **Acceptance.** Current sessions restore their saved progress once after reconnect. An expired session or a repeated reconnect leaves trainer output idle until the normal confirmation step.
- **Scope.** Own `session/recovery.py`, `trainer/controller.py`, and `tests/test_recovery.py`. Follow the existing explicit-start gate and fake-trainer test precedent. Retain the storage schema and command protocol. Firmware changes and live hardware testing are outside scope.
- **Verification and escalation.** Run `python3 -m unittest discover -s tests -p test_recovery.py -q` with the fake trainer and run the configured suite. Ask one focused question if the persisted session validity rules or the safe reconnect behavior remain unresolved.

## Ticket guidance and retention

Start-work reads project-wide instructions and selects guidance for the affected component or activity from the setup inventory. It uses separately approved repository rules directly and resolves private supporting details through the current user's access, including after interruption. A later item receives its own guidance and clarifications. Use setup to review any proposed reusable rule before adding it to the repository.

Read supporting material in place where possible. When a tool requires a copy, `context RUN --temporary` creates a private one-use directory under `domestique/supporting` in the common Git directory. Use `context RUN --discard` after the read or when resuming an interrupted read. Domestique removes those copies before delivery, on skip, when an active batch definition changes, and when a new run takes over that workspace through resume or revision. The engine keeps source tasks and selected lists under `domestique/tasks` and `domestique/batches`, run and acceptance records under `domestique/runs`, and worktrees under `domestique/trees` subject to the normal cleanup rules. Host history and source-system copies follow those systems' retention settings. [Ticket context steps](../plugin/skills/start-work/references/ticket-context.md)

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

## Batch scorecard

When a queue or selected batch completes or stops with no eligible item, its summary includes a `scorecard`. It counts distinct items started, delivered locally, published as draft or ready PRs, or skipped by the run. Pending items are unfinished, non-manual items in the requested queue or selected list that this run has yet to attempt. This includes items held by prerequisites or the run's count limit.

First-attempt verification is the number of measured items that passed their first check divided by the number with a recorded check attempt. An interrupted check counts as an attempt. Retries count subsequent attempts for the same item, including after resume. Median time to verification uses the elapsed time from initial selection to the first successful check, including any waits. Clarification waits count continuous waiting periods, with their measured duration shown separately. Active human time is unavailable.

The scorecard records ready PRs in `ready_prs_published` and `ready_pr_states`. It reports each published PR as merged, open, closed without merge, or unavailable using pull requests already observed during normal GitHub queue reads. Local and offline runs still report delivery and timing. Missing measurements appear as unavailable, and `items_with_metrics` shows how many items contributed to timing and verification statistics.

The local event files under `domestique/metrics` in the common Git directory record only identifiers, timestamps and structured outcomes. Batch previews leave those files untouched. Historical manual evaluation files remain where they were saved.

For a read-only comparison of explicitly selected local records, see [Compare saved attempts](compare-saved-attempts.md).

The [pre-run usage preview proposal](pre-run-usage-preview.md) shows how a host could pair the scope preview and final scorecard with separately sourced usage and allowance observations.
