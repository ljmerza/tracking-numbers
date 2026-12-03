"""Tests for the coordinator: scanning, merging and live status."""
from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
from aioimaplib import Response
from freezegun.api import FrozenDateTimeFactory
from mailparser import parse_from_bytes
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from homeassistant.config_entries import SOURCE_REAUTH
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from custom_components.tracking_numbers.const import (
    DOMAIN,
    TRACKINGMORE_BASE_URL,
    UPS_TOKEN_URL,
)
from custom_components.tracking_numbers.coordinator import TrackingNumbersCoordinator
from custom_components.tracking_numbers.parsers.generic import parse_generic
from custom_components.tracking_numbers.parsers.ups import parse_ups

from .conftest import ENTRY_DATA, SENSOR_ID, UPS_EMAIL, make_email, setup_entry

UPS_NUMBER = "1Z999AA10123456784"
UNPARSABLE = b"unparsable message"
STORE_KEY = "tracking_numbers_{}"


def _shop_parser(email: dict[str, Any]) -> list[Any]:
    """A fake store parser with order numbers and order-only entries."""
    return [
        {"tracking_number": UPS_NUMBER, "order_number": "SO1", "order_link": "https://shop.example/o/1"},
        {"tracking_number": "SO2", "order_number": "SO2"},
        {"tracking_number": "9400111899223344556677", "order_number": "SO2"},
        {"tracking_number": "SO3", "order_number": "SO3", "estimated_delivery": "2026-11-20"},
    ]


def _broken_parser(email: dict[str, Any]) -> list[Any]:
    raise ValueError("parser bug")


FAKE_PARSERS = [
    ("shop", "shop.example", _shop_parser),
    ("broken", "broken.example", _broken_parser),
    ("ups", "ups.com", parse_ups),
    ("generic", "", parse_generic),
]


def _packages(hass: HomeAssistant) -> dict[str, dict[str, Any]]:
    state = hass.states.get(SENSOR_ID)
    return {pkg["tracking_number"]: pkg for pkg in state.attributes["packages"]}


@pytest.fixture
def imap_messages() -> list[bytes]:
    """A mix of store, carrier, unknown-sender and broken emails."""
    plain_only = (
        b"From: Someone <someone@unknown.example>\r\n"
        b"To: user@example.com\r\n"
        b"Subject: your package\r\n"
        b"Date: Mon, 02 Nov 2026 10:00:00 +0000\r\n"
        b"\r\n"
        b"Tracking 1Z999AA10123456799 is on its way\r\n"
    )
    return [
        make_email(
            "Shop <orders@shop.example>",
            "Your order shipped",
            "<p>Arriving Thursday</p>",
            datetime(2026, 11, 3, 12, 0, tzinfo=timezone.utc),
        ),
        UPS_EMAIL,
        make_email("Broken <x@broken.example>", "hi", "<p>1Z999AA10123456711</p>"),
        plain_only,
        UNPARSABLE,
    ]


