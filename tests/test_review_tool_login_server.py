"""The login on a real server: behind a tunnel (decision 10), the event stream, and programs on
this computer (``PortFinder``, the update driver's check) with the right, a wrong or no
password."""

from __future__ import annotations

import http.client
import logging
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import pytest

from review_tool.login import LoginGate
from review_tool.port import PortFinder, ReviewServerRefused
from review_tool.settings import SETTINGS
from tests.review_tool_support import (
    HOST,
    FakeClock,
    build_app,
    new_bus,
    read_event,
    running_server,
    writer_spec,
)
from update_run.server import ReviewServerCheck

PASSWORD = "made-up tunnel password"
PUBLIC = "review.example.test"
FORM = {"content-type": "application/x-www-form-urlencoded"}
TUNNEL = {"host": PUBLIC, "x-forwarded-proto": "https", "origin": f"https://{PUBLIC}",
          "x-forwarded-for": "203.0.113.9"}


def ask(port: int, method: str, path: str, headers: dict[str, str], body: str | None = None
        ) -> http.client.HTTPResponse:
    """One request with exactly these headers (``Host`` included), as a tunnel sends it."""
    connection = http.client.HTTPConnection(HOST, port, timeout=5)
    connection.request(method, path, body=body, headers=headers)
    response = connection.getresponse()
    response.read()
    connection.close()
    return response


def finder(tmp_path: Path) -> PortFinder:
    return PortFinder(HOST, tmp_path, health_timeout_seconds=1.0, search_limit=1,
                      login=SETTINGS.login)


@pytest.fixture
def gate() -> LoginGate:
    return LoginGate(PASSWORD, SETTINGS.login, clock=FakeClock())


def test_behind_a_tunnel_the_login_is_https_and_writes_are_accepted(
    tmp_path: Path, gate: LoginGate, caplog: pytest.LogCaptureFixture
) -> None:
    bus = new_bus()
    app = build_app(tmp_path, bus=bus, specs=(writer_spec(),), login=gate, public_hosts=(PUBLIC,))
    with running_server(app, bus) as port:
        with caplog.at_level(logging.INFO):
            wrong = ask(port, "POST", "/login", TUNNEL | FORM, urlencode({"password": "nope"}))
            logged_in = ask(port, "POST", "/login", TUNNEL | FORM,
                            urlencode({"password": PASSWORD, "next": "/status"}))
        assert wrong.status == 401
        assert "from 203.0.113.9" in caplog.text  # the browser's address, not the tunnel's
        assert (logged_in.status, logged_in.headers["location"]) == (303, "/status")
        cookie = logged_in.headers["set-cookie"]
        assert "Secure" in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie
        session = {"cookie": cookie.split(";")[0]}
        saved = ask(port, "POST", "/api/writer/save", TUNNEL | session)
        assert saved.status == 200
        assert ask(port, "POST", "/api/writer/save", TUNNEL).status == 401  # no cookie
        other_host = TUNNEL | session | {"host": "evil.example", "origin": "https://evil.example"}
        assert ask(port, "POST", "/api/writer/save", other_host).status == 400
        other_origin = TUNNEL | session | {"origin": "https://evil.example"}
        assert ask(port, "POST", "/api/writer/save", other_origin).status == 403


def test_the_event_stream_needs_a_session(tmp_path: Path, gate: LoginGate) -> None:
    bus = new_bus()
    with running_server(build_app(tmp_path, bus=bus, login=gate), bus) as port:
        assert ask(port, "GET", "/api/events", {"host": HOST}).status == 401
        connection = http.client.HTTPConnection(HOST, port, timeout=5)
        connection.request("GET", "/api/events",
                           headers={"cookie": f"{SETTINGS.login.cookie_name}={gate.sessions.start()}"})
        stream = connection.getresponse()
        assert stream.status == 200 and stream.headers["cache-control"] == "no-store"
        assert stream.readline().startswith(b"data: ")
        connection.close()


