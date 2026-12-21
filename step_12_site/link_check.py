"""The link check: can the web addresses the wiki's pages name be opened, and where do they lead.

Step 12 makes a link only of an address that opens (``step_12_site.web_links``). This module
opens every web address of the pages (e-mail addresses cannot be opened) and keeps what it
found in ``web_links.json`` (``WEB_LINKS_PATH``, step 12's data folder, written with a backup)::

    {"links": {"<target of the address as written>": {
        "pages": ["<page id>"], "verdict": "ok", "opens": "<the target that opened>",
        "http": 200, "final": "<where it ended>", "title": "<the page's title>",
        "error": null, "by": "request", "checked_at": "<UTC time>"}},
     "metadata": {"config", "git_commit", "updated_at"}}

How an address is opened (``LinkChecks.check``): first by a plain request with a browser's
headers (``open_plain``), all the addresses at once; an address that does not answer that way
is opened in a real browser (``step_12_site.browser``), because many sites refuse a program
and answer a person. A site's bare name (``gov.il``) is tried as written and then behind
``www.``; the first that opens is its ``opens``.

The verdicts:

- ``ok``: it opens, on the site that was written and at the page that was written;
- ``moved``: it opens on the same site at another page (the page may be gone; a link is made);
- ``elsewhere``: it opens on ANOTHER site (a shortened address, a company that was bought, or
  a name someone else took over). No link is made unless the owner approved where it leads:
  the site is one of ``trusted_sites`` (sites any address may lead to), or
  ``approved_destinations`` names it for this address (``{target as written: site}``); an
  approval counts only while the address still ends on that site;
- ``broken``: it does not open (no such site, an error, an HTTP status of 400 or more);
- ``unverified``: the site refused the plain request (``refused_statuses``) and no browser was
  there to ask again.

Some sites answer a person and refuse this computer. An address the owner opened themselves
and approved (``approved_addresses``: the target as written) becomes a link while this
computer cannot open it (``broken`` or ``unverified``); once it opens here, it goes by where
it leads, like any other address.

``problems`` lists every address that is not ``ok`` (an approved ``elsewhere`` and an approved
address are left out): the build warns about each. A record is opened again after ``recheck_days``; a build with
nothing due opens nothing. The settings are ``site.web_links.check`` of config.json; the
request names no project and no person.
"""

from __future__ import annotations

import html
import logging
import re
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from step_12_site.web_links import BARE, MAIL, Address
from utils.config import section
from utils.json_io import read_json_if_present
from utils.logging_setup import git_commit
from utils.paths import STEP_12, step_path
from utils.reconcile import guarded_write
from utils.timestamps import utc_now

CHECK_CONFIG = section("site")["web_links"]["check"]
WEB_LINKS_PATH = step_path(STEP_12, CHECK_CONFIG["file"])
OK, MOVED, ELSEWHERE, BROKEN, UNVERIFIED = "ok", "moved", "elsewhere", "broken", "unverified"
REQUEST, BROWSER = "request", "browser"
_RECORD_KEYS = frozenset({"pages", "verdict", "opens", "http", "final", "title", "error", "by", "checked_at"})
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.DOTALL | re.IGNORECASE)


@dataclass(frozen=True)
class Opened:
    """One try at opening an address: the HTTP status, where it ended and the page's title,
    or the error; ``by``: a plain request or the browser."""

    by: str
    http: int | None = None
    final: str | None = None
    title: str | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.http is not None and self.http < 400


Opener = Callable[[str], Opened]
BrowserFactory = Callable[[], AbstractContextManager[Opener]]


def short_title(text: str | None) -> str | None:
    """A page title on one line, at most ``title_max_chars`` characters; ``None`` for none."""
    title = " ".join(html.unescape(text or "").split())
    return title[: CHECK_CONFIG["title_max_chars"]] or None


