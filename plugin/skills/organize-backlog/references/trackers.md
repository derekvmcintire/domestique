# Tracker operations

## GitHub

Read repository issues with pagination and exclude pull requests from issue collections. Read milestones, including closed ones when needed to avoid reusing an obsolete goal. Check relevant Projects only within the authorized repository/project scope.

Milestones and Projects are different groupings. Assigning a milestone does not require adding an issue to a Project. GitHub issue parents/sub-issues are not interchangeable with milestones; use the relationship the user requested.

For requested writes, use supported connector operations or the authenticated `gh` CLI/API. Resolve actual repository, milestone numbers, project IDs, item IDs, and field options from live reads. Preserve unrelated fields. Do not create a new board when an existing board suffices or when only milestone assignment was requested.

Milestone priority can be documented as an explicit sequence in descriptions or, when the user requests ranked names, numbered titles. Do not invent due dates to simulate priority. State the sorting convention the user should use; numbered names alone do not guarantee GitHub's default milestone page order.

Repository issue lists do not provide an arbitrary manual ticket order. For requested visual ordering, use an existing authorized Project with supported item-position operations. Inspect saved view sorts, grouping, and filters before claiming the order is visible. If no suitable board or ordering API is available, return a linked ordered list and explain the limitation rather than creating an unrequested board.

Domestique's automatic GitHub selection follows the configured Project's single-select Priority option order, then ascending issue number; moving cards does not change that order. Without a Project/backlog, it uses ascending issue number. Milestone ranks also do not change selection. If the user requests execution priority, inspect the configured source and existing Priority options before proposing or applying changes. Do not silently add options, reorder shared option definitions, or change workflow configuration. Exact sequencing within a priority tier may require a separately requested backlog/configuration change or explicit ticket selection. Explain the remaining difference between visual and execution order.

## Jira

Use available authorized Jira connectors or APIs. The existing Domestique Jira queue adapter is read-only; it is not an epic-creation, assignment, or rank-writing interface. If no write-capable authorized tool exists, provide the proposal and identify the unavailable operations.

Read the project's issue types, epic hierarchy, parent/epic field mapping, existing epics, and applicable board/filter scope. Use the actual project metadata rather than assuming an `Epic Link` field or treating all parented issues as epic members. Keep subtasks attached to their current parents; resolve inherited epic membership where the hierarchy supports it. Mark unavailable membership as unknown.

When authorized, create epics with the required project fields, use returned keys for assignment through the supported relationship, and preserve issue type, status, assignee, and unrelated fields. An epic belongs to the backlog scope only when its project and purpose match.

Use Jira priority and backlog Rank as separate concepts. Rank changes require the intended board and its supported ranking operation; a JQL sort can override displayed rank. Domestique's Jira automatic queue uses its configured `jira.order` and tie-breaking rules, not arbitrary visual board order. Explain what changed and what the active sort/queue will actually honor. Do not manufacture dependency links to force a sequence.
