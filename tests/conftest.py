"""Shared fixtures for the Tracking Numbers tests."""
from __future__ import annotations

from collections.abc import Generator
from email.message import EmailMessage
from email.utils import format_datetime
from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.tracking_numbers.const import (
    CONF_DAYS_OLD,
    CONF_EMAIL,
    CONF_EMAIL_FOLDER,
    CONF_IMAP_PORT,
    CONF_IMAP_SERVER,
    CONF_MAX_PACKAGES,
    CONF_PASSWORD,
    CONF_SCAN_INTERVAL,
    CONF_USE_SSL,
    DOMAIN,
)

EMAIL = "user@example.com"

ENTRY_DATA = {
    CONF_EMAIL: EMAIL,
    CONF_PASSWORD: "hunter2",
    CONF_IMAP_SERVER: "imap.example.com",
    CONF_IMAP_PORT: 993,
    CONF_USE_SSL: True,
}

ENTRY_OPTIONS = {
    CONF_EMAIL_FOLDER: "INBOX",
    CONF_DAYS_OLD: 30,
    CONF_SCAN_INTERVAL: 30,
    CONF_MAX_PACKAGES: 100,
}

SENSOR_ID = "sensor.user_example_com_tracking_numbers"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load the integration from custom_components/ in every test."""


def make_email(
    sender: str,
    subject: str,
    html: str,
    sent: datetime | None = None,
) -> bytes:
    """Build a raw RFC 822 message the way an IMAP server returns it."""
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = EMAIL
    msg["Subject"] = subject
    msg["Date"] = format_datetime(sent or datetime(2026, 11, 2, 15, 0, tzinfo=timezone.utc))
    msg.set_content("plain text part")
    msg.add_alternative(html, subtype="html")
    return msg.as_bytes()


UPS_EMAIL = make_email(
    "UPS <mcinfo@ups.com>",
    "UPS Update: Package Scheduled for Delivery Tomorrow",
    '<p>Your package is on the way. Estimated Delivery: Thursday, 11/05/2026</p>'
    '<a href="https://www.ups.com/track?loc=en_US&tracknum=1Z999AA10123456784&requester=ST">Track</a>',
)


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """A config entry the way the current config flow creates one."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=EMAIL,
        unique_id=EMAIL,
        data=dict(ENTRY_DATA),
        options=dict(ENTRY_OPTIONS),
    )


@pytest.fixture
def imap_messages() -> list[bytes]:
    """Raw messages the mocked IMAP server holds."""
    return [UPS_EMAIL]


@pytest.fixture
def mock_imap(imap_messages: list[bytes]) -> Generator[MagicMock]:
    """Mock the IMAP client used by the coordinator."""
    with patch(
        "custom_components.tracking_numbers.coordinator.IMAPClient", autospec=True
    ) as client_cls:
        client = client_cls.return_value
        client.search.side_effect = lambda *_: list(range(1, len(imap_messages) + 1))
        client.fetch.side_effect = lambda uids, *_: {
            uid: {b"RFC822": imap_messages[uid - 1]} for uid in uids
        }
        yield client


@pytest.fixture
def mock_flow_imap() -> Generator[MagicMock]:
    """Mock the IMAP client used by the config flow's connection test."""
    with patch(
        "custom_components.tracking_numbers.config_flow.IMAPClient", autospec=True
    ) as client_cls:
        yield client_cls.return_value


async def setup_entry(hass: Any, entry: MockConfigEntry) -> None:
    """Add (if needed) and set up a config entry."""
    if hass.config_entries.async_get_entry(entry.entry_id) is None:
        entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
