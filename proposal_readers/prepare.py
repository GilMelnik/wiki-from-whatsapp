"""``prepare``: a round's groups, items and prompts from the proposals that wait now.

Pages are packed whole into groups, the longest first, each into the first group where neither
its words nor its items pass the caps (a page above a cap has a group of its own). With
``refix_of`` it is a SECOND READING: the corrected proposals of that round's ``refix.json``
(``{item id: {the version's fields, "by": [who wrote it]}}``) under the ids of the ones they
correct, with the same brief, so the readers are not told that they are corrections; every one
must fit its page alone. A kind without second readings (``Kind.second_reading``) refuses it.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Any

from page_engine.fixes.reviews_file import VERSIONS, in_version
from page_engine.runs.page_files import PageFiles
from proposal_readers.kind import Kind, Packet, ProposalsNow, page_of, reason
from proposal_readers.panel import READERS_CONFIG, StageError, panel_of
from proposal_readers.round import Round
from utils.json_io import write_json_file
from utils.logging_setup import git_commit
from utils.timestamps import utc_now_z


def grouped(packets: Sequence[Packet], max_words: int, max_items: int) -> list[dict[str, Any]]:
    """``[{name, pages, words, items}]`` (see the module docstring)."""
    groups: list[dict[str, Any]] = []
    for packet in sorted(packets, key=lambda packet: -packet.words):
        home = next((group for group in groups if group["words"] + packet.words <= max_words
                     and group["items"] + len(packet.items) <= max_items), None)
        if home is None:
            home = {"name": f"G{len(groups) + 1:02d}", "pages": [], "words": 0, "items": 0}
            groups.append(home)
        home["pages"].append(packet.page_id)
        home["words"] += packet.words
        home["items"] += len(packet.items)
    return groups


def _block(tag: str, text: str) -> str:
    return f"<{tag}>\n{text}\n</{tag}>"


def user_message(instructions: str, packets: Sequence[Packet],
                 shared: Mapping[str, str] | None = None) -> str:
    """The user message of a group: the instructions, what every group is shown (``shared``, by
    tag) and each page's block (at call time a line that names the reader goes before it,
    ``proposal_readers.read``)."""
    before = {"editor_instructions": instructions, **(shared or {})}
    pages = ["\n".join([f'<page id="{packet.page_id}">',
                        *(_block(part.tag, part.text) for part in packet.parts()), "</page>"])
             for packet in packets]
    return "\n\n".join([*(_block(tag, text) for tag, text in before.items()), *pages]) + "\n"


def corrected(now: ProposalsNow, first: Round) -> dict[str, list[dict[str, Any]]]:
    """The corrected proposals of ``first`` by page, each checked alone on its page."""
    versions = VERSIONS[now.name]
    pages: dict[str, list[dict[str, Any]]] = {}
    refused: dict[str, str] = {}
    for item_id, given in first.read(first.refix_path).items():
        version = {key: value for key, value in given.items() if key != "by"}
        by = given.get("by")
        proposal = now.waiting(page_of(item_id)).get(item_id)
        if versions.problem(version) or not isinstance(by, list) or not by:
            refused[item_id] = f"it needs {', '.join(versions.fields)} and by (a list of names)"
        elif proposal is None:
            refused[item_id] = "not proposed now"
        else:
            corrected_one = in_version(proposal, version, now.name)
            problem = now.problem(corrected_one)
            if problem:
                refused[item_id] = reason(problem)
            pages.setdefault(page_of(item_id), []).append(corrected_one)
    if refused:
        raise StageError(f"{len(refused)} corrected proposals cannot be made: {refused}")
    return pages


def prepare(kind: Kind, stage: Round, files: PageFiles, logger: logging.Logger, *,
            max_words: int | None = None, max_items: int | None = None,
            refix_of: str | None = None) -> None:
    """Write the round ``stage`` (refused when it has packets already)."""
    if stage.packets.exists():
        raise StageError(f"the round {stage.name} already has packets; name another round")
    if refix_of and not kind.second_reading:
        raise StageError(f"{kind.name} have no second reading (--refix-of): a corrected version is "
                         "the orchestrator's own pick, and waits for the owner")
    max_words = max_words or kind.config["max_words_per_group"]
    max_items = max_items or kind.config["max_items_per_group"]
    panel = kind.config["panel"]
    panel_of(panel)
    now = kind.now(files)
    pages = corrected(now, Round(stage.rounds, refix_of)) if refix_of else now.pages()
    packets = {page_id: now.packet(page_id, proposals) for page_id, proposals in pages.items()}
    if not packets:
        raise StageError(f"no {kind.name} proposal waits for a decision; nothing to read")
    groups = grouped(list(packets.values()), max_words, max_items)
    shared = now.shared()
    items = {item_id: item for group in groups for page_id in group["pages"]
             for item_id, item in packets[page_id].items.items()}
    stage.prompts.mkdir(parents=True, exist_ok=True)
    stage.system_path.write_text(kind.brief, encoding="utf-8")
    for group in groups:
        folder = stage.packets / group["name"]
        folder.mkdir(parents=True)
        shown = [packets[page_id] for page_id in group["pages"]]
        for packet in shown:
            for part in packet.parts():
                (folder / f"{packet.page_id}.{part.ending}").write_text(part.text, encoding="utf-8")
        stage.prompt_path(group["name"]).write_text(
            user_message(kind.instructions, shown, shared), encoding="utf-8")
    write_json_file(groups, stage.groups_path)
    write_json_file(items, stage.items_path)
    write_json_file({
        "kind": kind.name, "round": stage.name, "created_at": utc_now_z(),
        "git_commit": git_commit(), "config": READERS_CONFIG, "max_words_per_group": max_words,
        "max_items_per_group": max_items, "panel": panel,
        "counts": {"pages": len(packets), "items": len(items), "groups": len(groups)},
        "refix_of": refix_of}, stage.info_path)
    listed = ", ".join(f"{group['name']} {len(group['pages'])}p/{group['words']}w/"
                       f"{group['items']}i" for group in groups)
    logger.info(f"{stage.folder}: {len(packets)} pages, {len(items)} "
                f"{'corrected ' if refix_of else ''}items, {len(groups)} groups: {listed}")
