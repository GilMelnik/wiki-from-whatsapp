"""The login in front of the review site, through the app (made-up passwords, fake clock)."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from starlette.middleware import Middleware
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send
from starlette.websockets import WebSocketDisconnect

from review_tool.artifacts import GRAPH
from review_tool.login import LoginGate, local_path
from review_tool.settings import SETTINGS, LoginSettings
from review_tool.toolset import TOOL_SPECS
from tests.review_tool_support import BASE_URL, FakeClock, build_app, writer_spec
from utils.config import DATA_DIR

PASSWORD = "made-up correct horse"
WRONG = "made-up wrong guess"
COOKIE = SETTINGS.login.cookie_name
WINDOW = SETTINGS.login.window_seconds
MAX_FAILURES = SETTINGS.login.max_failures
SAFETY_HEADERS = {
    "x-robots-tag": "noindex, nofollow",
    "referrer-policy": "no-referrer",
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
}


class Reached:
    """Innermost middleware (inside WriteGuard, just before the routes): records what got in."""

    def __init__(self, app: ASGIApp, *, record: list[tuple[str, str]]) -> None:
        self._app = app
        self._record = record

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            self._record.append((scope["method"], scope["path"]))
        await self._app(scope, receive, send)


def build_dist(root: Path) -> None:
    (root / "dist" / "assets").mkdir(parents=True)
    (root / "dist" / "index.html").write_text("<html>review shell</html>", encoding="utf-8")
    (root / "dist" / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def gate(clock: FakeClock) -> LoginGate:
    return LoginGate(PASSWORD, SETTINGS.login, clock=clock)


def client_for(root: Path, gate: LoginGate | None, *, base_url: str = BASE_URL,
               **options: Any) -> TestClient:
    build_dist(root)
    return TestClient(build_app(root, login=gate, **options), base_url=base_url,
                      follow_redirects=False)


def log_in(client: TestClient, password: str = PASSWORD, next_path: str | None = None
           ) -> httpx.Response:
    form = {"password": password} if next_path is None else {"password": password, "next": next_path}
    return client.post("/login", data=form)


def filled(path: str) -> str:
    """``path`` with every parameter filled in."""
    return re.sub(r"\{[^}]+\}", "x", path)


# ------------------------------------------------------- nothing without a session


def every_route(app: FastAPI) -> list[tuple[str, set[str]]]:
    """``(path, methods)`` of every route of the built app. FastAPI keeps an included
    router's routes behind its ``effective_route_contexts``; any other kind of route fails."""
    found: list[tuple[str, set[str]]] = []
    for route in app.routes:
        if hasattr(route, "effective_route_contexts"):
            for context in route.effective_route_contexts():
                assert isinstance(context.original_route, APIRoute), context.original_route
                found.append((context.path, context.original_route.methods))
        else:
            assert isinstance(route, (APIRoute, Route)), route
            found.append((route.path, route.methods))
    return found


def every_request(app: FastAPI) -> list[tuple[str, str]]:
    """Every route of the built app with each method it allows, plus a file of the web app
    and unknown paths."""
    routes = every_route(app)
    assert set(app.openapi()["paths"]) <= {path for path, _ in routes}
    requests = [(method, filled(path)) for path, methods in routes for method in sorted(methods)]
    extras = [("GET", "/"), ("GET", "/assets/app.js"), ("GET", "/no/such/page"),
              ("GET", "/api/nope"), ("POST", "/api/nope"), ("DELETE", "/status"),
              ("GET", "/api"), ("HEAD", "/plan")]
    return requests + extras


def test_every_route_is_refused_without_a_session_and_no_handler_runs(
    tmp_path: Path, gate: LoginGate
) -> None:
    build_dist(tmp_path)
    app = build_app(tmp_path, specs=TOOL_SPECS, graph=GRAPH, data_dir=DATA_DIR, login=gate)
    reached: list[tuple[str, str]] = []
    app.user_middleware.append(Middleware(Reached, record=reached))
    client = TestClient(app, base_url=BASE_URL, follow_redirects=False)
    requests = every_request(app)
    paths = {path for _, path in requests}
    assert {"/api/health", "/api/events", "/api/openapi.json", "/api/session", "/api/logout",
            "/api/jobs/x/cancel", "/x"} <= paths
    assert {spec.name for spec in TOOL_SPECS} <= {path.split("/")[2] for path in paths
                                                   if path.startswith("/api/")}
    for method, path in requests:
        response = client.request(method, path)
        if path == "/api" or path.startswith("/api/"):
            assert response.status_code == 401, (method, path)
            assert method == "HEAD" or response.json()["app"] == "review_tool", (method, path)
        elif method in ("GET", "HEAD"):
            assert response.status_code == 303, (method, path)
            assert response.headers["location"].startswith("/login?next="), (method, path)
        else:
            assert response.status_code == 401, (method, path)
        assert "set-cookie" not in response.headers
    assert reached == []  # not one request got past the login
    client.cookies.set(COOKIE, gate.sessions.start())
    assert client.get("/api/health").status_code == 200
    assert reached == [("GET", "/api/health")]


