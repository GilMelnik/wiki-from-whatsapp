"""The two routes of ``proposal_readers`` to a reader: the Claude Code command, against a fake
command this test writes, and the LLM client, against a fake client. No network, no real
``claude``, nothing paid."""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest

from proposal_readers.api_route import ApiRoute
from proposal_readers.claude_route import ClaudeRoute
from proposal_readers.panel import READERS_CONFIG
from proposal_readers.routes import Answer, Call, RouteError
from tests.readers_fixtures import SOUND, answer_of, items_in, make_call
from utils.llm_client import BatchRequest, _flatten
from utils.model_prices import usd

LOGGER = logging.getLogger("readers_tests")
FABLE = "claude-fable-5-2"
VALUE = {"reviews": [], "summary": "ok\u2028still one line"}
CHECK = READERS_CONFIG["claude"]["check"]
# It records what it was given beside itself, then does what ``mode.json`` says (the login check
# and a real call each have their own output).
FAKE_COMMAND = """#!{python}
import json, os, sys, time
from pathlib import Path
here = Path(__file__).parent
mode = json.loads((here / "mode.json").read_text(encoding="utf-8"))
model = sys.argv[sys.argv.index("--model") + 1]
given = {{"at": time.time_ns(), "args": sys.argv[1:], "stdin": sys.stdin.buffer.read().decode("utf-8"),
         "env": dict(os.environ), "cwd": os.getcwd()}}
(here / f"given-{{os.getpid()}}.json").write_text(json.dumps(given), encoding="utf-8")
if mode["check_system"] in sys.argv:
    sys.stdout.buffer.write(mode["check"].replace("@MODEL@", model).encode("utf-8"))
    sys.exit(0)
time.sleep(mode["sleep"])
sys.stdout.buffer.write(mode["output"].encode("utf-8"))
sys.stderr.write(mode["errors"])
sys.exit(mode["code"])
"""


