"""A real browser for the link check (``step_12_site.link_check``): headless Chrome.

Many sites refuse a program's request and answer a person's browser, so an address that did
not answer a plain request is opened here before it is called broken. Chrome is started once
(``Browser`` is a context manager; ``find_browser`` gives the first of
``site.web_links.check.browsers`` that is installed) with its sandbox on, a throwaway profile
and the same user agent and language as the plain request, and is driven over its debugging
pipe (``--remote-debugging-pipe``: JSON messages ended by a zero byte on the file descriptors 3
and 4), so nothing but the standard library is needed.

``Browser.open`` gives one address a tab of its own: it goes there, waits for the page's load
and then ``browser_settle_seconds`` more (a "checking your browser" page moves on by itself),
and reports the HTTP status of the page it ended on, that page's address and its title; an
address that cannot be reached, or that gives no page within ``browser_timeout_seconds``, is
reported with its error.
"""

from __future__ import annotations

import fcntl
import json
import os
import select
import shutil
import subprocess
import tempfile
import time
from contextlib import AbstractContextManager
from types import TracebackType
from typing import Any

from step_12_site.link_check import BROWSER, CHECK_CONFIG, Opened, Opener, short_title

_PIPE_IN, _PIPE_OUT = 3, 4  # the descriptors Chrome reads its messages from and writes them to
_FIRST_FREE = 10  # where the parent keeps its copies, clear of 3 and 4
_READ_BYTES = 65536
_CALL_SECONDS = CHECK_CONFIG["browser_call_seconds"]


def find_browser() -> str | None:
    """The path of the first installed browser of ``site.web_links.check.browsers``."""
    return next((path for name in CHECK_CONFIG["browsers"] if (path := shutil.which(name))), None)


class Browser(AbstractContextManager[Opener]):
    """Headless Chrome at ``executable`` for the length of a ``with`` block, which gets
    ``open`` (see the module docstring)."""

    def __init__(self, executable: str) -> None:
        self.executable = executable
        self.buffer = b""
        self.sent = 0

    def __enter__(self) -> Opener:
        to_chrome, write_end = os.pipe()
        read_end, from_chrome = os.pipe()
        chrome_in = fcntl.fcntl(to_chrome, fcntl.F_DUPFD, _FIRST_FREE)
        chrome_out = fcntl.fcntl(from_chrome, fcntl.F_DUPFD, _FIRST_FREE)
        os.close(to_chrome)
        os.close(from_chrome)
        self.profile = tempfile.mkdtemp(prefix="link-check-")

        def wire() -> None:
            os.dup2(chrome_in, _PIPE_IN)
            os.dup2(chrome_out, _PIPE_OUT)

        language = CHECK_CONFIG["accept_language"].split(",")[0]
        self.process = subprocess.Popen(
            [self.executable, "--headless=new", "--remote-debugging-pipe", "--disable-gpu", "--no-first-run",
             "--disable-blink-features=AutomationControlled", f"--user-data-dir={self.profile}",
             f"--lang={language}", f"--user-agent={CHECK_CONFIG['user_agent']}"],
            preexec_fn=wire, pass_fds=(_PIPE_IN, _PIPE_OUT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.close(chrome_in)
        os.close(chrome_out)
        self.writer = os.fdopen(write_end, "wb", buffering=0)
        self.reader = os.fdopen(read_end, "rb", buffering=0)
        return self.open

    def __exit__(self, kind: type[BaseException] | None, error: BaseException | None,
                 trace: TracebackType | None) -> None:
        self.process.terminate()
        try:
            self.process.wait(_CALL_SECONDS)
        except subprocess.TimeoutExpired:
            self.process.kill()
        self.writer.close()
        self.reader.close()
        shutil.rmtree(self.profile, ignore_errors=True)

    def _send(self, method: str, params: dict[str, Any], session: str | None) -> int:
        self.sent += 1
        message = {"id": self.sent, "method": method, "params": params, **({"sessionId": session} if session else {})}
        self.writer.write(json.dumps(message).encode() + b"\0")
        return self.sent

    def _read(self, deadline: float) -> dict[str, Any] | None:
        """Chrome's next message, or ``None`` when none came before ``deadline``."""
        while b"\0" not in self.buffer:
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([self.reader], [], [], left)[0]:
                return None
            chunk = self.reader.read(_READ_BYTES)
            if not chunk:
                raise ConnectionError("the browser closed its pipe")
            self.buffer += chunk
        raw, self.buffer = self.buffer.split(b"\0", 1)
        return json.loads(raw)

    def _call(self, method: str, params: dict[str, Any] | None = None, session: str | None = None) -> dict[str, Any]:
        """The result of one command (events that arrive before it are dropped)."""
        wanted = self._send(method, params or {}, session)
        deadline = time.monotonic() + _CALL_SECONDS
        while (message := self._read(deadline)) is not None:
            if message.get("id") == wanted:
                if "error" in message:
                    raise ConnectionError(f"{method}: {message['error']}")
                return message["result"]
        raise TimeoutError(f"the browser did not answer {method} within {_CALL_SECONDS} seconds")

    def _visit(self, address: str, session: str) -> Opened:
        self._call("Network.enable", session=session)
        self._call("Page.enable", session=session)
        frame = self._call("Page.getFrameTree", session=session)["frameTree"]["frame"]["id"]
        wanted = self._send("Page.navigate", {"url": address}, session)
        status = None
        deadline = time.monotonic() + CHECK_CONFIG["browser_timeout_seconds"]
        settling = False
        while (message := self._read(deadline)) is not None:
            params = message.get("params", {})
            if message.get("id") == wanted and message.get("result", {}).get("errorText"):
                return Opened(BROWSER, error=message["result"]["errorText"])
            if (message.get("method") == "Network.responseReceived" and params.get("type") == "Document"
                    and params.get("frameId") == frame):
                status = params["response"]["status"]
            if message.get("method") == "Page.loadEventFired" and not settling:
                settling = True
                deadline = min(deadline, time.monotonic() + CHECK_CONFIG["browser_settle_seconds"])
        if status is None:
            return Opened(BROWSER, error=f"no page within {CHECK_CONFIG['browser_timeout_seconds']} seconds")
        seen = self._call("Runtime.evaluate", {"expression": "JSON.stringify([location.href, document.title])",
                                               "returnByValue": True}, session)
        final, title = json.loads(seen["result"]["value"])
        return Opened(BROWSER, status, final, short_title(title))

    def open(self, address: str) -> Opened:
        """``address`` opened in a tab of its own (see the module docstring)."""
        try:
            target = self._call("Target.createTarget", {"url": "about:blank"})["targetId"]
            session = self._call("Target.attachToTarget", {"targetId": target, "flatten": True})["sessionId"]
            try:
                return self._visit(address, session)
            finally:
                self._call("Target.closeTarget", {"targetId": target})
        except (ConnectionError, TimeoutError, OSError, KeyError, ValueError) as error:
            return Opened(BROWSER, error=f"{type(error).__name__}: {error}")
