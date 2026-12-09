"""Step 8's batch route (task 74), fake models only: the same requests and the same pages as
the sync route, second asks as a second batch round, failures per page, the route switches, a
re-run after an interrupted batch, the shared disk cache and the estimate. Every page here is
synthetic."""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Sequence
from functools import partial
from pathlib import Path
from typing import Any

import pytest

from review_tool.steps import SERVED_STEPS
from step_8_write_pages import run as pages_run
from step_8_write_pages.fixes_file import read_fixes
from step_8_write_pages.inputs import PAGES_CONFIG
from step_8_write_pages.run import UPDATE_CONFIG, WRITE_CONFIG
from step_8_write_pages.prompts import WRITE_SCHEMA
from step_8_write_pages.second_ask import EDITS_SCHEMA
from tests.pages_fixtures import FakeWriter, PagesWorkspace, edits_answer
from update_run.estimate import Estimator
from utils.llm_client import BatchRequest, LLMClient, _flatten
from utils.paths import STEP_8
from utils.token_counters import CharTokenCounter

PAGES = ["agencies", "costs", "clinics", "hospital"]
WRITES = [f"write:{page_id}" for page_id in PAGES]
STAMP = "2026-01-01T00:00:00Z"
BAD_LINK = "[[no-such-page|דף שאינו בתוכנית]]\n"
FIX = {"kind": "pointer", "why": "synthetic", "edits": [{"old": "פתיח קצר על הדף.",
                                                         "new": "פתיח על הדף."}],
       "joins": [], "points": [], "left_out": []}
ROUTE_FREE = ("sources", "batch")  # the metadata that differs between the two routes


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pages_run, "utc_now_z", lambda: STAMP)


def _respond(*, bad_once: Collection[str] = (), bad_always: Collection[str] = (),
             unusable_first: Collection[str] = (), unusable_retry: Collection[str] = (),
             with_fix: Collection[str] = (), empty_first: Collection[str] = ()
             ) -> Callable[[Any, Any, str], dict[str, Any]]:
    """The fake model's answers by page: ``bad_once`` links a page outside the plan in its
    first answer and takes the link out by an edit when asked again; ``bad_always`` returns
    an edit that matches nothing; ``unusable_*`` answer with no body (the second ask: not
    the shape of either answer); an update gets no fix, ``with_fix`` one;
    ``empty_first`` answers first with an empty body (and is then asked for the whole
    answer)."""
    plain = FakeWriter()

    def respond(system: Any, user: Any, task: str) -> dict[str, Any]:
        page_id = task.split(":", 1)[1]
        retry = "<previous_answer>" in _flatten(user)
        if page_id in (unusable_retry if retry else unusable_first):
            return {"summary": "no body"}
        if task.startswith("update:"):
            return {"fixes": [FIX] if page_id in with_fix else []}
        if retry and page_id not in empty_first:
            return edits_answer(("no such text", "") if page_id in bad_always else (BAD_LINK, ""))
        answer = plain.complete_json(system, user, task)
        if page_id in empty_first and not retry:
            answer["body"] = ""
        if page_id in bad_always or (page_id in bad_once and not retry):
            answer["body"] += BAD_LINK
        return answer

    return respond


def _models(batch: bool, **answers: Collection[str]) -> tuple[FakeWriter, FakeWriter]:
    return (FakeWriter(respond=_respond(**answers), batch=batch),
            FakeWriter("fake-update", respond=_respond(**answers), batch=batch))


def _requests(*models: FakeWriter) -> list[tuple[str, str, str, str]]:
    """Every request the fakes received, as sorted comparable tuples."""
    return sorted((call["task"], call["system"], _flatten(call["user"]),
                   json.dumps(call["schema"], sort_keys=True))
                  for model in models for call in model.calls)


def _comparable(ws: PagesWorkspace) -> dict[str, Any]:
    payload = ws.pages()
    metadata = {key: value for key, value in payload["metadata"].items() if key not in ROUTE_FREE}
    return {"pages": payload["pages"], "metadata": metadata}


