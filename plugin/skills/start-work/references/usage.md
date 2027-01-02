# Usage observations

Ordinary Codex and Claude Code skills receive no built-in ticket usage stream. Leave missing fields unknown. Codex callers with a supported connection can observe thread or turn tokens and account buckets. Claude Code's configured status line can receive session counters, effective model and subscription windows. The host-specific interfaces and coverage are described in the [pre-run design](https://github.com/derekvmcintire/domestique/blob/main/docs/pre-run-usage-preview.md). Use an observation supplied for this task. Keep session files, prompts, transcripts and credentials out of the workflow.

While the recorded item is active, pipe one normalized JSON object to `dm record-usage RUN --ticket KEY`. Use an opaque source ID for the thread or counter and a stable provider checkpoint for replay. Supported hosts are `codex` and `claude`. A synthetic example follows.

```json
{"host":"codex","source":"thread-a","checkpoint":"end-1","scope":"ticket","coverage":"inclusive","model":"example-model","effort":"medium","baseline":{"input":100,"output":10},"tokens":{"input":400,"output":80}}
```

This example contributes 370 tokens. Both readings must cover the same uninterrupted counter and the interval must belong exclusively to the ticket. Use a final ticket or batch reading after verification and review, immediately before finish. Include all attempts and agents since the original start, including work before a resume. For a whole batch, submit the reading on its final item. A direct provider total for the whole scope can omit the baseline. A newer verification or resume requires a fresh end-to-end reading.

Use scope `session` for a broader counter. Coverage can be `inclusive`, `parent`, `worker` or `unknown`. Keep named child observations as supporting detail. Multiple inclusive readings with ambiguous overlap yield an unknown total. Counts may include `input`, `output`, `cached_input`, `cache_creation`, `cache_read`, `reasoning`, and `total`. Preserve the host's definitions. The Codex input and output categories establish a total when both exist. Other hosts can supply an explicit total. Supply a model and effort on an inclusive reading only when they apply to the entire measured work. For mixed routes record models on the individual coverage observations.

For an account observation, use JSON of this form. Times are Unix seconds.

```json
{"host":"claude","source":"subscription-weekly","checkpoint":"reading-1","scope":"account","window_minutes":10080,"remaining_percent":38,"observed_at":1800000000,"reset_at":1800100000}
```

Show the bucket, observation time and reset alongside the percentage. An estimate accepts a fresh observation with `--allowance-json JSON`. After five minutes or the reset, the preview shows unknown. Scorecards retain the historical observation with its time.

An optional `usage` object in the project's schema 1 JSON configuration supports these defaults.

```json
{"automatic_preview":true,"planned_model":"example-model","reasoning_effort":"medium","eligible_models":["example-smaller-model"],"approval_tokens":50000}
```

All fields are optional. Without a configured threshold a start proceeds immediately. A known upper bound above the threshold requires approval. Unknown demand stays qualitative. Estimates compare verified local or published tickets from this checkout with matching work type, description size, dependency presence, configured checks and worker settings. Three complete observations on a comparable route establish an observed minimum and maximum. The range describes historical demand. A recommendation requires three or more observed successes on an eligible alternative at the same host and effort, with every observed candidate total below the planned route's range. The user retains model selection. Human acceptance and unmeasured outcomes remain unknown.
