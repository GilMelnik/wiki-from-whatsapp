"""Typed view of the ``review`` section of ``config.json``."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from utils.config import PROJECT_ROOT, section

# What GET /api/health answers in "app"; a second launch recognises a running server by it.
APP_ID = "review_tool"
# Every JSON endpoint lives under this prefix; all other paths serve the web app.
API_PREFIX = "/api"


@dataclass(frozen=True)
class LoginSettings:
    """The ``review.login`` section: where the password comes from, the session, the lock."""

    password_env: str
    cookie_name: str
    session_days: float
    max_failures: int
    window_seconds: float
    max_form_bytes: int

    def password(self) -> str | None:
        """The password from the environment (``utils.config`` loads ``.env``), or ``None``
        when it is not set or empty: then the site asks for no login."""
        return os.environ.get(self.password_env) or None

    @classmethod
    def from_config(cls, raw: dict[str, Any]) -> LoginSettings:
        """Build the settings from the raw ``review.login`` section; name any missing key."""
        try:
            return cls(
                password_env=str(raw["password_env"]),
                cookie_name=str(raw["cookie_name"]),
                session_days=float(raw["session_days"]),
                max_failures=int(raw["max_failures"]),
                window_seconds=float(raw["window_seconds"]),
                max_form_bytes=int(raw["max_form_bytes"]),
            )
        except KeyError as exc:
            raise KeyError(
                f"config.json section 'review.login' is missing the key {exc.args[0]!r}"
            ) from None


@dataclass(frozen=True)
class ReviewSettings:
    host: str
    port: int
    port_search_limit: int
    health_timeout_seconds: float
    watch_interval_seconds: float
    watch_debounce_seconds: float
    lock_timeout_seconds: float
    sse_keepalive_seconds: float
    sse_queue_size: int
    shutdown_timeout_seconds: int
    dev_origins: tuple[str, ...]
    web_dist: Path
    log_folder: str
    login: LoginSettings

    @property
    def web_folder(self) -> Path:
        """The web app's folder (the parent of ``web_dist``), relative to the project root when
        it is inside it."""
        folder = self.web_dist.parent
        return folder.relative_to(PROJECT_ROOT) if folder.is_relative_to(PROJECT_ROOT) else folder

    @classmethod
    def from_config(cls, raw: dict[str, Any]) -> ReviewSettings:
        """Build the settings from the raw ``review`` section; name any missing key."""
        # Outside the try below, which would wrap the sub-section's own message.
        login = LoginSettings.from_config(raw.get("login", {}))
        try:
            return cls(
                host=str(raw["host"]),
                port=int(raw["port"]),
                port_search_limit=int(raw["port_search_limit"]),
                health_timeout_seconds=float(raw["health_timeout_seconds"]),
                watch_interval_seconds=float(raw["watch_interval_seconds"]),
                watch_debounce_seconds=float(raw["watch_debounce_seconds"]),
                lock_timeout_seconds=float(raw["lock_timeout_seconds"]),
                sse_keepalive_seconds=float(raw["sse_keepalive_seconds"]),
                sse_queue_size=int(raw["sse_queue_size"]),
                shutdown_timeout_seconds=int(raw["shutdown_timeout_seconds"]),
                dev_origins=tuple(str(origin) for origin in raw["dev_origins"]),
                web_dist=PROJECT_ROOT / str(raw["web_dist"]),
                log_folder=str(raw["log_folder"]),
                login=login,
            )
        except KeyError as exc:
            raise KeyError(
                f"config.json section 'review' is missing the key {exc.args[0]!r}"
            ) from None


SETTINGS = ReviewSettings.from_config(section("review"))
