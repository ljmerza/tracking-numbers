"""Tests for setting up and unloading the integration."""
from __future__ import annotations

from unittest.mock import MagicMock

from imapclient.exceptions import IMAPClientError, LoginError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from custom_components.tracking_numbers.const import DOMAIN

from .conftest import SENSOR_ID, setup_entry


async def test_setup_and_unload(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """The entry loads, creates the sensor and unloads cleanly."""
    await setup_entry(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert hass.states.get(SENSOR_ID).state == "1"
    mock_imap.login.assert_called_once_with("user@example.com", "hunter2")
    mock_imap.select_folder.assert_called_once_with("INBOX", readonly=True)
    mock_imap.logout.assert_called_once()

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED


async def test_setup_auth_failure_starts_reauth(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """A rejected login fails setup and asks the user for a new password."""
    mock_imap.login.side_effect = LoginError("bad password")

    await setup_entry(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert len(flows) == 1
    assert flows[0]["context"]["source"] == SOURCE_REAUTH
    assert flows[0]["step_id"] == "reauth_confirm"


async def test_setup_logout_failure_after_login_error(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """A failing logout doesn't hide the login error."""
    mock_imap.login.side_effect = LoginError("bad password")
    mock_imap.logout.side_effect = OSError("socket closed")

    await setup_entry(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR


async def test_setup_retry_when_server_unreachable(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """A connection problem retries setup later."""
    mock_imap.select_folder.side_effect = IMAPClientError("no such folder")

    await setup_entry(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_setup_retry_when_fetch_fails(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """A failed fetch fails the update instead of returning an empty scan."""
    mock_imap.fetch.side_effect = OSError("connection reset")
    mock_imap.logout.side_effect = OSError("socket closed")

    await setup_entry(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_options_update_reloads(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """Changing options reloads the entry with the new settings."""
    await setup_entry(hass, mock_config_entry)

    hass.config_entries.async_update_entry(
        mock_config_entry, options={**mock_config_entry.options, "days_old": 7}
    )
    await hass.async_block_till_done()

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert mock_config_entry.runtime_data.options["days_old"] == 7


async def test_remove_entry_clears_its_issues(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """Deleting an entry deletes its repair issues, and only its own."""
    await setup_entry(hass, mock_config_entry)
    for issue_id in (
        f"carrier_auth_failed_{mock_config_entry.entry_id}_ups",
        "carrier_auth_failed_other_entry_ups",
    ):
        ir.async_create_issue(
            hass,
            DOMAIN,
            issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key="carrier_auth_failed",
        )

    await hass.config_entries.async_remove(mock_config_entry.entry_id)
    await hass.async_block_till_done()

    registry = ir.async_get(hass)
    assert registry.async_get_issue(
        DOMAIN, f"carrier_auth_failed_{mock_config_entry.entry_id}_ups"
    ) is None
    assert registry.async_get_issue(DOMAIN, "carrier_auth_failed_other_entry_ups")