def test_an_open_event_stream_ends_with_its_session(
    tmp_path: Path, gate: LoginGate, caplog: pytest.LogCaptureFixture
) -> None:
    bus = new_bus()
    session = {"cookie": f"{SETTINGS.login.cookie_name}={gate.sessions.start()}"}
    with running_server(build_app(tmp_path, bus=bus, login=gate), bus) as port:
        connection = http.client.HTTPConnection(HOST, port, timeout=5)
        connection.request("GET", "/api/events", headers=session)
        stream = connection.getresponse()
        assert read_event(stream)["type"] == "hello"
        with caplog.at_level(logging.INFO):
            assert ask(port, "POST", "/api/logout", {"host": HOST} | session).status == 204
            with pytest.raises(EOFError):
                read_event(stream)  # closed at the next keep-alive, not left open
        connection.close()
    assert "Closed /api/events for 127.0.0.1: its session ended" in caplog.text
    assert "Exception in ASGI application" not in caplog.text


# --------------------------------------------------- programs on this computer


def test_port_finder_with_the_right_password_finds_the_server(
    tmp_path: Path, gate: LoginGate, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(SETTINGS.login.password_env, PASSWORD)
    bus = new_bus()
    with running_server(build_app(tmp_path, bus=bus, login=gate), bus) as port:
        decision = finder(tmp_path).find(port)
        assert (decision.port, decision.already_running) == (port, True)
        assert finder(tmp_path).running_port(port) == port
        assert ReviewServerCheck(finder(tmp_path), port=port)() is None


@pytest.mark.parametrize(("password", "says"), [
    ("", "WEBSITE_ADMIN_PASS is not set"),
    ("made-up other password", "WEBSITE_ADMIN_PASS differs from the server's"),
])
def test_port_finder_refused_by_the_server_says_so_and_goes_no_further(
    tmp_path: Path, gate: LoginGate, monkeypatch: pytest.MonkeyPatch, password: str, says: str
) -> None:
    monkeypatch.setenv(SETTINGS.login.password_env, password)
    bus = new_bus()
    with running_server(build_app(tmp_path, bus=bus, login=gate), bus) as port:
        with pytest.raises(ReviewServerRefused, match=says):
            finder(tmp_path).find(port)  # never "free" and never the next port
        with pytest.raises(ReviewServerRefused, match=says):
            finder(tmp_path).running_port(port)  # never "no server running"
        reason = ReviewServerCheck(finder(tmp_path), port=port)()
        assert reason is not None and says in reason  # the update driver: busy


def test_port_finder_against_a_locked_server(
    tmp_path: Path, gate: LoginGate, monkeypatch: pytest.MonkeyPatch
) -> None:
    for _ in range(SETTINGS.login.max_failures):
        gate.attempt(b"made-up wrong", client="test", via="test")
    monkeypatch.setenv(SETTINGS.login.password_env, PASSWORD)
    bus = new_bus()
    with running_server(build_app(tmp_path, bus=bus, login=gate), bus) as port:
        with pytest.raises(ReviewServerRefused, match="locked after too many wrong passwords"):
            finder(tmp_path).find(port)


def test_port_finder_with_a_password_and_a_server_without_login(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(SETTINGS.login.password_env, PASSWORD)
    bus = new_bus()
    with running_server(build_app(tmp_path, bus=bus), bus) as port:
        assert finder(tmp_path).running_port(port) == port


class _Listener(BaseHTTPRequestHandler):
    """Another program on a port of the range: answers 401 like many web servers do."""

    seen_authorization: list[str | None] = []

    def do_GET(self) -> None:  # noqa: N802 - name fixed by http.server
        self.seen_authorization.append(self.headers.get("Authorization"))
        body = b'{"detail": "who are you"}'
        self.send_response(401)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - inherited name
        return


@pytest.fixture
def other_program() -> Iterator[int]:
    server = ThreadingHTTPServer((HOST, 0), _Listener)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_the_password_never_goes_to_another_program(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, other_program: int
) -> None:
    monkeypatch.setenv(SETTINGS.login.password_env, PASSWORD)
    _Listener.seen_authorization.clear()
    assert finder(tmp_path).running_port(other_program) is None  # not ours: no refusal either
    assert _Listener.seen_authorization == [None]
