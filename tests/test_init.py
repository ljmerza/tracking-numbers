"""Tests for setting up and unloading the integration."""
from __future__ import annotations

from unittest.mock import MagicMock

from aioimaplib import Abort
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er, issue_registry as ir

from custom_components.tracking_numbers.const import DOMAIN

from .conftest import (
    EMAIL,
    ENTRY_DATA,
    SENSOR_ID,
    reject_login,
    reject_select,
    setup_entry,
)


async def test_setup_and_unload(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """The entry loads, creates the sensor and unloads cleanly."""
    await setup_entry(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert hass.states.get(SENSOR_ID).state == "1"
    mock_imap.ssl_cls.assert_called_once()
    assert mock_imap.ssl_cls.call_args.args == ("imap.example.com", 993)
    mock_imap.plain_cls.assert_not_called()
    mock_imap.login.assert_called_once_with('"user@example.com"', "hunter2")
    mock_imap.select.assert_called_once_with('"INBOX"')
    mock_imap.uid.assert_called_once_with("fetch", "1", "(BODY.PEEK[])")
    mock_imap.logout.assert_called_once()
    mock_imap.protocol.transport.close.assert_called_once()

    assert await hass.config_entries.async_unload(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_config_entry.state is ConfigEntryState.NOT_LOADED


async def test_setup_auth_failure_starts_reauth(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """A rejected login fails setup and asks the user for a new password."""
    mock_imap.login.side_effect = reject_login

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
    mock_imap.login.side_effect = reject_login
    mock_imap.logout.side_effect = OSError("socket closed")

    await setup_entry(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.SETUP_ERROR


async def test_setup_retry_when_server_unreachable(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """A folder that doesn't exist retries setup later."""
    mock_imap.select.side_effect = reject_select

    await setup_entry(hass, mock_config_entry)

    assert mock_config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_setup_retry_when_fetch_fails(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_imap: MagicMock
) -> None:
    """A failed fetch fails the update instead of returning an empty scan."""
    mock_imap.uid.side_effect = OSError("connection reset")
    mock_imap.logout.side_effect = Abort("command LOGOUT illegal in state STARTED")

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
        f"trackingmore_auth_failed_{mock_config_entry.entry_id}",
        "trackingmore_auth_failed_other_entry",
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
    assert registry.async_get_issue(
        DOMAIN, f"trackingmore_auth_failed_{mock_config_entry.entry_id}"
    ) is None
    assert registry.async_get_issue(DOMAIN, "carrier_auth_failed_other_entry_ups")
    assert registry.async_get_issue(DOMAIN, "trackingmore_auth_failed_other_entry")


async def test_migrate_legacy_entry(
    hass: HomeAssistant, mock_imap: MagicMock
) -> None:
    """An entry from before 1.2 keeps its settings, they move to options."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=EMAIL,
        unique_id=EMAIL,
        data={
            **ENTRY_DATA,
            "folder": "Shipping",
            "days_old": 14,
            "scan_interval": 5,
            "max_packages": 50,
            "trackingmore_api_key": "",
        },
        options={"days_old": 7, "scan_interval": 60, "status_provider": "none"},
    )

    await setup_entry(hass, entry)

    assert entry.state is ConfigEntryState.LOADED
    assert (entry.version, entry.minor_version) == (1, 2)
    assert entry.data == ENTRY_DATA
    assert entry.options == {
        "folder": "Shipping",
        "days_old": 7,
        "scan_interval": 60,
        "max_packages": 50,
        "trackingmore_api_key": "",
        "status_provider": "none",
    }
    assert entry.runtime_data.update_interval.total_seconds() == 60 * 60
    mock_imap.select.assert_called_once_with('"Shipping"')
    # Same sensor and unique_id as before the migration
    assert hass.states.get(SENSOR_ID).state == "1"
    entity = er.async_get(hass).async_get(SENSOR_ID)
    assert entity.unique_id == f"{entry.entry_id}_tracking_numbers"


async def test_migrate_from_future_version_fails(
    hass: HomeAssistant, mock_imap: MagicMock
) -> None:
    """An entry written by a newer major version isn't touched."""
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=EMAIL, data=dict(ENTRY_DATA), version=2
    )

    await setup_entry(hass, entry)

    assert entry.state is ConfigEntryState.MIGRATION_ERROR
    mock_imap.login.assert_not_called()


async def test_reconfigure_reloads_once(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_imap: MagicMock,
    mock_flow_imap: MagicMock,
) -> None:
    """Saving reconfigure reloads the entry once, not again from the update listener."""
    await setup_entry(hass, mock_config_entry)
    assert mock_imap.login.call_count == 1

    result = await mock_config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"imap_server": "imap.fastmail.com", "imap_port": 993, "use_ssl": True},
    )
    await hass.async_block_till_done()

    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry.state is ConfigEntryState.LOADED
    assert mock_config_entry.runtime_data.config["imap_server"] == "imap.fastmail.com"
    # Setup, the flow's connection test and one reload
    assert mock_imap.login.call_count == 3
