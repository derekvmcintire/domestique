# Design proposal · Pre-run usage preview

## What the maintainer sees

Show a short chat preview when the user asks what a run will involve or previews a batch. Use the queue plan to count eligible tickets in the current snapshot. For an until-blocked run, say that later snapshots can change the count. The preview adds no approval step to an already authorized start.

> **2 tickets selected** · SEED-01 and SEED-02 · local delivery
>
> Plan for two implementations, two independent acceptance reviews and two configured check runs. Example settings: GPT-6.2 Sol parent, high reasoning effort. Routine implementation may use the configured worker at medium effort. The parent reviews the diff. Corrections, repeated checks and a parent takeover can add turns.
>
> **Allowance unavailable. Completion capacity unknown.** To narrow this run, request `$start-work SEED-01` or preview the next ticket with `$start-work --count 1 --plan`.

Use the actual model name and effort if confirmed (for example, “worker GPT-6.2 Sol, medium”). A project role file supplies a *configured* model. Only a host observation confirms the effective route. Report unknowns for unobserved settings. Selecting two tickets establishes a work count. It supplies no token or time budget.

**Three possible allowance lines**, using illustrative observations:

| Host observation | Copy for the preview |
|---|---|
| Applicable account bucket at 62% used, five-hour window, reset at 18:00 UTC | **38% of the account's five-hour allowance remains.** Resets at 18:00 UTC. Completion capacity unknown. |
| Host explicitly reports the applicable weekly allowance exhausted, reset Friday at 09:00 UTC | **Weekly allowance exhausted until Friday at 09:00 UTC.** Save this plan and start after reset. Other buckets or credits are unknown unless separately reported. |
| No applicable field, unsupported sign-in, or stale observation | **Remaining allowance unavailable.** Preview one ticket or continue with the selected scope. Completion capacity unknown. |

Optional detail can expand inline to show observation time, host, sign-in type if known, bucket, coverage, unit, window and reset with timezone. Keep separately limited models or features on separate lines. A rounded 100% display alone cannot establish a hard stop. Refresh a stale observation before calling a limit exhausted. A persistent indicator would need fresh telemetry between runs and could present a session or account figure as a ticket budget. Start with the chat line and the existing host usage view.

## What each host exposes

The shipped skill invokes the Python CLI to read queue and workflow state. Its run data has ticket identities, checks and outcomes. It currently receives no provider usage events or allowance field. The interfaces below describe what a host user or a separately integrated client can observe. A skill invocation does not inherit the client protocol connection or another process's event stream.