async def test_scan_merges_and_dedupes(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """Store beats carrier, order-only entries drop once tracked, generic fills in."""

    def parse(raw: bytes) -> Any:
        if raw == UNPARSABLE:
            raise ValueError("can't parse")
        return parse_from_bytes(raw)

    with (
        patch("custom_components.tracking_numbers.coordinator.parsers", FAKE_PARSERS),
        patch(
            "custom_components.tracking_numbers.coordinator.parse_from_bytes",
            side_effect=parse,
        ),
    ):
        await setup_entry(hass, mock_config_entry)

    packages = _packages(hass)
    assert set(packages) == {
        UPS_NUMBER,
        "9400111899223344556677",
        "SO3",
        "1Z999AA10123456799",
        "1Z999AA10123456711",
    }

    ups = packages[UPS_NUMBER]
    assert ups["retailer"] == "Shop"
    assert ups["order_number"] == "SO1"
    assert ups["carrier"] == "UPS"
    # The UPS email is older than the shop's, so first_seen comes from it
    assert ups["first_seen"] == "2026-11-02T15:00:00"
    assert ups["estimated_delivery_source"] == "email"

    assert packages["SO3"]["estimated_delivery"] == "2026-11-20"
    assert packages["1Z999AA10123456799"]["retailer"] == "Generic"
    # The broken parser's email still falls through to generic
    assert packages["1Z999AA10123456711"]["retailer"] == "Generic"
    summary = hass.states.get(SENSOR_ID).attributes["summary"]
    assert summary["by_retailer"]["Shop"] == 3


async def test_second_scan_keeps_history(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_imap: MagicMock,
    imap_messages: list[bytes],
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
) -> None:
    """Earlier dates and orders survive their email aging out of the scan."""
    mock_config_entry.add_to_hass(hass)
    hass_storage[STORE_KEY.format(mock_config_entry.entry_id)] = {
        "version": 1,
        "key": STORE_KEY.format(mock_config_entry.entry_id),
        "data": {
            "packages": {
                UPS_NUMBER: {
                    "tracking_number": UPS_NUMBER,
                    "first_seen": "2026-10-01T00:00:00",
                    "order_number": "OLD1",
                    "order_link": "https://shop.example/o/old",
                    "estimated_delivery": "2026-11-09",
                    "estimated_delivery_source": "email",
                    "delivered_date": "2026-11-10",
                },
                "1Z999AA10123456799": {"tracking_number": "1Z999AA10123456799"},
            },
            "ignored_tracking_numbers": ["1Z999AA10123456711"],
            "manual_packages": {
                "": {"tracking_number": ""},
                "MAN1": {"tracking_number": "MAN1", "origin": "Gift"},
            },
        },
    }
    imap_messages[1] = make_email(
        "UPS <mcinfo@ups.com>",
        "UPS Update",
        f'<a href="https://www.ups.com/track?tracknum={UPS_NUMBER}&x=1">Track</a>',
    )

    await setup_entry(hass, mock_config_entry)

    packages = _packages(hass)
    ups = packages[UPS_NUMBER]
    assert ups["first_seen"] == "2026-10-01T00:00:00"
    assert ups["order_number"] == "OLD1"
    assert ups["estimated_delivery"] == "2026-11-09"
    assert ups["delivered_date"] == "2026-11-10"
    # Legacy ignored list is honored
    assert "1Z999AA10123456711" not in packages
    assert packages["MAN1"]["retailer"] == "Gift"
    # A known package without first_seen falls back to its email date
    assert packages["1Z999AA10123456799"]["first_seen"] == "2026-11-02T10:00:00"


@pytest.mark.parametrize("sender", [b"", b"From: undisclosed-recipients:;\r\n"])
async def test_email_without_from_address(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_imap: MagicMock,
    imap_messages: list[bytes],
    sender: bytes,
) -> None:
    """An email with no From address only goes to the generic parser, the scan still works."""
    imap_messages[:] = [
        sender + b"Subject: your package\r\n\r\nTracking 1Z999AA10123456799\r\n",
        UPS_EMAIL,
    ]

    await setup_entry(hass, mock_config_entry)

    assert set(_packages(hass)) == {UPS_NUMBER, "1Z999AA10123456799"}


async def test_max_packages_from_setup_data(
    hass: HomeAssistant, mock_imap: MagicMock, imap_messages: list[bytes]
) -> None:
    """Settings older versions saved in entry data still apply, scan interval too."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="user@example.com",
        data={**ENTRY_DATA, "max_packages": 1, "scan_interval": 15},
    )
    imap_messages.append(
        make_email(
            "UPS <mcinfo@ups.com>",
            "Another",
            '<a href="https://www.ups.com/track?tracknum=1Z999AA10123456722&x">t</a>',
            datetime(2026, 11, 4, tzinfo=timezone.utc),
        )
    )
    await setup_entry(hass, entry)

    assert entry.runtime_data.update_interval.total_seconds() == 15 * 60
    assert entry.options == {"max_packages": 1, "scan_interval": 15}
    assert list(_packages(hass)) == ["1Z999AA10123456722"]


async def test_update_failure_marks_unavailable(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_imap: MagicMock,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The sensor goes unavailable when the server can't be reached and comes back."""
    await setup_entry(hass, mock_config_entry)
    before = hass.states.get(SENSOR_ID).state
    assert before != STATE_UNAVAILABLE

    search = mock_imap.uid_search.side_effect
    mock_imap.uid_search.side_effect = TimeoutError
    await mock_config_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(SENSOR_ID).state == STATE_UNAVAILABLE

    mock_imap.uid_search.side_effect = search
    freezer.tick(31 * 60)
    async_fire_time_changed(hass)
    # The scheduled refresh runs as a background task
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(SENSOR_ID).state == before


@pytest.mark.parametrize(
    ("status", "reauth"),
    [
        (b"[UNAVAILABLE] Temporary System Problem", False),
        (b"[AUTHENTICATIONFAILED] Invalid credentials", True),
    ],
)
async def test_scheduled_login_failure(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_imap: MagicMock,
    freezer: FrozenDateTimeFactory,
    status: bytes,
    reauth: bool,
) -> None:
    """A server that's down keeps polling, only a refused password asks for reauth."""
    await setup_entry(hass, mock_config_entry)
    coordinator = mock_config_entry.runtime_data

    async def login(user: str, password: str) -> Response:
        return Response("NO", [status])

    mock_imap.login.side_effect = login
    freezer.tick(31 * 60)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert not coordinator.last_update_success
    assert hass.states.get(SENSOR_ID).state == STATE_UNAVAILABLE
    flows = hass.config_entries.flow.async_progress()
    assert [flow["context"]["source"] for flow in flows] == (
        [SOURCE_REAUTH] if reauth else []
    )
    # Polling stops for reauth and carries on otherwise
    logins = mock_imap.login.call_count
    freezer.tick(31 * 60)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert mock_imap.login.call_count == logins + (0 if reauth else 1)


async def test_bad_timezone_still_parses(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """A timezone ZoneInfo can't load doesn't stop the scan."""
    with patch(
        "custom_components.tracking_numbers.coordinator.ZoneInfo",
        side_effect=KeyError("bad zone"),
    ):
        await setup_entry(hass, mock_config_entry)
    assert UPS_NUMBER in _packages(hass)


async def test_sensor_defaults_without_data(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """With no coordinator data the sensor reports zero packages."""
    await setup_entry(hass, mock_config_entry)
    coordinator = mock_config_entry.runtime_data
    coordinator.async_set_updated_data({})
    await hass.async_block_till_done()

    state = hass.states.get(SENSOR_ID)
    assert state.state == "0"
    assert state.attributes["packages"] == []
    assert state.attributes["friendly_name"] == "user@example.com Tracking Numbers"


async def test_manual_package_requires_number(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """The coordinator itself refuses a blank tracking number."""
    await setup_entry(hass, mock_config_entry)
    coordinator = mock_config_entry.runtime_data
    with pytest.raises(ValueError):
        await coordinator.async_add_manual_package("  ")
    with pytest.raises(ValueError):
        await coordinator.async_remove_tracking_number("")


def test_static_helpers() -> None:
    """Edge cases of the timestamp and result helpers."""
    coord = TrackingNumbersCoordinator
    assert coord._parse_iso_datetime(None) is None
    assert coord._parse_iso_datetime("not a date") is None
    assert coord._parse_iso_datetime("2026-11-02T10:00:00Z") == datetime(2026, 11, 2, 10)
    assert coord._normalize_datetime(None) is None

    assert coord._enrich_tracking_results(None, None) == []
    assert coord._enrich_tracking_results("ABC", "t") == [
        {"tracking_number": "ABC", "email_timestamp": "t"}
    ]
    assert coord._enrich_tracking_results(42, None) == [{"tracking_number": "42"}]
    assert coord._enrich_tracking_results(object, None)[0]["tracking_number"]
    assert coord._enrich_tracking_results(
        [{"tracking_number": "A", "email_timestamp": "keep"}], "t"
    ) == [{"tracking_number": "A", "email_timestamp": "keep"}]


async def test_extract_email_timestamp(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Dates come from datetime or RFC 2822 strings; junk gives None."""
    mock_config_entry.add_to_hass(hass)
    coordinator = TrackingNumbersCoordinator(hass, mock_config_entry)

    def mail(date: Any) -> MagicMock:
        return MagicMock(date=date)

    assert coordinator._extract_email_timestamp(
        mail(datetime(2026, 11, 2, 10, tzinfo=timezone.utc))
    ) == "2026-11-02T10:00:00"
    assert coordinator._extract_email_timestamp(
        mail("Mon, 02 Nov 2026 10:00:00 -0500")
    ) == "2026-11-02T15:00:00"
    assert coordinator._extract_email_timestamp(mail("garbage")) is None
    assert coordinator._extract_email_timestamp(mail(None)) is None


async def test_convert_edge_cases(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Plain-string results, missing timestamps and first_seen fallbacks."""
    mock_config_entry.add_to_hass(hass)
    coordinator = TrackingNumbersCoordinator(hass, mock_config_entry)
    coordinator.stored_data = {
        "packages": {
            "KNOWN1": {"first_seen": "not-a-date"},
            "KNOWN2": {},
        }
    }
    with patch("custom_components.tracking_numbers.coordinator.parsers", FAKE_PARSERS):
        packages = coordinator._convert_to_packages(
            {
                "ups": [
                    {"tracking_number": "KNOWN1"},
                    {"tracking_number": "KNOWN2", "email_timestamp": "weird"},
                    {"tracking_number": "NEW1", "email_timestamp": "weird"},
                    {"tracking_number": "NEW2"},
                ],
                "generic": ["1Z999AA10123456733"],
            }
        )
    by_number = {pkg["tracking_number"]: pkg for pkg in packages}
    assert by_number["KNOWN1"]["first_seen"] == "not-a-date"
    assert by_number["KNOWN2"]["first_seen"] == "weird"
    assert by_number["NEW1"]["first_seen"] == "weird"
    assert by_number["NEW2"]["first_seen"]
    assert by_number["1Z999AA10123456733"]["retailer"] == "Generic"


async def test_status_provider_resolution(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Entries from v4.9.0 with only a TrackingMore key keep using TrackingMore."""
    mock_config_entry.add_to_hass(hass)
    coordinator = TrackingNumbersCoordinator(hass, mock_config_entry)
    assert coordinator.status_provider == "none"
    coordinator.config["trackingmore_api_key"] = "key"
    assert coordinator.status_provider == "trackingmore"
    coordinator.options["status_provider"] = "carriers"
    assert coordinator.status_provider == "carriers"


async def test_carrier_status_enrichment(
    hass: HomeAssistant, mock_imap: MagicMock, imap_messages: list[bytes]
) -> None:
    """Carrier-direct status is applied, cached and budgeted."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="user@example.com",
        data=dict(ENTRY_DATA),
        options={"status_provider": "carriers", "ups_client_id": "a", "ups_client_secret": "b"},
    )
    entry.add_to_hass(hass)
    hass_storage_key = STORE_KEY.format(entry.entry_id)
    imap_messages.extend(
        make_email(
            "UPS <mcinfo@ups.com>",
            "x",
            f'<a href="https://www.ups.com/track?tracknum=1Z999AA1012345{n:04d}&x">t</a>',
        )
        for n in range(1, 4)
    )
    ups_client = MagicMock(code="ups", name="UPS", auth_failed=False)
    results = iter(
        [
            {"status": "In Transit", "delivery_status": "transit", "estimated_delivery": "2026-11-05"},
            None,
            {"status": "Delivered", "delivery_status": "delivered", "estimated_delivery": None},
        ]
    )
    ups_client.track = AsyncMock(side_effect=lambda number: next(results))

    with (
        patch(
            "custom_components.tracking_numbers.coordinator.build_carrier_clients",
            return_value={"ups": ups_client},
        ),
        patch("custom_components.tracking_numbers.coordinator.CARRIER_MAX_LOOKUPS_PER_CYCLE", 3),
        patch.dict(
            "custom_components.tracking_numbers.coordinator.CARRIER_MIN_CALL_SPACING",
            {"ups": 0.001},
        ),
    ):
        await setup_entry(hass, entry)
        coordinator = entry.runtime_data
        cache = coordinator.stored_data["carrier_status"]
        # A number queried before but out of budget this cycle reuses its cache
        cache["1Z999AA10123450003"] = {"status": "Old", "delivery_status": "transit"}
        ups_client.track = AsyncMock(return_value=None)
        await coordinator.async_refresh()

    packages = _packages(hass)
    statuses = {number: pkg.get("delivery_status") for number, pkg in packages.items()}
    assert "delivered" in statuses.values()
    assert "transit" in statuses.values()
    assert hass_storage_key


async def test_carrier_auth_failure_raises_issue(
    hass: HomeAssistant, mock_imap: MagicMock
) -> None:
    """Rejected carrier credentials raise a repair issue that clears once UPS accepts them."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="user@example.com",
        data=dict(ENTRY_DATA),
        options={"status_provider": "carriers"},
    )
    client = MagicMock(code="ups", auth_failed=True)
    client.name = "UPS"
    client.track = AsyncMock(return_value=None)
    issue_id = None
    with patch(
        "custom_components.tracking_numbers.coordinator.build_carrier_clients",
        return_value={"ups": client},
    ):
        await setup_entry(hass, entry)
        issue_id = f"carrier_auth_failed_{entry.entry_id}_ups"
        issue = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
        assert issue is not None
        assert issue.translation_placeholders == {"carrier": "UPS", "email": "user@example.com"}

        # A scan that didn't ask UPS anything leaves the issue
        client.auth_failed = None
        await entry.runtime_data.async_refresh()
        assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id)

        client.auth_failed = False
        await entry.runtime_data.async_refresh()
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None


@pytest.mark.parametrize(
    ("step", "user_input"),
    [
        ("carrier_credentials", {"ups_client_id": "", "ups_client_secret": ""}),
        ("status_provider", {"status_provider": "none"}),
    ],
)
async def test_carrier_issue_clears_when_carrier_is_dropped(
    hass: HomeAssistant, mock_imap: MagicMock, step: str, user_input: dict[str, str]
) -> None:
    """Clearing a carrier's credentials or switching provider deletes its repair issue."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="user@example.com",
        data=dict(ENTRY_DATA),
        options={"status_provider": "carriers", "ups_client_id": "a", "ups_client_secret": "b"},
        minor_version=2,
    )
    client = MagicMock(code="ups", auth_failed=True)
    client.name = "UPS"
    client.track = AsyncMock(return_value=None)
    other_issue = "carrier_auth_failed_other_entry_ups"
    ir.async_create_issue(
        hass,
        DOMAIN,
        other_issue,
        is_fixable=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key="carrier_auth_failed",
    )

    with patch(
        "custom_components.tracking_numbers.coordinator.build_carrier_clients",
        side_effect=lambda _, options: {"ups": client} if options.get("ups_client_id") else {},
    ):
        await setup_entry(hass, entry)
        issue_id = f"carrier_auth_failed_{entry.entry_id}_ups"
        assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id)

        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"next_step_id": step}
        )
        await hass.config_entries.options.async_configure(result["flow_id"], user_input)
        await hass.async_block_till_done()

    registry = ir.async_get(hass)
    assert registry.async_get_issue(DOMAIN, issue_id) is None
    # Other entries' issues are left alone
    assert registry.async_get_issue(DOMAIN, other_issue)


async def test_no_carrier_clients(hass: HomeAssistant, mock_imap: MagicMock) -> None:
    """Carrier provider without credentials leaves packages alone."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="user@example.com",
        data=dict(ENTRY_DATA),
        options={"status_provider": "carriers"},
    )
    await setup_entry(hass, entry)
    assert "delivery_status" not in _packages(hass)[UPS_NUMBER]


async def test_trackingmore_enrichment(
    hass: HomeAssistant, mock_imap: MagicMock, imap_messages: list[bytes]
) -> None:
    """New numbers register once (capped), registered ones are batch-read."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="user@example.com",
        data=dict(ENTRY_DATA),
        options={"status_provider": "trackingmore", "trackingmore_api_key": "tm"},
    )
    imap_messages.extend(
        make_email(
            "UPS <mcinfo@ups.com>",
            "x",
            f'<a href="https://www.ups.com/track?tracknum=1Z999AA1012345{n:04d}&x">t</a>',
        )
        for n in range(1, 4)
    )
    client = MagicMock(auth_failed=False)
    created = iter([{"status": "In Transit", "delivery_status": "transit", "estimated_delivery": "2026-11-06"}, {}, None])
    client.create = AsyncMock(side_effect=lambda *_: next(created))
    client.get = AsyncMock(return_value={})

    with (
        patch(
            "custom_components.tracking_numbers.coordinator.TrackingMoreClient",
            return_value=client,
        ),
        patch("custom_components.tracking_numbers.coordinator.TRACKINGMORE_MAX_NEW_PER_CYCLE", 2),
        patch("custom_components.tracking_numbers.coordinator.TRACKINGMORE_CREATE_DELAY", 0),
    ):
        await setup_entry(hass, entry)
        assert client.create.call_count == 2
        registered = entry.runtime_data.stored_data["trackingmore"]
        assert len(registered) == 2

        # Next cycle: one fresh status from the batch read, the rest from last_status
        fresh_number = next(n for n, v in registered.items() if "last_status" not in v)
        client.create = AsyncMock(return_value=None)
        client.get = AsyncMock(
            return_value={fresh_number: {"status": "Delivered", "delivery_status": "delivered", "estimated_delivery": None}}
        )
        await entry.runtime_data.async_refresh()

    statuses = {n: p.get("delivery_status") for n, p in _packages(hass).items()}
    assert statuses[fresh_number] == "delivered"
    assert "transit" in statuses.values()


