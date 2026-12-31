---
name: review-work
description: Review a Domestique task, ticket or pull request against the current revision and acceptance criteria without posting or editing.
---

Use the installed [Domestique CLI](../../domestique.py). Resolve its absolute path relative to this SKILL.md and run `python3 /absolute/path/domestique.py` from the target Git project's original checkout. Below, `dm` means that command.

For a comparison of saved attempts, use the user's explicitly selected local control and candidate files. Run `dm compare-attempts --control BEFORE.json --candidate AFTER.json` without running checks or starting workers. Report matched ticket counts, observed outcomes, missing evidence and other changed inputs. Show at most one supported change and its matched rerun. For an open criterion, describe the observed variation without declaring a defect. Keep observations private.

For a merge-order preview, use only the user's explicitly selected open GitHub PRs. From the original checkout run `dm preview-merges 12 18 23` with their actual numbers. Check declared prerequisites in the selected PRs, linked tickets and project guidance. Pass any additional known ordering edges as `--after 18:12` (12 comes first). Report an unresolved external prerequisite instead of recommending delivery. Use the returned target/head revisions, tested orders, first conflict and paths. Explain whether the search was exhaustive and whether separate integration evidence exists. The preview never merges a live PR.

Read the project config and applicable instructions. Use `dm status RUN` for an available run ID, or inspect the named branch or PR directly. Identify the current base and head commits. For a fresh review, compare the whole diff, including tests and untracked files for local work. Read the ticket and latest check results. Independently derive expected behavior and inspect boundary cases. Report material findings by severity with file and line, trigger, impact and smallest test. Separate missing evidence from defects and optional suggestions. Do not edit, post, approve or merge.

When the user requests `--report`, run `dm report TICKET_OR_RUN --metadata` first, or use `--base REF --head REF` for a comparison of locally available refs. For new notes, write private JSON outside the checkout with `schema: 1`, the exact metadata `basis`, and `purpose`, `approach` and `fit` summaries. Include `criteria` entries with `criterion`, `status` (met, unmet, unverified, out of scope) and `evidence`, and `flows` entries with `name` and ordered `steps`. Each step has `kind` (new, changed, structural, supporting), `behavior`, repository-relative `path`, positive `line` and `symbol`. Summarize any relevant risks, untested behavior or open questions in notes. Use the same comparison with `--notes FILE`, return the resulting local HTML path, and remove any temporary notes you created. Keep private instructions, raw source excerpts and logs out of the report.

For a recommendation, the user can request `--report --review` for a fresh review or `--report --review-file FILE` to reuse existing structured notes. With `--review-file`, check that the saved notes have a `review` object and that the saved base, head and fingerprint match current metadata. Pass matching notes directly to `--notes FILE`. If the basis differs, report that the evidence needs a fresh review. Preserve the supplied notes. With `--review`, perform the read-only review above against the comparison from metadata. Use check results that apply to that comparison, and mark missing acceptance evidence `unverified`.

In fresh structured notes, add a `review` object with these fields.

- `findings` groups lists under `defects`, `suggestions`, `coverage_gaps` and `unknowns`. Each finding includes `severity` (blocker, high, medium, low or info), repository-relative `path`, a positive `line` or a `symbol`, `trigger`, `impact` and the smallest useful `verification` step. Record uncertain behavior as an unknown or coverage gap and reserve defects for confirmed failures.
- `checks` and `manual_checks` list `name`, `status` and `evidence` for each applicable check. Use `passed`, `failed` for a check that shows a product failure, `unavailable` for checks without usable results, or `pending` for outstanding manual checks. For a pending manual check, record the action, expected result and any merge impact in `evidence`. Supply an empty list when there are no applicable checks.
- Optional `feedback` is a list of reviewer observations, such as missed patterns or false positives. Include it when requested and keep it in the report.

Use `--notes FILE` as above. When the user supplies `--save-review FILE` with a fresh review, save the sanitized structured notes to that new private file outside the checkout for later reuse. Include the HTML report path and the recommendation in the response.

For a direct task, review the pasted instructions from chat when available. Use `dm task RUN` to retrieve the private instructions when needed. If the run has ended, use its recorded outcome to locate the worktree or published revision. Summarize acceptance and findings without quoting the paste.

For a selected batch, use `dm batch-item RUN` or `dm batch-item RUN --id ID` to read the private instructions for the item under review. Use the matching workspace and recorded base from the run.
