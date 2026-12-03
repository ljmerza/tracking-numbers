"""Async IMAP access for the email scan and the config flow's login test."""
from __future__ import annotations

import asyncio
import base64
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from datetime import date
import logging
from typing import Any

from aioimaplib import (
    AUTH,
    IMAP4,
    IMAP4_SSL,
    NONAUTH,
    SELECTED,
    AioImapException,
    CommandTimeout,
    Response,
)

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

# Login response codes that mean the credentials themselves were refused: the
# RFC 5530 ones, plus [ALERT] which Gmail uses for "Application-specific password
# required" and blocked sign-ins. Anything else, like [UNAVAILABLE] or [LIMIT],
# is the server having a bad moment and shouldn't send the user to reauth.
_AUTH_CODES = (
    b"[AUTHENTICATIONFAILED]",
    b"[AUTHORIZATIONFAILED]",
    b"[EXPIRED]",
    b"[ALERT]",
)

# UIDs per FETCH. aioimaplib re-scans the whole response after every line, so
# one big FETCH gets slower with the square of the message count
FETCH_BATCH_SIZE = 100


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

    return quote("".join(encoded))


def quote(value: str) -> str:
    """An IMAP quoted string (RFC 3501 4.3)."""
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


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
            await asyncio.wait_for(
                _async_connect_and_hello(client), IMAP_CONNECTION_TIMEOUT
            )
            if client.protocol.state == NONAUTH:
                _LOGGER.debug("Attempting IMAP login...")
                # aioimaplib only quotes the password, imapclient quoted both
                response = await client.login(
                    quote(data[CONF_EMAIL]), data[CONF_PASSWORD]
                )
                if response.result != "OK" or client.protocol.state != AUTH:
                    raise _login_error(host, data[CONF_EMAIL], response)
            _LOGGER.info("IMAP login successful")

            # SELECT, not EXAMINE (aioimaplib only tracks the selected state for
            # SELECT). Nothing is written: fetches use BODY.PEEK[] so messages
            # aren't marked read, and the folder is never CLOSEd (that expunges).
            _LOGGER.debug("Selecting folder: %s", folder)
            response = await client.select(encode_folder(folder))
            if response.result != "OK":
                raise ImapError(f"Can't open folder {folder}: {_text(response.lines)}")
            _LOGGER.info("Folder selected successfully")
        except (TimeoutError, CommandTimeout) as err:
            raise ImapError(f"Timed out talking to {host}:{port}") from err
        except (AioImapException, OSError) as err:
            raise ImapError(f"{host}:{port}: {err}") from err

        yield client
    finally:
        await _async_logout(client)


async def _async_connect_and_hello(client: IMAP4) -> None:
    """Wait for the connection, then for the server's greeting.

    aioimaplib 2.0.1 (core's pin up to 2026.10) only waits for the greeting and
    never awaits the task that opens the connection. A refused connection or a
    DNS or TLS error sat out the whole timeout, came back as a timeout, and
    asyncio logged "Task exception was never retrieved" on top. Awaiting the task
    here raises the real error right away, 2.0.3 does the same thing itself.
    """
    task: asyncio.Task[Any] | None = getattr(client, "_client_task", None)
    if task is not None:
        await task
    await client.wait_hello_from_server()


def _login_error(host: str, user: str, response: Response) -> Exception:
    """ImapAuthError when the credentials were refused, ImapError otherwise."""
    text = _text(response.lines)
    status = bytes(response.lines[-1]) if response.lines else b""
    # A NO without a response code is how most servers say wrong password
    if response.result == "NO" and (
        status.upper().startswith(_AUTH_CODES) or not status.startswith(b"[")
    ):
        return ImapAuthError(f"{host} rejected the login for {user}: {text}")
    return ImapError(f"{host} refused the login ({response.result}): {text}")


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
            messages: list[bytes] = []
            for start in range(0, len(uids), FETCH_BATCH_SIZE):
                batch = uids[start : start + FETCH_BATCH_SIZE]
                response = await client.uid(
                    "fetch", message_set(batch), "(BODY.PEEK[])"
                )
                if response.result != "OK":
                    raise ImapError(f"FETCH failed: {_text(response.lines)}")
                # Message bodies come back as the literals, the other lines are
                # the FETCH envelopes and status
                messages += [
                    bytes(line) for line in response.lines if isinstance(line, bytearray)
                ]
        except (TimeoutError, CommandTimeout) as err:
            # str(CommandTimeout) is the whole command, UID list included
            raise ImapError("Timed out fetching email") from err
        except (AioImapException, OSError) as err:
            raise ImapError(str(err)) from err
        return messages


def message_set(uids: list[int]) -> str:
    """A UID set with runs collapsed, e.g. [1, 2, 3, 7] is 1:3,7."""
    ranges: list[str] = []
    start = prev = uids[0]
    for uid in [*uids[1:], None]:
        if uid is not None and uid == prev + 1:
            prev = uid
            continue
        ranges.append(str(start) if start == prev else f"{start}:{prev}")
        if uid is not None:
            start = prev = uid
    return ",".join(ranges)


async def _async_search(client: IMAP4, since: date) -> list[int]:
    """UIDs of the messages since the given day."""
    criteria = f"SINCE {search_date(since)}"
    _LOGGER.debug("Searching for emails with flag: %s", criteria)
    # No CHARSET, the criteria is plain ASCII and not every server supports one
    response = await client.uid_search(criteria, charset=None)
    if response.result != "OK":
        raise ImapError(f"SEARCH failed: {_text(response.lines)}")
    lines: list[bytes] = response.lines
    # The last line is the status text, the ones before list the UIDs
    return sorted(
        {int(token) for line in lines[:-1] for token in line.split() if token.isdigit()}
    )


def _text(lines: list[bytes]) -> str:
    """The server's status text (the last line), for error messages."""
    return bytes(lines[-1]).decode(errors="replace") if lines else ""
