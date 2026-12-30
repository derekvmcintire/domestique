---
name: review-work
description: Review a Domestique task, ticket or pull request against the current revision and acceptance criteria without posting or editing.
---

Use the installed [Domestique CLI](../../domestique.py). Resolve its absolute path relative to this SKILL.md and run `python3 /absolute/path/domestique.py` from the target Git project's original checkout. Below, `dm` means that command.

Read the project config and applicable instructions. Use `dm status RUN` for an available run ID, or inspect the named branch or PR directly. Identify the current base and head commits. Compare the whole diff, including tests and untracked files for local work. Read the ticket and latest check results. Independently derive expected behavior and inspect boundary cases. Report material findings by severity with file and line, trigger, impact and smallest test. Separate missing evidence from defects and optional suggestions. Do not edit, post, approve or merge.

For a direct task, review the pasted instructions from chat when available. Use `dm task RUN` to retrieve the private instructions when needed. If the run has ended, use its recorded outcome to locate the worktree or published revision. Summarize acceptance and findings without quoting the paste.

For a selected batch, use `dm batch-item RUN` or `dm batch-item RUN --id ID` to read the private instructions for the item under review. Use the matching workspace and recorded base from the run.
