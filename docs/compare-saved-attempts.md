# Compare saved attempts

Run `compare-attempts` from the directory containing the records, using the installed CLI's absolute path. Select each file explicitly. The command prints JSON to stdout and can run offline outside a Git checkout.

```sh
python3 "$DM" compare-attempts --control before.json --candidate after.json
```

Each side accepts multiple filenames. A project can supply a schema 1 JSON object containing an `attempts` array. A saved Domestique status or completion response with `outcomes` is also accepted. A saved `scorecard` stays attached to its entire batch. It cannot establish one ticket's clarification count or acceptance. Use one representation of each ticket/attempt identity per comparison.

## Project observations

This abbreviated dataset has one guided attempt. Add the other attempts to the appropriate group file. `id` must identify an actual attempt on that ticket. Use the same ticket key in comparable files. Record what was known at the time. A source string identifies the measurement or artifact, and the result also includes the selected filename and row index.

```json
{
  "schema": 1,
  "attempts": [{
    "ticket": "UI-01", "id": "guided-1",
    "base_revision": "fixture-v1", "revision": "guided-output-1",
    "source": "viewport probe at desktop and mobile fixture widths",
    "criteria": "render the saved items", "fixture": "six cards, two widths",
    "checks": ["functional check"], "functional_check": true,
    "effective_model": "example-model", "effective_effort": "medium", "tools": ["renderer"],
    "configured_guidance": ["docs/layout.md"], "supplied_guidance": ["docs/layout.md"],
    "target": {"desktop_columns": 3, "mobile_columns": 1},
    "observed": {"desktop_columns": 3, "mobile_columns": 1},
    "clarifications": {"count": 0}, "rework": {"count": 0},
    "human_acceptance": null, "active_review_minutes": null
  }]
}
```

The fields in `target` are project-defined expected values. Each must match the corresponding observed value. Use `"open"` when the project explicitly leaves that outcome open. An absent or null target is unknown. Missing observations produce unknowns unless a recorded value already disproves the target. Extra observation fields are retained. Supply comparable units and fixture definitions. Record a stable revision or immutable worktree fingerprint for each observation.

A recorded empty guidance list means none was supplied or configured for that field. Use null when delivery is unrecorded. Include effective settings, including tool versions if material, from the attempt itself. Native outcome records can supply the checked revision and command results. They typically need project observations to support a standards recommendation. Keep human acceptance and active review time empty until a maintainer records them.

## Read the result

For each ticket, compare the group sizes, observed distributions, consistency and target counts (`met`, `missed`, `open`, `unknown`). Unmatched tickets stay visible. Inspect the per-attempt source/revision, differences and missing evidence before interpreting a count. Clarification and rework totals use only reporting attempts. Topic mentions identify repeated subjects without assigning missing counts to them.

In the synthetic six-attempt exercise, all six functional checks pass. Three controls render one column at each width. Three guided attempts render three desktop columns and one mobile column. With that declared target, the groups are internally consistent and meet it 0/3 and 3/3 times. When the same guide was configured throughout and recorded as delivered only in the second group, the candidate change is to supply it in the implementation handoff. Confirm its delivery and remeasure adherence on a matched rerun.

Leaving placement open preserves the two observed layouts with no placement finding. A changed effective model or unrecorded guide delivery preserves the target counts and leaves attribution unresolved. A confirmed difference is evidence for a rerun, not a causal estimate. The report proposes at most one change, tied to a matched ticket. It can also suggest addressing a recurring recorded clarification or rework topic at intake. A null recommendation means the supported patterns did not establish a change.
