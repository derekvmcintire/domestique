# Synthetic doctor exercises

Use the [synthetic setup project](../../setup-workflow/references/project-guidance.md#synthetic-setup-exercises). The contributor instructions point to `services/sync/docs/guide.md`. Both `services/sync/cli.py` and `services/sync/adapter.py` currently call the read client. The guide describes naming and tests and recommends stubbing reads in the adapter.

## Before the sync boundary is settled

The configured tools are available and the queue preview is unchanged. Report this separately as a documentation advisory.

- **Sync · Missing guidance.** `services/sync/cli.py` and `services/sync/adapter.py` both call the read client; `services/sync/docs/guide.md` covers testing but leaves ownership open. Another CLI read could bypass the adapter's test seam and split network handling across both layers.
- **Question for setup.** Should new sync reads go through the adapter, with the CLI calling that adapter? Record the choice in the existing sync guide if the maintainer agrees.

If the maintainer defers, keep the issue advisory and leave the project untouched. An independent UI label change can proceed if the queue preview shows it eligible.

## After the sync boundary is settled

The maintainer records the rule in `services/sync/docs/guide.md`. New or changed CLI reads go through the sync adapter. The guide identifies the existing direct CLI read as legacy. Rerun doctor. The sync advisory clears while the technical health and queue results stay the same. A guidance section in an unconventional file counts when the guide points to it and its rule applies. A project whose relevant guidance is settled receives no generic documentation prompt.

## Conflicting or stale sync guidance

- **Conflicting guidance.** For retry ownership, `services/sync/docs/guide.md` says to retry in the adapter, while `services/sync/docs/flows.md` says to retry in the CLI. Both cover the current sync path. A change that follows both could retry twice. Ask in setup which layer owns retries and update the superseded rule in place after approval.
- **Stale guidance.** For the legacy background sync command, `services/sync/docs/guide.md` directs the implementer to `services/sync/legacy_job.py`. `services/sync/adapter.py` and its current runner test show that the job moved. Ask in setup whether the adapter's current entry point supersedes the legacy instructions, then record the supported entry point.

These are separate variants of the setup project. Each finding is limited to the specified path or operation.

## Unavailable billing source

The local inventory `docs/guidance.md` records an external billing guide for payment retry ownership. The current session has no access to the guide. The queue includes an eligible UI label task.

- **Billing · Source unavailable.** The local inventory links a guide that may settle retry ownership for payment requests. Available sources cannot confirm which billing layer owns retries. Duplicate handling could submit a retry from both layers. Ask the source owner for an approved excerpt about retry ownership and use it to revisit that choice in setup.
- **Independent work.** The UI label task can proceed using the existing label mapping and tests. It has no billing prerequisite.

Identify the inaccessible source through the approved inventory label. Keep private source text and links in their original audience. The doctor report makes no changes to files, configuration or queue eligibility.