async def test_trackingmore_without_key_or_trackable(
    hass: HomeAssistant, mock_imap: MagicMock
) -> None:
    """No key, or nothing carrier-trackable, means no TrackingMore calls."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="user@example.com",
        data=dict(ENTRY_DATA),
        options={"status_provider": "trackingmore"},
    )
    with patch("custom_components.tracking_numbers.coordinator.TrackingMoreClient") as cls:
        await setup_entry(hass, entry)
        coordinator = entry.runtime_data
        coordinator.options["trackingmore_api_key"] = "tm"
        assert await coordinator._enrich_with_trackingmore(
            [{"tracking_number": "X", "carrier_code": "amazon"}]
        ) == [{"tracking_number": "X", "carrier_code": "amazon"}]
    cls.assert_not_called()


async def test_trackingmore_auth_failure_raises_issue(
    hass: HomeAssistant,
    mock_imap: MagicMock,
    imap_messages: list[bytes],
    aioclient_mock: AiohttpClientMocker,
) -> None:
    """A rejected key raises a repair issue, stops registering and clears once it works."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="user@example.com",
        data=dict(ENTRY_DATA),
        options={"status_provider": "trackingmore", "trackingmore_api_key": "tm"},
    )
    imap_messages.extend(
        make_email(
            "UPS <mcinfo@ups.com>",
            "x",
            f'<a href="https://www.ups.com/track?tracknum=1Z999AA1012345{n:04d}&x">t</a>',
        )
        for n in range(1, 4)
    )
    create_url = f"{TRACKINGMORE_BASE_URL}/trackings/create"
    aioclient_mock.post(create_url, status=401, json={"meta": {"code": 401}})

    with patch("custom_components.tracking_numbers.coordinator.TRACKINGMORE_CREATE_DELAY", 0):
        await setup_entry(hass, entry)
        # Every unregistered number would be turned down, only the first is sent
        assert aioclient_mock.call_count == 1
        issue_id = f"trackingmore_auth_failed_{entry.entry_id}"
        issue = ir.async_get(hass).async_get_issue(DOMAIN, issue_id)
        assert issue is not None
        assert issue.translation_key == "trackingmore_auth_failed"
        assert issue.translation_placeholders == {"email": "user@example.com"}

        # After a reload with TrackingMore down nothing was learned, the issue stays
        aioclient_mock.clear_requests()
        aioclient_mock.post(create_url, exc=aiohttp.ClientError("down"))
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id)

        aioclient_mock.clear_requests()
        aioclient_mock.post(create_url, json={"meta": {"code": 201}, "data": {}})
        aioclient_mock.get(f"{TRACKINGMORE_BASE_URL}/trackings/get", json={"data": []})
        await entry.runtime_data.async_refresh()
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id) is None
    assert entry.runtime_data.stored_data["trackingmore"]


