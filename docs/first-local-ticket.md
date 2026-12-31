# Set up your first local ticket

You'll give a fictional seed library a Markdown queue and ask Domestique to update its inventory label. Use a terminal for shell blocks and a Codex or Claude Code chat for host prompts. Start with Git 2.30+, Python 3.9+ and the [plugin installed](../README.md#install).

## 1. Create the starting project

**Terminal.** Keep this shell open for both tutorials. These commands create a fresh directory and set the Git identity only in this repository.

```sh
lab=$(mktemp -d)
git init -b main "$lab/seed-library"
cd "$lab/seed-library"
git config user.name "Seed Library"
git config user.email "maintainer@example.org"
mkdir -p docs tests
cat > stock.py <<'PY'
def inventory(counts):
    return "Inventory"
PY
cat > tests/test_stock.py <<'PY'
import unittest
from stock import inventory


class InventoryTest(unittest.TestCase):
    def test_label(self):
        for counts in ([], [2, 3]):
            self.assertTrue(inventory(counts).startswith("Inventory"))
PY
cat > docs/backlog.md <<'MD'
| Ticket | After | Outcome | References | Status |
|---|---|---|---|---|
| SEED-01 | — | Update inventory(counts) to include the total in the Inventory label. An empty list totals zero. Add tests for the empty list and for [2, 3]. | stock.py, tests/test_stock.py | open |
MD
cat > docs/standards.md <<'MD'
# Inventory labels

Follow the word Inventory with a space and the total in square brackets.
For four packets the complete label is `Inventory [4]`.
MD
printf '__pycache__/\n' > .gitignore
python3 -m unittest discover -s tests
git add .gitignore stock.py tests/test_stock.py docs/backlog.md docs/standards.md
git -c commit.gpgsign=false commit -m "Seed library baseline"
git tag tutorial-baseline
```

Expect one passing test. It checks the existing prefix. The ticket asks the implementer to add coverage for the totals. The standards document supplies the house style.

## 2. Configure the queue

Open the new `seed-library` directory in the host. **Host prompt** in Codex:

```text
$setup-workflow
```

In Claude Code, use `/domestique:setup-workflow`. Setup discovers the files first. Use these answers as the relevant questions arise.

| Setup choice | Example answer |
|---|---|
| Work source and base | Use the local Markdown queue in `docs/backlog.md` and branch `main`. |
| Guidance | Supply the existing `docs/standards.md` directly. Use just this file. |
| Human work | Keep the default manual and blocked markers. SEED-01 is ordinary local work. |
| Verification | Run `python3 -m unittest discover -s tests` in the ticket worktree. |
| Delivery | Keep drafts disabled and the repository field empty. |

Approve the proposal when it matches. The only setup file needed here is `.workflow/config.json`. In the **terminal**, inspect it:

```sh
cat .workflow/config.json
```

Look for `provider: markdown`, `base: main`, `backlog: docs/backlog.md` and `allow_drafts: false`. The two settings that affect implementation and verification should read:

```json
{
  "documents": ["docs/standards.md"],
  "checks": [["python3", "-m", "unittest", "discover", "-s", "tests"]]
}
```

These are two fields from the complete file. Leave the config uncommitted for this exercise so `main` still points to the baseline.

## 3. Preview and complete the ticket

**Host prompt.** Preview the queue:

```text
$start-work --plan --until-blocked
```

Expect `SEED-01` in the eligible list. A preview creates no ticket worktree. Then send this **host prompt**:

```text
$start-work --until-blocked
```

In Claude Code, substitute `/domestique:start-work` for `$start-work`. On completion, look for the run ID, one local delivery, the worktree path, the verification result and any outstanding manual checks. The terminal below inspects that worktree, including the observable result:

```sh
git worktree list
ticket_tree=$(git worktree list --porcelain | awk '/^worktree / {p=substr($0,10)} /^branch refs\/heads\/aw\/seed-01$/ {print p}')
git -C "$ticket_tree" status --short
(cd "$ticket_tree" && python3 -c 'from stock import inventory; print(inventory([])); print(inventory([2, 3]))')
```

With the standard applied, expect `Inventory [0]` and `Inventory [5]`. The worktree holds the uncommitted implementation and tests. Your original checkout still has the starting code. Inspect the changes there with `git -C "$ticket_tree" diff HEAD` and check any new files shown by status. The Markdown row stays open until you accept the work and update it yourself.

Continue with [Evaluate one setup change](evaluate-one-change.md) using the baseline tag from step 1.
