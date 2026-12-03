"""Async IMAP access for the email scan and the config flow's login test."""
from __future__ import annotations

import base64
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import date
import logging
from typing import Any

from aioimaplib import AUTH, IMAP4, IMAP4_SSL, NONAUTH, SELECTED, AioImapException

from homeassistant.util.ssl import client_context

from .const import (
    CONF_EMAIL,
    CONF_IMAP_PORT,
    CONF_IMAP_SERVER,
    CONF_PASSWORD,
    CONF_USE_SSL,
    DEFAULT_USE_SSL,
    IMAP_CONNECTION_TIMEOUT,
)

_LOGGER = logging.getLogger(__name__)

# SEARCH dates need English month names, strftime's %b follows the locale
_MONTHS = (
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)


class ImapAuthError(Exception):
    """The IMAP server rejected the login."""


class ImapError(Exception):
    """The IMAP server couldn't be reached or a command failed."""


def encode_folder(folder: str) -> str:
    """Quote a folder name, in IMAP's modified UTF-7 (RFC 3501 5.1.3)."""
    encoded: list[str] = []
    pending: list[str] = []

    def flush() -> None:
        if pending:
            utf16 = "".join(pending).encode("utf-16-be")
            b64 = base64.b64encode(utf16).decode("ascii").rstrip("=").replace("/", ",")
            encoded.append(f"&{b64}-")
            pending.clear()

    for char in folder:
        if 0x20 <= ord(char) <= 0x7E:
            flush()
            encoded.append("&-" if char == "&" else char)
        else:
            pending.append(char)
    flush()

    name = "".join(encoded).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{name}"'


def search_date(day: date) -> str:
    """Format a date for SEARCH SINCE, e.g. 03-Nov-2026."""
    return f"{day.day:02d}-{_MONTHS[day.month - 1]}-{day.year}"


@asynccontextmanager
async def async_connect(
    data: Mapping[str, Any], folder: str
) -> AsyncIterator[IMAP4]:
    """Log in, select the folder and log out when done.

    Raises ImapAuthError when the login is rejected and ImapError for anything
    else (connection refused, TLS, timeouts, a folder that doesn't exist).
    """
    host: str = data[CONF_IMAP_SERVER]
    port: int = data[CONF_IMAP_PORT]
    use_ssl: bool = data.get(CONF_USE_SSL, DEFAULT_USE_SSL)

    _LOGGER.info("Connecting to IMAP server: %s:%s (SSL: %s)", host, port, use_ssl)
    client: IMAP4
    if use_ssl:
        client = IMAP4_SSL(
            host, port, timeout=IMAP_CONNECTION_TIMEOUT, ssl_context=client_context()
        )
    else:
        # Plain IMAP like before, no STARTTLS
        client = IMAP4(host, port, timeout=IMAP_CONNECTION_TIMEOUT)

    try:
        try:
            await client.wait_hello_from_server()
            if client.protocol.state == NONAUTH:
                _LOGGER.debug("Attempting IMAP login...")
                await client.login(data[CONF_EMAIL], data[CONF_PASSWORD])
            if client.protocol.state not in (AUTH, SELECTED):
                raise ImapAuthError(f"{host} rejected the login for {data[CONF_EMAIL]}")
            _LOGGER.info("IMAP login successful")

            # SELECT, not EXAMINE (aioimaplib only tracks the selected state for
            # SELECT). Nothing is written: fetches use BODY.PEEK[] so messages
            # aren't marked read, and the folder is never CLOSEd (that expunges).
            _LOGGER.debug("Selecting folder: %s", folder)
            response = await client.select(encode_folder(folder))
            if response.result != "OK":
                raise ImapError(f"Can't open folder {folder}: {_text(response.lines)}")
            _LOGGER.info("Folder selected successfully")
        except TimeoutError as err:
            raise ImapError(f"Timed out talking to {host}:{port}") from err
        except (AioImapException, OSError) as err:
            raise ImapError(f"{host}:{port}: {err}") from err

        yield client
    finally:
        await _async_logout(client)


async def _async_logout(client: IMAP4) -> None:
    """Log out and drop the connection, even when the server doesn't answer."""
    protocol = client.protocol
    try:
        if protocol.state in (NONAUTH, AUTH, SELECTED):
            await client.logout()
    except (AioImapException, OSError, TimeoutError) as err:
        _LOGGER.debug("IMAP logout failed: %s", err)
    finally:
        if protocol.transport is not None:
            protocol.transport.close()


async def async_fetch_messages(
    data: Mapping[str, Any], folder: str, since: date
) -> list[bytes]:
    """Every raw message in the folder received since the given day."""
    _LOGGER.info("Email: %s, Folder: %s, Since: %s", data[CONF_EMAIL], folder, since)
    async with async_connect(data, folder) as client:
        try:
            uids = await _async_search(client, since)
            _LOGGER.info("Found %d messages matching search criteria", len(uids))
            if not uids:
                return []
            response = await client.uid("fetch", ",".join(uids), "(BODY.PEEK[])")
        except TimeoutError as err:
            raise ImapError("Timed out fetching email") from err
        except (AioImapException, OSError) as err:
            raise ImapError(str(err)) from err
        if response.result != "OK":
            raise ImapError(f"FETCH failed: {_text(response.lines)}")
        # Message bodies come back as the literals, the other lines are the
        # FETCH envelopes and status
        return [bytes(line) for line in response.lines if isinstance(line, bytearray)]


async def _async_search(client: IMAP4, since: date) -> list[str]:
    """UIDs of the messages since the given day."""
    criteria = f"SINCE {search_date(since)}"
    _LOGGER.debug("Searching for emails with flag: %s", criteria)
    # No CHARSET, the criteria is plain ASCII and not every server supports one
    response = await client.uid_search(criteria, charset=None)
    if response.result != "OK":
        raise ImapError(f"SEARCH failed: {_text(response.lines)}")
    lines: list[bytes] = response.lines
    # The last line is the status text, the ones before list the UIDs
    return [
        token.decode()
        for line in lines[:-1]
        for token in line.split()
        if token.isdigit()
    ]


def _text(lines: list[bytes]) -> str:
    """The server's status text (the last line), for error messages."""
    return bytes(lines[-1]).decode(errors="replace") if lines else ""
