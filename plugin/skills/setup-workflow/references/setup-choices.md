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

Open setup again in the configured Markdown project. For an optional change, offer “Choose a different source” and “Skip and keep the Markdown queue.” Do the same for any other open choice. With all changes skipped, the proposal matches the saved config, configure reports `unchanged`, and the queue preview still lists SEED-01. Keep existing filters, checks and PR permissions throughout a rerun unless the maintainer selects a change.

## Upgrade a draft-only configuration

Start with a GitHub project whose saved config includes `"allow_drafts": true` and omits `allow_ready_prs`. Ask which PR modes to allow before showing the approval preview. Choosing **Both** adds the following settings to the proposal.

```json
{
  "allow_drafts": true,
  "allow_ready_prs": true
}
```

If the maintainer chooses Skip, keep the saved config as written. An omitted `allow_ready_prs` keeps ready publication disabled.

## Defer a consequential visual standard

The maintainer wants to postpone choosing the inventory screen's visual reference. Offer “Record a revisit condition” and “Continue without a note.” If they choose the note, show the destination, audience and proposed sentence: “Revisit the visual reference when a ticket explicitly requires consistency with the existing inventory screen.” Save it only after approval in the project's registered guidance.

- A later backend ticket totals packets. Its acceptance checks concern counts. Read the applicable guidance, implement and verify the totals. The visual decision stays dormant.
- A later ticket explicitly asks for a badge consistent with the inventory screen. If existing guidance does not identify the reference, record a decision wait in that ticket's current workspace and ask, “Which screen state should the badge match?” Once answered, use that reference for the ticket and verify the same worktree.
