"""Tests for the carrier-direct status clients."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator

import aiohttp
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from homeassistant.core import HomeAssistant

from custom_components.tracking_numbers.carriers import (
    DhlClient,
    FedexClient,
    UpsClient,
    UspsClient,
    _date_only,
    _result,
    _ups_date,
    build_carrier_clients,
)
from custom_components.tracking_numbers.const import (
    DHL_TRACK_URL,
    FEDEX_TOKEN_URL,
    FEDEX_TRACK_URL,
    UPS_TOKEN_URL,
    UPS_TRACK_URL,
    USPS_TOKEN_URL,
    USPS_TRACK_URL,
)

TOKEN = {"access_token": "tok", "expires_in": "3600"}


@pytest.fixture
async def session(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> AsyncGenerator[aiohttp.ClientSession]:
    """A client session wired to the request mocker."""
    session = aioclient_mock.create_session(hass.loop)
    yield session
    await session.close()


def test_helpers() -> None:
    """Small normalizing helpers."""
    assert _result("out_for_delivery")["status"] == "Out for Delivery"
    assert _result("weird_state")["status"] == "Weird State"
    assert _result("")["status"] is None
    assert _date_only("2026-11-05T10:00:00") == "2026-11-05"
    assert _date_only(None) is None
    assert _ups_date("20261105") == "2026-11-05"
    assert _ups_date("2026-11") is None


def test_build_clients() -> None:
    """Only carriers with full credentials get a client."""
    session = object()
    clients = build_carrier_clients(
        session,  # type: ignore[arg-type]
        {
            "usps_client_id": "a", "usps_client_secret": "b",
            "ups_client_id": "a", "ups_client_secret": "b",
            "fedex_client_id": "a", "fedex_client_secret": "b",
            "dhl_api_key": "k",
        },
    )
    assert set(clients) == {"usps", "ups", "fedex", "dhl"}
    assert {c.name for c in clients.values()} == {"USPS", "UPS", "FedEx", "DHL"}
    assert build_carrier_clients(session, {"ups_client_id": "only-id"}) == {}  # type: ignore[arg-type]


async def test_usps(session: aiohttp.ClientSession, aioclient_mock: AiohttpClientMocker) -> None:
    """USPS maps statusCategory and caches the token."""
    aioclient_mock.post(USPS_TOKEN_URL, json=TOKEN)
    aioclient_mock.get(
        USPS_TRACK_URL.format(number="9400"),
        json={"statusCategory": "Out for Delivery", "expectedDeliveryDate": "2026-11-05T00:00:00"},
    )
    aioclient_mock.get(USPS_TRACK_URL.format(number="404"), status=404, text="")
    aioclient_mock.get(USPS_TRACK_URL.format(number="bad"), text="not json")
    client = UspsClient(session, "id", "secret")

    assert await client.track("9400") == {
        "delivery_status": "out_for_delivery",
        "status": "Out for Delivery",
        "estimated_delivery": "2026-11-05",
    }
    assert (await client.track("404"))["delivery_status"] == "notfound"
    assert await client.track("bad") is None
    token_calls = [c for c in aioclient_mock.mock_calls if str(c[1]) == USPS_TOKEN_URL]
    assert len(token_calls) == 1
    assert client.auth_failed is False


async def test_oauth_rejected_credentials(
    session: aiohttp.ClientSession, aioclient_mock: AiohttpClientMocker
) -> None:
    """A 401 from the token endpoint flags auth_failed; a 500 says nothing either way."""
    aioclient_mock.post(UPS_TOKEN_URL, status=401, json={"error": "invalid_client"})
    client = UpsClient(session, "id", "secret")
    assert client.auth_failed is None
    assert await client.track("1Z") is None
    assert client.auth_failed is True

    aioclient_mock.clear_requests()
    aioclient_mock.post(UPS_TOKEN_URL, status=500, text="oops")
    other = UpsClient(session, "id", "secret")
    assert await other.track("1Z") is None
    assert other.auth_failed is None


async def test_oauth_refresh_on_401(
    session: aiohttp.ClientSession, aioclient_mock: AiohttpClientMocker
) -> None:
    """A stale token is refreshed once; a bad expires_in uses the fallback."""
    aioclient_mock.post(UPS_TOKEN_URL, json={"access_token": "tok", "expires_in": "soon"})
    aioclient_mock.get(UPS_TRACK_URL.format(number="1Z"), status=401, json={})
    client = UpsClient(session, "id", "secret")
    assert await client.track("1Z") is None
    token_calls = [c for c in aioclient_mock.mock_calls if str(c[1]) == UPS_TOKEN_URL]
    assert len(token_calls) == 2

    # Refresh fails the second time round
    aioclient_mock.clear_requests()
    calls = 0

    async def token(*_: object) -> object:
        nonlocal calls
        calls += 1
        if calls == 1:
            return aioclient_mock_response(TOKEN)
        return aioclient_mock_response({}, status=401)

    def aioclient_mock_response(body: dict, status: int = 200) -> object:
        from pytest_homeassistant_custom_component.test_util.aiohttp import (
            AiohttpClientMockResponse,
        )

        return AiohttpClientMockResponse("post", UPS_TOKEN_URL, status=status, json=body)

    aioclient_mock.post(UPS_TOKEN_URL, side_effect=token)
    aioclient_mock.get(UPS_TRACK_URL.format(number="1Z"), status=401, json={})
    fresh = UpsClient(session, "id", "secret")
    assert await fresh.track("1Z") is None
    assert fresh.auth_failed is True


async def test_ups(session: aiohttp.ClientSession, aioclient_mock: AiohttpClientMocker) -> None:
    """UPS reads currentStatus and the scheduled delivery date."""
    aioclient_mock.post(UPS_TOKEN_URL, json=TOKEN)
    pkg = {
        "currentStatus": {"type": "D", "description": "Out For Delivery Today"},
        "deliveryDate": [{"type": "DEL", "date": "20261101"}, {"type": "SDD", "date": "20261105"}],
    }
    aioclient_mock.get(
        UPS_TRACK_URL.format(number="1ZOFD"),
        json={"trackResponse": {"shipment": [{"package": [pkg]}]}},
    )
    aioclient_mock.get(UPS_TRACK_URL.format(number="1ZEMPTY"), json={"trackResponse": {}})
    aioclient_mock.get(UPS_TRACK_URL.format(number="1ZLIST"), json=[])
    client = UpsClient(session, "id", "secret")

    assert await client.track("1ZOFD") == {
        "delivery_status": "out_for_delivery",
        "status": "Out for Delivery",
        "estimated_delivery": "2026-11-05",
    }
    assert await client.track("1ZEMPTY") is None
    assert await client.track("1ZLIST") is None


async def test_fedex(session: aiohttp.ClientSession, aioclient_mock: AiohttpClientMocker) -> None:
    """FedEx maps derivedCode and per-number errors."""
    aioclient_mock.post(FEDEX_TOKEN_URL, json=TOKEN)
    results = iter(
        [
            {"output": {"completeTrackResults": [{"trackResults": [{
                "latestStatusDetail": {"derivedCode": "DL"},
                "dateAndTimes": [
                    {"type": "SHIP", "dateTime": "2026-11-01T00:00:00"},
                    {"type": "ESTIMATED_DELIVERY", "dateTime": "2026-11-04T12:00:00"},
                ],
            }]}]}},
            {"output": {"completeTrackResults": [{"trackResults": [{"error": {"code": "NOTFOUND"}}]}]}},
            {"output": {}},
            "not a dict",
        ]
    )

    async def track(*_: object) -> object:
        from pytest_homeassistant_custom_component.test_util.aiohttp import (
            AiohttpClientMockResponse,
        )

        return AiohttpClientMockResponse("post", FEDEX_TRACK_URL, json=next(results))

    aioclient_mock.post(FEDEX_TRACK_URL, side_effect=track)
    client = FedexClient(session, "id", "secret")

    assert await client.track("1") == {
        "delivery_status": "delivered",
        "status": "Delivered",
        "estimated_delivery": "2026-11-04",
    }
    assert (await client.track("2"))["delivery_status"] == "notfound"
    assert await client.track("3") is None
    assert await client.track("4") is None


async def test_dhl(session: aiohttp.ClientSession, aioclient_mock: AiohttpClientMocker) -> None:
    """DHL maps statusCode and flags a rejected API key."""
    responses = {
        "OK": (200, {"shipments": [{"status": {"statusCode": "transit"}, "estimatedTimeOfDelivery": "2026-11-06T10:00:00"}]}),
        "NONE": (200, {"shipments": []}),
        "MISSING": (404, {}),
        "LIST": (200, []),
        "DENIED": (401, {}),
        "DOWN": (503, {}),
    }

    async def track(method: str, url: object, data: object) -> object:
        from pytest_homeassistant_custom_component.test_util.aiohttp import (
            AiohttpClientMockResponse,
        )

        number = str(url).rsplit("=", 1)[1]
        status, body = responses[number]
        return AiohttpClientMockResponse("get", url, status=status, json=body)

    aioclient_mock.get(DHL_TRACK_URL, side_effect=track)
    client = DhlClient(session, "key")

    assert await client.track("DENIED") is None
    assert client.auth_failed is True
    # A server error doesn't say the key works
    await client.track("DOWN")
    assert client.auth_failed is True
    assert await client.track("OK") == {
        "delivery_status": "transit",
        "status": "In Transit",
        "estimated_delivery": "2026-11-06",
    }
    assert client.auth_failed is False
    assert (await client.track("NONE"))["delivery_status"] == "notfound"
    assert (await client.track("MISSING"))["delivery_status"] == "notfound"
    assert await client.track("LIST") is None


@pytest.mark.parametrize("exc", [aiohttp.ClientError("down"), asyncio.TimeoutError(), RuntimeError("boom")])
async def test_request_errors(
    session: aiohttp.ClientSession, aioclient_mock: AiohttpClientMocker, exc: Exception
) -> None:
    """Network errors are logged and turned into None."""
    aioclient_mock.get(DHL_TRACK_URL, exc=exc)
    client = DhlClient(session, "key")
    assert await client.track("X") is None
    assert client.auth_failed is None


async def test_oauth_base_needs_fetch_token(session: aiohttp.ClientSession) -> None:
    """The OAuth base class leaves the token request to each carrier."""
    from custom_components.tracking_numbers.carriers import _OAuthCarrierClient

    with pytest.raises(NotImplementedError):
        await _OAuthCarrierClient(session, "id", "secret")._fetch_token()


def _availability_logs(caplog: pytest.LogCaptureFixture) -> list[tuple[str, str]]:
    """The carriers logger's (level, message) pairs from INFO up."""
    return [
        (record.levelname, record.getMessage())
        for record in caplog.records
        if record.name.endswith(".carriers") and record.levelno >= logging.INFO
    ]


