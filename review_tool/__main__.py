"""Run the review site: ``python -m review_tool [--tool NAME] [--host H] [--port N] [--no-browser]
[--public-host NAME ...]``.

One server, one site with a page per tool (``/NAME``; ``/`` opens the first, the pipeline
page). ``--tool`` picks the page the browser opens. If the server is already running for this
data directory, this command only opens that page and exits; that is how several tools run at
once (one server, many tabs). A port taken by another program is skipped, never freed by
force.

The site asks for a password when the environment variable ``review.login.password_env``
names is set (``.env``); ``review_tool.login_http`` describes the login. ``--public-host``
(may be given more than once) is a name the site is reached by through a tunnel; the server
refuses to start with one and no password.
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
import webbrowser
from collections.abc import Sequence

from review_tool.app import ReviewApp
from review_tool.artifacts import GRAPH
from review_tool.events import BUS
from review_tool.guard import WILDCARD_HOSTS
from review_tool.jobs import JOB_SETTINGS, JobRunner
from review_tool.login import LoginGate
from review_tool.port import PortFinder, ReviewServerRefused
from review_tool.registry import ToolRegistry
from review_tool.server import ReviewServer
from review_tool.settings import SETTINGS
from review_tool.steps import SERVED_STEPS
from review_tool.toolset import TOOL_SPECS
from utils.config import DATA_DIR, PROJECT_ROOT
from utils.logging_setup import setup_step_logging

# A bare host name as a browser sends it in ``Host`` (no scheme, port or path).
HOST_NAME = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*")


def public_host(value: str) -> str:
    """``--public-host``: a bare host name, in lower case."""
    name = value.strip().lower()
    if not HOST_NAME.fullmatch(name):
        raise argparse.ArgumentTypeError(
            f"{value!r} is not a bare host name (like review.example.org: no scheme, port or path)"
        )
    return name


class Launcher:
    """One invocation of the command line: reuse the running server or start one."""

    def __init__(
        self, args: argparse.Namespace, registry: ToolRegistry, logger: logging.Logger
    ) -> None:
        self._args = args
        self._registry = registry
        self._logger = logger
        self._login = LoginGate.from_environment(SETTINGS.login)
        self._finder = PortFinder(
            args.host,
            DATA_DIR,
            health_timeout_seconds=SETTINGS.health_timeout_seconds,
            search_limit=SETTINGS.port_search_limit,
            login=SETTINGS.login,
        )

    def run(self) -> int:
        if self._args.public_host and self._login is None:
            self._logger.error(
                f"--public-host {' '.join(self._args.public_host)}: the site would be reachable "
                f"without a password. Set {SETTINGS.login.password_env} (in .env) and run this "
                "again."
            )
            return 1
        decision = self._finder.find(self._args.port)
        url = f"{self._finder.base_url(decision.port)}/{self._args.tool or ''}"
        if decision.already_running:
            return self._reuse(decision.port, url)
        self._warn_about_setup()
        app = ReviewApp(
            registry=self._registry,
            graph=GRAPH,
            bus=BUS,
            jobs=JobRunner(
                SERVED_STEPS, BUS, cwd=PROJECT_ROOT, data_dir=DATA_DIR, settings=JOB_SETTINGS
            ),
            settings=SETTINGS,
            data_dir=DATA_DIR,
            bind_host=self._args.host,
            login=self._login,
            public_hosts=tuple(self._args.public_host),
        ).build()
        server = ReviewServer(app, BUS, shutdown_timeout_seconds=SETTINGS.shutdown_timeout_seconds)
        login = "asks for a password" if self._login is not None else "asks for no password"
        self._logger.info(f"Review tools on {url} (data: {DATA_DIR}, {login}); Ctrl+C to stop")
        self._open(url)  # the socket already listens, so the browser cannot be too early
        server.run(sockets=[decision.listener])
        return 0

    def _reuse(self, port: int, url: str) -> int:
        if self._args.public_host:
            self._logger.error(
                f"A review server is already running on port {port}; --public-host applies only "
                "to a new server. Stop that one with Ctrl+C in its terminal and run this again."
            )
            return 1
        health = self._finder.fetch_json(port, "health") or {}
        running = f"the server already running on port {port} (pid {health.get('pid')})"
        served = {tool.get("name") for tool in self._finder.fetch_json(port, "tools") or []}
        if self._args.tool and self._args.tool not in served:
            self._logger.error(
                f"{running} was started from older code and does not have the tool "
                f"{self._args.tool!r}. Stop it with Ctrl+C in its terminal and run this again."
            )
            return 1
        self._logger.info(f"Using {running}: {url}")
        self._open(url)
        return 0

    def _open(self, url: str) -> None:
        if not self._args.no_browser:
            webbrowser.open(url)

    def _warn_about_setup(self) -> None:
        if not (SETTINGS.web_dist / "index.html").is_file():
            self._logger.warning(
                f"The web app is not built ({SETTINGS.web_dist} has no index.html): "
                f"run `npm install && npm run build` in {SETTINGS.web_folder}"
            )
        if self._args.host in WILDCARD_HOSTS and self._login is None:
            self._logger.warning(
                f"Listening on {self._args.host}: the tools and the private data they show "
                "are reachable from the network without a login"
            )
        for spec in self._registry.specs:
            if spec.name == self._args.tool and (missing := GRAPH.missing(spec.reads)):
                self._logger.warning(
                    f"Tool {spec.name!r} needs files that do not exist yet: {', '.join(missing)}"
                )


def main(argv: Sequence[str] | None = None) -> int:
    registry = ToolRegistry(TOOL_SPECS)
    parser = argparse.ArgumentParser(
        prog="python -m review_tool",
        description="The review site: one server, one page per review tool",
    )
    parser.add_argument("--tool", choices=registry.names, help="the tool page to open in the browser")
    parser.add_argument("--host", default=SETTINGS.host)
    parser.add_argument("--port", type=int, default=SETTINGS.port)
    parser.add_argument("--no-browser", action="store_true", help="do not open a browser tab")
    parser.add_argument(
        "--public-host",
        action="append",
        default=[],
        type=public_host,
        metavar="NAME",
        help="a public name the site is reached by through a tunnel (may be repeated); "
        "needs the login password",
    )
    args = parser.parse_args(argv)
    logger = setup_step_logging(SETTINGS.log_folder)
    try:
        return Launcher(args, registry, logger).run()
    except ReviewServerRefused as exc:
        logger.error(str(exc))
        return 1


if __name__ == "__main__":
    sys.exit(main())
