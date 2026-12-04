"""Tests for the async IMAP helpers."""
from __future__ import annotations

import asyncio
from datetime import date
import gc
import logging
import re
import socket
import time
from unittest.mock import ANY, MagicMock, patch

from aioimaplib import AUTH, AioImapException, CommandTimeout, Response
import pytest

from custom_components.tracking_numbers.imap import (
    ImapAuthError,
    ImapError,
    async_fetch_messages,
    encode_folder,
    message_set,
    quote,
    search_date,
)

from .conftest import ENTRY_DATA, UPS_EMAIL, make_email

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


@pytest.mark.parametrize(
    ("value", "quoted"),
    [
        ("user@example.com", '"user@example.com"'),
        ("DOMAIN\\user", '"DOMAIN\\\\user"'),
        ('a "b" (c) %', '"a \\"b\\" (c) %"'),
    ],
)
def test_quote(value: str, quoted: str) -> None:
    """Backslashes and double quotes are escaped inside the quotes."""
    assert quote(value) == quoted


@pytest.mark.parametrize(
    ("uids", "expected"),
    [
        ([7], "7"),
        ([1, 2, 3], "1:3"),
        ([1, 2, 3, 7, 9, 10], "1:3,7,9:10"),
        ([4, 6, 8], "4,6,8"),
    ],
)
def test_message_set(uids: list[int], expected: str) -> None:
    """Runs of UIDs collapse to ranges."""
    assert message_set(uids) == expected


def test_search_date_ignores_locale() -> None:
    """Month names are always English, strftime's %b isn't."""
    assert search_date(SINCE) == "03-Nov-2026"
    assert search_date(date(2027, 1, 9)) == "09-Jan-2027"


async def test_fetch_messages(mock_imap: MagicMock) -> None:
    """UID SEARCH SINCE without a charset, then one UID FETCH of BODY.PEEK[]."""
    messages = await async_fetch_messages(ENTRY_DATA, "INBOX", SINCE)

    assert messages == [UPS_EMAIL]
    mock_imap.ssl_cls.assert_called_once_with(
        "imap.example.com", 993, timeout=10, ssl_context=ANY
    )
    mock_imap.login.assert_called_once_with('"user@example.com"', "hunter2")
    mock_imap.uid_search.assert_called_once_with("SINCE 03-Nov-2026", charset=None)
    mock_imap.uid.assert_called_once_with("fetch", "1", "(BODY.PEEK[])")
    mock_imap.logout.assert_called_once()


@pytest.mark.parametrize("imap_messages", [[UPS_EMAIL] * 250])
async def test_fetch_in_batches(mock_imap: MagicMock) -> None:
    """Big folders are fetched 100 UIDs at a time, runs sent as ranges."""
    uids = [uid for uid in range(1, 251) if uid != 150]

    async def uid_search(*criteria: str, charset: str | None = None) -> Response:
        return Response(
            "OK", [" ".join(map(str, reversed(uids))).encode(), b"SEARCH completed"]
        )

    mock_imap.uid_search.side_effect = uid_search

    messages = await async_fetch_messages(ENTRY_DATA, "INBOX", SINCE)

    assert len(messages) == 249
    assert [call.args[1] for call in mock_imap.uid.call_args_list] == [
        "1:100",
        "101:149,151:201",
        "202:250",
    ]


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

    mock_imap.plain_cls.assert_called_once_with("imap.example.com", 993, timeout=10)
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
        (CommandTimeout(MagicMock()), "^Timed out fetching email$"),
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


@pytest.mark.parametrize(
    ("result", "text", "error"),
    [
        ("NO", b"[AUTHENTICATIONFAILED] Invalid credentials", ImapAuthError),
        ("NO", b"[AUTHORIZATIONFAILED] Not allowed", ImapAuthError),
        ("NO", b"[EXPIRED] Password expired", ImapAuthError),
        ("NO", b"[ALERT] Application-specific password required", ImapAuthError),
        ("NO", b"LOGIN failed.", ImapAuthError),
        ("NO", b"[UNAVAILABLE] Temporary System Problem", ImapError),
        ("NO", b"[INUSE] Mailbox in use", ImapError),
        ("NO", b"[LIMIT] Too many connections", ImapError),
        ("NO", b"[CONTACTADMIN] Call us", ImapError),
        ("BAD", b"Invalid arguments", ImapError),
    ],
)
async def test_login_errors(
    mock_imap: MagicMock, result: str, text: bytes, error: type[Exception]
) -> None:
    """Only a refused password is an auth error, a server that's busy or down isn't."""

    async def login(user: str, password: str) -> Response:
        return Response(result, [text])

    mock_imap.login.side_effect = login

    with pytest.raises(error) as err:
        await async_fetch_messages(ENTRY_DATA, "INBOX", SINCE)
    assert err.type is error
    assert text.decode() in str(err.value)
    mock_imap.select.assert_not_called()


