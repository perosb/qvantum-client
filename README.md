# qvantum-client

[![PyPI](https://img.shields.io/pypi/v/qvantum-client.svg?cacheSeconds=300)](https://pypi.org/project/qvantum-client/)
[![Python versions](https://img.shields.io/pypi/pyversions/qvantum-client.svg)](https://pypi.org/project/qvantum-client/)
[![CI](https://img.shields.io/github/actions/workflow/status/perosb/qvantum-client/ci.yml?branch=main&label=ci)](https://github.com/perosb/qvantum-client/actions/workflows/ci.yml)
[![License](https://img.shields.io/pypi/l/qvantum-client.svg)](https://github.com/perosb/qvantum-client/blob/main/LICENSE)

Async Python client for Qvantum heat pumps, with two transports:

- **cloud** — the Qvantum HTTP API (Firebase auth + REST), `qvantum_client.cloud`
- **local Modbus TCP** — the pump's register map over an injected
  `modbus_connection.ModbusUnit`, `qvantum_client.modbus`

It is the client used by the Home Assistant integration
[`perosb/qvantum_custom_component`](https://github.com/perosb/qvantum_custom_component),
which installs this package from PyPI. Release notes for every version live in
[`docs/releases/`](https://github.com/perosb/qvantum-client/tree/main/docs/releases) and
on the [GitHub releases page](https://github.com/perosb/qvantum-client/releases).

The package imports neither Home Assistant nor either transport's dependency at
top level: `import qvantum_client` pulls only the standard library.

## Features

- **One API for both transports:** metrics and settings come back as the same
  HTTP-shaped payloads with canonical names, and every write is checked with
  the same `result_applied` helper.
- **Cloud:** Firebase authentication with automatic token refresh, live metrics
  and settings, device inventory and metadata, SmartControl, setting and
  command writes, and temporary Elevate Access.
- **Local Modbus:** input and holding register reads, device identity probe,
  and optional local writes validated against the datasheet ranges.
- **Typed errors:** `AuthError`, `TransportError` and `RateLimitError` (with
  `retry_after`), plus the Home Assistant integration's historical aliases.
- **No Home Assistant dependency:** the package is usable in any asynchronous
  Python 3.13+ application.

## Install

```bash
pip install "qvantum-client[cloud]"    # HTTP API
pip install "qvantum-client[modbus]"   # local Modbus TCP
pip install "qvantum-client[cloud,modbus]"
```

Python 3.13+.

## Cloud

Pass an `aiohttp.ClientSession` you own, or omit `session` and the client
creates and closes its own. An injected session is never closed; `close()`
drains in-flight requests first.

```python
import asyncio

import aiohttp
from qvantum_client.cloud import QvantumCloudClient


async def main() -> None:
    device_id = "your-device-id"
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


if __name__ == "__main__":
    asyncio.run(main())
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
written unless you ask for it. Each operation is bounded by the operation
timeout (15 s by default).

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

Transport and protocol errors derive from `QvantumError` (importable from
`qvantum_client` or `qvantum_client.exceptions`):

| Exception | Meaning | Aliases |
|---|---|---|
| `AuthError` | credentials rejected / token refresh failed | `APIAuthError` |
| `TransportError` | network failure, HTTP 5xx, invalid JSON body, Modbus failure | `APIConnectionError` |
| `RateLimitError` | HTTP 429, carries `retry_after` seconds | `APIRateLimitError` |
| `IdentityProbeError` | Modbus identity probe returned no usable serial (subclass of `TransportError`, from `qvantum_client.modbus`) | — |

Invalid argument values (an unknown capacity level, fan preset or curve point)
raise `ValueError` before any request is sent.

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

The suite runs without Home Assistant: `tests/test_no_ha.py` enforces that
`import qvantum_client` pulls neither `aiohttp` nor `modbus_connection`, and
that each transport imports without the other's dependency. Coverage floor is
92 %; `ruff check .` uses `ruff.toml`. CI runs on Python 3.13 and 3.14 and
checks the built wheel.

## License

MIT — see [LICENSE](https://github.com/perosb/qvantum-client/blob/main/LICENSE).
