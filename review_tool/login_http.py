"""The login in front of the whole review site: one ASGI middleware, the login page, logout.

On when ``review.login.password_env`` names a non-empty environment variable (a
``review_tool.login.LoginGate`` exists); off otherwise, and then the site is as without it.
``LoginGuard`` sits inside ``OriginGuard`` (a cross-site request is refused first) and outside
``WriteGuard`` and every route, so a tool added later is covered without code of its own.

Answered by the middleware itself, the only two answers without a session:

- ``GET  /login``  the login page (one self-contained HTML answer: no script, no file of the
                   web app, no outside resource)
- ``POST /login``  form ``password``, ``next``: right -> 303 to ``next`` (a local path, else
                   ``/``) with the session cookie; wrong -> the page again, 401; locked -> the
                   page saying how long, 429 with ``Retry-After``; an unreadable form -> 400,
                   413 or 415

Every other request needs the session cookie or ``Authorization: Bearer <password>`` (programs
on this computer, ``review_tool.port.PortFinder``; under the same counter: wrong -> 401,
locked -> 429 with ``Retry-After``, both ``{"detail", "app"}``). Without either: a path under
``/api`` gets 401 ``{"detail", "app"}``, any other GET or HEAD a 303 to
``/login?next=<path and query>``, any other method 401. A WebSocket is closed (the server
runs without them). An answer still streaming (the event stream) ends at its next chunk once
its session has ended (logout or expiry).

Routes behind the login (``LoginApi``, mounted under ``/api`` by ``review_tool.app``):

- ``GET  /session``  ``{"login": true|false}``: whether this server asks for a login
- ``POST /logout``   ends the session and clears the cookie (204); only with the login on

Every response while the login is on carries ``X-Robots-Tag``, ``Referrer-Policy``,
``X-Content-Type-Options``, ``X-Frame-Options`` and a ``Cache-Control`` no shared cache may
keep: ``private, no-cache`` for a successful answer of the web app's files, ``no-store`` for
everything else (the login page, redirects, errors, all of ``/api``).
"""

from __future__ import annotations

import html
import logging
import math
from string import Template
from urllib.parse import parse_qs, quote, urlencode

from fastapi import APIRouter, Request
from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import HTTPConnection
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.status import WS_1008_POLICY_VIOLATION
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from starlette.websockets import WebSocketClose

from review_tool.login import HOME_PATH, Attempt, LoginGate, Verdict, local_path
from review_tool.settings import API_PREFIX, APP_ID

logger = logging.getLogger(__name__)

LOGIN_PATH = "/login"
FORM_TYPE = "application/x-www-form-urlencoded"
# Without a session these are sent to the login page; other methods get 401.
REDIRECT_METHODS = frozenset({"GET", "HEAD"})
NO_STORE = "no-store"
WEB_APP_CACHE = "private, no-cache"
SAFETY_HEADERS = {
    "X-Robots-Tag": "noindex, nofollow",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}
# The login page needs nothing but its own inline style and a form posted to this site.
PAGE_POLICY = (
    "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
    "frame-ancestors 'none'; base-uri 'none'"
)
NOT_LOGGED_IN = "Log in first: this site asks for a password."
# The page's own referrer policy is "same-origin" (its header still says "no-referrer"): under
# "no-referrer" a browser sends "Origin: null" with a form's POST, which OriginGuard refuses.
# The page loads nothing and posts only to this site, so no address leaves the site either way.
PAGE = Template("""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<meta name="referrer" content="same-origin">
<title>Review site: log in</title>
<style>
:root { color-scheme: light dark; --bg: #f1f5f9; --card: #ffffff; --text: #0f172a;
  --muted: #475569; --border: #cbd5e1; --accent: #2563eb; --on-accent: #ffffff;
  --error: #be123c; }
@media (prefers-color-scheme: dark) {
  :root { --bg: #0f172a; --card: #1e293b; --text: #e2e8f0; --muted: #94a3b8;
    --border: #334155; --accent: #93c5fd; --on-accent: #0f172a; --error: #fda4af; }
}
body { margin: 0; min-height: 100vh; display: grid; place-items: center;
  background: var(--bg); color: var(--text); font: 16px/1.5 system-ui, sans-serif; }
main { box-sizing: border-box; width: min(22rem, calc(100% - 2rem)); padding: 2rem;
  background: var(--card); border: 1px solid var(--border); border-radius: 0.75rem; }
h1 { margin: 0 0 1rem; font-size: 1.25rem; }
label { display: block; margin-bottom: 0.25rem; color: var(--muted); font-size: 0.875rem; }
input { box-sizing: border-box; width: 100%; padding: 0.5rem 0.75rem; font: inherit;
  border: 1px solid var(--border); border-radius: 0.375rem; background: var(--bg);
  color: var(--text); }
button { margin-top: 1rem; width: 100%; padding: 0.5rem; border: 0; border-radius: 0.375rem;
  background: var(--accent); color: var(--on-accent); font: inherit; font-weight: 600;
  cursor: pointer; }
.message { margin: 0 0 1rem; color: var(--error); }
</style>
</head>
<body>
<main>
<h1>Review site</h1>
$message<form method="post" action="$action">
<input type="hidden" name="next" value="$next">
<label for="password">Password</label>
<input id="password" name="password" type="password" autocomplete="current-password"
  required autofocus>
<button type="submit">Log in</button>
</form>
</main>
</body>
</html>
""")