class FakeCommand:
    """A command that prints what the test sets, and the route that runs it."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.path = root / "fake-claude"
        self.path.write_text(FAKE_COMMAND.format(python=sys.executable), encoding="utf-8")
        self.path.chmod(0o755)
        self.round = root / "round"
        self.round.mkdir()
        self.check = [self.event(model="@MODEL@"), self.result()]
        self.prints(self.event(), self.result())

    def event(self, **fields: Any) -> dict[str, Any]:
        return {"type": "system", "subtype": "init", "apiKeySource": "none",
                "model": "claude-opus-5-5", **fields}

    def result(self, **fields: Any) -> dict[str, Any]:
        return {"type": "result", "is_error": False, "structured_output": VALUE,
                "usage": {"input_tokens": 7, "output_tokens": 3}, "total_cost_usd": 0.25, **fields}

    def prints(self, *events: Any, sleep: float = 0, errors: str = "", code: int = 0) -> None:
        output = "\n".join(event if isinstance(event, str)
                           else json.dumps(event, ensure_ascii=False) for event in events)
        (self.root / "mode.json").write_text(json.dumps(
            {"check_system": CHECK["system"], "check": "\n".join(map(json.dumps, self.check)),
             "output": output, "sleep": sleep, "errors": errors, "code": code}), encoding="utf-8")

    def ask(self, *calls: Call, **config: Any) -> list[Answer]:
        route = ClaudeRoute(self.round, LOGGER, {**READERS_CONFIG["claude"],
                                                 "command": str(self.path), **config})
        return list(route.ask(calls or [make_call()]))

    def given(self, *, checks: bool = False) -> list[dict[str, Any]]:
        """What the real calls (``checks``: the login checks) were given, the first first."""
        found = [json.loads(path.read_text(encoding="utf-8"))
                 for path in self.root.glob("given-*.json")]
        return sorted((given for given in found if (CHECK["system"] in given["args"]) is checks),
                      key=lambda given: given["at"])


@pytest.fixture()
def command(tmp_path: Path) -> FakeCommand:
    return FakeCommand(tmp_path)


def test_the_command_gets_the_prompt_and_no_api_key(command: FakeCommand,
                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "made-up-key")
    monkeypatch.setenv("CLAUDECODE", "1")
    call = make_call(user="Reader 1 of 3.\n\nטקסט", schema={"type": "object", "title": "כותרת"})
    [answer] = command.ask(call)
    assert (answer.call, answer.value, answer.error) == (call, VALUE, "")
    assert answer.usage == {"input_tokens": 7, "output_tokens": 3, "total_cost_usd": 0.25}
    [given] = command.given()
    assert given["stdin"] == call.user and given["cwd"] == str(command.round)
    assert given["args"] == [
        "-p", "--safe-mode", "--model", "claude-opus-5-5", "--effort", "high", "--tools", "",
        "--system-prompt", call.system, "--output-format", "stream-json", "--verbose",
        "--no-session-persistence", "--strict-mcp-config", "--disable-slash-commands",
        "--json-schema", json.dumps(call.schema, ensure_ascii=False)]
    assert "ANTHROPIC_API_KEY" not in given["env"] and "CLAUDECODE" not in given["env"]
    assert given["env"]["PATH"]
    python_adds = {"LC_CTYPE", "__CF_USER_TEXT_ENCODING"}
    assert set(given["env"]) - python_adds <= set(READERS_CONFIG["claude"]["keep_env"])


def test_another_login_or_model_stops_the_read(command: FakeCommand) -> None:
    command.prints(command.event(apiKeySource="ANTHROPIC_API_KEY"), command.result())
    with pytest.raises(RouteError, match="apiKeySource 'ANTHROPIC_API_KEY'"):
        command.ask()
    command.prints(command.event(model="claude-sonnet-5-5"), command.result())
    with pytest.raises(RouteError, match="'claude-sonnet-5-5', not the model asked for"):
        command.ask()
    command.prints(command.result())
    with pytest.raises(RouteError, match="does not say which login"):
        command.ask()
    with pytest.raises(RouteError, match="cannot be run"):
        command.ask(command=str(command.root / "no-such-command"))


def model_of(given: dict[str, Any]) -> str:
    return given["args"][given["args"].index("--model") + 1]


def test_one_tiny_check_per_model_runs_before_the_real_calls(command: FakeCommand,
                                                             monkeypatch: pytest.MonkeyPatch
                                                             ) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "made-up-key")
    command.prints(command.event(model="claude-opus-5-5"), command.result())
    calls = [make_call("G01-A", 1), make_call("G01-B", 2), make_call("G02-A", 1)]
    assert [answer.value for answer in command.ask(*calls)] == [VALUE] * 3  # no check among them
    [check] = command.given(checks=True)
    real = command.given()
    assert len(real) == 3 and check["at"] < real[0]["at"]
    assert check["stdin"] == CHECK["user"] and "ANTHROPIC_API_KEY" not in check["env"]
    assert check["args"][check["args"].index("--effort") + 1] == CHECK["effort"]
    differs = {CHECK["system"], CHECK["effort"], check["args"][-1]}
    assert [arg for arg in check["args"] if arg not in differs] == [
        arg for arg in real[0]["args"] if arg not in {calls[0].system, "high",
                                                      real[0]["args"][-1]}]
    with pytest.raises(RouteError):  # the fake's real call names opus also when asked for Fable
        command.ask(calls[0], make_call("G01-C", 3, FABLE))
    assert sorted(map(model_of, command.given(checks=True))) == [
        FABLE, "claude-opus-5-5", "claude-opus-5-5"]


@pytest.mark.parametrize(("event", "result", "why"), [
    ({"apiKeySource": "user"}, {}, "login check of claude-opus-5-5: .* apiKeySource 'user'"),
    ({"model": "claude-sonnet-5-5"}, {}, "'claude-sonnet-5-5', not the model asked for"),
    ({}, {"is_error": True, "result": "Please log in"}, "Please log in; no reader was asked")])
def test_a_failed_check_stops_the_read_before_any_real_call(
        command: FakeCommand, event: dict[str, Any], result: dict[str, Any], why: str) -> None:
    command.check = [command.event(**{"model": "@MODEL@", **event}), command.result(**result)]
    command.prints(command.event(), command.result())
    with pytest.raises(RouteError, match=why):
        command.ask(make_call(), make_call("G01-B", 2))
    assert len(command.given(checks=True)) == 1 and command.given() == []


def test_a_refused_login_leaves_nothing_running(command: FakeCommand) -> None:
    command.prints(command.event(apiKeySource="user"), command.result())
    calls = [make_call(f"G{n:02d}-A") for n in range(1, 9)]
    with pytest.raises(RouteError):
        command.ask(*calls, concurrency=1)
    assert len(command.given()) < len(calls)  # those not started yet were dropped


def test_a_failed_call_says_why_and_the_others_go_on(command: FakeCommand) -> None:
    command.prints(command.event(), command.result(is_error=True, result="Usage limit reached",
                                                   structured_output=None))
    [answer] = command.ask()
    assert answer.value is None
    assert answer.error == "the command reports an error: Usage limit reached"
    command.prints("not json", "[1]", errors="something broke", code=3)
    first, second = command.ask(make_call(), make_call("G01-B", 2))
    assert first.error == second.error == ("no result from the command (exit code 3): something "
                                           "broke")
    assert "not json" in first.raw and first.usage == {}
    command.prints("noise", command.event(), "{half", command.result(structured_output=None))
    [answer] = command.ask()
    assert answer.error == "the result holds no structured_output" and answer.usage
    command.prints("noise", command.event(), command.result())
    assert command.ask()[0].value == VALUE


def test_a_call_that_takes_too_long_is_ended(command: FakeCommand) -> None:
    command.prints(command.event(), command.result(), sleep=30)
    [answer] = command.ask(timeout_seconds=1)
    assert answer.error == "no answer within 1 seconds" and answer.value is None


# ----------------------------------------------------------------------- the LLM client


class FakeClient:
    """Stands in for ``LLMClient``: answers every request (``answer``) and reports usage as the
    provider does (a sync call's row names no request)."""

    made: list[FakeClient] = []

    def __init__(self, **options: Any) -> None:
        self.options = options
        self.model = options["model"]
        self.usage: list[dict[str, Any]] = []
        self.use_cache = True
        self.batches: list[tuple[list[BatchRequest], bool, bool]] = []
        self.calls: list[tuple[str, bool]] = []
        FakeClient.made.append(self)

    def _answer(self, user: Any, request_id: str | None) -> dict[str, Any]:
        self.usage.append({"request_id": request_id, "input_tokens": 1000, "output_tokens": 100,
                           "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0})
        return answer_of(dict.fromkeys(items_in(_flatten(user)), SOUND))

    def complete_batch_json(self, requests: Sequence[BatchRequest], *, resumable: bool = False
                            ) -> dict[str, Any]:
        self.batches.append((list(requests), resumable, self.use_cache))
        if any(request.request_id.startswith("BAD") for request in requests):
            raise RuntimeError("the batch is gone")
        return {request.request_id: self._answer(request.user, request.request_id)
                for request in requests if not request.request_id.startswith("NONE")}

    def complete_json(self, system: Any, user: Any, task: str = "",
                      response_schema: dict[str, Any] | None = None) -> dict[str, Any]:
        self.calls.append((task, self.use_cache))
        if "BAD" in task:
            raise RuntimeError("refused")
        return self._answer(user, None)


@pytest.fixture()
def made() -> list[FakeClient]:
    FakeClient.made = []
    return FakeClient.made


CALLS = [make_call("G01-A", 1), make_call("G01-B", 2), make_call("G01-C", 3, FABLE)]


def test_the_api_route_asks_one_resumable_batch_per_model(made: list[FakeClient]) -> None:
    route = ApiRoute(LOGGER, client=FakeClient)
    answers = {answer.call.id: answer for answer in route.ask(CALLS)}
    assert {client.model: [r.request_id for r in client.batches[0][0]] for client in made} == {
        "claude-opus-5-5": ["G01-A", "G01-B"], FABLE: ["G01-C"]}
    settings = READERS_CONFIG["api"]
    assert {key: made[0].options[key] for key in ("provider", "thinking_param", "max_tokens")} == {
        "provider": "anthropic", "thinking_param": "high",
        "max_tokens": settings["max_output_tokens"]}
    requests, resumable, cached = made[0].batches[0]
    assert resumable and cached and made[0].calls == []
    assert requests[0].system[0].cache and _flatten(requests[0].system) == CALLS[0].system
    assert requests[0].user != requests[1].user and requests[0].response_schema == CALLS[0].schema
    assert set(answers) == {"G01-A", "G01-B", "G01-C"}
    assert answers["G01-B"].usage["output_tokens"] == 100 and not answers["G01-B"].error
    list(route.ask(CALLS))
    assert len(made) == 2  # the clients are kept


def test_sync_asks_call_by_call_and_a_failed_one_does_not_stop_the_rest(made: list[FakeClient]
                                                                        ) -> None:
    calls = [make_call("BAD-A"), *CALLS]
    answers = {a.call.id: a for a in ApiRoute(LOGGER, batch=False, client=FakeClient).ask(calls)}
    assert made[0].batches == made[1].batches == []
    assert [task for task, _ in made[0].calls] == ["readers:BAD-A", "readers:G01-A",
                                                   "readers:G01-B"]
    assert answers["BAD-A"].error.startswith("no usable answer") and answers["BAD-A"].usage == {}
    assert answers["G01-A"].usage["input_tokens"] == 1000
    off = ApiRoute(LOGGER, client=FakeClient, config={**READERS_CONFIG["api"], "batch": False})
    assert not off.batch


def test_a_failed_batch_and_a_missing_answer_are_failed_calls(made: list[FakeClient]) -> None:
    [gone] = ApiRoute(LOGGER, client=FakeClient).ask([make_call("BAD-A")])
    assert gone.error == "RuntimeError('the batch is gone')"
    none, good = ApiRoute(LOGGER, client=FakeClient).ask([make_call("NONE-A"), CALLS[1]])
    assert none.error.startswith("no usable answer") and good.value


def test_a_call_whose_answer_was_refused_is_not_served_from_the_cache(made: list[FakeClient]
                                                                      ) -> None:
    calls = [CALLS[0], make_call("G01-B", 2, again=True)]
    list(ApiRoute(LOGGER, client=FakeClient).ask(calls))
    assert [([r.request_id for r in requests], cached)
            for requests, _, cached in made[0].batches] == [(["G01-A"], True), (["G01-B"], False)]


def test_the_estimate_and_the_price_of_what_was_spent(made: list[FakeClient]) -> None:
    config = {**READERS_CONFIG["api"], "estimate": {
        "chars_per_token": 2, "output_tokens_per_item": {"low": 100, "high": 1000}}}
    calls = [make_call("G01-A", 1, system="x" * 1000, user="y" * 199000, items=50),
             make_call("G01-C", 3, FABLE, system="x" * 1000, user="y" * 199000, items=50)]
    route = ApiRoute(LOGGER, client=FakeClient, config=config)
    opus = [usd("claude-opus-5-5", 100000, out, batch=True) for out in (5000, 50000)]
    fable = [usd(FABLE, 100000, out, batch=True) for out in (5000, 50000)]
    assert route.estimate(calls) == [
        f"claude-opus-5-5: 1 calls, about 100000 input tokens, 5000 to 50000 output tokens, "
        f"${opus[0]:.2f} to ${opus[1]:.2f}",
        f"{FABLE}: 1 calls, about 100000 input tokens, 5000 to 50000 output tokens, "
        f"${fable[0]:.2f} to ${fable[1]:.2f}",
        f"in all 2 calls by batch, ${opus[0] + fable[0]:.2f} to ${opus[1] + fable[1]:.2f}"]
    assert made == []  # an estimate builds no client
    row = {"input_tokens": 1_000_000, "output_tokens": 100_000}
    price = usd("claude-opus-5-5", 2_000_000, 200_000, batch=True)
    assert route.spent([Answer(calls[0], usage=row), Answer(calls[0], usage=row)]) == [
        "claude-opus-5-5: 2 calls, tokens {'input_tokens': 2000000, 'output_tokens': 200000}, "
        f"${price:.2f}"]


def test_what_the_command_reports_is_said_to_be_no_bill(command: FakeCommand) -> None:
    route = ClaudeRoute(command.round, LOGGER)
    [line] = route.spent([Answer(make_call(), usage={"total_cost_usd": 0.5}),
                          Answer(make_call(), usage={"total_cost_usd": None})])
    assert line == ("2 calls on the subscription; the command reports $0.50, a list price that is "
                    "not billed")