def test_a_websocket_is_closed(tmp_path: Path, gate: LoginGate) -> None:
    with pytest.raises(WebSocketDisconnect), client_for(tmp_path, gate).websocket_connect("/api/events"):
        pass


def test_login_off_is_the_site_as_before(tmp_path: Path) -> None:
    client = client_for(tmp_path, None)
    assert client.get("/api/session").json() == {"login": False}
    assert client.get("/api/health").status_code == 200
    assert client.get("/login").text == "<html>review shell</html>"  # no login page at all
    assert client.post("/api/logout").status_code == 405
    assert "x-frame-options" not in client.get("/").headers


# ------------------------------------------------------------- logging in


def test_a_page_without_a_session_goes_to_the_login_page_and_back(
    tmp_path: Path, gate: LoginGate, caplog: pytest.LogCaptureFixture
) -> None:
    client = client_for(tmp_path, gate)
    redirect = client.get("/plan?page=a b")
    assert redirect.status_code == 303
    assert redirect.headers["location"] == "/login?next=%2Fplan%3Fpage%3Da%2520b"
    page = client.get(redirect.headers["location"])
    assert page.status_code == 200 and "<script" not in page.text and 'type="password"' in page.text
    assert 'name="next" value="/plan?page=a%20b"' in page.text
    assert "prefers-color-scheme: dark" in page.text
    # A form's POST under "no-referrer" carries "Origin: null", which OriginGuard refuses.
    assert '<meta name="referrer" content="same-origin">' in page.text
    with caplog.at_level(logging.INFO):
        response = log_in(client, next_path="/plan?page=a%20b")
    assert (response.status_code, response.headers["location"]) == (303, "/plan?page=a%20b")
    assert client.get("/plan").text == "<html>review shell</html>"
    assert client.get("/api/session").json() == {"login": True}
    assert "Login from testclient" in caplog.text
    token = client.cookies[COOKIE]
    assert PASSWORD not in caplog.text and token not in caplog.text


def test_a_wrong_password_shows_the_page_again(
    tmp_path: Path, gate: LoginGate, caplog: pytest.LogCaptureFixture
) -> None:
    client = client_for(tmp_path, gate)
    response = log_in(client, WRONG, next_path="/plan")
    assert response.status_code == 401 and "Wrong password." in response.text
    assert 'name="next" value="/plan"' in response.text
    assert "set-cookie" not in response.headers and COOKIE not in client.cookies
    assert client.get("/api/health").status_code == 401
    assert "Wrong password (form, from testclient)" in caplog.text and WRONG not in caplog.text
    ours = [record for record in caplog.records if record.name.startswith("review_tool")]
    assert [record.levelname for record in ours] == ["WARNING"]


def test_the_page_escapes_what_it_is_given(tmp_path: Path, gate: LoginGate) -> None:
    page = client_for(tmp_path, gate).get("/login", params={"next": '/a"><b>x'})
    assert 'value="/a&quot;&gt;&lt;b&gt;x"' in page.text and "<b>x" not in page.text


@pytest.mark.parametrize("candidate", [
    None, "", "plan", "//evil.example/x", "/\\evil.example", "\\\\evil.example",
    "https://evil.example/", "javascript:alert(1)", "/\t/evil.example", "/\n/evil.example",
    "/plan\r\nSet-Cookie: x=1",
])
def test_a_next_that_is_not_a_local_path_becomes_home(candidate: str | None) -> None:
    assert local_path(candidate) == "/"


@pytest.mark.parametrize("candidate", ["/", "/plan", "/plan?x=1&y=//z", "/a:b", "/pii#c-1"])
def test_a_local_next_is_kept(candidate: str) -> None:
    assert local_path(candidate) == candidate


def test_a_refused_next_logs_in_to_home(tmp_path: Path, gate: LoginGate) -> None:
    client = client_for(tmp_path, gate)
    for refused in ("//evil.example", "https://evil.example", "/\\evil.example"):
        response = log_in(client, next_path=refused)
        assert (response.status_code, response.headers["location"]) == (303, "/")