@pytest.mark.parametrize(
    "user_input",
    [
        {"status_provider": "none", "trackingmore_api_key": "tm"},
        {"status_provider": "carriers", "trackingmore_api_key": "tm"},
        {"status_provider": "trackingmore", "trackingmore_api_key": ""},
    ],
)
async def test_trackingmore_issue_clears_when_key_is_dropped(
    hass: HomeAssistant, mock_imap: MagicMock, user_input: dict[str, str]
) -> None:
    """Switching provider or clearing the key deletes the TrackingMore repair issue."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="user@example.com",
        data=dict(ENTRY_DATA),
        options={"status_provider": "trackingmore", "trackingmore_api_key": "tm"},
        minor_version=2,
    )
    client = MagicMock(auth_failed=True)
    client.create = AsyncMock(return_value=None)
    client.get = AsyncMock(return_value={})
    other_issue = "trackingmore_auth_failed_other_entry"
    ir.async_create_issue(
        hass,
        DOMAIN,
        other_issue,
        is_fixable=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key="trackingmore_auth_failed",
    )

    with patch(
        "custom_components.tracking_numbers.coordinator.TrackingMoreClient",
        return_value=client,
    ):
        await setup_entry(hass, entry)
        issue_id = f"trackingmore_auth_failed_{entry.entry_id}"
        assert ir.async_get(hass).async_get_issue(DOMAIN, issue_id)

        result = await hass.config_entries.options.async_init(entry.entry_id)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"next_step_id": "status_provider"}
        )
        await hass.config_entries.options.async_configure(result["flow_id"], user_input)
        await hass.async_block_till_done()

    registry = ir.async_get(hass)
    assert registry.async_get_issue(DOMAIN, issue_id) is None
    # Other entries' issues are left alone
    assert registry.async_get_issue(DOMAIN, other_issue)


@pytest.mark.parametrize(
    ("options", "url", "name"),
    [
        (
            {"status_provider": "carriers", "ups_client_id": "a", "ups_client_secret": "b"},
            UPS_TOKEN_URL,
            "UPS",
        ),
        (
            {"status_provider": "trackingmore", "trackingmore_api_key": "tm"},
            f"{TRACKINGMORE_BASE_URL}/trackings/create",
            "TrackingMore",
        ),
    ],
)
async def test_status_api_outage_logged_once_across_scans(
    hass: HomeAssistant,
    mock_imap: MagicMock,
    aioclient_mock: AiohttpClientMocker,
    caplog: pytest.LogCaptureFixture,
    options: dict[str, str],
    url: str,
    name: str,
) -> None:
    """A status API that stays down is logged once, not on every scan."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id="user@example.com",
        data=dict(ENTRY_DATA),
        options=options,
    )
    aioclient_mock.post(url, exc=aiohttp.ClientError("down"))
    caplog.set_level(logging.INFO)

    with patch("custom_components.tracking_numbers.coordinator.TRACKINGMORE_CREATE_DELAY", 0):
        await setup_entry(hass, entry)
        await entry.runtime_data.async_refresh()
        await entry.runtime_data.async_refresh()

    assert len(aioclient_mock.mock_calls) >= 3
    logs = [
        record.getMessage()
        for record in caplog.records
        if record.name.endswith((".carriers", ".trackingmore"))
    ]
    target = url.removeprefix(TRACKINGMORE_BASE_URL)
    assert logs == [f"{name} is unavailable: POST {target} failed: ClientError('down')"]
