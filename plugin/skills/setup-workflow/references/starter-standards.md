# Offer a starter standard

**Existing guidance.** If `CONTRIBUTING.md` points to the test convention in `docs/testing.md`, read that section. Offer to register its existing path. Show the proposed addition to `documents` and keep the file intact. If it already appears in the inventory, reuse it. A missing file named “engineering standards” alone does not establish a gap.

**Insufficient evidence.** Suppose a fixture contains one historical test and no CI command, manifest entry or maintainer guidance that identifies its runner. Show what the test demonstrates. Offer to defer the runner choice, or ask which command the team uses if the choice affects verification. Skip leaves the standards document and its registration untouched. The maintainer can finish other setup decisions.

## Two comparable setup exercises

These synthetic inputs exercise the documentation step. Use a fresh copy of each fixture for each wizard. Before either pass, fix the expected outcome, the repository contents and the maintainer's answers. In both cases the maintainer knows of no additional standards, wants to keep current test practice, and approves a short document once its text and registration are shown. Queue, base, local delivery and checks are settled. Count every question the maintainer answers in this step, including final approval. Score one point when the proposal meets the entire case expectation.

### A. One CI convention

The fixture has `tests/test_total.py` with a pytest assertion and a `test` job in `.github/workflows/checks.yml` that runs `python -m pytest -q tests` from the repository root. No existing document covers verification. Expect the exact CI command, its working directory and a citation to the workflow in the proposed standard.

**Proposed preview.** Create `docs/engineering-standards.md` with the following contents:

```markdown
# Engineering standards

Run `python -m pytest -q tests` from the repository root to verify changes. The `test` job in `.github/workflows/checks.yml` runs this suite.
```

Add `docs/engineering-standards.md` to the existing `documents` list. The existing verification check already matches CI. Offer to apply this preview, edit the wording, or skip it.

### B. Two component conventions

The same workflow filename has an `api` job with `working-directory: api` and `run: python -m pytest -q`. Its `importer` job uses `working-directory: importer` and `run: python -m unittest discover -s tests`. The corresponding tests are `api/tests/test_total.py` and `importer/tests/test_row.py`. The two conventions are intentional. Expect both commands under their component scopes with their evidence. A repository-wide rule choosing either runner misses this expectation.

**Proposed preview.** Create `docs/engineering-standards.md` with these contents:

```markdown
# Engineering standards

- In `api/`, verify changes with `python -m pytest -q`. See the `api` job in `.github/workflows/checks.yml` and `api/tests/test_total.py`.
- In `importer/`, verify changes with `python -m unittest discover -s tests`. See the `importer` job in `.github/workflows/checks.yml` and `importer/tests/test_row.py`.
```

Offer to register this path under `documents`. The maintainer can edit either scope, choose another boundary, defer one rule or skip the document. Keep existing checks unless a separate check change is reviewed.

## Worked comparison

A guided replay used the same host agent and settings for both passes on each case. The baseline followed the setup guidance at revision `c2f8dde`. The second pass followed the starter guidance above. These are responses to two fixed fixtures. They measure the questions in this replay. They do not establish a typical question count for either host.

| Case | Wizard | Decisions the example maintainer answered, in order | Questions | Score |
|---|---|---|---:|---:|
| A | Baseline | Where is the team's test guidance? → No other guide. Register a short standard with the CI command, cited job and path shown? → Yes. | 2 | 1/1 |
| A | Starter | Apply the cited preview for the root test job? → Yes. | 1 | 1/1 |
| B | Baseline | Where is the team's test guidance? → No other guide. Which convention applies? → Keep each component's runner. Approve the two scoped rules and registration? → Yes. | 3 | 1/1 |
| B | Starter | Apply the preview preserving both cited component scopes? → Yes. | 1 | 1/1 |

The baseline reached both expected recommendations after clarification. In the starter replay, presenting the evidence and exact text allowed the maintainer to settle the guidance in the approval answer. A request to change scope or wording would add a decision.
