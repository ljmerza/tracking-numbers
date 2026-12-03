"""Tests for the config flow and options flow."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import logging
from unittest.mock import MagicMock, patch

from aioimaplib import AioImapException
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.selector import TextSelectorType

from custom_components.tracking_numbers.const import (
    CONF_DHL_API_KEY,
    CONF_PASSWORD,
    CONF_STATUS_PROVIDER,
    CONF_TRACKINGMORE_API_KEY,
    DOMAIN,
    STATUS_PROVIDER_CARRIERS,
)

from .conftest import EMAIL, ENTRY_DATA, reject_login, reject_select, setup_entry

USER_INPUT = {
    "email": "New.User@Example.com",
    "password": "secret",
    "imap_server": "imap.example.com",
    "imap_port": 993,
    "use_ssl": True,
    "days_old": 14,
    "folder": "Shipping",
    "scan_interval": 15,
    "max_packages": 50,
    "trackingmore_api_key": "tm-key",
}

# Each error the reauth and reconfigure forms can show
FORM_ERRORS = pytest.mark.parametrize(
    "error", ["invalid_auth", "cannot_connect", "unknown"]
)


@contextmanager
def fail_validation(mock_flow_imap: MagicMock, error: str) -> Iterator[None]:
    """Make the IMAP test fail with the given form error until the block exits."""
    working = mock_flow_imap.login.side_effect
    mock_flow_imap.login.side_effect = {
        "invalid_auth": reject_login,
        "cannot_connect": AioImapException("BYE"),
        "unknown": RuntimeError("boom"),
    }[error]
    try:
        yield
    finally:
        mock_flow_imap.login.side_effect = working


@pytest.fixture(autouse=True)
def no_setup() -> object:
    """Don't run the real entry setup after the flow creates an entry."""
    with patch(
        "custom_components.tracking_numbers.async_setup_entry", return_value=True
    ) as mock_setup:
        yield mock_setup


async def test_user_flow(hass: HomeAssistant, mock_flow_imap: MagicMock) -> None:
    """Connection data goes to data, the rest to options."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {}
    fields = {str(key): value for key, value in result["data_schema"].schema.items()}
    # Secrets are masked
    assert fields["password"].config["type"] == TextSelectorType.PASSWORD
    assert fields["trackingmore_api_key"].config["type"] == TextSelectorType.PASSWORD
    assert "scan_interval" in fields

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], dict(USER_INPUT)
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "New.User@Example.com"
    assert result["result"].unique_id == "new.user@example.com"
    assert result["data"] == {
        "email": "New.User@Example.com",
        "password": "secret",
        "imap_server": "imap.example.com",
        "imap_port": 993,
        "use_ssl": True,
    }
    assert result["options"] == {
        "days_old": 14,
        "folder": "Shipping",
        "scan_interval": 15,
        "max_packages": 50,
        "trackingmore_api_key": "tm-key",
    }
    mock_flow_imap.login.assert_called_once_with('"New.User@Example.com"', "secret")
    mock_flow_imap.select.assert_called_once_with('"Shipping"')
    mock_flow_imap.logout.assert_called_once()
    # Only logs in, no search or fetch
    mock_flow_imap.uid_search.assert_not_called()


async def test_user_flow_defaults(hass: HomeAssistant, mock_flow_imap: MagicMock) -> None:
    """Only email and password are needed; the rest takes the defaults."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"email": EMAIL, "password": "secret"}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["imap_server"] == "imap.gmail.com"
    assert result["data"]["imap_port"] == 993
    assert result["options"]["folder"] == "INBOX"
    assert result["options"]["days_old"] == 30
    assert result["options"]["scan_interval"] == 30


