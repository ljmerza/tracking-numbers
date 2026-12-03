"""Tests for diagnostics."""
from __future__ import annotations

from http import HTTPStatus
from typing import Any
from unittest.mock import MagicMock

from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from .conftest import setup_entry


async def get_diagnostics_for_config_entry(
    hass: HomeAssistant, hass_client: ClientSessionGenerator, entry: MockConfigEntry
) -> Any:
    """Download the entry's diagnostics like the frontend does.

    pytest-homeassistant-custom-component only ships this helper from 0.13.226
    (Home Assistant 2025.4.0b1), so it's copied here to keep the tests running
    on 2025.2.0.
    """
    assert await async_setup_component(hass, "diagnostics", {})
    await hass.async_block_till_done()
    client = await hass_client()
    response = await client.get(f"/api/diagnostics/config_entry/{entry.entry_id}")
    assert response.status == HTTPStatus.OK
    return (await response.json())["data"]


async def test_diagnostics_redacts_secrets(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    mock_config_entry: MockConfigEntry,
    mock_imap: MagicMock,
) -> None:
    """Credentials and tracking numbers never show up in diagnostics."""
    mock_config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_config_entry,
        options={**mock_config_entry.options, "dhl_api_key": "dhl-secret"},
    )
    await setup_entry(hass, mock_config_entry)

    diag = await get_diagnostics_for_config_entry(hass, hass_client, mock_config_entry)

    assert diag["entry"]["data"]["email"] == "**REDACTED**"
    assert diag["entry"]["data"]["password"] == "**REDACTED**"
    assert diag["entry"]["data"]["imap_server"] == "imap.example.com"
    assert diag["entry"]["options"]["dhl_api_key"] == "**REDACTED**"
    assert diag["coordinator"] == {
        "last_update_success": True,
        "update_interval": "0:30:00",
        "status_provider": "none",
    }
    assert diag["data"]["count"] == 1
    assert diag["data"]["summary"] == {"by_carrier": {"UPS": 1}, "by_retailer": {"UPS": 1}}
    pkg = diag["data"]["packages"][0]
    assert pkg["tracking_number"] == "**REDACTED**"
    assert pkg["link"] == "**REDACTED**"
    assert pkg["carrier"] == "UPS"
    assert "1Z999AA10123456784" not in str(diag)
    assert "user@example.com" not in str(diag)
