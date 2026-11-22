"""Find the running review server, or bind a free port for a new one.

Nothing is ever killed (the old per-tool servers freed a port by stopping its process). A port that is taken is asked
``GET /api/health``; if it answers as this app for the same data directory it is reused,
otherwise the next port is tried.

A review server that asks for a login answers 401 with this app's id; only then is the
request repeated with ``Authorization: Bearer <password>`` (``review.login.password_env``), so
the password never goes to another program on a port in the range. Fail closed: a review
server that still refuses us (no password here, a different one, or its login is locked: 429)
raises ``ReviewServerRefused``; it is never taken for "no server" or skipped for the next port.
"""

from __future__ import annotations

import errno
import http.client
import json
import logging
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from review_tool.guard import WILDCARD_HOSTS
from review_tool.settings import API_PREFIX, APP_ID, LoginSettings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PortDecision:
    """Where the app is served: on a socket we just bound, or by a server already running."""

    port: int
    listener: socket.socket | None

    @property
    def already_running(self) -> bool:
        return self.listener is None


class ReviewServerRefused(RuntimeError):
    """A review server answered, but refused this program (no or a wrong password, or the
    login is locked)."""


class PortFinder:
    def __init__(
        self,
        host: str,
        data_dir: Path,
        *,
        health_timeout_seconds: float,
        search_limit: int,
        login: LoginSettings,
    ) -> None:
        self._host = host
        self._data_dir = data_dir
        self._health_timeout_seconds = health_timeout_seconds
        self._search_limit = search_limit
        self._login = login
        password = login.password()
        # Bytes, so a password outside latin-1 is sent as the UTF-8 the server compares.
        self._authorization = None if password is None else b"Bearer " + password.encode("utf-8")
        self._ports_asking_login: set[int] = set()
        # Local requests must not go through a system HTTP proxy.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def find(self, preferred_port: int) -> PortDecision:
        """Return the first port from ``preferred_port`` up that is ours or free.

        A free port is returned already bound and listening, so no other process can take it
        between this check and the server start.
        """
        last_port = preferred_port + self._search_limit - 1
        for port in range(preferred_port, last_port + 1):
            listener = self._bind(port)
            if listener is not None:
                return PortDecision(port, listener)
            if self._is_our_server(port):
                return PortDecision(port, None)
            logger.info(f"Port {port} is in use by something else; trying the next one")
        raise RuntimeError(
            f"no usable port between {preferred_port} and {last_port} on {self._host}; "
            "pass --port to choose another range"
        )

    def running_port(self, preferred_port: int) -> int | None:
        """The port of the review server already running for this data directory, else
        ``None``. Binds nothing (for a process that only wants to talk to the server)."""
        last_port = preferred_port + self._search_limit - 1
        return next(
            (port for port in range(preferred_port, last_port + 1) if self._is_our_server(port)),
            None,
        )

    def base_url(self, port: int) -> str:
        """URL a browser on this machine uses to reach the server on ``port``."""
        host = "127.0.0.1" if self._host in WILDCARD_HOSTS else self._host
        return f"http://[{host}]:{port}" if ":" in host else f"http://{host}:{port}"

    def fetch_json(self, port: int, api_path: str) -> Any | None:
        """``GET /api/<api_path>`` from the server on ``port``; ``None`` if it is not JSON.

        Raises ``ReviewServerRefused`` when a review server refuses this program."""
        authorized = port in self._ports_asking_login
        try:
            return self._get_json(port, api_path, authorized=authorized)
        except ReviewServerRefused:
            if authorized or self._authorization is None:
                raise
        self._ports_asking_login.add(port)  # a review server: from now on with the password
        return self._get_json(port, api_path, authorized=True)

    def _get_json(self, port: int, api_path: str, *, authorized: bool) -> Any | None:
        request = urllib.request.Request(f"{self.base_url(port)}{API_PREFIX}/{api_path}")
        if authorized:
            request.add_header("Authorization", self._authorization)
        try:
            with self._opener.open(request, timeout=self._health_timeout_seconds) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            with exc:
                self._raise_if_refused(port, exc, authorized=authorized)
            return None
        except (OSError, ValueError, http.client.HTTPException):
            return None

    def _raise_if_refused(
        self, port: int, error: urllib.error.HTTPError, *, authorized: bool
    ) -> None:
        if error.code not in (401, 429):
            return
        try:
            answer = json.loads(error.read().decode("utf-8"))
        except (OSError, ValueError, http.client.HTTPException):
            return  # not identified as a review server
        if not isinstance(answer, dict) or answer.get("app") != APP_ID:
            return
        server = f"The review server on port {port} refused this program"
        if error.code == 429:
            raise ReviewServerRefused(
                f"{server}: its login is locked after too many wrong passwords; try again in "
                f"{error.headers.get('Retry-After')} s"
            )
        state = "differs from the server's" if authorized else "is not set"
        raise ReviewServerRefused(
            f"{server}: it asks for a password and this program's {self._login.password_env} "
            f"{state}"
        )

    def _bind(self, port: int) -> socket.socket | None:
        family = socket.AF_INET6 if ":" in self._host else socket.AF_INET
        listener = socket.socket(family, socket.SOCK_STREAM)
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind((self._host, port))
            listener.listen()
        except OSError as exc:
            listener.close()
            if exc.errno == errno.EADDRINUSE:
                return None
            raise OSError(f"cannot listen on {self._host}:{port}: {exc}") from exc
        return listener

    def _is_our_server(self, port: int) -> bool:
        health = self.fetch_json(port, "health")
        if not isinstance(health, dict) or health.get("app") != APP_ID:
            return False
        if health.get("data_dir") != str(self._data_dir):
            logger.info(
                f"Port {port} is a review server for another data directory "
                f"({health.get('data_dir')})"
            )
            return False
        return True
