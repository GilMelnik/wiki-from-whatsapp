"""How a call reaches a reader: the interface of the two routes.

A ``Route`` takes ``Call``s and gives back an ``Answer`` for each as it comes: the parsed object,
or why there is none. It does not judge the answer. ``proposal_readers.claude_route`` runs the
Claude Code command on the machine's own login, ``proposal_readers.api_route`` the project's LLM
client.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from proposal_readers.panel import Reader, StageError


class RouteError(StageError):
    """Something is wrong with the route itself: the whole ``read`` stops."""


@dataclass(frozen=True)
class Call:
    """One request to one reader (``id``: ``G<nn>-<letter>``) about ``items`` items. ``again``:
    an answer to this same request came and did not count, so a stored copy of it must not be
    served."""

    id: str
    reader: Reader
    system: str
    user: str
    schema: Mapping[str, Any]
    items: int
    again: bool = False

    @property
    def chars(self) -> int:
        return len(self.system) + len(self.user)


@dataclass(frozen=True)
class Answer:
    """What came back for ``call``: ``value``, or ``error`` (why there is none); ``raw``: the
    text it came as, when the route has it; ``usage``: the tokens as reported."""

    call: Call
    value: Any = None
    error: str = ""
    usage: dict[str, Any] = field(default_factory=dict)
    raw: str = ""


class Route(ABC):
    """One way to ask the readers; ``name``: as ``--route`` names it. ``paid``: its calls cost
    money, so they need ``--pay``."""

    name: str
    paid: bool

    @abstractmethod
    def ask(self, calls: Sequence[Call]) -> Iterator[Answer]:
        """The answers of ``calls``, each as it comes, in any order (``RouteError``: stop)."""

    @abstractmethod
    def estimate(self, calls: Sequence[Call]) -> list[str]:
        """What ``calls`` would take, for the log; no call is made."""

    @abstractmethod
    def spent(self, answers: Sequence[Answer]) -> list[str]:
        """What ``answers`` took, for the log, from their reported usage."""
