"""The readers through the Claude Code command (``claude -p``), on the machine's own Claude login
(the subscription), with no tools; config section ``readers.claude``.

The login is guarded, because the project's ``.env`` puts ``ANTHROPIC_API_KEY`` into this process
and a ``claude`` that inherits it bills the API account, and because the machine's own login could
be an API key: the command gets ONLY the environment variables named in ``keep_env``; before the
real calls of an ``ask`` one tiny call per model (``check``) must answer; and any call, the check
too, whose first event does not say ``apiKeySource: "none"``, or names another model than the one
asked, stops the whole ``read``.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
from collections.abc import Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from pathlib import Path
from threading import Lock
from typing import Any

from page_engine.model.rules import object_schema
from proposal_readers.panel import READERS_CONFIG
from proposal_readers.routes import Answer, Call, Route, RouteError

SUBSCRIPTION = "none"  # the ``apiKeySource`` of a call no API key pays for
CHECK_SCHEMA = object_schema({"ready": {"type": "boolean"}})
_SHOWN = 300           # characters of the command's own message kept in a reason


def _events(output: str) -> list[dict[str, Any]]:
    """The JSON objects of a ``stream-json`` output, one a line; any other line is skipped."""
    events = []
    for line in output.split("\n"):  # not splitlines: a text may hold U+2028 as it is
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


class ClaudeRoute(Route):
    """``folder``: the working directory of the calls (the round's); ``config``: the section
    ``readers.claude``."""

    name = "claude"
    paid = False

    def __init__(self, folder: Path, logger: logging.Logger,
                 config: Mapping[str, Any] = READERS_CONFIG["claude"]) -> None:
        self.folder = folder
        self.logger = logger
        self.config = config
        self._lock = Lock()
        self._running: set[subprocess.Popen[str]] = set()
        self._stopped = False

    def command(self, call: Call) -> list[str]:
        return [self.config["command"], "-p", "--safe-mode", "--model", call.reader.model,
                "--effort", call.reader.effort, "--tools", "", "--system-prompt", call.system,
                "--output-format", "stream-json", "--verbose", "--no-session-persistence",
                "--strict-mcp-config", "--disable-slash-commands", "--json-schema",
                json.dumps(call.schema, ensure_ascii=False)]

    def ask(self, calls: Sequence[Call]) -> Iterator[Answer]:
        self._stopped = False
        pool = ThreadPoolExecutor(self.config["concurrency"])
        try:
            for checked in pool.map(self._run, self._checks(calls)):
                if checked.error:
                    raise RouteError(f"{checked.call.id}: {checked.error}; no reader was asked")
            for done in as_completed([pool.submit(self._run, call) for call in calls]):
                yield done.result()
        finally:  # also when the login is refused or the user interrupts: leave nothing running
            pool.shutdown(wait=False, cancel_futures=True)
            with self._lock:
                self._stopped = True
                for process in self._running:
                    process.kill()
            pool.shutdown(wait=True)

    def _checks(self, calls: Sequence[Call]) -> list[Call]:
        """One tiny call per distinct model of ``calls``, run as they are."""
        check = self.config["check"]
        readers = {call.reader.model: call.reader for call in calls}
        return [Call(f"login check of {model}", replace(reader, effort=check["effort"]),
                     check["system"], check["user"], CHECK_SCHEMA, 0)
                for model, reader in readers.items()]

    def _start(self, call: Call) -> subprocess.Popen[str]:
        environment = {name: os.environ[name] for name in self.config["keep_env"]
                       if name in os.environ}
        with self._lock:
            if self._stopped:
                raise RouteError("the read was stopped")
            try:
                process = subprocess.Popen(
                    self.command(call), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, encoding="utf-8", errors="replace", cwd=self.folder,
                    env=environment)
            except OSError as exc:
                raise RouteError(f"the command {self.config['command']!r} cannot be run: {exc}"
                                 ) from exc
            self._running.add(process)
        return process

    def _run(self, call: Call) -> Answer:
        process = self._start(call)
        timeout = self.config["timeout_seconds"]
        try:
            output, errors = process.communicate(call.user, timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            return Answer(call, error=f"no answer within {timeout} seconds",
                          raw=process.communicate()[0])
        finally:
            with self._lock:
                self._running.discard(process)
        return self._answer(call, output, errors, process.returncode)

    def _answer(self, call: Call, output: str, errors: str, code: int) -> Answer:
        events = _events(output)
        first = next((event for event in events if event.get("type") == "system"
                      and event.get("subtype") == "init"), None)
        result = next((event for event in reversed(events) if event.get("type") == "result"), None)
        if first is not None:
            self._check_login(call, first)
        raw = output + errors
        if result is None:
            return Answer(call, error=f"no result from the command (exit code {code}): "
                                      f"{errors.strip()[:_SHOWN]}", raw=raw)
        usage = {**(result.get("usage") or {}), "total_cost_usd": result.get("total_cost_usd")}
        if result.get("is_error"):
            said = str(result.get("result") or result.get("errors") or result.get("subtype"))
            return Answer(call, error=f"the command reports an error: {said[:_SHOWN]}",
                          usage=usage, raw=raw)
        if not isinstance(result.get("structured_output"), dict):
            return Answer(call, error="the result holds no structured_output", usage=usage, raw=raw)
        if first is None:
            raise RouteError(f"{call.id}: the command does not say which login and model answered; "
                             "the answer is refused")
        return Answer(call, result["structured_output"], usage=usage, raw=raw)

    def _check_login(self, call: Call, first: Mapping[str, Any]) -> None:
        source, model = first.get("apiKeySource"), first.get("model")
        if source != SUBSCRIPTION:
            raise RouteError(f"{call.id}: the command ran with apiKeySource {source!r}, not "
                             f"{SUBSCRIPTION!r}: an API key would pay for it. Log the machine's "
                             "claude command in to the subscription")
        if model != call.reader.model:
            raise RouteError(f"{call.id}: the command ran {model!r}, not the model asked for, "
                             f"{call.reader.model!r}")
        self.logger.info(f"{call.id}: ran on {model}, apiKeySource {source}")

    def estimate(self, calls: Sequence[Call]) -> list[str]:
        return [f"{len(calls)} calls of the {self.config['command']} command, "
                f"{sum(call.chars for call in calls)} prompt characters, on the machine's Claude "
                "login (the subscription): nothing is billed by the call; one tiny login check per "
                "model goes first"]

    def spent(self, answers: Sequence[Answer]) -> list[str]:
        listed = sum(answer.usage.get("total_cost_usd") or 0 for answer in answers)
        return [f"{len(answers)} calls on the subscription; the command reports ${listed:.2f}, a "
                "list price that is not billed"]
