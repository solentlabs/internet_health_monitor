---
name: ha-safe-deps-bump
description: Bump IHM's drifted dependencies to latest while keeping Core's runtime floors inside Home Assistant's package constraints. Use when make deps-check lists outdated declared versions, or for a periodic dependency refresh.
---

# HA-Safe Dependency Bump

Ported from Cable Modem Monitor's skill of the same name, trimmed to IHM.
Move declared versions that have fallen behind their latest releases,
without raising a floor HA cannot install: Core ships to PyPI and HA
installs it into its own environment, where
`homeassistant/package_constraints.txt` pins shared packages. A Core
floor above HA's pin installs on its own and fails inside HA.

## When to Use

- `make deps-check` (`scripts/check_owned_deps.py`) lists a declared
  version behind its latest release. It is IHM's only update check: there
  is no Dependabot.
- A periodic refresh, or before preparing a release (docs/RELEASING.md).

## Key Rule: what may move

Sort each listed row by where it is declared:

- **HA-constrained: hold by default.** Core's runtime dependencies,
  `[project].dependencies` in
  `packages/internet_health_monitor_core/pyproject.toml` (today only
  `aiohttp>=3.9`). Their floors are low on purpose, so Core installs on
  every HA from the floor (ADR-008) up. Raise one only for a real need,
  and only while `tests/test_ha_compat.py` passes on both HA versions.
- **The HA floor: never moved here.** `ha-minimum.txt` and the
  `homeassistant>=` floors in `requirements-dev.txt` and `hacs.json` follow
  ADR-008. `deps-check` does not read `ha-minimum.txt`.
- **Free: bump.** Everything HA never installs:
  - `requirements-dev.txt` caps and pins (most lines are floors, which CI
    and `make setup` already install at the latest)
  - `pip install` specs in `.github/workflows/*.yml`
  - `uses: owner/repo@vN` refs in `.github/workflows/*.yml`
  - `npx --yes name@version` pins in the Makefile, the workflows and
    `.pre-commit-config.yaml` (pyright, markdownlint-cli2, cspell)
  - `rev:` lines in `.pre-commit-config.yaml`
  - dev container feature pins in `.devcontainer/devcontainer.json`

**Tools that run in more than one place move together.** A pinned tool
that also runs elsewhere at another version passes in one place and fails
in the other. Bump every copy in the same commit:

- `pyright`, `markdownlint-cli2` and `cspell`: the Makefile, the workflows
  and `.pre-commit-config.yaml`.
- `black`, `ruff` and `mypy`: `requirements-dev.txt` declares floors, so
  CI and `make setup` run the latest, while `.pre-commit-config.yaml` pins
  each hook's `rev:`. Move the `rev:` to the latest release, the version
  CI runs.

```bash
grep -nE 'npx --yes|rev: |(ruff|black|mypy)(==|>=)' Makefile .github/workflows/*.yml \
  .pre-commit-config.yaml requirements-dev.txt
```

## Workflow

1. **Survey:** `make deps-check`. It reads declared versions, not the
   venv, and lists only rows that need a commit: a spec that excludes the
   latest release HA can install, or a pin behind its latest tag at the
   pin's precision (`@v6` is behind only when v7 exists). A lookup that
   fails is counted as skipped, never as current.
2. **Sort** each row by the Key Rule. A package declared both in Core's
   runtime list and a dev file is HA-constrained.
3. **Read before moving a cap.** A cap may be deliberate: keep one whose
   comment or ADR gives a reason. A cap with none, such as
   `pytest-homeassistant-custom-component<1.0`, is tried at the new
   version and kept moved only if step 5 stays green.
4. **Bump the free rows**, one major version at a time, each tool's
   copies together.
5. **Verify:** `make check`, `make test-all` (both HA versions), and
   `make hassfest` when a workflow or the manifest changed. A dev
   container feature bump is checked only by the Devcontainer CI job,
   which runs on a PR touching `.devcontainer/**`.
   - Green: keep the batch.
   - Red: find the bump that broke it (usually a formatter, linter or
     pytest major), revert that one, re-run, and report it as held with
     the reason. Never force a broken bump through.
6. **Core's floors:** report them as held, with the latest available.
   If one must rise, `tests/test_ha_compat.py` must pass under both
   `make test` and `make test-current`.
7. **Commit:** a standalone `chore(deps)` commit, never folded into
   feature work, with a table in the body:

   ```text
   | Package | Old | New | Action | Reason |
   |---------|-----|-----|--------|--------|
   | psf/black (pre-commit) | 24.10.0 | 26.10.1 | bumped | match CI |
   | aiohttp | >=3.9 | (3.13.x) | held | Core runtime floor |
   ```

   Then the normal flow: report the changed files, let the developer
   stage, and commit on their word.

## Notes

- `deps-check` reports only what IHM declares, not the transitive HA and
  test-harness tree.
- The riskiest bumps change what passes, not what HA allows: `black`,
  `ruff`, `mypy`, `pyright` and the pytest family. That is where step 5's
  back-off matters.
