"""One round of the readers' stage: its folder ``<data dir>/<the kind's step folder>/
<readers.rounds_folder>/<ROUND>/`` (private: it holds page and claim text) and its files:

- ``round.json``: ``{kind, round, created_at, git_commit, config, max_words_per_group,
  max_items_per_group, panel, counts, refix_of}``;
- ``groups.json``: ``[{name, pages, words, items}]``; ``groups/G<nn>/<page>.page.md``,
  ``<page>.edits.md`` and any others of the kind (``Packet.parts``): what the readers are shown
  of each page;
- ``items.json``: ``{item id: {page, ...}}``, the items the readers judge (the rest of an entry
  is the kind's);
- ``prompt/system.md`` and ``prompt/G<nn>.md``: the prompts as the readers get them;
- ``reviews/G<nn>-<A|B|C>.json``: each reader's valid review; ``failed/``: the answers that did
  not count;
- ``outcome.json``, ``mine/`` and ``wait/``: ``proposal_readers.collect``;
- ``refix.json``, written by the orchestrator: the corrected proposals a second reading takes.
"""

from __future__ import annotations

import json
from functools import cached_property
from pathlib import Path
from typing import Any

from proposal_readers.panel import Reader, StageError, panel_of
from utils.json_io import read_json_file


class Round:
    """The round ``name`` under ``rounds`` (the kind's folder of rounds)."""

    def __init__(self, rounds: Path, name: str) -> None:
        if name in ("", "..") or Path(name).name != name:
            raise StageError(f"a round's name is a plain folder name, not {name!r}")
        self.rounds = rounds
        self.name = name
        self.folder = rounds / name
        self.info_path = self.folder / "round.json"
        self.groups_path = self.folder / "groups.json"
        self.items_path = self.folder / "items.json"
        self.packets = self.folder / "groups"
        self.prompts = self.folder / "prompt"
        self.system_path = self.prompts / "system.md"
        self.failed = self.folder / "failed"
        self.outcome_path = self.folder / "outcome.json"
        self.refix_path = self.folder / "refix.json"

    def read(self, path: Path) -> Any:
        """The JSON value of one of the round's files."""
        try:
            return read_json_file(path)
        except FileNotFoundError:
            raise StageError(f"the round {self.name} has no {path.relative_to(self.folder)}: run "
                             "the command before this one first") from None
        except json.JSONDecodeError as exc:
            raise StageError(f"{path} is not valid JSON: {exc}") from exc

    @cached_property
    def info(self) -> dict[str, Any]:
        return self.read(self.info_path)

    @cached_property
    def groups(self) -> list[dict[str, Any]]:
        return self.read(self.groups_path)

    @cached_property
    def items(self) -> dict[str, dict[str, Any]]:
        return self.read(self.items_path)

    @cached_property
    def panel(self) -> list[Reader]:
        """The panel the round was prepared for."""
        return panel_of(self.info["panel"])

    @property
    def first(self) -> Round | None:
        """The round whose corrected proposals this one reads again (``None``: a first
        reading)."""
        return Round(self.rounds, self.info["refix_of"]) if self.info["refix_of"] else None

    def item_ids(self, group: dict[str, Any]) -> list[str]:
        return [item_id for item_id, item in self.items.items() if item["page"] in group["pages"]]

    def prompt_path(self, group: str) -> Path:
        return self.prompts / f"{group}.md"

    def review_path(self, group: str, reader: Reader) -> Path:
        return self.folder / "reviews" / f"{group}-{reader.letter}.json"