def _scenario(ws: PagesWorkspace, *, batch: bool) -> list[tuple[str, str, str, str]]:
    """Write every page (a retry, a page still wrong after it), then ask three pages for fixes
    (one gets a fix, two none: an update has no second ask); returns every request sent."""
    write, update = _models(batch, bad_once={"costs"}, bad_always={"clinics"})
    first = ws.run(write, update, use_batch=batch)
    assert first["batch"] is batch and first["failed"] == {}
    report = ws.pages()["metadata"]["pages"]["clinics"]["report"]
    assert report["calls"] == 2 and report["final_problems"]  # still wrong: repaired, recorded
    assert BAD_LINK.strip() not in ws.pages()["pages"]["clinics"]["body_md"]
    claims = ws.claims()
    for index in (0, 1, 2):  # agencies, costs, clinics
        claims[index]["supporter_count"] += 1
    ws.write_claims(claims)
    write_again, update_again = _models(batch, with_fix={"agencies"})
    second = ws.run(write_again, update_again, use_batch=batch)
    assert second["asked"] == 3 and second["fixes"] == 1 and second["failed"] == {}
    if batch:
        assert write.batches == [WRITES, ["write:costs", "write:clinics"]]
        assert update_again.batches == [["update:agencies", "update:costs", "update:clinics"]]
    return _requests(write, update, write_again, update_again)


def test_both_routes_send_the_same_requests_and_write_the_same_pages(tmp_path: Path) -> None:
    plain, batch = PagesWorkspace(tmp_path / "plain"), PagesWorkspace(tmp_path / "batch")
    assert _scenario(plain, batch=False) == _scenario(batch, batch=True)
    assert _comparable(plain) == _comparable(batch)
    assert (plain.pages()["metadata"]["batch"], batch.pages()["metadata"]["batch"]) == (False, True)
    states = batch.pages()["metadata"]["pages"]
    assert states["costs"]["mode"] == "fixes"  # no fix: stored with the state it was asked
    assert states["agencies"]["mode"] == "write"  # its fix waits for the owner
    fixes = [read_fixes(ws.fixes_path)["pages"]["agencies"]["fixes"] for ws in (plain, batch)]
    assert fixes[0] == fixes[1] and [fix["id"] for fix in fixes[0]] == ["agencies:1.1"]


@pytest.mark.parametrize("batch", [False, True])
def test_a_failing_answer_is_asked_again_by_edits_and_an_unusable_one_fails_only_its_page(
        tmp_path: Path, batch: bool) -> None:
    ws = PagesWorkspace(tmp_path)
    write, update = _models(batch, bad_once={"costs", "clinics"}, unusable_first={"hospital"},
                            unusable_retry={"clinics"})
    result = ws.run(write, update, use_batch=batch)
    assert list(result["failed"]) == ["hospital"] and "no body" in result["failed"]["hospital"]
    payload = ws.pages()
    assert list(payload["pages"]) == ["agencies", "costs", "clinics"]
    reports = {pid: payload["metadata"]["pages"][pid]["report"] for pid in payload["pages"]}
    assert reports["costs"]["calls"] == 2 and reports["costs"]["first_problems"]
    assert reports["costs"]["final_problems"] == [] and reports["costs"]["repairs"] == []
    assert reports["costs"]["second_ask"] == {"by": "edits", "usable": True, "applied": 1,
                                              "skipped": 0, "points_changed": False}
    # an unusable second answer: the first answer is kept, and repaired
    assert reports["clinics"]["calls"] == 2 and reports["clinics"]["final_problems"]
    assert reports["clinics"]["second_ask"]["usable"] is False
    assert "unlinked page no-such-page" in reports["clinics"]["repairs"]
    assert "no-such-page" not in payload["pages"]["clinics"]["body_md"]
    assert "second_ask" not in reports["agencies"]
    assert sorted(write.tasks()) == sorted(WRITES + ["write:costs", "write:clinics"])
    second = [call for call in write.calls if "<previous_answer>" in _flatten(call["user"])]
    assert all(call["schema"] is EDITS_SCHEMA for call in second) and len(second) == 2
    if batch:  # the second asks of one round go out together, as a second batch
        assert write.batches == [WRITES, ["write:costs", "write:clinics"]]
    again = FakeWriter(batch=batch)
    ws.run(again, FakeWriter("fake-update", batch=batch), use_batch=batch)
    assert again.tasks() == ["write:hospital"]  # asked again next run


