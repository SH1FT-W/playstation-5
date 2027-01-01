"""Protokoll gegen die nachgebaute PS5: Status, Suche, Aufwecken, Kopplung, Ruhemodus."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest

from custom_components.ps5 import protocol as P

from .fake_ps5 import HOST_ID, PIN, REGIST_KEY, RP_KEY, FakePS5

# Echte UDP/TCP-Sockets auf localhost: die HA-Testumgebung sperrt Sockets beim Testaufbau,
# das Fixture socket_enabled (pytest-socket) hebt die Sperre danach auf. Der Marker
# enable_socket reichte unter Linux (GitHub Actions) nicht, nur unter macOS.
pytestmark = pytest.mark.usefixtures("socket_enabled")


@pytest.fixture
async def ps5(monkeypatch: pytest.MonkeyPatch, socket_enabled: None) -> AsyncIterator[FakePS5]:
    fake = FakePS5()
    await fake.start()
    monkeypatch.setattr(P, "DDP_PORT", fake.ddp_port)
    monkeypatch.setattr(P, "RP_PORT", fake.rp_port)
    yield fake
    await fake.stop()


async def test_status(ps5: FakePS5) -> None:
    status = await P.async_get_status("127.0.0.1")
    assert status is not None and not status.on
    assert (status.host_id, status.mac, status.firmware) == (HOST_ID, "aa:bb:cc:dd:ee:ff", "14.10.00.03")
    ps5.on, ps5.app = True, ("ASTRO BOT", "PPSA01325")
    status = await P.async_get_status("127.0.0.1")
    assert status is not None and status.on and (status.app_name, status.title_id) == ("ASTRO BOT", "PPSA01325")


async def test_no_answer_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(P, "DDP_PORT", 9)  # niemand antwortet
    assert await P.async_get_status("127.0.0.1", seconds=0.2) is None


async def test_wakeup(ps5: FakePS5) -> None:
    await P.async_wakeup("127.0.0.1", REGIST_KEY)
    await P.async_get_status("127.0.0.1")
    assert ps5.on
    assert ps5.woken_with == str(int("abcd1234", 16))


@pytest.mark.parametrize(
    ("digits", "credential"),
    [("abcd1234", "2882343476"), ("01234567", "19088743"), ("1234567", "19088743"), ("00AB", "171"), ("f", "15")],
)
def test_wake_credential(digits: str, credential: str) -> None:
    """The registration key is a number in hex digits, some consoles send it with an odd number of them (#7)."""
    assert P.wake_credential(digits.encode().hex()) == credential


@pytest.mark.parametrize("digits", ["", "xyz12345", "0x123456", "12_34567", " 1234567"])
def test_wake_credential_rejects_other_text(digits: str) -> None:
    """No hex number: an error that does not repeat the key."""
    with pytest.raises(ValueError, match=r"^Registration key is not a hex number$"):
        P.wake_credential(digits.encode().hex())


async def test_register(ps5: FakePS5) -> None:
    reg = await P.async_register("127.0.0.1", "1234567890123456789", PIN)
    assert (reg.regist_key, reg.rp_key, reg.nickname) == (REGIST_KEY, RP_KEY, "PS5-Test")


async def test_register_not_in_link_mode(ps5: FakePS5) -> None:
    ps5.linking = False
    with pytest.raises(P.PS5Error):
        await P.async_register("127.0.0.1", "1234567890123456789", PIN, seconds=0.3)


async def test_standby(ps5: FakePS5) -> None:
    ps5.on = True
    await P.async_standby("127.0.0.1", REGIST_KEY, RP_KEY)
    assert ps5.standby_received


async def test_standby_unknown_key(ps5: FakePS5) -> None:
    with pytest.raises(P.PS5AuthError):
        await P.async_standby("127.0.0.1", "3030303030303030", RP_KEY)


def test_account_id() -> None:
    assert P.account_id_b64("1234567890123456789") == P.account_id_b64(P.account_id_b64("1234567890123456789"))
    with pytest.raises(ValueError, match="account ID"):
        P.account_id_b64("keine-id")


def test_parse_ddp_ignores_others() -> None:
    assert P.parse_ddp(b"SRCH * HTTP/1.1\n") is None
    assert P.parse_ddp(b"HTTP/1.1 200 Ok\nhost-type:PS4\nhost-id:AA\n") is None
    assert P.parse_ddp(b"\xff\xfe") is None


async def test_standby_busy_is_not_auth(ps5: FakePS5) -> None:
    ps5.busy = True
    with pytest.raises(P.PS5BusyError):
        await P.async_standby("127.0.0.1", REGIST_KEY, RP_KEY)


async def test_read_head_rejects_garbage() -> None:
    """Kein HTTP (Statuscode keine Zahl) oder endloser Kopf → PS5Error statt ValueError/LimitOverrunError."""
    reader = asyncio.StreamReader()
    reader.feed_data(b"HTTP/1.1 abc Unsinn\r\n\r\n")
    with pytest.raises(P.PS5Error, match="unreadable"):
        await P._read_head(reader, 1)
    reader = asyncio.StreamReader(limit=32)
    reader.feed_data(b"x" * 100)
    with pytest.raises(P.PS5Error, match="too long"):
        await P._read_head(reader, 1)
    reader = asyncio.StreamReader()
    reader.feed_data(b"HTTP/1.1 200 Ok\r\nRP-Nonce: abc\r\n\r\n")
    assert await P._read_head(reader, 1) == (200, {"rp-nonce": "abc"})


async def test_host_name_resolved_off_the_event_loop(ps5: FakePS5, monkeypatch: pytest.MonkeyPatch) -> None:
    """A host name (instead of an IP) is resolved without blocking the event loop.

    A UDP socket resolves a name passed to sendto with a blocking DNS lookup in the calling thread, here the event
    loop, every 5 s. The name must reach the socket as an address already.
    """
    import socket

    sent_to: list[str] = []
    original = socket.socket.sendto

    def spy(sock: socket.socket, data: bytes, *args: object) -> int:
        sent_to.append(str(args[-1][0]))  # type: ignore[index]
        return original(sock, data, *args)  # type: ignore[call-overload,no-any-return]

    monkeypatch.setattr(socket.socket, "sendto", spy)
    status = await P.async_get_status("localhost")
    assert status is not None and status.host_id == HOST_ID
    await P.async_wakeup("localhost", REGIST_KEY)
    reg = await P.async_register("localhost", "1234567890123456789", PIN)
    assert reg.regist_key == REGIST_KEY
    assert sent_to and set(sent_to) == {"127.0.0.1"}


async def test_host_name_with_ipv6_first_connects_over_ipv4(ps5: FakePS5, monkeypatch: pytest.MonkeyPatch) -> None:
    """Pairing over TCP uses the IPv4 address of a host name, like the UDP status query.

    Resolvers often list an IPv6 address first (CI: localhost -> ::1); the console speaks IPv4 only.
    """
    import socket

    loop = asyncio.get_running_loop()
    real = loop.getaddrinfo

    async def ipv6_first(host: str, port: object, *, family: int = 0, **kwargs: object) -> list:  # type: ignore[type-arg]
        infos = await real(host, port, family=family, **kwargs)  # type: ignore[arg-type]
        if family == socket.AF_INET:
            return infos
        return [(socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("::1", port, 0, 0)), *infos]

    monkeypatch.setattr(loop, "getaddrinfo", ipv6_first)
    reg = await P.async_register("localhost", "1234567890123456789", PIN)
    assert reg.regist_key == REGIST_KEY


async def test_unknown_host_name_is_no_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    """A name that does not resolve counts as a console that does not answer, not as an error."""
    import socket

    async def fail(*args: object, **kwargs: object) -> object:
        raise socket.gaierror(socket.EAI_NONAME, "unknown")

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", fail)
    assert await P.async_get_status("ps5.invalid", seconds=0.2) is None
    await P.async_wakeup("ps5.invalid", REGIST_KEY)  # nothing to wake, no exception
    with pytest.raises(P.PS5Error):
        await P.async_register("ps5.invalid", "1234567890123456789", PIN, seconds=0.2)


@pytest.mark.parametrize(
    ("fault", "message"),
    [
        ("init-reset", "session request: ECONNRESET"),
        ("init-hang", "session request: no answer in time"),
        ("ctrl-reset", "control connection: ECONNRESET"),
        ("ctrl-hang", "control connection: no answer in time"),
        ("ctrl-close", "control connection: the PS5 closed the connection"),
        ("ctrl-80108bff", "control connection: refused (HTTP 403 80108bff)"),
    ],
)
async def test_standby_error_names_the_step(ps5: FakePS5, fault: str, message: str) -> None:
    """#6: a failed rest mode command says at which step and why, and none of these asks to link again."""
    ps5.on, ps5.fault = True, fault
    with pytest.raises(P.PS5Error) as err:
        await P.async_standby("127.0.0.1", REGIST_KEY, RP_KEY, seconds=0.2)
    assert str(err.value) == message
    assert not isinstance(err.value, P.PS5AuthError)
    assert ps5.on


async def test_standby_unreachable_does_not_name_the_address(monkeypatch: pytest.MonkeyPatch) -> None:
    """asyncio writes the address into connect errors: it must not end up in logs people post."""
    monkeypatch.setattr(P, "RP_PORT", 9)
    with pytest.raises(P.PS5Error) as err:
        await P.async_standby("127.0.0.1", REGIST_KEY, RP_KEY, seconds=0.5)
    assert str(err.value) == "session request: ECONNREFUSED"


async def test_control_busy_is_not_auth(ps5: FakePS5) -> None:
    ps5.fault = "ctrl-80108b10"
    with pytest.raises(P.PS5BusyError):
        await P.async_standby("127.0.0.1", REGIST_KEY, RP_KEY)


async def test_standby_waits_until_control_is_ready(ps5: FakePS5) -> None:
    """#6: some consoles reset a control connection that comes right after the session request."""
    ps5.on, ps5.control_ready_after = True, 0.03
    await P.async_standby("127.0.0.1", REGIST_KEY, RP_KEY)
    assert ps5.standby_received


async def test_standby_repeats_the_control_connection(ps5: FakePS5) -> None:
    """#6: still not ready after the first pause: connect again with the same nonce, no second session request."""
    ps5.on, ps5.control_ready_after = True, 0.2
    await P.async_standby("127.0.0.1", REGIST_KEY, RP_KEY)
    assert ps5.standby_received
    assert ps5.control_attempts == 2


@pytest.mark.parametrize("message", [None, P.MSG_LOGIN_PIN_REQUEST])
async def test_standby_without_session_id(ps5: FakePS5, message: int | None) -> None:
    """#6: a console that wants a login first (or shows the power loss dialog) sends no session ID."""
    ps5.on, ps5.session_message = True, message
    await P.async_standby("127.0.0.1", REGIST_KEY, RP_KEY, seconds=0.3)
    assert ps5.standby_received
