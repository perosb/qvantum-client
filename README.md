# qvantum-client

[![PyPI](https://img.shields.io/pypi/v/qvantum-client.svg)](https://pypi.org/project/qvantum-client/)
[![Python versions](https://img.shields.io/pypi/pyversions/qvantum-client.svg)](https://pypi.org/project/qvantum-client/)
[![Downloads](https://img.shields.io/pypi/dm/qvantum-client.svg)](https://pypi.org/project/qvantum-client/)
[![License](https://img.shields.io/pypi/l/qvantum-client.svg)](LICENSE)

Async Python client for Qvantum heat pumps, with two transports:

- **cloud** — the Qvantum HTTP API (Firebase auth + REST), `qvantum_client.cloud`
- **local Modbus TCP** — the pump's register map over an injected
  `modbus_connection.ModbusUnit`, `qvantum_client.modbus`

The package imports neither Home Assistant nor either transport's dependency at
top level: `import qvantum_client` pulls only the standard library.

## Install

```bash
pip install "qvantum-client[cloud]"    # HTTP API
pip install "qvantum-client[modbus]"   # local Modbus TCP
pip install "qvantum-client[cloud,modbus]"
```

Python 3.13+.

## Cloud

The caller owns the `aiohttp.ClientSession` and passes it in; the client never
creates or closes a session it did not own.

```python
import aiohttp
from qvantum_client.cloud import QvantumCloudClient

async with aiohttp.ClientSession() as session:
    client = QvantumCloudClient(
        username="user@example.com",
        password="secret",
        user_agent="my-app/1.0",
        session=session,
    )
    await client.authenticate()
    # The cloud values endpoint answers only the names you ask for (the supply
    # limits and lifetime counters are appended automatically), so pass the
    # canonical metrics you need — an empty list fetches just those aliases.
    metrics = await client.get_metrics(
        device_id, ["bt1", "bt2", "bt30", "powertotal", "hp_status"]
    )
    settings = await client.get_settings(device_id)
    await client.close()
```

`get_metrics` returns `{"metrics": {name: value, ...}}`; `get_settings` returns
`{"settings": [{"name": ..., "value": ...}, ...]}`.

Writes that change the pump's configuration (SmartControl, a curve point, a
setpoint) may need an elevated access level — call `get_access_level(device_id)`
and, if it is below 20, `elevate_access(device_id)` first. A plain account gets
HTTP 403 from the write endpoints.

## Modbus

The library never opens or closes TCP. Hand it a `ModbusUnit` from
`modbus_connection`; `writable` defaults to off so no holding register is
written unless you ask for it.

```python
from modbus_connection import ModbusUnit
from qvantum_client.modbus import QvantumModbusClient

client = QvantumModbusClient(unit, writable=True)
try:
    metrics = await client.get_metrics(device_id)
    settings = await client.get_settings(device_id)
    identity = await client.probe_identity()
    await client.write_metric(device_id, "tap_water_start", 55.0)
finally:
    await client.close()
```

## Write results

Both transports return the raw response body for a write. A successful write is
`{"status": "APPLIED"}`, a cloud settings PATCH adds `"res"`, and a cloud
command answers `{"heatpump_status": "APPLIED"}`. Check with `result_applied`
before treating a write as applied; anything else means the caller should wait
for the next poll.

```python
from qvantum_client import result_applied

if result_applied(await client.update_setting(device_id, "tap_water_start", 55)):
    ...
```

## Errors

Every error derives from `QvantumError`:

| Exception | Meaning | Aliases |
|---|---|---|
| `AuthError` | credentials rejected / token refresh failed | `APIAuthError` |
| `TransportError` | network failure, HTTP 5xx, Modbus failure | `APIConnectionError` |
| `RateLimitError` | HTTP 429, carries `retry_after` seconds | `APIRateLimitError` |

## Public API

`QvantumClient` is the transport-agnostic protocol both clients satisfy.
`QvantumCloudClientProtocol` narrows it to the cloud-only operations (inventory,
metadata, access, SmartControl); `QvantumModbusClientProtocol` to the
Modbus-only ones (holding writes, identity probe).

The register and setting names live in `qvantum_client.constants`,
`qvantum_client.modbus.maps` and `qvantum_client.cloud.endpoints` — a caller
that needs a canonical key (e.g. `HEATING_CURVE_OUTDOOR_TEMPS`) imports it from
there rather than hard-coding a string.

## Development

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-test.txt
pip install -e .
pytest tests
```

The suite must pass in a virtualenv that never installs Home Assistant —
`tests/test_no_ha.py` enforces that the package imports without it, that
`import qvantum_client` pulls neither `aiohttp` nor `modbus_connection`, and
that each transport imports without the other's dependency. Coverage floor is
92 % (`--cov=qvantum_client` in `pyproject.toml`); `ruff` runs with the
configuration in `ruff.toml`. CI runs the suite on Python 3.13 and 3.14,
builds the sdist/wheel, runs `twine check` and imports the wheel in a bare
venv with `--no-deps`.

The version lives in exactly one place: `__version__` in
`src/qvantum_client/__init__.py`; `pyproject.toml` reads it through
`dynamic = ["version"]`.

## Releasing

The bump is **manual, on purpose**. `publish-lib.yml` refuses any `v*` tag
whose number differs from `__version__`, so a forgotten or mismatched bump
fails the job instead of shipping the wrong version.

While the major is 0:

| Change | Bump |
|---|---|
| backwards-incompatible API change | minor (`0.1.0` → `0.2.0`) |
| new backwards-compatible capability | minor (`0.1.0` → `0.2.0`) |
| bug fix, docs or metadata only, no API change | patch (`0.1.0` → `0.1.1`) |

1. Change `__version__` in `src/qvantum_client/__init__.py` — in the PR
   carrying the change, or in a dedicated `chore: bump version` PR.
2. Run `pytest tests`, `ruff check .` and, if packaging metadata changed,
   `python -m build && python -m twine check dist/*`.
3. Merge the PR to `main`.
4. Tag the merged commit and push the tag:
   `git tag v<version> <main-sha> && git push origin v<version>`.
5. Approve the `pypi` deployment in the running **Publish qvantum-client**
   workflow (if the `pypi` environment requires a reviewer).
6. Verify `https://pypi.org/project/qvantum-client/` and
   `pip download qvantum-client==<version>`.

The workflow's `release` job then writes `docs/releases/<tag>.md` (plus the
index) and creates the GitHub Release in the same format as the integration
repository's notes: a `Highlights:` overview paragraph, New features/Bug
fixes sections built from each merged PR's `## Summary`, a compare link and an
internal-changes footer (the generator also accepts `--polish --themed` when
run manually with `OPENROUTER_API_KEY`, but the release job runs the
deterministic path). The notes are pushed to a `release-notes/<tag>` branch with a PR
(never directly to `main`) and the release is only created after the PyPI
upload succeeded — so write user-facing PR titles and `## Summary` sections
while developing.

A tag on a commit not reachable from `main`, or a tag whose number is not
`__version__`, fails the workflow without uploading: delete the tag and retag
the right commit. A retry of an existing tag is **Run workflow** with the tag
as input — but a version already on PyPI is spent and must never be uploaded
again with different content; bump instead.

`publish-lib.yml` uploads through **trusted publishing** (OIDC `id-token`
in the `pypi` environment — no long-lived token). One-time setup on PyPI is a
trusted (or pending) publisher naming this repository, the workflow file
`publish-lib.yml` and the environment `pypi`.

`qvantum-client` 0.1.0 and 0.1.1 were first published from the Home Assistant
integration repository (`perosb/qvantum_custom_component`), which now depends
on this package from PyPI. `lib-v0.1.2` was the initial tag here before the
`lib-` prefix was dropped; releases use `v*` tags (`v0.1.3`, …).

## License

MIT — see `LICENSE`.