@pytest.mark.parametrize(("content", "content_type", "status"), [
    (b'{"password": "x"}', "application/json", 415),
    (b"password=" + b"a" * SETTINGS.login.max_form_bytes, "application/x-www-form-urlencoded", 413),
    (b"password=%ff", "application/x-www-form-urlencoded", 400),
])
def test_an_unreadable_form_is_refused_and_not_counted(
    tmp_path: Path, gate: LoginGate, content: bytes, content_type: str, status: int
) -> None:
    client = client_for(tmp_path, gate)
    for _ in range(MAX_FAILURES):
        response = client.post("/login", content=content, headers={"content-type": content_type})
        assert response.status_code == status
    assert log_in(client).status_code == 303  # none of them counted as a wrong password


# ------------------------------------------------------------- the cookie


def test_the_cookie_over_http(tmp_path: Path, gate: LoginGate) -> None:
    cookie = log_in(client_for(tmp_path, gate)).headers["set-cookie"]
    attributes = {part.strip().split("=")[0].lower() for part in cookie.split(";")[1:]}
    assert attributes == {"httponly", "max-age", "path", "samesite"}
    assert f"Max-Age={30 * 24 * 60 * 60}" in cookie and "Path=/" in cookie
    assert "SameSite=lax" in cookie


def test_the_cookie_over_https_is_secure(tmp_path: Path, gate: LoginGate) -> None:
    client = client_for(tmp_path, gate, base_url="https://127.0.0.1")
    cookie = log_in(client).headers["set-cookie"]
    assert "Secure" in cookie and "HttpOnly" in cookie
    cleared = client.post("/api/logout").headers["set-cookie"]
    assert "Secure" in cleared and "Max-Age=0" in cleared


def test_an_expired_session_is_refused(tmp_path: Path, gate: LoginGate, clock: FakeClock) -> None:
    client = client_for(tmp_path, gate)
    log_in(client)
    clock.now += gate.session_seconds - 1
    assert client.get("/api/health").status_code == 200
    clock.now += 1
    assert client.get("/api/health").status_code == 401
    assert client.get("/plan").status_code == 303


def test_a_made_up_cookie_is_refused(tmp_path: Path, gate: LoginGate) -> None:
    client = client_for(tmp_path, gate)
    client.cookies.set(COOKIE, "made-up-token")
    assert client.get("/api/health").status_code == 401


def test_logout_ends_the_session_and_clears_the_cookie(
    tmp_path: Path, gate: LoginGate, caplog: pytest.LogCaptureFixture
) -> None:
    client = client_for(tmp_path, gate)
    log_in(client)
    token = client.cookies[COOKIE]
    with caplog.at_level(logging.INFO):
        response = client.post("/api/logout")
    assert response.status_code == 204
    assert "Max-Age=0" in response.headers["set-cookie"]
    assert "Logout from testclient" in caplog.text and token not in caplog.text
    client.cookies.set(COOKIE, token)  # the old token is worth nothing now
    assert client.get("/api/health").status_code == 401


# ---------------------------------------------------------------- guessing


def test_the_counter_locks_out_even_the_right_password_until_the_window_passes(
    tmp_path: Path, gate: LoginGate, clock: FakeClock, caplog: pytest.LogCaptureFixture
) -> None:
    client = client_for(tmp_path, gate)
    started = clock.now
    for _ in range(MAX_FAILURES):
        assert log_in(client, WRONG).status_code == 401
        clock.now += 10
    assert "Login locked" in caplog.text
    locked = log_in(client)  # the right password, refused unchecked
    assert locked.status_code == 429 and COOKIE not in client.cookies
    assert locked.headers["retry-after"] == str(int(started + WINDOW - clock.now))
    assert "Too many wrong passwords. Try again in 15 minutes." in locked.text
    for _ in range(20):  # refused attempts do not extend the lock
        assert log_in(client, WRONG).status_code == 429
    clock.now = started + WINDOW - 1
    assert log_in(client).status_code == 429
    clock.now = started + WINDOW  # the oldest failure left the window: one attempt is free
    assert log_in(client, WRONG).status_code == 401
    assert log_in(client).status_code == 429  # full again, until the next oldest leaves
    clock.now = started + WINDOW + 10
    assert log_in(client).status_code == 303
    assert PASSWORD not in caplog.text and WRONG not in caplog.text


def test_one_counter_for_every_client(tmp_path: Path, gate: LoginGate) -> None:
    for index in range(MAX_FAILURES):
        client = client_for(tmp_path / str(index), gate)
        headers = {"x-forwarded-for": f"203.0.113.{index}"}  # untrusted: changes nothing
        assert client.post("/login", data={"password": WRONG}, headers=headers).status_code == 401
    assert log_in(client_for(tmp_path / "last", gate)).status_code == 429