async def test_outage_logged_once(
    session: aiohttp.ClientSession,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An unreachable carrier logs once at info, then once when it answers again."""
    from pytest_homeassistant_custom_component.test_util.aiohttp import (
        AiohttpClientMockResponse,
    )

    answers = iter([aiohttp.ClientError("down"), asyncio.TimeoutError(), 503, 200, 200])

    async def track(method: str, url: object, data: object) -> object:
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        if answer >= 500:
            return AiohttpClientMockResponse("get", url, status=answer, text="unavailable")
        return AiohttpClientMockResponse("get", url, status=answer, json={"shipments": []})

    aioclient_mock.get(DHL_TRACK_URL, side_effect=track)
    client = DhlClient(session, "key")
    caplog.set_level(logging.DEBUG)

    for _ in range(3):
        assert await client.track("X") is None
    assert _availability_logs(caplog) == [
        ("INFO", f"DHL is unavailable: GET {DHL_TRACK_URL} failed: ClientError('down')"),
    ]
    assert caplog.text.count("DHL is still unavailable") == 2

    await client.track("X")
    await client.track("X")
    assert _availability_logs(caplog)[1:] == [("INFO", "DHL is available again")]


async def test_rejected_credentials_logged_once(
    session: aiohttp.ClientSession,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Rejected credentials log once however often they're retried."""
    aioclient_mock.post(UPS_TOKEN_URL, status=401, json={"error": "invalid_client"})
    aioclient_mock.get(DHL_TRACK_URL, status=403, json={})
    ups = UpsClient(session, "id", "secret")
    dhl = DhlClient(session, "key")
    caplog.set_level(logging.INFO)

    for _ in range(3):
        assert await ups.track("1Z") is None
        assert await dhl.track("X") is None

    assert _availability_logs(caplog) == [
        ("INFO", "UPS is unavailable: could not get an OAuth token (HTTP 401)"),
        ("INFO", "DHL is unavailable: API key rejected (HTTP 403)"),
    ]


async def test_oauth_outage_and_recovery(
    session: aiohttp.ClientSession,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A token endpoint that's down logs once; the next good lookup logs the recovery."""
    aioclient_mock.post(USPS_TOKEN_URL, exc=aiohttp.ClientError("down"))
    client = UspsClient(session, "id", "secret")
    caplog.set_level(logging.INFO)

    assert await client.track("9400") is None
    assert await client.track("9400") is None

    aioclient_mock.clear_requests()
    aioclient_mock.post(USPS_TOKEN_URL, json=TOKEN)
    aioclient_mock.get(USPS_TRACK_URL.format(number="9400"), json={"statusCategory": "Delivered"})
    assert (await client.track("9400"))["delivery_status"] == "delivered"

    assert _availability_logs(caplog) == [
        ("INFO", f"USPS is unavailable: POST {USPS_TOKEN_URL} failed: ClientError('down')"),
        ("INFO", "USPS is available again"),
    ]
    assert client.auth_failed is False
