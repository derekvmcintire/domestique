# Setup choices in the seed library

Use the fictional seed library with branch `main`, `stock.py`, `tests/test_stock.py`, `docs/standards.md` and a Markdown ticket `SEED-01` in `docs/backlog.md`. Run each fresh case in a new copy. The host presents one row at a time, as buttons when supported or as the same numbered choices in text. A recommendation is selected only when the maintainer confirms it.

## Skip optional setup

| Question | Choices | Example selection and result |
|---|---|---|
| Add a backlog? | Set up a backlog / Skip and use pasted tasks | Skip. Use `provider: none` with `backlog: ""`. Move directly to the next unresolved choice. |
| Supply the existing label standard? | Use the existing standard / Skip extra documents | Skip. Use `documents: []`. |
| Set an additional convention? | Define it now / Skip conventions | Skip. Continue without writing a convention or asking when to revisit it. |
| Which PR modes should be available? | Local only (recommended here) / Draft / Ready for review / Both | Skip PR setup by choosing local delivery. Both permissions default to false. |

Keep the local base and confirm the discovered check, `python3 -m unittest discover -s tests`. Show the whole proposal and exact check before applying it. After approval, configure, run doctor, and preview. Expect zero queued tickets. A pasted task with `--plan` previews successfully. The existing backlog and standard files stay in the project.

For an optional integration, suppose the maintainer selects Jira, then discovers the ready status ID is unavailable. Offer to supply the ID or defer Jira. If they choose deferral and pasted tasks, review the local configuration above with no Jira settings. Finish setup in this session.

## Accept the recommended options

In a fresh seed library, recommend the existing Markdown queue, `main`, the existing standards document, the discovered check and local delivery. Explain that these choices make SEED-01 selectable and give the implementing agent the inventory-label convention. Show the proposal with `provider: markdown`, `backlog: docs/backlog.md`, `documents: ["docs/standards.md"]`, the check argument array and drafts disabled. After approval, doctor reports one ticket and the queue preview lists SEED-01.

## Skip on rerun

Open setup again in the configured Markdown project. For an optional change, offer “Choose a different source” and “Skip and keep the Markdown queue.” Do the same for any other open choice. With all changes skipped, the proposal matches the saved config, configure reports `unchanged`, and the queue preview still lists SEED-01. Keep existing checks and PR permissions throughout a rerun unless the maintainer selects a change.

## GitHub setup and rerun

In a fresh seed library with a GitHub origin, choose GitHub Issues. Proceed from the queue explanation to the project checks. The proposal contains empty schema-1 filter lists. On a rerun with saved filter names, keep them in the preview and proceed to the next unresolved decision. Neither interview has a label step. Two open, unassigned issues with different labels and the same dependency and delivery evidence have the same eligibility.

## Upgrade a draft-only configuration

Start with a GitHub project whose saved config includes `"allow_drafts": true` and omits `allow_ready_prs`. Ask which PR modes to allow before showing the approval preview. Choosing **Both** adds the following settings to the proposal.

```json
{
  "allow_drafts": true,
  "allow_ready_prs": true
}
```

If the maintainer chooses Skip, keep the saved config as written. An omitted `allow_ready_prs` keeps ready publication disabled.

## Exercise the setup picker

1. Open a fresh Codex session in a disposable committed Git project. Invoke setup, settle the work source and checks, and leave the PR modes undecided. Wait before answering. Count the selectable delivery questions, select **Local only**, and check that setup advances to one proposal.
2. Wait at the proposal. Confirm there is one selectable approval question and no configuration write before submission. Choose **Apply proposal** and count one application.
3. Start a fresh session in the configured project and ask setup to revisit PR modes. Answer the delivery question in writing, then choose **Stop setup** at approval. Expect one advance per answer and the original config on disk.
4. On a text-only host, expect numbered choices and an explicit invitation to reply at each decision. Reply with a number at one step and words at the other.

**Observed in the Codex terminal (0.180.0-alpha.5.1).** The installed 0.2.0 skill produced a native question whose choices also appeared as ordinary transcript text. The terminal kept the selectable form under **Queued follow-up inputs**. Shift+Left opened it before an answer was submitted. This host presentation can make an existing picker look late. An after-answer picker flash in the desktop client still needs a live check there.

With the revised skill in read-only fixtures, selecting **Local only** in fresh setup produced one preview and one approval picker. On a rerun with saved settings, a typed Skip in the main chat dismissed the pending delivery question and produced one approval picker. Selecting **Apply proposal** in the first session and **Stop setup** in the second ended each interview once. Both sessions were asked to stop before any writes. If the queued form is hard to find, use the host’s displayed shortcut, answer in chat, or ask for numbered choices.

## Defer a consequential visual standard

The maintainer wants to postpone choosing the inventory screen's visual reference. Offer “Record a revisit condition” and “Continue without a note.” If they choose the note, show the destination, audience and proposed sentence: “Revisit the visual reference when a ticket explicitly requires consistency with the existing inventory screen.” Save it only after approval in the project's registered guidance.

- A later backend ticket totals packets. Its acceptance checks concern counts. Read the applicable guidance, implement and verify the totals. The visual decision stays dormant.
- A later ticket explicitly asks for a badge consistent with the inventory screen. If existing guidance does not identify the reference, record a decision wait in that ticket's current workspace and ask, “Which screen state should the badge match?” Once answered, use that reference for the ticket and verify the same worktree.