def is_api(path: str) -> bool:
    return path == API_PREFIX or path.startswith(f"{API_PREFIX}/")


def client_of(scope: Scope) -> str:
    """The client's address as the server sees it (behind a tunnel: from X-Forwarded-For)."""
    client = scope.get("client")
    return client[0] if client else "an unknown address"


def wait_text(seconds: int) -> str:
    minutes = math.ceil(seconds / 60)
    return f"{minutes} minute{'' if minutes == 1 else 's'}"


def login_page(message: str | None, next_path: str, *, status_code: int = 200,
               headers: dict[str, str] | None = None) -> HTMLResponse:
    paragraph = f'<p class="message" role="alert">{html.escape(message)}</p>\n' if message else ""
    return HTMLResponse(
        PAGE.substitute(
            message=paragraph, action=LOGIN_PATH, next=html.escape(next_path, quote=True)
        ),
        status_code=status_code,
        headers={"Content-Security-Policy": PAGE_POLICY, **(headers or {})},
    )


class SessionEnded(Exception):
    """The session of an answer that is still streaming ended; the answer was closed."""


class FormRefused(Exception):
    """The login form's body cannot be read; ``status`` is the answer's status."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _bearer(scope: Scope) -> bytes | None:
    """The token of the first ``Authorization: Bearer`` header, as raw bytes."""
    for name, value in scope["headers"]:
        if name == b"authorization":
            scheme, _, token = value.partition(b" ")
            return token if scheme.lower() == b"bearer" else None
    return None


class LoginGuard:
    """ASGI middleware: nothing passes without a session or the Bearer password."""

    def __init__(self, app: ASGIApp, *, gate: LoginGate) -> None:
        self._app = app
        self._gate = gate
        self._cookie_name = gate.settings.cookie_name

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self._app(scope, receive, send)
            return
        if scope["type"] != "http":
            await WebSocketClose(code=WS_1008_POLICY_VIOLATION)(scope, receive, send)
            return
        send = self._with_headers(scope, send)
        path, method = scope["path"], scope["method"]
        if path == LOGIN_PATH and method == "GET":
            next_path = local_path(HTTPConnection(scope).query_params.get("next"))
            response: Response = login_page(None, next_path)
        elif path == LOGIN_PATH and method == "POST":
            response = await self._log_in(scope, receive)
        elif self._gate.sessions.is_valid(
            session := HTTPConnection(scope).cookies.get(self._cookie_name)
        ):
            try:
                await self._app(scope, receive, self._while_valid(session, send))
            except SessionEnded:
                logger.info(f"Closed {path} for {client_of(scope)}: its session ended")
            return
        elif (token := _bearer(scope)) is not None:
            attempt = self._gate.attempt(token, client=client_of(scope), via="Bearer")
            if attempt.verdict is Verdict.ACCEPTED:
                await self._app(scope, receive, send)
                return
            response = self._bearer_refusal(attempt)
        elif is_api(path) or method not in REDIRECT_METHODS:
            response = JSONResponse({"detail": NOT_LOGGED_IN, "app": APP_ID}, status_code=401)
        else:
            response = RedirectResponse(self._login_url(scope), status_code=303)
        await response(scope, receive, send)

    @staticmethod
    def _login_url(scope: Scope) -> str:
        query = scope["query_string"].decode("latin-1")
        target = quote(scope["path"]) + (f"?{query}" if query else "")
        return f"{LOGIN_PATH}?{urlencode({'next': target})}"

    @staticmethod
    def _bearer_refusal(attempt: Attempt) -> JSONResponse:
        if attempt.verdict is Verdict.LOCKED:
            return JSONResponse(
                {
                    "detail": f"The login is locked after too many wrong passwords; try again "
                    f"in {attempt.retry_after} s.",
                    "app": APP_ID,
                },
                status_code=429,
                headers={"Retry-After": str(attempt.retry_after)},
            )
        return JSONResponse({"detail": "Wrong password.", "app": APP_ID}, status_code=401)

    async def _log_in(self, scope: Scope, receive: Receive) -> Response:
        try:
            form = await self._read_form(scope, receive)
        except FormRefused as exc:
            return login_page(exc.message, HOME_PATH, status_code=exc.status)
        next_path = local_path((form.get("next") or [None])[0])
        password = (form.get("password") or [""])[0]
        client = client_of(scope)
        attempt = self._gate.attempt(password.encode("utf-8"), client=client, via="form")
        if attempt.verdict is Verdict.LOCKED:
            return login_page(
                f"Too many wrong passwords. Try again in {wait_text(attempt.retry_after or 0)}.",
                next_path,
                status_code=429,
                headers={"Retry-After": str(attempt.retry_after)},
            )
        if attempt.verdict is Verdict.WRONG:
            return login_page("Wrong password.", next_path, status_code=401)
        response = RedirectResponse(next_path, status_code=303)
        response.set_cookie(
            self._cookie_name,
            self._gate.sessions.start(),
            max_age=self._gate.session_seconds,
            path="/",
            secure=scope["scheme"] == "https",
            httponly=True,
            samesite="lax",
        )
        logger.info(f"Login from {client}")
        return response

    async def _read_form(self, scope: Scope, receive: Receive) -> dict[str, list[str]]:
        headers = Headers(scope=scope)
        if headers.get("content-type", "").split(";")[0].strip().lower() != FORM_TYPE:
            raise FormRefused(415, "The form was not sent as a form.")
        limit = self._gate.settings.max_form_bytes
        too_large = FormRefused(413, "The form is too large.")
        declared = headers.get("content-length", "")
        if declared.isdigit() and int(declared) > limit:
            raise too_large
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                raise FormRefused(400, "The form did not arrive.")
            body += message.get("body", b"")
            if len(body) > limit:
                raise too_large
            if not message.get("more_body", False):
                break
        try:
            return parse_qs(body.decode("ascii"), keep_blank_values=True, errors="strict")
        except UnicodeDecodeError:
            raise FormRefused(400, "The form could not be read.") from None

    def _while_valid(self, session: str, send: Send) -> Send:
        """``send`` that closes a streaming answer once ``session`` is no longer valid."""

        async def send_while_valid(message: Message) -> None:
            streaming = message["type"] == "http.response.body" and message.get("more_body")
            if streaming and not self._gate.sessions.is_valid(session):
                await send({"type": "http.response.body", "body": b"", "more_body": False})
                raise SessionEnded
            await send(message)

        return send_while_valid

    @staticmethod
    def _with_headers(scope: Scope, send: Send) -> Send:
        """``send`` that adds the safety headers and the cache rule to the response."""
        web_app_file = not is_api(scope["path"]) and scope["path"] != LOGIN_PATH

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SAFETY_HEADERS.items():
                    headers[name] = value
                cacheable = web_app_file and 200 <= message["status"] < 300
                headers["Cache-Control"] = WEB_APP_CACHE if cacheable else NO_STORE
            await send(message)

        return send_with_headers


class LoginApi:
    """``GET /session`` always; ``POST /logout`` only when the login is on."""

    def __init__(self, gate: LoginGate | None) -> None:
        self._gate = gate
        self.router = APIRouter()
        self.router.add_api_route("/session", self.session, methods=["GET"])
        if gate is not None:
            self.router.add_api_route("/logout", self.logout, methods=["POST"], status_code=204)

    def session(self) -> dict[str, bool]:
        return {"login": self._gate is not None}

    async def logout(self, request: Request) -> Response:
        """End this browser's session (the route exists only with a gate) and clear its cookie.

        ``async``: it runs on the event loop like the middleware, never in a worker thread
        beside it, so the sessions are only ever changed from one thread."""
        cookie_name = self._gate.settings.cookie_name
        if self._gate.sessions.end(request.cookies.get(cookie_name)):
            logger.info(f"Logout from {client_of(request.scope)}")
        response = Response(status_code=204)
        response.delete_cookie(
            cookie_name,
            path="/",
            secure=request.url.scheme == "https",
            httponly=True,
            samesite="lax",
        )
        return response
