# Project brief examples

These synthetic exercises show how the template carries decisions and acceptance examples into work breakdown.

## A new project idea

> I coordinate equipment for a community repair workshop. I need a static checkout list people can open offline on a shared tablet. A coordinator types an equipment name, adds it to the list, and removes it when it comes back. Keep the list on that tablet across refreshes. There is one coordinator at a time. Leave accounts, synchronization, and reminders out. An empty name should leave the list alone.

### Resulting brief

```markdown
# Workshop checkout list brief

## User and outcome

The workshop coordinator can see which equipment is out and remove returned equipment from the list.

## Scope

- **Included.** Add and remove entries and retain the list across refreshes on the shared tablet.
- **Excluded.** Accounts, device synchronization, and reminders.

## Constraints and prerequisites

The tablet serves one coordinator at a time. The list operates offline and stores its state on that tablet.

## Acceptance examples

- Enter “Cordless drill” and add it. The list displays the entry. Refresh while offline and confirm the entry is still present.
- Remove the drill and refresh. The entry stays removed.
- Submit an empty name. The list and its stored entries stay as they were.

## Decisions and planning readiness

**Ready for planning.** Offline entry and removal, local persistence, and empty-name handling.

## Sources

The project idea above.
```

---

## An existing feature with a deferred decision

### Feature notes

A workshop coordinator needs a CSV of the check-in count for each session shown in the current filtered view. Export only the Session and Count columns in their display order, including a zero count. An empty view shows “No sessions to export” and produces no file. Permissions follow the existing read access rule. Keep participant records and background exports out of scope. The feature notes specify an ISO date in the filename. The release checklist specifies `check-ins.csv`. The maintainer has deferred choosing a filename convention.

### Resulting feature brief

```markdown
# Workshop check-in export brief

## User and outcome

The workshop coordinator can take the visible session check-in counts into a spreadsheet for a summary.

## Scope

- **Included.** Export the filtered session rows as CSV with Session and Count columns in display order. Show an empty-view message when the filter has no results.
- **Excluded.** Participant records, background exports, and changes to read permissions.

## Constraints and prerequisites

Use the current filters and existing read access rules. The exported data contains only the displayed session names and counts.

## Acceptance examples

- Filter to “Morning repair” and “Afternoon repair” with counts 3 and 0. Export produces a header and those two rows in display order, including the zero. A filtered-out session is absent.
- Choose a filter with no results and export. The interface shows “No sessions to export” and no file is downloaded.

## Decisions and planning readiness

- **Ready for planning.** Filtered row selection, CSV structure and field order, zero counts, and the empty state.
- **Blocked for planning — filename.** The feature notes specify an ISO date. The release checklist specifies `check-ins.csv`. The maintainer needs to choose the convention before filename requirements or checks can be planned.

## Sources

[Feature notes and release checklist summary](#feature-notes).
```