def open_plain(address: str) -> Opened:
    """``address`` asked for once with a browser's headers, its redirects followed."""
    headers = {"User-Agent": CHECK_CONFIG["user_agent"], "Accept-Language": CHECK_CONFIG["accept_language"],
               "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
    try:
        with httpx.Client(follow_redirects=True, timeout=CHECK_CONFIG["timeout_seconds"], headers=headers) as client:
            response = client.get(address)
    except (httpx.HTTPError, httpx.InvalidURL) as error:
        return Opened(REQUEST, error=f"{type(error).__name__}: {error}")
    title = _TITLE.search(response.text[: CHECK_CONFIG["title_scan_chars"]])
    return Opened(REQUEST, response.status_code, str(response.url), short_title(title.group(1) if title else None))


def _site(address: str) -> str:
    """The site an address is on: its host in lower case, without a leading ``www.``."""
    return urlsplit(address).netloc.lower().removeprefix("www.")


def _page(address: str) -> str:
    return urlsplit(address).path.rstrip("/")


def verdict(target: str, result: Opened) -> str:
    """The verdict on the address ``target`` from the last try at opening it (module docstring)."""
    if not result.ok:
        refused = result.by == REQUEST and result.http in CHECK_CONFIG["refused_statuses"]
        return UNVERIFIED if refused else BROKEN
    if _site(result.final) != _site(target):
        return ELSEWHERE
    written, ended = _page(target), _page(result.final)
    return OK if not written or ended == written or ended.startswith(f"{written}/") else MOVED


def _linked(target: str, record: Mapping[str, Any]) -> bool:
    """Whether the address ``target`` becomes a link, by its record (module docstring)."""
    if record["verdict"] == ELSEWHERE:
        site = _site(record["final"])
        return site in CHECK_CONFIG["trusted_sites"] or CHECK_CONFIG["approved_destinations"].get(target) == site
    if record["verdict"] in (BROKEN, UNVERIFIED):
        return target in CHECK_CONFIG["approved_addresses"]
    return True


def _load(path: Path) -> dict[str, dict[str, Any]]:
    """The stored records of ``path`` (none when there is no file); ``ValueError`` names a broken one."""
    payload = read_json_if_present(path)
    if payload is None:
        return {}
    if not isinstance(payload, dict) or not isinstance(payload.get("links"), dict):
        raise ValueError(f"{path} has no 'links' object")
    for target, record in payload["links"].items():
        if not isinstance(record, dict) or not _RECORD_KEYS <= record.keys():
            raise ValueError(f"{path}: the record of {target!r} needs {sorted(_RECORD_KEYS)}")
    return payload["links"]


class LinkChecks:
    """The link check of one build: the stored records of ``path`` for the web addresses of
    ``addresses`` (``{page id: the addresses of its text}``), and the opening of those due."""

    def __init__(self, path: Path, addresses: Mapping[str, Sequence[Address]]) -> None:
        self.path = path
        self.stored = _load(path)
        self.tries: dict[str, tuple[str, ...]] = {}
        on_pages: dict[str, set[str]] = {}
        for page_id, found in addresses.items():
            for address in found:
                if address.kind != MAIL:
                    behind_www = (f"https://www.{address.text}",) if address.kind == BARE else ()
                    self.tries[address.target] = max(self.tries.get(address.target, ()),
                                                     (address.target, *behind_www), key=len)
                    on_pages.setdefault(address.target, set()).add(page_id)
        self.pages = {target: sorted(page_ids) for target, page_ids in on_pages.items()}
        self.records = {target: {**self.stored[target], "pages": pages}
                        for target, pages in self.pages.items() if target in self.stored}

    def due(self) -> list[str]:
        """The targets to open now: never opened, or opened more than ``recheck_days`` ago."""
        limit = datetime.now(timezone.utc) - timedelta(days=CHECK_CONFIG["recheck_days"])
        return [target for target in self.pages if target not in self.records
                or datetime.fromisoformat(self.records[target]["checked_at"]) < limit]

    def _opened(self, target: str, asked: Mapping[str, Opened], look: Opener | None) -> tuple[str, Opened]:
        """``(the try that opened, how)``: each try of ``target`` by its plain answer, then by
        the browser ``look`` when there is one; when none opens, the first try and its failure."""
        failure = None
        for address in self.tries[target]:
            result = asked[address]
            if not result.ok and look is not None:
                result = look(address)
            if result.ok:
                return address, result
            failure = failure or result
        return target, failure

    def check(self, plain: Opener, browser: BrowserFactory | None, logger: logging.Logger, *,
              everything: bool = False) -> int:
        """Open the targets that are due (all of them with ``everything``) and record what was
        found; returns how many were opened. ``browser`` is started only when a plain request
        failed; ``None``: there is no browser."""
        due = list(self.pages) if everything else self.due()
        if not due:
            return 0
        addresses = sorted({address for target in due for address in self.tries[target]})
        logger.info(f"link check: {len(due)} web addresses to open ({len(addresses)} requests)")
        with ThreadPoolExecutor(max_workers=CHECK_CONFIG["workers"]) as pool:
            asked = dict(zip(addresses, pool.map(plain, addresses)))
        failed = [target for target in due if not asked[target].ok]
        if failed:
            logger.info(f"link check: {len(failed)} did not answer a plain request; "
                        + ("opening them in a browser" if browser else "no browser was found to ask again"))
        with (browser() if browser and failed else nullcontext()) as look:
            found = {target: self._opened(target, asked, look) for target in due}
        now = utc_now()
        for target, (address, result) in found.items():
            self.records[target] = {
                "pages": self.pages[target], "verdict": verdict(target, result),
                "opens": address if result.ok else None, "http": result.http, "final": result.final,
                "title": result.title, "error": result.error, "by": result.by, "checked_at": now}
        counts = Counter(self.records[target]["verdict"] for target in due)
        logger.info(f"link check: {dict(counts)}")
        return len(due)

    @property
    def opens(self) -> dict[str, str]:
        """``{target of an address as written: the target that opens}`` for the addresses that
        become links (``step_12_site.web_links.with_web_links``); an approved address that
        did not open here is linked as it is written."""
        return {target: record["opens"] or target for target, record in self.records.items()
                if _linked(target, record)}

    def problems(self) -> list[dict[str, Any]]:
        """The records of this build's addresses that need the owner's look, each with its
        ``target``: every verdict but ``ok``, what is a link by the owner's approval left out
        (an approved ``elsewhere``, an approved address that did not open here)."""
        return [{"target": target, **record} for target, record in self.records.items()
                if record["verdict"] != OK and not (record["verdict"] != MOVED and _linked(target, record))]

    def unchecked(self) -> list[str]:
        """This build's targets that were never opened (they stay plain text)."""
        return [target for target in self.pages if target not in self.records]

    def save(self) -> bool:
        """Store the records of this build's addresses; written, with a backup of the old
        file, only when a record changed."""
        if self.records == self.stored:
            return False
        guarded_write(self.path, {
            "links": {target: self.records[target] for target in sorted(self.records)},
            "metadata": {"config": CHECK_CONFIG, "git_commit": git_commit(), "updated_at": utc_now()},
        }, backup=True)
        self.stored = dict(self.records)
        return True
