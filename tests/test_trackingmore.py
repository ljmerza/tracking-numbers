"""Tests for the TrackingMore client."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator

import aiohttp
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from homeassistant.core import HomeAssistant

from custom_components.tracking_numbers.const import TRACKINGMORE_BASE_URL
from custom_components.tracking_numbers.trackingmore import TrackingMoreClient

CREATE_URL = f"{TRACKINGMORE_BASE_URL}/trackings/create"
GET_URL = f"{TRACKINGMORE_BASE_URL}/trackings/get"


@pytest.fixture
async def client(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> AsyncGenerator[TrackingMoreClient]:
    """A TrackingMore client on a mocked session."""
    session = aioclient_mock.create_session(hass.loop)
    yield TrackingMoreClient(session, "key")
    await session.close()


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        (
            {"meta": {"code": 200}, "data": {"delivery_status": "Transit", "scheduled_delivery_date": "2026-11-05"}},
            {"delivery_status": "transit", "status": "In Transit", "estimated_delivery": "2026-11-05"},
        ),
        (
            {"meta": {"code": 201}, "data": {"delivery_status": "odd"}},
            {"delivery_status": "odd", "status": "Odd", "estimated_delivery": None},
        ),
        ({"meta": {"code": 201}, "data": None}, {"delivery_status": None, "status": None, "estimated_delivery": None}),
        ({"meta": {"code": 4016, "message": "Tracking No. already exists."}}, {}),
        ({"meta": {"code": 4101, "message": "Tracking No. already exists"}}, {}),
        ({"meta": {"code": 401, "message": "Unauthorized"}}, None),
        ({"meta": {"code": 4190, "message": "Invalid tracking number"}}, None),
        ([], None),
    ],
)
async def test_create(
    client: TrackingMoreClient,
    aioclient_mock: AiohttpClientMocker,
    body: object,
    expected: object,
) -> None:
    """Create returns status, {} for already-registered, or None on failure."""
    aioclient_mock.post(CREATE_URL, json=body)
    assert await client.create("1Z", "ups") == expected


@pytest.mark.parametrize("exc", [aiohttp.ClientError("down"), asyncio.TimeoutError(), RuntimeError("boom")])
async def test_request_errors(
    client: TrackingMoreClient, aioclient_mock: AiohttpClientMocker, exc: Exception
) -> None:
    """Network errors never escape the client."""
    aioclient_mock.post(CREATE_URL, exc=exc)
    assert await client.create("1Z", "ups") is None


async def test_get_batches_and_shapes(
    client: TrackingMoreClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """Batch reads accept list, wrapped-list and single-object responses."""
    bodies = iter(
        [
            {"data": [{"tracking_number": "A", "delivery_status": "delivered"}, {"tracking_number": None}]},
            {"data": {"items": [{"tracking_number": "B", "delivery_status": "pickup"}]}},
            {"data": {"tracking_number": "C", "delivery_status": "pending"}},
            {"data": "nope"},
        ]
    )

    async def respond(*_: object) -> object:
        from pytest_homeassistant_custom_component.test_util.aiohttp import (
            AiohttpClientMockResponse,
        )

        try:
            return AiohttpClientMockResponse("get", GET_URL, json=next(bodies))
        except StopIteration:
            return AiohttpClientMockResponse("get", GET_URL, exc=aiohttp.ClientError())

    aioclient_mock.get(GET_URL, side_effect=respond)
    numbers = [f"N{i}" for i in range(40 * 5)]
    results = await client.get(numbers)

    assert results == {
        "A": {"delivery_status": "delivered", "status": "Delivered", "estimated_delivery": None},
        "B": {"delivery_status": "pickup", "status": "Out for Pickup", "estimated_delivery": None},
        "C": {"delivery_status": "pending", "status": "Pending", "estimated_delivery": None},
    }


async def test_outage_logged_once(
    client: TrackingMoreClient,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An outage or a rejected key logs once at info, the recovery once more."""
    from pytest_homeassistant_custom_component.test_util.aiohttp import (
        AiohttpClientMockResponse,
    )

    answers = iter(
        [
            aiohttp.ClientError("down"),
            asyncio.TimeoutError(),
            (502, {"meta": {"code": 502}}),
            (401, {"meta": {"code": 401, "message": "Unauthorized"}}),
            (200, {"meta": {"code": 401, "message": "Unauthorized"}}),
            (200, {"meta": {"code": 200}, "data": []}),
            (200, {"meta": {"code": 200}, "data": []}),
        ]
    )

    async def respond(method: str, url: object, data: object) -> object:
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        status, body = answer
        return AiohttpClientMockResponse("get", url, status=status, json=body)

    aioclient_mock.get(GET_URL, side_effect=respond)
    caplog.set_level(logging.DEBUG)

    for _ in range(5):
        assert await client.get(["1Z"]) == {}
    assert caplog.text.count("TrackingMore is still unavailable") == 4
    await client.get(["1Z"])
    await client.get(["1Z"])

    logs = [
        (record.levelname, record.getMessage())
        for record in caplog.records
        if record.name.endswith(".trackingmore") and record.levelno >= logging.INFO
    ]
    assert logs == [
        ("INFO", "TrackingMore is unavailable: GET /trackings/get failed: ClientError('down')"),
        ("INFO", "TrackingMore is available again"),
    ]


async def test_auth_failed(
    client: TrackingMoreClient, aioclient_mock: AiohttpClientMocker
) -> None:
    """auth_failed is None until TrackingMore answers, then says whether it took the key."""
    from pytest_homeassistant_custom_component.test_util.aiohttp import (
        AiohttpClientMockResponse,
    )

    answers = iter(
        [
            (401, {"meta": {"code": 401}}),
            (502, {"meta": {"code": 502}}),
            aiohttp.ClientError("down"),
            (200, {"meta": {"code": 4190, "message": "Invalid tracking number"}}),
            (200, {"meta": {"code": 401, "message": "Unauthorized"}}),
            (200, {"meta": {"code": 4016, "message": "Tracking No. already exists."}}),
            (403, {}),
        ]
    )

    async def respond(method: str, url: object, data: object) -> object:
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        status, body = answer
        return AiohttpClientMockResponse("post", url, status=status, json=body)

    aioclient_mock.post(CREATE_URL, side_effect=respond)
    assert client.auth_failed is None

    assert await client.create("1Z", "ups") is None
    assert client.auth_failed is True
    # A server error or no answer at all says nothing about the key
    await client.create("1Z", "ups")
    await client.create("1Z", "ups")
    assert client.auth_failed is True
    # Turning down the number means it took the key
    assert await client.create("1Z", "ups") is None
    assert client.auth_failed is False
    # A 401 in the body counts too
    await client.create("1Z", "ups")
    assert client.auth_failed is True
    assert await client.create("1Z", "ups") == {}
    assert client.auth_failed is False
    await client.create("1Z", "ups")
    assert client.auth_failed is True
