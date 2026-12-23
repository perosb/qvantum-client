"""Signature-level contract checks between the protocols and the clients.

`runtime_checkable` isinstance only verifies that attribute names exist, so
a renamed keyword argument, a keyword-only narrowing or a changed default
would pass `test_package.py` while breaking keyword callers. These tests
compare signatures as well, and include negative controls proving the
comparator catches what isinstance misses.
"""

from __future__ import annotations

import inspect
from unittest.mock import Mock

import pytest

from qvantum_client.cloud import QvantumCloudClient
from qvantum_client.modbus import QvantumModbusClient
from qvantum_client.protocol import (
    QvantumClient,
    QvantumCloudClientProtocol,
    QvantumModbusClientProtocol,
)

_POSITIONAL = (
    inspect.Parameter.POSITIONAL_ONLY,
    inspect.Parameter.POSITIONAL_OR_KEYWORD,
)
_OPTIONAL_KINDS = (
    inspect.Parameter.VAR_POSITIONAL,
    inspect.Parameter.VAR_KEYWORD,
)


def _without_self(sig: inspect.Signature) -> list[inspect.Parameter]:
    params = list(sig.parameters.values())
    if params and params[0].name in ("self", "cls"):
        return params[1:]
    return params


def _defaults_equal(left: object, right: object) -> bool:
    if left is inspect.Parameter.empty or right is inspect.Parameter.empty:
        return left is right
    return bool(left == right)


def _check_parameters(label: str, proto_func, impl_func) -> None:
    assert inspect.iscoroutinefunction(impl_func) == inspect.iscoroutinefunction(
        proto_func
    ), f"{label}: async vs sync mismatch"

    proto_params = _without_self(inspect.signature(proto_func))
    impl_params = _without_self(inspect.signature(impl_func))

    proto_pos = [p for p in proto_params if p.kind in _POSITIONAL]
    impl_pos = [p for p in impl_params if p.kind in _POSITIONAL]
    assert len(impl_pos) >= len(proto_pos), (
        f"{label}: implementation has fewer positional parameters "
        f"({len(impl_pos)}) than the protocol ({len(proto_pos)})"
    )
    for index, proto_p in enumerate(proto_pos):
        impl_p = impl_pos[index]
        assert impl_p.name == proto_p.name and impl_p.kind == proto_p.kind, (
            f"{label}: positional parameter #{index + 1} is "
            f"{impl_p.name!r} ({impl_p.kind.description}) in implementation, "
            f"expected {proto_p.name!r} ({proto_p.kind.description})"
        )
        assert _defaults_equal(impl_p.default, proto_p.default), (
            f"{label}: parameter {proto_p.name!r} default "
            f"{impl_p.default!r} != protocol default {proto_p.default!r}"
        )
    for extra_p in impl_pos[len(proto_pos):]:
        assert (
            extra_p.default is not inspect.Parameter.empty
            or extra_p.kind in _OPTIONAL_KINDS
        ), f"{label}: extra positional parameter {extra_p.name!r} is required"

    proto_kw = {p.name: p for p in proto_params if p.kind not in _POSITIONAL}
    impl_kw = {p.name: p for p in impl_params if p.kind not in _POSITIONAL}
    for name, proto_p in proto_kw.items():
        assert name in impl_kw, f"{label}: keyword-only parameter {name!r} missing"
        impl_p = impl_kw[name]
        assert impl_p.kind == proto_p.kind, (
            f"{label}: parameter {name!r} kind {impl_p.kind.description} != "
            f"{proto_p.kind.description}"
        )
        assert _defaults_equal(impl_p.default, proto_p.default), (
            f"{label}: parameter {name!r} default "
            f"{impl_p.default!r} != protocol default {proto_p.default!r}"
        )
    for name, extra_p in impl_kw.items():
        if name in proto_kw:
            continue
        assert (
            extra_p.default is not inspect.Parameter.empty
            or extra_p.kind in _OPTIONAL_KINDS
        ), f"{label}: extra keyword parameter {name!r} is required"


def _check_member(label: str, protocol_cls: type, impl_cls: type, name: str) -> None:
    proto_attr = inspect.getattr_static(protocol_cls, name)
    impl_attr = inspect.getattr_static(impl_cls, name, None)
    assert impl_attr is not None, f"{label}: {name!r} missing on implementation"

    if isinstance(proto_attr, property):
        assert isinstance(impl_attr, property), f"{label}: {name!r} is not a property"
        assert impl_attr.fget is not None and proto_attr.fget is not None
        assert list(inspect.signature(impl_attr.fget).parameters) == list(
            inspect.signature(proto_attr.fget).parameters
        ), f"{label}: {name!r} getter signature mismatch"
        return

    assert not isinstance(impl_attr, property), f"{label}: {name!r} is a property"
    _check_parameters(f"{label}.{name}", getattr(protocol_cls, name), getattr(impl_cls, name))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("protocol_cls", "impl_cls", "is_cloud"),
    [
        (QvantumClient, QvantumCloudClient, True),
        (QvantumClient, QvantumModbusClient, False),
        (QvantumCloudClientProtocol, QvantumCloudClient, True),
        (QvantumModbusClientProtocol, QvantumModbusClient, False),
    ],
    ids=[
        "base-cloud",
        "base-modbus",
        "cloud-protocol",
        "modbus-protocol",
    ],
)
async def test_client_implementations_match_protocol_signatures(
    protocol_cls: type, impl_cls: type, is_cloud: bool
):
    client = (
        QvantumCloudClient("user", "pass", "agent", session=Mock())
        if is_cloud
        else QvantumModbusClient()
    )
    try:
        assert isinstance(client, protocol_cls), "runtime_checkable baseline failed"
        label = protocol_cls.__name__ + " vs " + impl_cls.__name__
        members = sorted(protocol_cls.__protocol_attrs__)
        assert members, f"{label}: no protocol members discovered"
        for name in members:
            _check_member(label, protocol_cls, type(client), name)
    finally:
        await client.close()


class _KeywordOnlyNarrowing(QvantumCloudClient):
    async def set_tap_water(self, device_id, *, start=0, stop=0):
        return {}


async def _wrong_default_async(device_id, start=10, stop=0):
    raise NotImplementedError


def _sync_set(device_id, start=0, stop=0):
    return {}


async def _extra_required(device_id, extra, start=0, stop=0):
    return {}


async def _fewer_positional(device_id, start=0):
    return {}


@pytest.mark.parametrize(
    ("impl_func", "match"),
    [
        (_KeywordOnlyNarrowing.set_tap_water, "positional parameter"),
        (_wrong_default_async, "default"),
        (_sync_set, "async vs sync"),
        (_extra_required, "parameter"),
        (_fewer_positional, "fewer positional"),
    ],
)
def test_comparator_catches_drift(impl_func, match):
    with pytest.raises(AssertionError, match=match):
        _check_parameters(
            "set_tap_water", QvantumClient.set_tap_water, impl_func
        )


@pytest.mark.asyncio
async def test_runtime_isinstance_alone_misses_keyword_only_drift():
    wrong = _KeywordOnlyNarrowing("u", "p", session=Mock())
    try:
        # The exact check test_package.py relies on still says True.
        assert isinstance(wrong, QvantumClient)
        with pytest.raises(AssertionError):
            _check_member("mod", QvantumClient, type(wrong), "set_tap_water")
    finally:
        await wrong.close()
