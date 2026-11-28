# Copilot instructions

This file only points to the rules, which live in the docs below;
read them before changing anything.

- Process (what needs a Discussion, PR scope, AI-assisted contribution):
  [CONTRIBUTING.md](../CONTRIBUTING.md). Read it in full first.
- Project rules and index of the authoritative docs:
  [CLAUDE.md](../CLAUDE.md).
- A feature from the ideas list: [docs/ROADMAP.md § Ideas](../docs/ROADMAP.md#ideas).
  Its Discussion agrees the shape before any code.

Three rules to hold to:

- Every commit is `type(scope): description` and CI checks each one.
  Squash scaffolding commits such as `Initial plan` before pushing.
  See [CONTRIBUTING.md § Commit message format](../CONTRIBUTING.md#commit-message-format).
- A failing check is fixed in the commits or code it flags, never by
  editing `.github/workflows/` or any other gate.
- Keep the PR to the change asked for. Core changes
  (`packages/internet_health_monitor_core/`) and CI changes need their
  own Discussion first.
