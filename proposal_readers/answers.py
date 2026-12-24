"""A reader's answer, checked by code before it counts: it has the answer's shape, every item of
the group has exactly one entry, no entry names another id, and each entry is as the kind asks
(``Kind.entry_problem``). The problems name items by id and quote nothing of the answer, so they
can be logged.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from typing import Any

from proposal_readers.kind import Kind
from proposal_readers.panel import Reader
from proposal_readers.round import Round
from utils.json_io import read_json_file


@dataclass(frozen=True)
class Checked:
    """An answer as checked: ``reviews`` (``{item id: the entry without its id}``) and
    ``problems`` (``[]``: it counts)."""

    reviews: dict[str, dict[str, Any]] = field(default_factory=dict)
    summary: str = ""
    problems: list[str] = field(default_factory=list)


def checked(kind: Kind, item_ids: Collection[str], answer: Any) -> Checked:
    """``answer`` (the parsed object) checked against the items of its group."""
    if (not isinstance(answer, dict) or set(answer) != {"reviews", "summary"}
            or not isinstance(answer["reviews"], list) or not isinstance(answer["summary"], str)):
        return Checked(problems=["an answer is {reviews: [entry], summary: text}"])
    reviews: dict[str, dict[str, Any]] = {}
    problems: list[str] = []
    for number, entry in enumerate(answer["reviews"], start=1):
        item_id = entry.get("id") if isinstance(entry, dict) else None
        if not isinstance(item_id, str) or item_id not in item_ids:
            problems.append(f"entry {number} names no item of the group")
            continue
        if item_id in reviews:
            problems.append(f"{item_id}: more than one entry")
            continue
        problem = kind.entry_problem(entry)
        if problem:
            problems.append(f"{item_id}: {problem}")
        reviews[item_id] = {key: value for key, value in entry.items() if key != "id"}
    problems += [f"{item_id}: no entry" for item_id in item_ids if item_id not in reviews]
    return Checked(reviews, answer["summary"], problems)


def valid_reviews(kind: Kind, stage: Round, group: dict[str, Any], reader: Reader
                  ) -> dict[str, dict[str, Any]] | None:
    """The reviews of the reader's file of a group (``None``: there is no valid file)."""
    try:
        stored = read_json_file(stage.review_path(group["name"], reader))
        entries = [{"id": item_id, **review} for item_id, review in stored["reviews"].items()]
        found = checked(kind, stage.item_ids(group),
                        {"reviews": entries, "summary": stored["summary"]})
    except FileNotFoundError:
        return None
    except (ValueError, KeyError, TypeError, AttributeError):  # not a review file
        return None
    return None if found.problems else found.reviews