# ------------------------------------------------------------ Bearer route


def test_bearer_password_is_accepted_like_a_session(tmp_path: Path, gate: LoginGate) -> None:
    client = client_for(tmp_path, gate)
    answer = client.get("/api/health", headers={"authorization": f"Bearer {PASSWORD}"})
    assert answer.status_code == 200 and answer.json()["app"] == "review_tool"
    assert "set-cookie" not in answer.headers
    wrong = client.get("/api/health", headers={"authorization": f"Bearer {WRONG}"})
    assert wrong.status_code == 401 and wrong.json()["app"] == "review_tool"
    basic = client.get("/api/health", headers={"authorization": f"Basic {PASSWORD}"})
    assert basic.status_code == 401


def test_bearer_shares_the_counter(tmp_path: Path, gate: LoginGate, clock: FakeClock) -> None:
    client = client_for(tmp_path, gate)
    for _ in range(MAX_FAILURES - 1):
        log_in(client, WRONG)
    client.get("/api/health", headers={"authorization": f"Bearer {WRONG}"})
    locked = client.get("/api/health", headers={"authorization": f"Bearer {PASSWORD}"})
    assert (locked.status_code, locked.json()["app"]) == (429, "review_tool")
    assert locked.headers["retry-after"] == str(int(WINDOW))
    assert log_in(client).status_code == 429
    clock.now += WINDOW
    assert client.get("/api/health", headers={"authorization": f"Bearer {PASSWORD}"}).status_code == 200


def test_a_non_ascii_password_works_as_form_and_bearer(tmp_path: Path, clock: FakeClock) -> None:
    password = "סיסמה-made-up"
    client = client_for(tmp_path, LoginGate(password, SETTINGS.login, clock=clock))
    bearer = b"Bearer " + password.encode("utf-8")
    assert client.get("/api/health", headers=[(b"authorization", bearer)]).status_code == 200
    assert log_in(client, password).status_code == 303


# ----------------------------------------------------------------- headers


def test_every_answer_carries_the_safety_headers(tmp_path: Path, gate: LoginGate) -> None:
    client = client_for(tmp_path, gate)
    answers = {
        "login page": (client.get("/login"), "no-store"),
        "redirect": (client.get("/plan"), "no-store"),
        "api refusal": (client.get("/api/health"), "no-store"),
    }
    log_in(client)
    answers |= {
        "web app page": (client.get("/plan"), "private, no-cache"),
        "web app file": (client.get("/assets/app.js"), "private, no-cache"),
        "missing file": (client.get("/assets/gone.js"), "no-store"),
        "api": (client.get("/api/health"), "no-store"),
    }
    for name, (response, cache) in answers.items():
        assert response.headers["cache-control"] == cache, name
        for header, value in SAFETY_HEADERS.items():
            assert response.headers[header] == value, (name, header)
    policy = answers["login page"][0].headers["content-security-policy"]
    assert "default-src 'none'" in policy and "form-action 'self'" in policy


# ------------------------------------------------------------ public names


def test_a_public_name_is_accepted_and_others_are_refused(tmp_path: Path, gate: LoginGate) -> None:
    for bind_host in ("127.0.0.1", "0.0.0.0"):
        client = client_for(tmp_path / bind_host, gate, bind_host=bind_host,
                            public_hosts=("review.example.test",))
        assert client.get("/login", headers={"host": "review.example.test"}).status_code == 200
        assert client.get("/login", headers={"host": "localhost:8780"}).status_code == 200
        assert client.get("/login", headers={"host": "my-laptop.lan:8780"}).status_code == 400
        assert client.get("/login", headers={"host": "evil.example"}).status_code == 400


def test_a_public_name_without_a_login_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="without a login"):
        build_app(tmp_path, public_hosts=("review.example.test",))


def test_the_settings_need_a_whole_login_section() -> None:
    raw = {"password_env": "X", "cookie_name": "c", "session_days": 1, "max_failures": 1,
           "window_seconds": 1}
    with pytest.raises(KeyError, match="'review.login' is missing the key 'max_form_bytes'"):
        LoginSettings.from_config(raw)


def test_writes_with_a_session_still_meet_the_write_guard(tmp_path: Path, gate: LoginGate) -> None:
    client = client_for(tmp_path, gate, specs=(writer_spec(),))
    assert client.post("/api/writer/save").status_code == 401
    log_in(client)
    assert client.post("/api/writer/save").json() == {"saved": "yes"}
