"""Tests for the async IMAP helpers."""
from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock

from aioimaplib import AUTH, AioImapException, Response
import pytest

from custom_components.tracking_numbers.imap import (
    ImapAuthError,
    ImapError,
    async_fetch_messages,
    encode_folder,
    search_date,
)

from .conftest import ENTRY_DATA, UPS_EMAIL

SINCE = date(2026, 11, 3)


@pytest.mark.parametrize(
    ("folder", "encoded"),
    [
        ("INBOX", '"INBOX"'),
        ("[Gmail]/All Mail", '"[Gmail]/All Mail"'),
        ("Orders & Returns", '"Orders &- Returns"'),
        ("Envoyés", '"Envoy&AOk-s"'),
        ("日本語", '"&ZeVnLIqe-"'),
        ('say "hi" \\o/', '"say \\"hi\\" \\\\o/"'),
    ],
)
def test_encode_folder(folder: str, encoded: str) -> None:
    """Folder names are quoted, non-ASCII goes to modified UTF-7 like imapclient did."""
    assert encode_folder(folder) == encoded


def test_search_date_ignores_locale() -> None:
    """Month names are always English, strftime's %b isn't."""
    assert search_date(SINCE) == "03-Nov-2026"
    assert search_date(date(2027, 1, 9)) == "09-Jan-2027"


async def test_fetch_messages(mock_imap: MagicMock) -> None:
    """UID SEARCH SINCE without a charset, then one UID FETCH of BODY.PEEK[]."""
    messages = await async_fetch_messages(ENTRY_DATA, "INBOX", SINCE)

    assert messages == [UPS_EMAIL]
    mock_imap.uid_search.assert_called_once_with("SINCE 03-Nov-2026", charset=None)
    mock_imap.uid.assert_called_once_with("fetch", "1", "(BODY.PEEK[])")
    mock_imap.logout.assert_called_once()


async def test_fetch_messages_empty_folder(mock_imap: MagicMock) -> None:
    """No FETCH is sent when the search finds nothing."""
    mock_imap.uid_search.side_effect = None
    mock_imap.uid_search.return_value = Response("OK", [b"SEARCH completed"])

    assert await async_fetch_messages(ENTRY_DATA, "INBOX", SINCE) == []
    mock_imap.uid.assert_not_called()
    mock_imap.logout.assert_called_once()


async def test_preauth_skips_login(mock_imap: MagicMock) -> None:
    """A PREAUTH greeting is already logged in."""

    async def preauth() -> None:
        mock_imap.protocol.state = AUTH

    mock_imap.wait_hello_from_server.side_effect = preauth

    assert await async_fetch_messages(ENTRY_DATA, "INBOX", SINCE) == [UPS_EMAIL]
    mock_imap.login.assert_not_called()


async def test_plain_imap(mock_imap: MagicMock) -> None:
    """use_ssl off connects without TLS."""
    await async_fetch_messages({**ENTRY_DATA, "use_ssl": False}, "INBOX", SINCE)

    mock_imap.plain_cls.assert_called_once()
    mock_imap.ssl_cls.assert_not_called()


async def test_rejected_search(mock_imap: MagicMock) -> None:
    """A SEARCH the server refuses is an error, not an empty scan."""
    mock_imap.uid_search.side_effect = None
    mock_imap.uid_search.return_value = Response("BAD", [b"Could not parse command"])

    with pytest.raises(ImapError, match="SEARCH failed: Could not parse command"):
        await async_fetch_messages(ENTRY_DATA, "INBOX", SINCE)
    mock_imap.logout.assert_called_once()


async def test_rejected_fetch(mock_imap: MagicMock) -> None:
    """A FETCH the server refuses is an error."""
    mock_imap.uid.side_effect = None
    mock_imap.uid.return_value = Response("NO", [])

    with pytest.raises(ImapError, match="FETCH failed"):
        await async_fetch_messages(ENTRY_DATA, "INBOX", SINCE)


@pytest.mark.parametrize(
    ("side_effect", "message"),
    [
        (TimeoutError, "Timed out fetching email"),
        (AioImapException("connection lost"), "connection lost"),
    ],
)
async def test_fetch_errors(
    mock_imap: MagicMock, side_effect: Exception, message: str
) -> None:
    """Timeouts and protocol errors during the scan become ImapError."""
    mock_imap.uid.side_effect = side_effect
    mock_imap.logout.side_effect = TimeoutError

    with pytest.raises(ImapError, match=message):
        await async_fetch_messages(ENTRY_DATA, "INBOX", SINCE)
    mock_imap.protocol.transport.close.assert_called_once()


async def test_connect_timeout(mock_imap: MagicMock) -> None:
    """A server that never says hello times out as a connection error."""
    mock_imap.wait_hello_from_server.side_effect = TimeoutError
    mock_imap.protocol.transport = None

    with pytest.raises(ImapError, match="Timed out talking to imap.example.com:993"):
        await async_fetch_messages(ENTRY_DATA, "INBOX", SINCE)
    mock_imap.logout.assert_not_called()


async def test_rejected_login(mock_imap: MagicMock) -> None:
    """A login the server refuses is ImapAuthError, the connection is still closed."""
    mock_imap.login.side_effect = None
    mock_imap.login.return_value = Response("NO", [b"[AUTHENTICATIONFAILED] nope"])

    with pytest.raises(ImapAuthError):
        await async_fetch_messages(ENTRY_DATA, "INBOX", SINCE)
    mock_imap.logout.assert_called_once()
    mock_imap.protocol.transport.close.assert_called_once()
