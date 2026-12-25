# qvantum-client

Standalone async client for Qvantum heat pumps (cloud HTTP + local Modbus TCP),
published to PyPI as `qvantum-client`. The Home Assistant integration
`perosb/qvantum_custom_component` depends on this package from PyPI; keep
backwards-compatible 0.x releases in mind when changing public APIs.

## Workflow

- **Never push to `main`** — the only exceptions are the two automated
  release commits: the `bump` job's `chore: bump version to <version>` and the
  `release` job's generated `docs/releases/` commit, both over
  `RELEASE_DEPLOY_KEY`. Create a feature branch from the latest `main`, commit
  conventionally (`feat:` / `fix:` / `refactor:` / `test:` / `docs:` / `chore:`),
  push the branch and open a pull request. The `main review` ruleset allows only
  squash merges and blocks a pull request until every review thread is resolved.
  Locally, `.githooks/pre-commit` (committed, so every clone can point
  `core.hooksPath` at it: `git config core.hooksPath .githooks`) refuses a commit
  on `main`/`master` — the automated release commits run in CI without the hook,
  and mirroring one locally bypasses it with `QV_ALLOW_MAIN_COMMIT=1`. It is a
  local backstop, not a gate: branch-first still applies to the first edit, and
  the hook only proves the *commit* landed on a branch.
- PR labels come from the title via the `PR title` / `PR labels` workflows
  (`feat…` → `enhancement`, `fix…` → `bug`, everything else including a `ci`
  scope → `chore`); they group the `Release Drafter` **Next release** draft
  and feed the release notes. The PR title, labels and `## Summary` are the
  release-note input: the release job builds `docs/releases/<tag>.md` and the
  GitHub Release body from the merged PRs (New features/Bug fixes via
  `.github/scripts/generate_release_changelog.py`). Write them for users, not
  for reviewers.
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
- **Version bumps are automatic on release; the level is chosen from PR
  titles.** `__version__` in `src/qvantum_client/__init__.py` is the single
  source (`pyproject.toml` reads it through `dynamic`). Feature, fix, docs, test
  and refactor PRs leave `__version__` unchanged. Cut a release by publishing
  the Release Drafter draft **as-is** (placeholder tag `next`): the `bump` job
  in `publish-lib.yml` derives the next version from the merged PR titles since
  the previous `v*` tag — any `feat:` PR bumps minor (`0.1.3` → `0.2.0`), else
  patch (`0.1.3` → `0.1.4`); a `ci`-only scope (`feat(ci):`) is tooling and
  counts as patch, the same rule `pr-labels.yml` applies — commits `chore: bump version to <X.Y.Z>` on
  `main` over the SSH deploy key (`RELEASE_DEPLOY_KEY`, bypass actor in the
  `main review` ruleset), creates tag `v<version>` on that commit and renames
  the release from `next` to the version tag, then dispatches a `workflow_dispatch`
  run on `main` for that tag (the `pypi` environment allows only `main` and
  `v*` tags, not `next`; the `next`-ref run skips publish/release). Editing the
  draft's tag to an explicit `v<version>` overrides the derivation (the tag
  must be greater than the current `__version__`); pushing a `v*` tag or
  **Run workflow** with an existing tag also bumps `main` if it still carries
  the previous version.
  `publish-lib.yml` refuses any tag not reachable from `main` and any tag that
  does not equal `__version__`. While the major is 0: a backwards-incompatible
  API change or a new backwards-compatible capability bumps minor; a bug fix,
  docs or metadata-only change with no API change bumps patch. The derived
  level is only a heuristic (a `feat:` PR is not always new public API) — set
  the explicit tag when that matters.
- **Releases go through PyPI trusted publishing.** The `pypi` environment
  requires a reviewer; no long-lived PyPI token exists in the repository. A
  version already on PyPI is spent — bump instead of re-uploading. The optional
  `OPENROUTER_API_KEY` is the only third-party secret: the release-notes
  generator uses it for the overview polish and theme grouping (only
  already-public PR titles/summaries are sent; a deterministic fallback runs
  when the secret is absent or the API fails).
- **Release Drafter keeps a draft release** (`.github/workflows/release-drafter.yml`
  + `.github/release-drafter.yml`): the **Next release** draft (placeholder tag
  `next`) is updated on every push to `main` with the merged PRs since the last
  published release, grouped by the `bug`/`enhancement`/`chore` labels. Cut a
  release by publishing the draft as-is (the `next` tag is derived to
  `v<version>` by the `bump` job), or edit the draft's tag to an explicit
  `v<version>` before publishing; publishing fires `publish-lib.yml` on
  `release: published`.
- **GitHub Releases are updated after the upload succeeds** (`release` job): it
  writes `docs/releases/<tag>.md` and the release body with the integration's
  format (a `Highlights:` overview, themed sections or New features/Bug fixes,
  compare link, internal footer), running the generator with `--polish
  --themed` and `OPENROUTER_API_KEY` and falling back to deterministic text
  when the key is absent or the API fails. It replaces a published draft's body
  (or creates the release after a manual tag push; a PyPI-exists check skips
  re-uploading that second event).
  The generated notes are committed directly on `main` over the SSH deploy
  key (`RELEASE_DEPLOY_KEY`) so the link in the release body resolves
  immediately (rebased on `origin/main` before the push; no PR, no checks to
  dispatch). Together with the `bump` job's version commit, these are the only
  direct pushes to `main`.
- The version tag is plain `v<version>` (the initial `lib-v0.1.2` tag predates
  dropping the `lib-` prefix); 0.1.0/0.1.1 were published from the integration
  repository.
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