class FakeImapServer:
    """Just enough of an IMAP server to run a real aioimaplib client against.

    Replies go out in small chunks so literals and lines get split across reads,
    with unsolicited EXISTS and FLAGS-only FETCH lines in the FETCH response.
    """

    def __init__(self, messages: list[bytes]) -> None:
        self.messages = messages
        self.commands: list[str] = []
        self.sent: list[bytes] = []

    async def handle(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        await self.send(writer, b"* OK fake IMAP ready\r\n")
        while line := await reader.readline():
            tag, _, command = line.decode().rstrip("\r\n").partition(" ")
            self.commands.append(command)
            name = command.split(" ")[0].upper()
            if command.upper().startswith("UID FETCH"):
                await self.send(writer, self.fetch(tag, command.split(" ")[2]))
            elif command.upper().startswith("UID SEARCH"):
                uids = " ".join(str(uid) for uid in range(1, len(self.messages) + 1))
                reply = f"* SEARCH {uids}\r\n{tag} OK SEARCH completed\r\n"
                await self.send(writer, reply.encode())
            elif name == "SELECT":
                reply = (
                    f"* {len(self.messages)} EXISTS\r\n* FLAGS (\\Seen)\r\n"
                    f"{tag} OK [READ-WRITE] SELECT completed\r\n"
                )
                await self.send(writer, reply.encode())
            elif name == "CAPABILITY":
                reply = f"* CAPABILITY IMAP4rev1\r\n{tag} OK done\r\n"
                await self.send(writer, reply.encode())
            elif name == "LOGOUT":
                await self.send(writer, f"* BYE\r\n{tag} OK bye\r\n".encode())
                break
            else:
                await self.send(writer, f"{tag} OK done\r\n".encode())
        writer.close()
        await writer.wait_closed()

    def fetch(self, tag: str, message_set: str) -> bytes:
        reply = b""
        for part in message_set.split(","):
            first, _, last = part.partition(":")
            for uid in range(int(first), int(last or first) + 1):
                # A body that looks like the end of the response
                raw = self.messages[uid - 1].replace(b"TAG", tag.encode())
                self.sent.append(raw)
                reply += f"* {uid} FETCH (UID {uid} BODY[] {{{len(raw)}}}\r\n".encode()
                reply += raw + b")\r\n"
                if uid == 1:
                    reply += b"* 9 EXISTS\r\n* 2 FETCH (FLAGS (\\Seen))\r\n"
        return reply + f"{tag} OK FETCH completed\r\n".encode()

    async def send(self, writer: asyncio.StreamWriter, data: bytes) -> None:
        for start in range(0, len(data), 61):
            writer.write(data[start : start + 61])
            await writer.drain()


@pytest.mark.usefixtures("socket_enabled")
async def test_fetch_over_the_wire() -> None:
    """The real aioimaplib client against a fake server, no mocks."""
    trap = make_email(
        "Shop <orders@shop.example>",
        "Order (1)",
        "<p>Order (shipped)</p>\r\nTAG OK FETCH completed\r\n)",
    )
    fake = FakeImapServer([UPS_EMAIL, trap, UPS_EMAIL])
    server = await asyncio.start_server(fake.handle, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    data = {
        **ENTRY_DATA,
        "email": 'DOMAIN\\us"er',
        "imap_server": "127.0.0.1",
        "imap_port": port,
        "use_ssl": False,
    }

    async with server:
        messages = await async_fetch_messages(data, "Envoyés", SINCE)

    assert messages == fake.sent
    assert len(messages) == 3
    assert re.search(rb"[A-Z]+\d+ OK FETCH completed", messages[1])
    assert fake.commands[1:] == [
        'LOGIN "DOMAIN\\\\us\\"er" "hunter2"',
        'SELECT "Envoy&AOk-s"',
        "UID SEARCH SINCE 03-Nov-2026",
        "UID FETCH 1:3 (BODY.PEEK[])",
        "LOGOUT",
    ]


def _plain(port: int) -> dict[str, object]:
    """Entry data for a plain IMAP server on localhost."""
    return {**ENTRY_DATA, "imap_server": "127.0.0.1", "imap_port": port, "use_ssl": False}


def _assert_task_exceptions_retrieved(caplog: pytest.LogCaptureFixture) -> None:
    """asyncio logs a task's exception when it's garbage collected unretrieved."""
    gc.collect()
    assert "exception was never retrieved" not in caplog.text


@pytest.mark.usefixtures("socket_enabled")
async def test_connection_refused(caplog: pytest.LogCaptureFixture) -> None:
    """A refused connection fails right away with the real error, not a timeout."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    caplog.set_level(logging.ERROR, logger="asyncio")

    start = time.monotonic()
    with (
        patch("custom_components.tracking_numbers.imap.IMAP_CONNECTION_TIMEOUT", 5),
        pytest.raises(ImapError) as err,
    ):
        await async_fetch_messages(_plain(port), "INBOX", SINCE)

    assert time.monotonic() - start < 2
    assert "Timed out" not in str(err.value)
    assert isinstance(err.value.__cause__, ConnectionRefusedError)
    del err
    _assert_task_exceptions_retrieved(caplog)


@pytest.mark.usefixtures("socket_enabled")
async def test_server_never_says_hello(caplog: pytest.LogCaptureFixture) -> None:
    """A server that accepts but never greets times out and the socket is closed."""
    closed = asyncio.Event()

    async def silent(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        await reader.read()
        closed.set()
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_server(silent, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    caplog.set_level(logging.ERROR, logger="asyncio")

    async with server:
        with (
            patch("custom_components.tracking_numbers.imap.IMAP_CONNECTION_TIMEOUT", 0.2),
            pytest.raises(ImapError, match=f"Timed out talking to 127.0.0.1:{port}"),
        ):
            await async_fetch_messages(_plain(port), "INBOX", SINCE)
        await asyncio.wait_for(closed.wait(), 2)

    _assert_task_exceptions_retrieved(caplog)
