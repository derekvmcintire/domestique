# Evaluate one setup change

Does supplying the seed library's existing standard improve its inventory labels? Complete [Set up your first local ticket](first-local-ticket.md) first. Decide the observation before running either comparison: for `[]` and `[2, 3]`, count exact matches to `Inventory [0]` and `Inventory [5]`. The ticket requires correct totals in both conditions. The project standard adds the formatting requirement.

## 1. Start twice from the same commit

**Terminal.** In the shell from the first tutorial, create two independent clones. The baseline tag excludes the first ticket's uncommitted implementation and setup file. Each clone gets a fresh run history and its own local queue.

```sh
for variant in a b; do
    git clone --no-local --single-branch --branch tutorial-baseline "$lab/seed-library" "$lab/$variant"
    git -C "$lab/$variant" switch -c main
    git -C "$lab/$variant" remote remove origin
    git -C "$lab/$variant" rev-parse HEAD
done
```

Expect the same commit hash twice. Both copies contain the same backlog, code, standards file, two input cases and starting test. Record the hash, plugin version, host/version, effective model, reasoning effort and delegation mode. Use the same settings for both runs. If the host hides a value, write **unknown** for it and qualify the comparison. Start fresh implementation chats, with the same available tools and permissions, to avoid carrying the setup interview or the first solution into either run.

## 2. Change only the supplied guidance

In each clone, use the setup host prompt and answers from the first tutorial. For **A** choose an empty documents list and decline new guidance. For **B** supply only `docs/standards.md`. Approve only the configuration file in each clone. In the **terminal** compare the files:

```sh
diff -u "$lab/a/.workflow/config.json" "$lab/b/.workflow/config.json"
```

Expect a difference only in `documents`: `[]` in A and `["docs/standards.md"]` in B. A diff exit status of 1 means there is a difference. Align any other settings before continuing.

In each fresh implementation chat, give the same instruction: “For project guidance, read only the files listed in the configured documents. Use the backlog, implementation and tests for the work itself.” Keep the example outputs and the first run's findings out of both chats. Then use this **host prompt** in each clone:

```text
$start-work --until-blocked
```

Claude Code uses `/domestique:start-work --until-blocked`. Record each run ID and the final summary. If A reads the standard anyway, record that and repeat with a fresh clone and chat before attributing a difference to the setting.

## 3. Read the scorecard and observe the labels

When the queue is exhausted, the host summarizes the automatic batch scorecard returned by `next RUN` with `complete: true`. Look for `started`, `delivered_local`, `first_verification` (passed and checked), `verification_retries`, `clarification_waits` and `median_seconds_to_verification`. Save each summary beside its run ID. The median measures elapsed time to first successful verification. Human acceptance and active review time are unknown unless a maintainer recorded them. [Scorecard field definitions](workflow-reference.md#batch-scorecard)

**Terminal.** Observe the two outputs in each returned worktree:

```sh
for variant in a b; do
    ticket_tree=$(git -C "$lab/$variant" worktree list --porcelain | awk '/^worktree / {p=substr($0,10)} /^branch refs\/heads\/aw\/seed-01$/ {print p}')
    echo "Run $variant"
    (cd "$ticket_tree" && python3 -c 'from stock import inventory; print(inventory([])); print(inventory([2, 3]))')
done
```

An illustrative pair is shown below. The wording in A, timing, retries and even the difference between the runs can vary.

| Measure | A · no guidance supplied | B · standard supplied |
|---|---|---|
| Local deliveries / items started | 1/1 | 1/1 |
| First verification passed / items with a recorded attempt | 1/1 | 1/1 |
| Verification retries / clarification waits | 0 / 0 | 0 / 0 |
| Skipped / pending / drafts published | 0 / 0 / 0 | 0 / 0 / 0 |
| Observed labels | `Inventory: 0`, `Inventory: 5` | `Inventory [0]`, `Inventory [5]` |
| Exact style matches / observed inputs | 0/2 | 2/2 |
| Human acceptance / active review time | unknown / unknown | unknown / unknown |

Both example implementations deliver the requested totals and pass their checks. B also follows the existing style on both inputs. That is a reason to keep the document in setup for this project and try another label ticket. One pair does not measure a general model improvement. If both score 2/2, this ticket gives no observed benefit from the setting. If B misses a case, inspect what guidance it actually read and revise the document or its registration before repeating. Record actual outputs and denominators even when they differ from this example.
