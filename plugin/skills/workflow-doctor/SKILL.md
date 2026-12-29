---
name: workflow-doctor
description: Diagnose Domestique setup, Git identity, ticket dependencies and installed verification tools without editing the project.
---

Use the installed [Domestique CLI](../../domestique.py). Resolve its absolute path relative to this SKILL.md and run `python3 /absolute/path/domestique.py` from the target Git project's original checkout. Below, `dm` means that command.

Run `dm discover`, then `dm doctor`. When successful, run `dm start --plan --until-blocked` for queue health. Report actionable failures and distinguish an empty queue from a broken integration. Checks are inspected here, not executed. Keep this operation read-only.