@pytest.mark.parametrize(
    ("method", "side_effect", "error"),
    [
        ("login", reject_login, "invalid_auth"),
        ("login", AioImapException("BYE"), "cannot_connect"),
        ("login", TimeoutError(), "cannot_connect"),
        ("wait_hello_from_server", OSError("refused"), "cannot_connect"),
        ("select", reject_select, "cannot_connect"),
    ],
)
async def test_user_flow_errors_then_recover(
    hass: HomeAssistant,
    mock_flow_imap: MagicMock,
    caplog: pytest.LogCaptureFixture,
    method: str,
    side_effect: object,
    error: str,
) -> None:
    """Show the error, then create the entry once the login works."""
    working = getattr(mock_flow_imap, method).side_effect
    getattr(mock_flow_imap, method).side_effect = side_effect
    mock_flow_imap.logout.side_effect = OSError("already closed")

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], dict(USER_INPUT)
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}
    # A wrong password or an unreachable server isn't an error in the log
    assert not [
        record
        for record in caplog.records
        if record.name.startswith("custom_components.tracking_numbers")
        and record.levelno >= logging.WARNING
    ]

    getattr(mock_flow_imap, method).side_effect = working
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], dict(USER_INPUT)
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_unknown_error(
    hass: HomeAssistant, mock_flow_imap: MagicMock
) -> None:
    """An exception that isn't an IMAP or connection error shows unknown, then recovers."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    working = mock_flow_imap.login.side_effect
    # aioimaplib 2.0.3 raises ValueError for a CR or LF in a command argument
    mock_flow_imap.login.side_effect = ValueError("CR/LF in the user name")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], dict(USER_INPUT)
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "unknown"}

    mock_flow_imap.login.side_effect = working
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], dict(USER_INPUT)
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == "new.user@example.com"


async def test_user_flow_already_configured(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry, mock_flow_imap: MagicMock
) -> None:
    """The same mailbox can't be added twice (case-insensitive)."""
    mock_config_entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**USER_INPUT, "email": "USER@example.com"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    mock_flow_imap.login.assert_not_called()


@FORM_ERRORS
async def test_reauth(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_flow_imap: MagicMock,
    error: str,
) -> None:
    """Reauth shows the error, then tests the new password and saves it."""
    mock_config_entry.add_to_hass(hass)
    result = await mock_config_entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"
    assert result["description_placeholders"]["email"] == EMAIL

    with fail_validation(mock_flow_imap, error):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_PASSWORD: "wrong"}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PASSWORD: "new-password"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert mock_config_entry.data[CONF_PASSWORD] == "new-password"
    mock_flow_imap.login.assert_called_with(f'"{EMAIL}"', "new-password")


@FORM_ERRORS
async def test_reconfigure(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_flow_imap: MagicMock,
    error: str,
) -> None:
    """Reconfigure shows the error, then tests and saves new IMAP server settings."""
    mock_config_entry.add_to_hass(hass)
    result = await mock_config_entry.start_reconfigure_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"

    new_settings = {"imap_server": "imap.fastmail.com", "imap_port": 143, "use_ssl": False}
    with fail_validation(mock_flow_imap, error):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], new_settings
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], new_settings
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_config_entry.data == {**ENTRY_DATA, **new_settings}
    # use_ssl off connects with plain IMAP
    assert mock_flow_imap.plain_cls.call_args.args == ("imap.fastmail.com", 143)


async def test_options_email_settings(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Scan settings merge into the existing options."""
    await setup_entry(hass, mock_config_entry)

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    assert result["type"] is FlowResultType.MENU

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "email_settings"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "email_settings"
    assert "scan_interval" in {str(key) for key in result["data_schema"].schema}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"days_old": 7, "folder": "Orders", "scan_interval": 60, "max_packages": 20},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options == {
        "days_old": 7,
        "folder": "Orders",
        "scan_interval": 60,
        "max_packages": 20,
    }


async def test_options_status_provider(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """The provider step keeps the other options."""
    await setup_entry(hass, mock_config_entry)

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "status_provider"}
    )
    assert result["step_id"] == "status_provider"
    selector = result["data_schema"].schema[CONF_STATUS_PROVIDER]
    assert selector.config["translation_key"] == "status_provider"
    assert selector.config["options"] == ["none", "trackingmore", "carriers"]

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_STATUS_PROVIDER: STATUS_PROVIDER_CARRIERS, CONF_TRACKINGMORE_API_KEY: ""},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options[CONF_STATUS_PROVIDER] == STATUS_PROVIDER_CARRIERS
    assert mock_config_entry.options["days_old"] == 30


async def test_options_carrier_credentials(
    hass: HomeAssistant, mock_config_entry: MockConfigEntry
) -> None:
    """Carrier credentials are saved to options."""
    await setup_entry(hass, mock_config_entry)

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "carrier_credentials"}
    )
    assert result["step_id"] == "carrier_credentials"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_DHL_API_KEY: "dhl-key"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_config_entry.options[CONF_DHL_API_KEY] == "dhl-key"
