"""Tests for the integration's actions."""
from __future__ import annotations

from unittest.mock import MagicMock

import pytest
import voluptuous as vol
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components.tracking_numbers.const import DOMAIN

from .conftest import ENTRY_DATA, ENTRY_OPTIONS, SENSOR_ID, reject_login, setup_entry


def _packages(hass: HomeAssistant, entity_id: str = SENSOR_ID) -> dict[str, dict]:
    state = hass.states.get(entity_id)
    return {pkg["tracking_number"]: pkg for pkg in state.attributes["packages"]}


async def test_add_and_remove_manual(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """A manual number shows up on the sensor and can be removed again."""
    await setup_entry(hass, mock_config_entry)

    await hass.services.async_call(
        DOMAIN,
        "add_manual_tracking_number",
        {
            "entity_id": SENSOR_ID,
            "tracking_number": " 9400111899223344556677 ",
            "carrier": "USPS",
            "origin": "Etsy shop",
            "status": "Label created",
        },
        blocking=True,
    )
    pkg = _packages(hass)["9400111899223344556677"]
    assert pkg["source"] == "manual"
    assert pkg["retailer"] == "Etsy shop"
    assert pkg["status"] == "Label created"
    assert pkg["link"].endswith("9400111899223344556677")
    assert hass.states.get(SENSOR_ID).state == "2"

    # Updating keeps the earlier fields and takes a custom link
    await hass.services.async_call(
        DOMAIN,
        "add_manual_tracking_number",
        {
            "entity_id": SENSOR_ID,
            "tracking_number": "9400111899223344556677",
            "link": "https://example.com/track",
        },
        blocking=True,
    )
    pkg = _packages(hass)["9400111899223344556677"]
    assert pkg["link"] == "https://example.com/track"
    assert pkg["status"] == "Label created"

    await hass.services.async_call(
        DOMAIN,
        "remove_tracking_number",
        {"entity_id": SENSOR_ID, "tracking_number": "9400111899223344556677"},
        blocking=True,
    )
    assert "9400111899223344556677" not in _packages(hass)


async def test_hide_email_package_survives_refresh(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """Removing a parsed number hides it from later scans; re-adding unhides it."""
    await setup_entry(hass, mock_config_entry)
    assert "1Z999AA10123456784" in _packages(hass)

    await hass.services.async_call(
        DOMAIN,
        "remove_tracking_number",
        {"entity_id": SENSOR_ID, "tracking_number": "1Z999AA10123456784"},
        blocking=True,
    )
    # Hiding an already hidden number is a no-op
    await hass.services.async_call(
        DOMAIN,
        "remove_tracking_number",
        {"entity_id": SENSOR_ID, "tracking_number": "1Z999AA10123456784"},
        blocking=True,
    )
    await hass.services.async_call(DOMAIN, "refresh", {"entity_id": SENSOR_ID}, blocking=True)
    await hass.async_block_till_done()
    assert "1Z999AA10123456784" not in _packages(hass)
    assert mock_imap.uid_search.call_count == 2

    await hass.services.async_call(
        DOMAIN,
        "add_manual_tracking_number",
        {"entity_id": SENSOR_ID, "tracking_number": "1Z999AA10123456784"},
        blocking=True,
    )
    pkg = _packages(hass)["1Z999AA10123456784"]
    assert pkg["carrier"] == "Custom"
    assert pkg["retailer"] == "Manual Entry"


async def test_refresh_all(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """Refresh without a target rescans every loaded account."""
    await setup_entry(hass, mock_config_entry)

    await hass.services.async_call(DOMAIN, "refresh", {}, blocking=True)
    await hass.async_block_till_done()

    assert mock_imap.uid_search.call_count == 2


async def test_refresh_scans_every_call(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """Back to back refreshes each scan, nothing is debounced away."""
    await setup_entry(hass, mock_config_entry)

    await hass.services.async_call(DOMAIN, "refresh", {}, blocking=True)
    await hass.services.async_call(DOMAIN, "refresh", {"entity_id": SENSOR_ID}, blocking=True)

    assert mock_imap.uid_search.call_count == 3


async def test_refresh_raises_when_the_scan_fails(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """A scan that fails makes the action fail instead of reporting success."""
    await setup_entry(hass, mock_config_entry)
    mock_imap.uid.side_effect = OSError("connection reset")

    for data in ({}, {"entity_id": SENSOR_ID}):
        with pytest.raises(HomeAssistantError) as err:
            await hass.services.async_call(DOMAIN, "refresh", data, blocking=True)
        assert not isinstance(err.value, ServiceValidationError)
        assert err.value.translation_key == "refresh_failed"
        assert err.value.translation_placeholders["email"] == "user@example.com"
        assert "connection reset" in err.value.translation_placeholders["error"]


async def test_refresh_raises_when_the_login_is_rejected(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """A rejected password says so and starts reauth."""
    await setup_entry(hass, mock_config_entry)
    mock_imap.login.side_effect = reject_login

    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call(DOMAIN, "refresh", {}, blocking=True)
    assert err.value.translation_key == "refresh_auth_failed"
    assert err.value.translation_placeholders == {"email": "user@example.com"}
    await hass.async_block_till_done()
    assert any(
        flow["context"]["source"] == "reauth"
        for flow in hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    )


async def test_refresh_without_entries(hass: HomeAssistant) -> None:
    """Refresh with nothing loaded raises a translated error."""
    assert await async_setup_component(hass, DOMAIN, {})
    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, "refresh", {}, blocking=True)
    assert err.value.translation_key == "no_loaded_entries"


async def test_actions_target_the_right_account(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """With two accounts, a manual number lands on the targeted sensor only."""
    second = MockConfigEntry(
        domain=DOMAIN,
        title="other@example.com",
        unique_id="other@example.com",
        data={**ENTRY_DATA, "email": "other@example.com"},
        options=dict(ENTRY_OPTIONS),
    )
    await setup_entry(hass, mock_config_entry)
    await setup_entry(hass, second)
    other_sensor = "sensor.other_example_com_tracking_numbers"

    await hass.services.async_call(
        DOMAIN,
        "add_manual_tracking_number",
        {"entity_id": other_sensor, "tracking_number": "MANUAL1"},
        blocking=True,
    )
    assert "MANUAL1" in _packages(hass, other_sensor)
    assert "MANUAL1" not in _packages(hass)


@pytest.mark.parametrize(
    ("service", "data", "translation_key"),
    [
        (
            "add_manual_tracking_number",
            {"entity_id": "sensor.nope", "tracking_number": "X"},
            "entity_not_found",
        ),
        (
            "remove_tracking_number",
            {"entity_id": SENSOR_ID, "tracking_number": "   "},
            "tracking_number_required",
        ),
        (
            "add_manual_tracking_number",
            {"entity_id": SENSOR_ID, "tracking_number": ""},
            "tracking_number_required",
        ),
        ("refresh", {"entity_id": "sensor.nope"}, "entity_not_found"),
    ],
)
async def test_action_validation_errors(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_imap: MagicMock,
    service: str,
    data: dict[str, str],
    translation_key: str,
) -> None:
    """Bad input raises ServiceValidationError with a translation key."""
    await setup_entry(hass, mock_config_entry)

    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(DOMAIN, service, data, blocking=True)
    assert err.value.translation_key == translation_key


async def test_action_on_unloaded_entry(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """Targeting a sensor whose account is unloaded raises a clear error."""
    await setup_entry(hass, mock_config_entry)
    await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert er.async_get(hass).async_get(SENSOR_ID)

    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN,
            "add_manual_tracking_number",
            {"entity_id": SENSOR_ID, "tracking_number": "X"},
            blocking=True,
        )
    assert err.value.translation_key == "entry_not_loaded"


@pytest.mark.parametrize(
    ("service", "data"),
    [
        ("add_manual_tracking_number", {"entity_id": "not an entity", "tracking_number": "X"}),
        ("remove_tracking_number", {"entity_id": "sensor", "tracking_number": "X"}),
        ("refresh", {"entity_id": "nope"}),
    ],
)
async def test_action_rejects_malformed_entity_id(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_imap: MagicMock,
    service: str,
    data: dict[str, str],
) -> None:
    """A malformed entity_id fails the action's schema."""
    await setup_entry(hass, mock_config_entry)

    with pytest.raises(vol.Invalid):
        await hass.services.async_call(DOMAIN, service, data, blocking=True)


async def test_refresh_empty_entity_id_refreshes_all(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """An empty entity_id still means every account, like before."""
    await setup_entry(hass, mock_config_entry)

    await hass.services.async_call(DOMAIN, "refresh", {"entity_id": ""}, blocking=True)
    await hass.async_block_till_done()

    assert mock_imap.uid_search.call_count == 2
