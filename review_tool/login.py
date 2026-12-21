"""The login's state: the password check, the one guessing counter, the sessions.

The HTTP side (the middleware, the login page, ``/api/logout``) is ``review_tool.login_http``;
this module holds no request and no response.

- The password is compared as bytes with ``hmac.compare_digest``; it is never logged.
- ONE counter for the whole server (every request through a tunnel comes from 127.0.0.1, and
  an address a client sends cannot be trusted): at most ``max_failures`` wrong passwords
  within ``window_seconds``. While it is full every attempt is refused unchecked, also one
  with the right password, until the oldest failure leaves the window; a refused attempt does
  not extend the lock.
- Sessions live in memory as the SHA-256 of a random token, with an expiry. A restart ends
  them all.
"""

from __future__ import annotations

import enum
import hashlib
import hmac
import logging
import math
import secrets
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

from review_tool.settings import LoginSettings

logger = logging.getLogger(__name__)

SECONDS_PER_DAY = 24 * 60 * 60
HOME_PATH = "/"


class Verdict(enum.Enum):
    ACCEPTED = "accepted"
    WRONG = "wrong"
    LOCKED = "locked"


@dataclass(frozen=True)
class Attempt:
    """What one password attempt got; ``retry_after`` (whole seconds) only when locked."""

    verdict: Verdict
    retry_after: int | None = None


def local_path(candidate: str | None) -> str:
    """``candidate`` when it is a path on this site, else ``/``.

    A path starts with one ``/`` (``//host`` is another site), has no backslash (browsers read
    ``/\\host`` as ``//host``), no control character (browsers drop tabs and newlines, which
    can turn ``/<tab>/host`` into ``//host``) and no scheme or host.
    """
    if (
        not candidate
        or not candidate.startswith("/")
        or candidate.startswith("//")
        or "\\" in candidate
        or not candidate.isprintable()
    ):
        return HOME_PATH
    parts = urlsplit(candidate)
    return candidate if not parts.scheme and not parts.netloc else HOME_PATH


class FailureCounter:
    """The wrong passwords of the last ``window_seconds``, for the whole server."""

    def __init__(
        self, *, max_failures: int, window_seconds: float, clock: Callable[[], float]
    ) -> None:
        if max_failures < 1:
            raise ValueError(f"review.login.max_failures must be at least 1, got {max_failures}")
        self._max_failures = max_failures
        self._window_seconds = window_seconds
        self._clock = clock
        self._failures: deque[float] = deque()

    def locked_for(self) -> int | None:
        """Whole seconds until an attempt is allowed again, or ``None`` when it is now."""
        now = self._clock()
        while self._failures and self._failures[0] + self._window_seconds <= now:
            self._failures.popleft()
        if len(self._failures) < self._max_failures:
            return None
        return max(1, math.ceil(self._failures[0] + self._window_seconds - now))

    def record_failure(self) -> None:
        self._failures.append(self._clock())


class SessionStore:
    """Sessions in memory: the SHA-256 of each token and when it expires."""

    def __init__(self, *, lifetime_seconds: float, clock: Callable[[], float]) -> None:
        self._lifetime_seconds = lifetime_seconds
        self._clock = clock
        self._expiry_by_digest: dict[str, float] = {}

    def start(self) -> str:
        """A new session; the token goes to the browser and only its digest stays here."""
        now = self._clock()
        self._expiry_by_digest = {
            digest: expiry for digest, expiry in self._expiry_by_digest.items() if expiry > now
        }
        token = secrets.token_urlsafe()
        self._expiry_by_digest[self._digest(token)] = now + self._lifetime_seconds
        return token

    def is_valid(self, token: str | None) -> bool:
        if not token:
            return False
        digest = self._digest(token)
        expiry = self._expiry_by_digest.get(digest)
        if expiry is None:
            return False
        if expiry <= self._clock():
            del self._expiry_by_digest[digest]
            return False
        return True

    def end(self, token: str | None) -> bool:
        """End the session of ``token``; ``False`` when there was none."""
        return bool(token) and self._expiry_by_digest.pop(self._digest(token), None) is not None

    @staticmethod
    def _digest(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()


class LoginGate:
    """The password, the counter and the sessions of one server."""

    def __init__(
        self, password: str, settings: LoginSettings, *, clock: Callable[[], float] = time.time
    ) -> None:
        if not password:
            raise ValueError("the login needs a non-empty password")
        self._password = password.encode("utf-8")
        self.settings = settings
        self._counter = FailureCounter(
            max_failures=settings.max_failures,
            window_seconds=settings.window_seconds,
            clock=clock,
        )
        self.sessions = SessionStore(lifetime_seconds=self.session_seconds, clock=clock)

    @classmethod
    def from_environment(cls, settings: LoginSettings) -> LoginGate | None:
        """The gate for the password in the environment, or ``None`` (no login) without one."""
        password = settings.password()
        return None if password is None else cls(password, settings)

    @property
    def session_seconds(self) -> int:
        return int(self.settings.session_days * SECONDS_PER_DAY)

    def attempt(self, given: bytes, *, client: str, via: str) -> Attempt:
        """Check one password ``via`` the form or a Bearer header, under the counter."""
        retry_after = self._counter.locked_for()
        if retry_after is not None:
            logger.warning(
                f"Login refused ({via}, from {client}): locked after "
                f"{self.settings.max_failures} wrong passwords, {retry_after} s left"
            )
            return Attempt(Verdict.LOCKED, retry_after)
        if hmac.compare_digest(given, self._password):
            return Attempt(Verdict.ACCEPTED)
        self._counter.record_failure()
        logger.warning(f"Wrong password ({via}, from {client})")
        retry_after = self._counter.locked_for()
        if retry_after is not None:
            logger.warning(
                f"Login locked for {retry_after} s: {self.settings.max_failures} wrong "
                f"passwords within {self.settings.window_seconds:g} s"
            )
        return Attempt(Verdict.WRONG)
