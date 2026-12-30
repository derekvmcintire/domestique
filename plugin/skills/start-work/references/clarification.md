# When information is missing

Before declaring work blocked, check the request, linked requirements, tests and project conventions. Use precedent for local, reversible choices. If the exit criteria remain unclear, essential data is missing or a consequential decision needs the user, ask **one focused question per turn**. Explain what the answer changes and suggest a testable default when justified. Ask for a safe sample or location instead of secrets or private records.

For an active ticket before delivery, run `dm wait RUN --need criteria` (or `data` or `decision`) before asking. Keep the run ID and worktree. Wait for the reply without skipping, advancing, publishing or assuming an answer. If no ticket has been selected yet, ask directly without creating a run. A preview remains read-only.

After each answer, use `dm context RUN` to confirm the same active ticket and workspace. Update that ticket's acceptance checks and keep the answer in its working context. Ask the next question only if a gap remains. Continue the same run and verify again before finishing. If the user defers, cannot supply the missing information, or the session is explicitly unattended, record the precise remaining blocker without private details and continue eligible work. Never use clarification to bypass an unmet dependency or authorization boundary.
