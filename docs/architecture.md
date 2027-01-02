# Architecture and acceptance rules

The host agent conducts the interview, reads requirements and assesses acceptance. Both marketplaces ship the same skills. A parent in Codex can delegate routine implementation to a configured project agent. The parent keeps run ownership and delivery. The CLI records workflow state without invoking a model. No paid API key, background daemon or external database is required.

The CLI validates explicit arguments. The project module discovers configuration and checks origin identity. Markdown, GitHub and Jira Cloud providers normalize work into Ticket records. Selection is deterministic for a given queue, requested scope, branch list and attempted set. A skipped ticket stays isolated, and fresh snapshots determine subsequent eligibility. An open PR cannot satisfy a prerequisite.

Projects can select `none` for the ticket provider. Direct tasks bypass queue selection and provider reads in every project. Their stdin payload is stored in a private record under the common Git directory and excluded from ordinary run output. A generated identity ties the instructions to one worktree across resumes. Local direct tasks use the local base ref. PR delivery uses the GitHub origin base independently of the task source, and only GitHub Issues supply a closing reference. Schema 1 configurations retain their existing fields.

A selected batch keeps its reviewed list in a private file under the common Git directory. Each item has a stable worktree identity within the batch. The shared queue selector uses verified, reviewed local outcomes as completion evidence. The active item's definition is bound to verification, so a revision requires fresh evidence for delivery.

The optional `github_project` setting uses a read-only, paginated Projects snapshot to select and order automatic candidates. The GitHub adapter reads repository issues and PRs for the full dependency graph. The queue applies board membership, Status and Priority without changing the evidence required for completion.

The Jira adapter uses read-only Jira Cloud REST requests. It follows cursor pagination, rereads linked prerequisites by key, and feeds the shared queue graph. Configured accepted statuses are the completion evidence, with a human-applied verified label required for manual prerequisites. Jira and GitHub delivery use separate configuration and authentication.

The run coordinator records each transition under the common Git directory. A worktree belongs to a run only while its ticket record names that run. The verification fingerprint covers HEAD, staged entries, tracked changes and nonignored new files. The engine rejects stale evidence. PR publication requires project opt-in for the chosen mode (`allow_drafts` or optional `allow_ready_prs`), a delivery mode selected at start by flag or project default, a matching flag at finish, a successful check set and a reviewed evidence file. A human or agent still evaluates scope, ownership, output sensitivity and whether review is complete.

Before delivery, `wait RUN --need criteria|data|decision` keeps the active workspace and invalidates previous verification. The host asks one question and waits for the answer. Repeated questions update the category. Once the missing information is supplied, verify transitions back through working on the same run. Skip is available for explicitly deferred work.

The Git adapter never force-pushes or force-removes a worktree. The GitHub adapter rechecks PR identity and replaces only its marked evidence block. An uncertain publication keeps the worktree and commit available for reconciliation. CI and human acceptance remain separate.

The walkthrough command reads Git metadata for a recorded worktree or committed comparison. The versioned facts and optional revision-bound review notes feed a static HTML renderer. The renderer embeds its styles and uses in-page links. Reports are private local files and omit raw patches, ticket bodies and check logs.

## Versioning

The package version and configuration schema are independent. Schema 1 is the initial format. Reject unknown versions before starting work. A later schema change must include a migration and a test preserving preferences. Keep runtime dependencies in the standard library. Add new ticket providers by implementing snapshot and a separate, explicitly authorized delivery path.

## Release checks

Run unit and disposable Git tests, check the marketplace metadata, install from a clean checkout in each host, then exercise local, draft, interruption and revision flows. Check a real project's queue read-only before adopting it. Preserve the original skills until equivalent behavior has been demonstrated. A new project should be able to complete local work without GitHub.
