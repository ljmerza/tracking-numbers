"""Shared fixtures for the Tracking Numbers tests."""
from __future__ import annotations

from collections.abc import Generator
from email.message import EmailMessage
from email.utils import format_datetime
from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock, patch

from aioimaplib import AUTH, LOGOUT, NONAUTH, SELECTED, Response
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
        minor_version=2,
    )


@pytest.fixture
def imap_messages() -> list[bytes]:
    """Raw messages the mocked IMAP server holds."""
    return [UPS_EMAIL]


LOGIN_REJECTED = Response("NO", [b"[AUTHENTICATIONFAILED] Invalid credentials"])
NO_SUCH_FOLDER = Response("NO", [b"[NONEXISTENT] Unknown Mailbox"])


async def reject_login(user: str, password: str) -> Response:
    """A login the server turns down, the state stays NONAUTH."""
    return LOGIN_REJECTED


async def reject_select(mailbox: str) -> Response:
    """A SELECT for a folder that doesn't exist."""
    return NO_SUCH_FOLDER


@pytest.fixture
def mock_imap(imap_messages: list[bytes]) -> Generator[MagicMock]:
    """Mock aioimaplib, the coordinator and the config flow both go through imap.py.

    UIDs are 1-based positions in imap_messages. The client also has ssl_cls and
    plain_cls, the patched IMAP4_SSL and IMAP4 classes.
    """
    with (
        patch(
            "custom_components.tracking_numbers.imap.IMAP4_SSL", autospec=True
        ) as ssl_cls,
        patch("custom_components.tracking_numbers.imap.IMAP4", autospec=True) as plain_cls,
    ):
        client = ssl_cls.return_value
        plain_cls.return_value = client
        client.ssl_cls = ssl_cls
        client.plain_cls = plain_cls
        client.protocol = MagicMock()

        async def wait_hello_from_server() -> None:
            client.protocol.state = NONAUTH

        async def login(user: str, password: str) -> Response:
            client.protocol.state = AUTH
            return Response("OK", [b"LOGIN completed"])

        async def select(mailbox: str) -> Response:
            client.protocol.state = SELECTED
            return Response("OK", [b"[READ-WRITE] SELECT completed"])

        async def uid_search(*criteria: str, charset: str | None = "utf-8") -> Response:
            uids = " ".join(str(uid) for uid in range(1, len(imap_messages) + 1))
            return Response("OK", [uids.encode(), b"SEARCH completed"])

        async def uid(command: str, message_set: str, parts: str) -> Response:
            lines: list[bytes | bytearray] = []
            uids = []
            for part in message_set.split(","):
                first, _, last = part.partition(":")
                uids += range(int(first), int(last or first) + 1)
            for uid in uids:
                raw = imap_messages[uid - 1]
                lines += [
                    f"{uid} FETCH (UID {uid} BODY[] {{{len(raw)}}}".encode(),
                    bytearray(raw),
                    b")",
                ]
            lines.append(b"FETCH completed")
            return Response("OK", lines)

        async def logout() -> Response:
            client.protocol.state = LOGOUT
            return Response("OK", [b"LOGOUT completed"])

        client.wait_hello_from_server.side_effect = wait_hello_from_server
        client.login.side_effect = login
        client.select.side_effect = select
        client.uid_search.side_effect = uid_search
        client.uid.side_effect = uid
        client.logout.side_effect = logout
        yield client


@pytest.fixture
def mock_flow_imap(mock_imap: MagicMock) -> MagicMock:
    """The config flow's connection test uses the same mocked client."""
    return mock_imap


async def setup_entry(hass: Any, entry: MockConfigEntry) -> None:
    """Add (if needed) and set up a config entry."""
    if hass.config_entries.async_get_entry(entry.entry_id) is None:
        entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
