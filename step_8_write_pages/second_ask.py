"""The page writer's second ask: one more request when a first answer fails its checks.

The second request is the first one (same system prompt, same catalogue segment, same page
material) with the previous answer and the problems found in it appended, so the cached
prefix of the first request is read again. What it asks for depends on the problems:

- By edits (``EDITS_SCHEMA``, the usual case): the model returns only what changes:
  ``body_edits`` (``{old, new}`` replacements in the previous body), ``points_changed`` and,
  when it is true, the complete new ``points`` and ``left_out``. ``questions`` and
  ``related`` stay as they were. ``SecondAsk.patched`` applies the edits in order: an
  ``old`` that occurs exactly once in the body as it stands is replaced (``find_once``),
  any other is skipped and counted. A second answer that is not that shape, or one whose
  edits were all skipped and whose points did not change, is unusable: the first answer is
  kept (and repaired, like any answer that is still wrong).
- Whole (``retry_prompt``, the request's own schema): only when the first body is empty, as
  there is nothing to edit; the model returns the whole answer again.

Either way there is no third request. ``SecondAsk.record`` describes the second ask for the
page's report: ``{by: "edits", usable, applied, skipped, points_changed}`` or ``{by: "whole"}``.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from step_8_write_pages.prompts import POINTS_PROPERTIES, object_schema
from utils.llm_client import CacheSegment

EDITS = "edits"
WHOLE = "whole"
EDIT_SCHEMA = object_schema({"old": {"type": "string"}, "new": {"type": "string"}})
EDITS_SCHEMA = object_schema({
    "body_edits": {"type": "array", "items": EDIT_SCHEMA},
    "points_changed": {"type": "boolean"},
    **POINTS_PROPERTIES,
})
_POINT_KEYS = {"points": ("kind", "statement", "claims"), "left_out": ("claim", "reason")}

_WHOLE_ANSWER = ("\nReturn the whole answer again with these problems fixed. Keep everything "
                 "else as it was.")
_ONLY_THE_CHANGES = """
Fix these problems and change nothing else. Do not return the whole answer again: return \
only what changes, as a JSON object:
- `body_edits`: the changes to the body of your previous answer, in the order they are to be \
made. Each is `{old, new}`: `old` is a piece of the previous body copied exactly, marks and \
links included, long enough to occur only once in it; `new` is the text that replaces it. To \
add text, take the sentence before the place as `old` and return it followed by the addition \
as `new`. An empty `new` deletes `old`. Two edits never touch the same text.
- `points_changed`: true when the points or the claims left out must change, false otherwise.
- `points` and `left_out`: when `points_changed` is true, the complete new lists (they \
replace the previous ones); when it is false, empty lists (they are ignored).
`questions` and `related` stay as they were."""


def _with_problems(user: list[CacheSegment], answer: Mapping[str, Any],
                   problems: Sequence[str], instruction: str) -> list[CacheSegment]:
    """``user`` with the previous answer, its problems and ``instruction`` appended."""
    listed = "\n".join(f"- {problem}" for problem in problems)
    note = (
        "\n\n<previous_answer>\n" + json.dumps(dict(answer), ensure_ascii=False)
        + "\n</previous_answer>\n\nYour previous answer (above) broke these rules:\n" + listed
        + instruction
    )
    return [*user[:-1], CacheSegment(user[-1].text + note)]


def retry_prompt(user: list[CacheSegment], answer: Mapping[str, Any],
                 problems: Sequence[str]) -> list[CacheSegment]:
    """The same request again, with the previous answer and what was wrong with it; the
    whole answer is asked for again."""
    return _with_problems(user, answer, problems, _WHOLE_ANSWER)


def edits_prompt(user: list[CacheSegment], answer: Mapping[str, Any],
                 problems: Sequence[str]) -> list[CacheSegment]:
    """The same request again, with the previous answer and what was wrong with it; only the
    changes are asked for (``EDITS_SCHEMA``)."""
    return _with_problems(user, answer, problems, _ONLY_THE_CHANGES)


def find_once(text: str, old: str) -> int | None:
    """Where ``old`` starts when it occurs exactly once in ``text`` (overlapping occurrences
    counted), else None."""
    start = text.find(old)
    return start if old and start >= 0 and text.find(old, start + 1) < 0 else None


def _list_of(value: Any, keys: Sequence[str]) -> bool:
    return isinstance(value, list) and all(
        isinstance(item, dict) and all(key in item for key in keys) for item in value)


def _shaped(raw: Any) -> bool:
    """Whether ``raw`` is an answer to the second ask by edits (``EDITS_SCHEMA``)."""
    if not isinstance(raw, dict) or not isinstance(raw.get("points_changed"), bool):
        return False
    edits = raw.get("body_edits")
    if not isinstance(edits, list) or not all(
            isinstance(edit, dict) and isinstance(edit.get("old"), str)
            and isinstance(edit.get("new"), str) for edit in edits):
        return False
    return not raw["points_changed"] or all(
        _list_of(raw.get(name), keys) for name, keys in _POINT_KEYS.items())


@dataclass(frozen=True)
class SecondAsk:
    """The second request of a page (``user``, ``schema``), the checked first answer it
    starts from and the problems found in it."""

    user: list[CacheSegment]
    schema: dict[str, Any]
    first: Mapping[str, Any]
    problems: list[str]

    @property
    def by_edits(self) -> bool:
        return self.schema is EDITS_SCHEMA

    def patched(self, raw: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        """The answer to finish the page with, and the report's record of the second ask:
        the first answer with the edits of ``raw`` applied (and its points when they
        changed), or the first answer itself when ``raw`` is unusable."""
        first = dict(self.first)
        if not _shaped(raw):
            return first, self.record(usable=False)
        body, applied, skipped = first["body"], 0, 0
        for edit in raw["body_edits"]:
            start = find_once(body, edit["old"])
            if start is None:
                skipped += 1
                continue
            body = body[:start] + edit["new"] + body[start + len(edit["old"]):]
            applied += 1
        changed = raw["points_changed"]
        record = self.record(usable=bool(applied or changed), applied=applied, skipped=skipped,
                             points_changed=changed)
        if not record["usable"]:
            return first, record
        answer = {**first, "body": body}
        if changed:
            answer.update(points=raw["points"], left_out=raw["left_out"])
        if applied and answer.get("no_change"):
            answer["no_change"] = False  # an update whose text the edits changed
        return answer, record

    def record(self, *, usable: bool = True, applied: int = 0, skipped: int = 0,
               points_changed: bool = False) -> dict[str, Any]:
        """The second ask as the page's report keeps it (see the module docstring)."""
        if not self.by_edits:
            return {"by": WHOLE}
        return {"by": EDITS, "usable": usable, "applied": applied, "skipped": skipped,
                "points_changed": points_changed}


def second_ask(user: list[CacheSegment], schema: dict[str, Any], answer: Mapping[str, Any],
               problems: list[str]) -> SecondAsk:
    """The second ask of a request (``user``, ``schema``) whose checked ``answer`` has
    ``problems``: by edits, or the whole answer again when its body is empty."""
    if not answer["body"].strip():
        return SecondAsk(retry_prompt(user, answer, problems), schema, answer, problems)
    return SecondAsk(edits_prompt(user, answer, problems), EDITS_SCHEMA, answer, problems)
