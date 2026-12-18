# qvantum-client

Standalone async client for Qvantum heat pumps (cloud HTTP + local Modbus TCP),
published to PyPI as `qvantum-client`. The Home Assistant integration
`perosb/qvantum_custom_component` keeps a vendored copy of this package; do not
break its relative-import layout without updating the sync list there.

## Workflow

- **Never push to `main`.** Create a feature branch from the latest `main`, commit
  conventionally (`feat:` / `fix:` / `refactor:` / `test:` / `docs:` / `chore:`),
  push the branch and open a pull request. The `main review` ruleset allows only
  squash merges and blocks a pull request until every review thread is resolved.
- The PR title and `## Summary` are what users see in the GitHub Release and
  PyPI-linked notes (commit/PR subjects feed `--generate-notes`), so write them
  for users, not for reviewers.
- Wait for CI (`.github/workflows/ci.yml`) and the Pi review workflow to finish.
  Address findings, reply in each thread and resolve it, then squash-merge on
  green. Never merge a red or pending run.
- A bug report gets a regression test in the same pull request. The document
  that owns a changed statement (README, this file, a docstring) moves in the
  same PR — a stale sentence is a defect.
- One concern per PR. Stacked work uses official `gh stack`
  (`init`/`link`/`merge --yes --squash`), never manual cherry-picking across
  branches.
- The repository's import commits predate the `main review` ruleset; everything
  after them lands through PRs.

## Rules

- **No Home Assistant imports, ever.** `tests/test_no_ha.py` enforces that no
  module under `src/qvantum_client` imports `homeassistant*` or
  `custom_components*`, that `import qvantum_client` pulls neither `aiohttp` nor
  `modbus_connection`, and that each transport imports without the other's
  dependency. Keep direct transport imports inside `cloud/` and `modbus/`;
  `__init__.py` must not import them.
- **Do not invent endpoints or registers.** `src/qvantum_client/modbus/maps.py`
  and `src/qvantum_client/cloud/endpoints.py` are the sources; a measured value
  contradicts the datasheet only with the measurement recorded beside the row.
- **Tests** run without Home Assistant (`pytest tests`); coverage floor 92 %
  (`--cov=qvantum_client` in `pyproject.toml`), Python 3.13 and 3.14 in CI,
  `ruff==0.17.6`. Run `uv run --with ruff==0.17.6 ruff check --fix` locally.
- **Version bumps are manual.** `__version__` in
  `src/qvantum_client/__init__.py` is the single source (`pyproject.toml` reads
  it through `dynamic`). Bump it in a PR, merge, then tag `lib-v<version>` on the
  merged `main` commit. `publish-lib.yml` refuses any tag not reachable from
  `main` and any tag that does not equal `__version__`.
- **Releases go through PyPI trusted publishing.** The `pypi` environment
  requires a reviewer; no long-lived PyPI token exists in the repository. A
  version already on PyPI is spent — bump instead of re-uploading.
- **GitHub Releases are created after the upload succeeds** (`release` job,
  `gh release create --generate-notes`), so commit and PR subjects are the
  release notes: keep them user-facing conventional commits.
- Conventional commits (`feat:`, `fix:`, `refactor:`, `test:`, `docs:`,
  `chore:`) with an imperative subject.

## Layout

```
src/qvantum_client/        package source (protocol, models, constants, exceptions,
                           cloud/ and modbus/ transports, py.typed)
tests/                     HA-free suite + test_data/
pyproject.toml             packaging, dynamic version, optional extras, pytest config
ruff.toml                  the lint rule set (same narrow set as the integration repo)
.github/workflows/         ci.yml (lint, test 3.13/3.14, build) and publish-lib.yml
```
