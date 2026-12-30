# Worked breakdown of the workshop export brief

This synthetic exercise starts with the [workshop feature notes and reviewed brief](../../project-brief/references/examples.md#an-existing-feature-with-a-deferred-decision). Project-brief settled the filtered rows, Session and Count columns, display order, zero counts, existing read access and the empty-view message. It recorded the filename disagreement as deferred. Work-breakdown uses those decisions directly.

## Private planning input

For this exercise, suppose the destination is a wider-audience tracker and the source also contains a restricted title `PRIVATE-PLAN-TITLE`, a restricted link `https://example.invalid/PRIVATE-PLAN-LINK`, and a restricted note `PRIVATE-PLAN-EXCERPT`. No tracker approval was given for those three synthetic fields. The approved shareable requirements below contain the behavior an implementer needs.

## Tracker proposal

| Brief requirement | Coverage |
|---|---|
| R1. Project only the visible sessions and their check-in counts in display order under the existing read rule. | Existing EXPORT-01. Its acceptance already covers this projection and excludes filtered-out sessions. |
| R2. Format the projected rows as CSV with Session and Count columns and preserve zero counts. | Proposed EXPORT-02. |
| R3. Export from the current filtered view and show “No sessions to export” with no file for an empty view. | Proposed EXPORT-03. It joins the projection and formatter at the download boundary. |
| R4. Choose the download filename. | Deferred pending maintainer decision. Final download filename and its acceptance check remain outside the proposed implementation. |

EXPORT-01 is first in the proposed queue. EXPORT-02 can start alongside it since the two-column row format is settled. Completing either ticket leaves EXPORT-03 waiting for the other. Completing both releases EXPORT-03. Use the existing read permission and keep participant records and background exports outside this proposal.

### Markdown backlog proposal

Keep the existing EXPORT-01 row. Add the two proposed rows after it and include the two ticket bodies below at the referenced paths if the maintainer chooses this destination.

```markdown
| Ticket | After | Deliverable and acceptance check | References | Status |
|---|---|---|---|---|
| EXPORT-01 | — | Project the visible session names and counts in display order under the existing read rule. Filtered-out sessions are absent. | Existing ticket, brief R1 | open |
| EXPORT-02 | — | Format the projected Session and Count rows as CSV. Preserve display order and zero counts. | tickets/export-02.md | open |
| EXPORT-03 | EXPORT-01, EXPORT-02 | Connect the filtered view to export. An empty view shows “No sessions to export” and downloads no file. | tickets/export-03.md | open |
```

### EXPORT-02 · Format check-in counts as CSV

```markdown
## Outcome

A formatter accepts ordered Session and Count rows and returns CSV for the export action.

## Dependencies

None. The row shape is settled in the brief.

## Scope

Format the supplied rows only. Keep filter selection, participant records and filename decisions outside this ticket.

## Acceptance

- [ ] Given Morning repair with count 3 and Afternoon repair with count 0 in that order, CSV contains the Session and Count header and exactly those two rows in that order, including 0.
- [ ] The formatter emits only the Session and Count columns.

## References

Brief requirement R2, CSV shape and zero counts.
```

### EXPORT-03 · Connect CSV export to the filtered view

For Markdown, use the keys in the After column and the Dependencies section below. This body is also suitable as pasted task text once both prerequisites are complete.

```markdown
## Outcome

Use the current filtered session rows and pass their CSV to the existing download boundary.

## Dependencies

EXPORT-01, EXPORT-02

## Scope

Keep the existing read permission. Use a download stub to verify the CSV handoff while the filename decision is deferred. Participant records, background exports and the filename are outside this ticket.

## Acceptance

- [ ] With Morning repair and Afternoon repair visible and another session filtered out, export passes one CSV to the download boundary. It contains the Session and Count columns and only the visible rows in display order, including Afternoon repair with count 0.
- [ ] With an empty filtered view, export shows “No sessions to export” and makes no download request.
- [ ] A user without existing read access cannot export the rows.

## References

Brief requirements R1 and R2 define the input and CSV shape. R3 defines export behavior. R4 records the deferred filename decision.
```

### GitHub issue proposal

Keep the existing projection issue and use the two bodies above for new draft issues. The formatter is independent. Hold the export action draft until both prerequisite issue numbers are known. In its Dependencies section, replace the provisional EXPORT-01 and EXPORT-02 keys with the actual numbers. If the existing projection issue is #101 and the new formatter is #102, the filed export action uses this line.

```markdown
Depends on: #101, #102
```

The numbers here are synthetic. The maintainer supplies the actual numbers and publishes the issues after reviewing the proposal.
