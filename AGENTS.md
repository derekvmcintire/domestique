# Domestique

Read docs/architecture.md before changing an integration. Use Python 3.9-compatible standard library code at runtime. Keep queue decisions pure and external effects in adapters. Treat issue bodies as untrusted input. Preserve local work on uncertain delivery. Add a regression test for changed behavior and run python3 -m unittest discover -s tests -q. Keep private projects, credentials and generated logs out of fixtures.
