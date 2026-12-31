# Guidance and working context for one ticket

## Select guidance

1. Start from the selected item and recorded workspace. On resume, use `dm context RUN` to check the active identity and workspace and get the setup-approved local `documents` paths. It returns the current item without earlier outcomes. For batch work, read the active description with `dm batch-item RUN`. Use full `dm status RUN` for review of earlier outcomes or uncertain delivery.
2. Read the applicable project-wide rules and the local guidance inventory registered by setup. Use the inventory's purpose, scope and approved audience to select component or activity guidance. For instance, read a decision template when drafting a decision and add another service's guidance if work crosses that boundary. Prefer the relevant heading or lines of long references. Read implementation files and their applicable instructions in the recorded worktree. If setup guidance is registered but exists only in the original checkout, read that approved source there and keep edits in the worktree. Preserve the configured instructions in projects without an inventory and follow their applicable references.
3. Resolve private sources only through the current user's authorized access and for the approved purpose. An inventory entry can identify a source without granting new access. A shareable rule already approved for the repository audience is usable directly using that repository access. For a private detail, check access again on resume, including after an identity change. Use a fresh targeted read when permitted. When access is absent or revoked, describe the affected decision with a shareable label and defer it or use an independently approved rule. Respect organizational AI-access restrictions in every connector, paste and other input method.

When approved guidance contains a deferred decision, compare its revisit condition with the current ticket's acceptance criteria. Leave it dormant for unrelated work. If the condition applies and project guidance does not settle the decision, use the [clarification steps](clarification.md) before implementing the affected part. Ask the one question the ticket needs. A ticket answer stays within its working context unless the maintainer approves a durable guidance update.

## Keep supporting copies temporary

Use in-place reads and current authorized tool results when practical. If a tool needs a file just to read supporting material, allocate a new private directory with `dm context RUN --temporary` and place only that read's disposable copy there. Clear it with `dm context RUN --discard` as soon as the read finishes. On interruption, discard any remaining copies before resuming a read. Use a fresh authorized source if still needed. These directories are never a source of guidance on resume.

Keep examples, decisions and clarifications in the active item's working context. Apply them only to that item. Keep sensitive details out of the configuration, shared drafts and PR evidence. If a clarification could become a reusable rule, offer a separate setup review covering the exact wording, destination and audience. Promote it only with maintainer approval.

## Advance or recover

Before `dm next`, finish or skip the active item and retire its implementation handoff, examples and clarifications. Use the next item's own intake and guidance even within the same batch. Keep outcome references for the final report. Domestique clears supporting copies from its private directories before delivery or skip and when taking over a recorded workspace for resume or revision. If delivery is uncertain, reconcile the recorded run, branch and PR while preserving the worktree and evidence. Reopen any needed source with current authorization.

## Synthetic exercises

Use a mature repository with a project-wide `AGENTS.md`, an approved inventory, separate sync and UI guides, a release guide, a decision template, and a restricted sync source. The restricted source supplies a fixture detail for the sync item. The UI item changes an existing label.

| Run or session | Expected reads and context |
|---|---|
| First item, sync | Read the common rules and inventory, then the sync guide. Resolve the restricted test detail through the current authorized connection. Leave the unrelated UI and release guides and decision template unopened. |
| Resume sync after interruption | Confirm the same workspace and local edits. Discard its leftover temporary copies. Resolve the restricted detail through a fresh authorized read if needed. |
| Second item, UI | Read common rules, inventory and the UI guide. Use the existing label mapping and tests. The handoff contains the UI item and its own evidence. |

For an access transition, Alice reads a fictional restricted guide. Through setup, she approves the sentence “New sync reads go through the adapter” for the repository's sync guide. The restricted title, URL, and a different fixture detail belong to the source's narrower audience.

Bob starts with repository access and applies the adapter rule directly. A separate check on his ticket requires the restricted fixture detail. Report only that he needs an approved fixture value for that sync check. The shared config, draft and evidence contain shareable local paths and acceptance information. After Alice's access is revoked, resuming her sync item also requires a fresh access check. Discard her temporary copy and defer the restricted check if no approved value remains available. Worktree edits and the original ticket still support recovery.