| Surface | Available to the user | Documented machine interface and coverage |
|---|---|---|
| Claude Code | `/usage` and a configured status line can show applicable rate-limit windows. Context usage and session cost have separate fields. | A user-configured status-line command receives JSON on stdin. For supported subscription sessions it can receive percent used and Unix reset seconds for five-hour and seven-day windows. Missing windows stay unknown. Session input/output token counters, context-window occupancy and a session USD cost estimate have different scopes. An SDK caller can also receive result and per-step data for queries it owns. The shipped skill installs neither collector. [Status-line fields](https://code.claude.com/docs/en/statusline) · [SDK usage scopes](https://code.claude.com/docs/en/agent-sdk/cost-tracking) |
| Codex CLI | `/status` shows available limits in an active session. The usage dashboard shows applicable limits and reset times. API-key usage has a different billing basis. | A caller running `codex exec --json` can receive turn-completed token categories for that invocation. An authenticated App Server client can request ChatGPT rate limits. Read each returned bucket's used percentage, window length in minutes and next reset in Unix seconds. Thread token updates concern the identified thread. A skill inside an existing CLI session receives neither stream automatically. [Usage and sign-in modes](https://learn.chatgpt.com/docs/pricing) · [Exec events](https://learn.chatgpt.com/docs/non-interactive-mode) · [App Server](https://learn.chatgpt.com/docs/app-server) |
| Codex desktop | A signed-in user can consult the account usage dashboard. Its limits may be shared across multiple chats and surfaces. The displayed model or worktree identifies the chat, not its fraction of an allowance. | The documented App Server account and thread surfaces are for clients with an appropriate connection. No documented per-skill desktop allowance or batch-usage feed was identified. Default to unavailable unless the host explicitly passes a scoped observation or the user supplies one. Label a user-reported figure with its source and observation time. [Account limits and dashboard](https://learn.chatgpt.com/docs/pricing) · [Client protocol and notifications](https://learn.chatgpt.com/docs/app-server) |

**Measurement rules.** Context remaining is the space left in a model's current input window, measured in tokens or percent. Consumption counts completed activity, with the host's input, output, cache and reasoning categories preserved. Some categories are subsets. A rate limit is an account, workspace or feature bucket with its own unit and replenishment window. A host's estimated USD spend applies only to the reported scope and pricing assumptions. Display credits in credits when the host gives their scope. Do not convert context, token counts or dollars to subscription capacity, infer a reset from a different window, or present estimated cost as an invoice. Workload size, model routing and caching affect demand. [Codex usage variability](https://learn.chatgpt.com/docs/pricing) · [Claude usage accounting](https://code.claude.com/docs/en/agent-sdk/cost-tracking)

## After a two-ticket run resumes

The preview above planned two implementation and review cycles. In this fixture the first ticket completes a delegated review, the batch pauses, then a resumed second ticket needs one correction. Use the stable run, ticket and attempt identities across the pause. Keep the scorecard's verification retries separate from model turns. A command retry can involve zero or several model requests.

**Host A · inclusive counter with attributable coverage.** For this example the host identifies the session, explicitly includes the delegated review, and confirms this batch owns all activity between the start and finish readings. The same counter definition applies across resume.

| Observation | Cumulative session tokens | Batch increment |
|---|---:|---:|
| Before SEED-01 | 8,000 | baseline |
| After SEED-01, including its 600-token delegated review | 10,400 | 2,400 |
| First snapshot after resume, same session and checkpoint | 10,400 | 0 |
| After SEED-02 implementation and review | 12,000 | 1,600 |
| After correction and verification | 12,500 | 500 |

> **2/2 delivered locally.** Two planned ticket reviews completed. One additional correction. **4,500 batch-attributable tokens**, including the 600-token review. Session total 12,500 tokens. **Account allowance** 38% remaining in the five-hour bucket at the last observation, reset 18:00 UTC.

Use the difference between the final and initial inclusive readings, or the three non-overlapping increments. Adding the child review again would overstate consumption by 600. A new actual retry counts once even when its output resembles an earlier attempt. A replayed observation of the same request or checkpoint counts zero additional usage.

**Host B · broader counter only.** Suppose the user sees the same 12,500-token session total, but another task used that session during the pause or the inclusion of child activity is unknown.

> **2/2 delivered locally.** One correction. **Session total 12,500 tokens. Batch-attributable usage unknown.** Weekly account allowance 20% remaining at the observation, reset Friday 09:00 UTC. Completion capacity for another batch unknown.

For a future adapter, keep the measurement unit and coverage (parent only, named child, inclusive session, or account), source session/thread, and provider event or checkpoint identity. Deduplicate repeated messages by the provider's stable ID. Count disjoint child events only when the parent measure excludes them. Across a session change, decrease, reset or missing boundary, compute separate deltas only for intervals with known coverage. Leave the batch total unknown if any required interval cannot be isolated. A known subset can be displayed with its coverage. Keep aggregate observations local and omit prompts and raw transcripts. [SDK deduplication and resume semantics](https://code.claude.com/docs/en/agent-sdk/cost-tracking)

## Fit with existing evaluation

Pair the final scope and actual check counts with the [automatic scorecard](workflow-reference.md#batch-scorecard). Reuse it for delivery, first-check denominator, verification retries, clarification waits and elapsed time. For the [delegation evaluation](https://github.com/derekvmcintire/domestique/issues/6), compare matched cases with the same usage units and coverage, including worker, reviewer, correction and fallback work. Mark partial or unattributable usage unknown. Human acceptance and active review time require a maintainer observation. Ship the preview as a design first. A future implementation can add scoped usage details when a supported host supplies them.