@pytest.mark.parametrize("batch", [False, True])
def test_an_empty_body_is_asked_for_the_whole_answer_again(tmp_path: Path, batch: bool) -> None:
    ws = PagesWorkspace(tmp_path)
    write, update = _models(batch, empty_first={"costs", "clinics"}, unusable_retry={"clinics"})
    result = ws.run(write, update, use_batch=batch)
    assert list(result["failed"]) == ["clinics"] and "no body" in result["failed"]["clinics"]
    report = ws.pages()["metadata"]["pages"]["costs"]["report"]
    assert report["first_problems"] == ["the body is empty: return the whole article"]
    assert report["second_ask"] == {"by": "whole"} and report["final_problems"] == []
    second = [call for call in write.calls if "<previous_answer>" in _flatten(call["user"])]
    assert [call["task"] for call in second] == ["write:costs", "write:clinics"]
    assert all(call["schema"] == WRITE_SCHEMA for call in second)
    assert all(_flatten(call["user"]).endswith("Return the whole answer again with these "
                                               "problems fixed. Keep everything else as it was.")
               for call in second)


@pytest.mark.parametrize("batch", [False, True])
def test_an_unusable_update_keeps_the_old_page_and_is_asked_again(tmp_path: Path,
                                                                  batch: bool) -> None:
    ws = PagesWorkspace(tmp_path)
    ws.run(FakeWriter(batch=batch), FakeWriter("fake-update", batch=batch), use_batch=batch)
    before = ws.pages()
    claims = ws.claims()
    claims[8]["supporter_count"] += 1  # agencies
    ws.write_claims(claims)
    write, update = _models(batch, unusable_first={"agencies"})
    result = ws.run(write, update, use_batch=batch)
    assert list(result["failed"]) == ["agencies"] and write.calls == []
    assert update.tasks() == ["update:agencies"]  # no retry, no full write in its place
    after = ws.pages()
    assert after["pages"]["agencies"] == before["pages"]["agencies"]
    assert after["metadata"]["pages"]["agencies"] == before["metadata"]["pages"]["agencies"]
    update = FakeWriter("fake-update", batch=batch)
    assert ws.run(FakeWriter(batch=batch), update, use_batch=batch)["asked"] == 1
    assert update.tasks() == ["update:agencies"]


