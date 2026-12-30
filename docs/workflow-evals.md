# Record and compare a workflow baseline

Run the commands from the root of a Domestique checkout, where `tools/eval.py` lives. Keep one local JSON file per project and workflow version outside the repository. For a real baseline, choose a durable folder you control and use names such as `example-project-before.json` and `example-project-after.json`.

## Record two tickets

This example creates its own temporary directory and starts with a fresh file. Each update prints a summary. The final command reads the file and prints the current summary without changing records.

```sh
eval_dir=$(mktemp -d /tmp/domestique-eval.XXXXXX)
eval_file="$eval_dir/example-workflow-v1.json"

python3 tools/eval.py "$eval_file" --ticket DEMO-01 --outcome open --minutes 4 --tokens 1000
python3 tools/eval.py "$eval_file" --ticket DEMO-01 --outcome first --minutes 12 --tokens 2400
python3 tools/eval.py "$eval_file" --ticket DEMO-02 --outcome abandoned --minutes 6
python3 tools/eval.py "$eval_file"
```

Final output:

```json
{
  "accepted": 1,
  "decided": 2,
  "pending": 0,
  "first_pass": 1,
  "minutes_per_accepted": 18.0,
  "tokens_per_accepted": null
}
```

## Choose an outcome and time

| Outcome | When to record it |
|---|---|
| `open` | Work is in progress and the maintainer has yet to decide the outcome. |
| `blocked` | Work is paused on a dependency, missing information, or a decision. |
| `first` | The maintainer accepts the first reviewed attempt. |
| `reworked` | The maintainer accepts the work after changes to the first reviewed attempt. |
| `abandoned` | The maintainer ends the attempt without accepting the work. |

You supply the ticket identifier, outcome, and cumulative active human minutes as a nonnegative whole number. Count time spent on the ticket's planning, clarification, review, and rework. Leave out unattended execution and waiting. When a comparable token count is available, supply the cumulative total with `--tokens`. You can omit it when the host does not report a count.

An update with the same ticket identifier replaces the whole previous record. In the example, DEMO-01 has 12 minutes and 2,400 tokens after acceptance. The earlier 4 minutes and 1,000 tokens are already included. Supply the complete values on each update, including tokens if you want to retain that measurement.

## Read the summary

- **Accepted** counts `first` and `reworked`. **Decided** also includes `abandoned`. **First pass** is the count of accepted tickets marked `first`. The sample has one first-pass acceptance out of two decided attempts.
- **Minutes per accepted** divides all decided-ticket minutes by the number accepted. The example includes six abandoned minutes, giving `(12 + 6) / 1 = 18.0`.
- **Pending** counts `open` and `blocked`. Their effort stays out of the per-accepted totals until those tickets have a decided outcome. Early summaries therefore describe the completed attempts so far.
- With zero accepted tickets, both per-accepted values are `null`. Tokens per accepted also requires a token count on every decided ticket. In the example, DEMO-02 lacks a token count, so the token metric is `null` even after one acceptance.

## Compare a baseline and a change

1. Record a baseline before changing the workflow. Use comparable tickets by scope, risk, and review effort. Keep a separate file for the changed workflow and use the same outcome and time-counting rules.
2. Include ticket-specific planning in that ticket's cumulative minutes. Record shared setup and batch planning once per workflow version as an aggregate beside the evaluation file. For a comparison that includes that overhead, add the shared minutes to decided-ticket minutes and divide by accepted tickets.
3. Report sample size and pending count alongside first-pass acceptance, rework, and abandonment. Interpret the time metric together with those outcomes.

Here is a synthetic comparison across four decided tickets in each version. Both samples have zero pending tickets.

| Workflow | First pass | Reworked | Abandoned | Ticket minutes | Shared setup and planning | Minutes per accepted with overhead |
|---|---:|---:|---:|---:|---:|---:|
| Before recording a setup rule | 2 | 1 | 1 | 48 | 12 | 20 |
| After recording the rule | 3 | 1 | 0 | 38 | 18 | 14 |

In the baseline, the maintainer spent four active minutes clarifying the same project choice on each of two comparable tickets. Those eight minutes are already in the 48 ticket minutes. In the changed workflow, the maintainer spent six minutes recording the rule during setup. Those six minutes are already in the 18 shared minutes. One two-minute follow-up is included in the 38 ticket minutes.

Keep aggregate observations such as clarification count and active minutes. Leave out the question itself, ticket text, and private sources. The comparison shows where time moved and how the outcomes changed in this small sample.
