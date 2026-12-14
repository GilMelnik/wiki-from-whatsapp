"""The conversations tool of the review server: ``python -m review_tool --tool threads``.

The owner checks step 1's split of the chat into conversations and corrects it: which
messages belong together, where a conversation starts and ends. In gold-window mode the same
screens serve the hand-tagging of the gold windows. Endpoints, under ``/api/threads``:

- ``GET  /summary``           the file's state (``ready`` | ``old_format`` + ``problem``), the
  gold windows (``index, start, end, message_count, thread_ids, done``), the undo offer,
  ``quiet_minutes`` (step 1's pause rule) and ``context_step``
- ``GET  /threads?q&sort``     one row per thread (``sort`` = time | size; ``q`` searches the
  messages' text and senders)
- ``GET  /view?thread | window [&include …] [&context first-last …]``  the blocks of the
  thread view (a thread, its split parts, the conversations right around it) or of a gold
  window, plus whole threads to ``include`` and stretches of the chat to show as context
  (``review_tool.tools.threads.views``)
- ``POST /windows/{index}/done``  ``{done}`` → the windows (``gold_progress.json``)
- ``POST /move``   ``{message_ids, target_id | null}`` (null: a new conversation)
- ``POST /merge``  ``{thread_ids}`` (the earliest keeps its id)
- ``POST /undo``   takes back the newest edit of this session
  Edits answer ``{label, focus, created?, removed?, summary}``.
- ``GET  /knowledge``              the labels: ``{ready, reason, threshold, manual_count,
  needs_label_count, changed_count}``
- ``GET  /knowledge/{thread_id}``  ``{thread_id, label}``: the label in force, with step 2's own
  answer (``label`` null when the conversation has none)
- ``POST /knowledge/{thread_id}``  ``{value: true | false | null}``: the owner's label for the
  conversation as it is now, or (null) take it away; saved in step 2's edited file
  (``review_tool.tools.threads.knowledge``). Nothing here runs step 2.

``GET /threads`` also takes ``knowledge`` = all | yes | no | manual (set by hand) |
needs_label | changed (made or changed by the owner's edits), ``updated`` (only the
conversations that hold a message the last update brought) and ``keep`` = thread ids listed
whatever the filter (the ones labelled since the filter was chosen, so the list does not jump);
every row carries its ``knowledge`` label, ``update`` (``["new"]``: every message is of the last
update; ``["new_messages"]``: an older conversation that grew; else ``[]``) and
``update_count`` (how many of its messages the last update brought). The summary also says
which update that is (``last_update: {chat_until, problem} | null``, ``update_run.last_update``; the
driver's state is watched, so a new update shows without a restart) and ``updated`` (how many
conversations hold a message of it); in ``GET /view`` a message of the last update carries
``in_last_update: true``.

Errors: unknown thread, message or window → 404; an edit that does not fit, nothing to undo,
an old-format file, a label before step 2 ever ran → 409; a bad ``context`` range → 422; the
file locked by a step → 423 (the frame's write guard also answers 423 while step 1 or step 2
runs).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from review_tool.artifacts import ArtifactGraph
from review_tool.registry import ToolSpec
from review_tool.stores import StoreHandle
from review_tool.tools.threads.gold_windows import GoldWindows
from review_tool.tools.threads.history import EditHistory
from review_tool.tools.threads.knowledge import KnowledgeFilter, KnowledgeLabels, passes
from review_tool.tools.threads.operations import EditRefused, UnknownItem
from review_tool.tools.threads.store import OldFormat, ThreadsStore
from review_tool.tools.threads.views import REVIEW_CONFIG, SortKind, parse_ranges
from update_run.last_update import LatestUpdate, latest_update
from utils.paths import UPDATE_STATE_PATH

THREADS_KEY = "threads"
EXPORT_KEY = "export"
CLASSIFIED_KEY = "classified"
# Why a conversation is "changed by the last update" (a row's ``update``).
NEW, NEW_MESSAGES = "new", "new_messages"


class MoveRequest(BaseModel):
    message_ids: list[str] = Field(min_length=1)
    target_id: str | None = None


class MergeRequest(BaseModel):
    thread_ids: list[str] = Field(min_length=2)


class DoneRequest(BaseModel):
    done: bool


class LabelRequest(BaseModel):
    value: bool | None


def threads_handle(
    graph: ArtifactGraph, gold: GoldWindows, *, lock_timeout: float | None = None
) -> StoreHandle[ThreadsStore]:
    """The conversations store over ``graph``'s files: this tool's own, and what another tool
    reads a conversation through (the Plan tool's claim dialog)."""
    threads = graph.node(THREADS_KEY)
    export = graph.node(EXPORT_KEY).original
    history = EditHistory(int(REVIEW_CONFIG["undo_depth"]))
    return StoreHandle(
        partial(ThreadsStore, threads.original, threads.edited, export, gold, history),
        graph.files(*ThreadsTool.READS),
        lock_paths=graph.files(THREADS_KEY),
        lock_timeout=lock_timeout,
    )


class ThreadsTool:
    NAME = "threads"
    TITLE = "Conversations"
    READS = (THREADS_KEY, EXPORT_KEY)
    # Step 2's file is optional here (the label control waits for it), so it is not a read the
    # frame reports as missing; writing it makes the write guard refuse labels while step 2 runs.
    WRITES = (THREADS_KEY, CLASSIFIED_KEY)

    def __init__(
        self,
        graph: ArtifactGraph,
        *,
        gold: GoldWindows | None = None,
        update_state: Path = UPDATE_STATE_PATH,
        lock_timeout: float | None = None,
    ) -> None:
        self.gold = GoldWindows.from_config() if gold is None else gold
        self._update: StoreHandle[LatestUpdate] = StoreHandle(
            partial(latest_update, update_state), (update_state,))
        self.store_handle = threads_handle(graph, self.gold, lock_timeout=lock_timeout)
        classified = graph.node(CLASSIFIED_KEY)
        self._labels: StoreHandle[KnowledgeLabels] = StoreHandle(
            partial(KnowledgeLabels, classified.original, classified.edited),
            graph.files(CLASSIFIED_KEY),
            lock_timeout=lock_timeout,
        )
        router = APIRouter()
        router.add_api_route("/summary", self.summary, methods=["GET"])
        router.add_api_route("/threads", self.rows, methods=["GET"])
        router.add_api_route("/view", self.view, methods=["GET"])
        router.add_api_route("/windows/{index}/done", self.set_done, methods=["POST"])
        router.add_api_route("/move", self.move, methods=["POST"])
        router.add_api_route("/merge", self.merge, methods=["POST"])
        router.add_api_route("/undo", self.undo, methods=["POST"])
        router.add_api_route("/knowledge", self.knowledge, methods=["GET"])
        router.add_api_route("/knowledge/{thread_id}", self.label, methods=["GET"])
        router.add_api_route("/knowledge/{thread_id}", self.set_label, methods=["POST"])
        self.spec = ToolSpec(
            name=self.NAME, title=self.TITLE, router=router, reads=self.READS, writes=self.WRITES
        )

    def summary(self) -> dict[str, Any]:
        store = self.store_handle.get()
        update = self._update.get()
        return {**store.summary(), "last_update": update.summary(),
                "updated": sum(1 for thread in store.threads if _brought(thread, update))}

    def rows(
        self,
        q: str = "",
        sort: SortKind = "time",
        knowledge: KnowledgeFilter = "all",
        updated: bool = False,
        keep: list[str] = Query([]),
    ) -> dict[str, Any]:
        store = self.store_handle.get()
        with _as_http_errors():
            views = store.views
            answer = views.rows(q, sort)
        labels = self._labels.get()
        update = self._update.get()
        changed = store.changed_ids if knowledge == "changed" else set()
        kept = set(keep)
        items = []
        for row in answer["items"]:
            thread = views.by_id[row["thread_id"]]
            label = labels.label(thread)
            count = _brought(thread, update)
            if row["thread_id"] in kept or (passes(label, knowledge, row["thread_id"] in changed)
                                            and (count or not updated)):
                reasons = [] if not count else [NEW] if count == row["size"] else [NEW_MESSAGES]
                items.append({**row, "knowledge": label, "update": reasons, "update_count": count})
        return {**answer, "items": items, "knowledge": knowledge, "updated": updated}

    def view(
        self,
        thread: str | None = None,
        window: int | None = Query(None, ge=0),
        include: list[str] = Query([]),
        context: list[str] = Query([]),
    ) -> dict[str, Any]:
        try:
            ranges = parse_ranges(context)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        with _as_http_errors():
            views = self.store_handle.get().views
            if thread is not None:
                return _marked(views.thread_view(thread, include, ranges, window), self._update.get())
            if window is not None:
                return _marked(views.window_view(window, include, ranges), self._update.get())
        raise HTTPException(status_code=422, detail="Name a conversation (thread=…) or a gold window (window=…).")

    def set_done(self, index: int, body: DoneRequest) -> list[dict[str, Any]]:
        with _as_http_errors():
            self.gold.set_done(index, body.done)
            return self.store_handle.get().summary()["windows"]

    def move(self, body: MoveRequest) -> dict[str, Any]:
        with _as_http_errors(), self.store_handle.mutate() as store:
            return store.apply(store.editor().move(body.message_ids, body.target_id))

    def merge(self, body: MergeRequest) -> dict[str, Any]:
        with _as_http_errors(), self.store_handle.mutate() as store:
            return store.apply(store.editor().merge(body.thread_ids))

    def undo(self) -> dict[str, Any]:
        with _as_http_errors(), self.store_handle.mutate() as store:
            return store.undo()

    def knowledge(self) -> dict[str, Any]:
        store = self.store_handle.get()
        return self._labels.get().state(store.threads, store.changed_ids)

    def label(self, thread_id: str) -> dict[str, Any]:
        with _as_http_errors():
            thread = self.store_handle.get().views.thread(thread_id)
        return {"thread_id": thread_id, "label": self._labels.get().label(thread)}

    def set_label(self, thread_id: str, body: LabelRequest) -> dict[str, Any]:
        with _as_http_errors():
            thread = self.store_handle.get().views.thread(thread_id)
            with self._labels.mutate() as labels:
                return {"thread_id": thread_id, "label": labels.set(thread, body.value)}


def _brought(thread: dict[str, Any], update: LatestUpdate) -> int:
    """How many of the conversation's messages the last update brought."""
    return update.brought(message["id"] for message in thread["messages"])


def _marked(view: dict[str, Any], update: LatestUpdate) -> dict[str, Any]:
    """The view with ``in_last_update: true`` on every message the last update brought."""
    if not update.message_ids:
        return view
    for block in view["blocks"]:
        block["messages"] = [{**message, "in_last_update": True}
                             if str(message["id"]) in update.message_ids else message
                             for message in block["messages"]]
    return view


@contextmanager
def _as_http_errors() -> Iterator[None]:
    """Turn the store's own errors into HTTP errors whose detail the page shows as is."""
    try:
        yield
    except (UnknownItem, IndexError) as exc:
        raise HTTPException(status_code=404, detail=exc.args[0]) from exc
    except (EditRefused, OldFormat) as exc:
        raise HTTPException(status_code=409, detail=exc.args[0]) from exc