def test_the_sync_keyword_a_client_without_batch_and_the_config_take_the_plain_route(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name, (write, update), kwargs in (
            ("sync", (FakeWriter(batch=True), FakeWriter(batch=True)), {"use_batch": False}),
            ("no batch API", (FakeWriter(batch=True), FakeWriter()), {}),
            ("default", (FakeWriter(batch=True), FakeWriter(batch=True)), {})):
        ws = PagesWorkspace(tmp_path / name.replace(" ", "-"))
        result = ws.run(write, update, **kwargs)
        assert result["batch"] is (name == "default"), name
        assert ws.pages()["metadata"]["batch"] is result["batch"]
        assert (write.batches == []) is (name != "default") and len(write.calls) == 4
    monkeypatch.setitem(PAGES_CONFIG, "batch", False)
    write = FakeWriter(batch=True)
    assert PagesWorkspace(tmp_path / "off").run(write, FakeWriter(batch=True))["batch"] is False
    assert write.batches == []


def test_the_command_line_sync_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []
    monkeypatch.setattr(pages_run, "run", lambda **kwargs: seen.append(kwargs))
    pages_run.main(["--sync", "--only", "costs"])
    pages_run.main([])
    assert [(kw["use_batch"], kw["only"]) for kw in seen] == [(False, ["costs"]), (True, None)]


# ------------------------------------------------- the real client over a fake provider


class PagesProvider:
    """A fake Anthropic provider answering as ``FakeWriter(respond=respond)`` does;
    ``fail_polling`` makes a batch fail after it was submitted (the run dies or the connection
    drops while polling), ``fail_retries`` only a batch of retries."""

    supports_batch = True

    def __init__(self, respond: Callable[[Any, Any, str], dict[str, Any]] | None = None) -> None:
        self.max_tokens = 0
        self.usage: list[dict[str, Any]] = []
        self.fail_polling = False
        self.fail_retries = False
        self.batches: list[tuple[str | None, list[str]]] = []
        self.sync: list[str] = []
        self.model = FakeWriter(respond=respond)

    def _text(self, system: Any, user: Any, task: str) -> str:
        return json.dumps(self.model.complete_json(system, user, task), ensure_ascii=False)

    def generate(self, system: Any, user: Any, *, json_mode: bool = False,
                 response_schema: dict | None = None) -> tuple[str, bool]:
        task = ("update:" if "no_change" in json.dumps(response_schema) else "write:")
        self.sync.append(task)
        return self._text(system, user, task), False

    def generate_batch(self, requests: Sequence[BatchRequest], *, batch_id: str | None = None,
                       on_submit: Callable[[str], None] | None = None
                       ) -> dict[str, tuple[str, bool]]:
        self.batches.append((batch_id, [request.task for request in requests]))
        if batch_id is None and on_submit is not None:
            on_submit(f"batch_{len(self.batches)}")
        retries = any("<previous_answer>" in _flatten(r.user) for r in requests)
        if self.fail_polling or (self.fail_retries and retries):
            raise RuntimeError("the connection dropped while polling")
        return {r.request_id: (self._text(r.system, r.user, r.task), False) for r in requests}


def _clients(root: Path, provider: PagesProvider) -> tuple[LLMClient, LLMClient]:
    clients = []
    for effort, config in (("high", WRITE_CONFIG), ("medium", UPDATE_CONFIG)):
        client = LLMClient(provider="anthropic", model="claude-opus-5-5", cache_dir=root / "cache",
                           failure_log=root / "failures.jsonl", thinking_param=effort,
                           max_tokens=config["max_output_tokens"])
        client._provider = provider
        client.batch_state_dir = root / "batches"
        clients.append(client)
    return clients[0], clients[1]


def test_a_rerun_after_an_interrupted_batch_picks_it_up_and_pays_for_nothing_twice(
        tmp_path: Path) -> None:
    ws, provider = PagesWorkspace(tmp_path / "ws"), PagesProvider()
    provider.fail_polling = True
    with pytest.raises(RuntimeError, match="nothing was written. Run again"):
        ws.run(*_clients(tmp_path, provider))
    assert not ws.artifact.original.exists()
    assert len(list((tmp_path / "batches").glob("*.json"))) == 1  # the batch id is kept
    provider.fail_polling = False
    second = ws.run(*_clients(tmp_path, provider))
    assert second["failed"] == {} and list(ws.pages()["pages"]) == PAGES
    assert provider.batches == [(None, WRITES), ("batch_1", WRITES)]  # picked up, not sent
    assert not list((tmp_path / "batches").glob("*.json"))
    third = ws.run(*_clients(tmp_path, provider), rebuild=True)
    assert third["write"] == 4 and len(provider.batches) == 2  # every answer from the cache
    assert provider.sync == []


def test_an_interrupted_round_of_retries_is_picked_up_after_the_cached_first_round(
        tmp_path: Path) -> None:
    ws, provider = PagesWorkspace(tmp_path / "ws"), PagesProvider(_respond(bad_once={"costs"}))
    provider.fail_retries = True
    with pytest.raises(RuntimeError, match="round 2"):
        ws.run(*_clients(tmp_path, provider))
    provider.fail_retries = False
    result = ws.run(*_clients(tmp_path, provider))
    assert result["write"] == 4 and result["failed"] == {}
    assert provider.batches == [(None, WRITES), (None, ["write:costs"]),
                                ("batch_2", ["write:costs"])]
    assert ws.pages()["metadata"]["pages"]["costs"]["report"]["calls"] == 2


@pytest.mark.parametrize("first_batch", [True, False])
def test_either_route_reuses_the_answers_the_other_got(tmp_path: Path, first_batch: bool) -> None:
    ws, provider = PagesWorkspace(tmp_path / "ws"), PagesProvider()
    ws.run(*_clients(tmp_path, provider), use_batch=first_batch)
    sent = (len(provider.batches), len(provider.sync))
    assert sent == ((1, 0) if first_batch else (0, 4))
    again = ws.run(*_clients(tmp_path, provider), use_batch=not first_batch, rebuild=True)
    assert again["write"] == 4 and (len(provider.batches), len(provider.sync)) == sent


# ------------------------------------------------------------------ the estimate


def test_the_estimate_names_the_route_and_prices_the_batch_at_half(tmp_path: Path) -> None:
    ws = PagesWorkspace(tmp_path)
    write, update = FakeWriter(batch=True), FakeWriter("fake-update", batch=True)
    counter = CharTokenCounter()
    assert ws.run(write, update, estimate=True, count_tokens=counter)["batch"] is True
    assert ws.run(write, update, estimate=True, count_tokens=counter,
                  use_batch=False)["batch"] is False
    step = SERVED_STEPS.step(STEP_8)
    prices = {batch: Estimator(lambda _: partial(ws.run, write, update, use_batch=batch))(step)
              for batch in (False, True)}
    assert prices[False].usd > 0 and prices[True].usd == pytest.approx(prices[False].usd / 2)
    assert "batch price" in prices[True].counted and "batch" not in prices[False].counted
    assert write.calls == [] and update.calls == [] and not ws.artifact.original.exists()
