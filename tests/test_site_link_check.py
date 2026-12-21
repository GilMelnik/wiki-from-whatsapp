"""Step 12's link check: what is opened and how, how an address is judged, what is stored
and what the build says. Nothing here goes to the network: the web is a fake, and the real
browser is tried against a server on this computer."""

from __future__ import annotations

import json
import logging
import socket
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from step_12_site.browser import Browser, find_browser
from step_12_site.link_check import (
    BROKEN,
    BROWSER,
    CHECK_CONFIG,
    ELSEWHERE,
    MOVED,
    OK,
    REQUEST,
    UNVERIFIED,
    LinkChecks,
    Opened,
    Opener,
    verdict,
)
from step_12_site.web_links import Address, find_addresses
from tests.site_fixtures import LINKS_FILE, make_page, make_site_plan, run_site

LOGGER = logging.getLogger(__name__)
REFUSED = Opened(REQUEST, 403, title="Access denied")


def _opens(address: str, by: str = REQUEST, final: str | None = None) -> Opened:
    return Opened(by, 200, final or address, "כותרת")


class Web:
    """A fake web: what a plain request and what the browser find at each address (an address
    not listed cannot be reached); it records every request, visit and browser start."""

    def __init__(self, plain: dict[str, Opened], seen: dict[str, Opened] | None = None) -> None:
        self.answers, self.seen = plain, seen or {}
        self.requests: list[str] = []
        self.visits: list[str] = []
        self.started = 0

    def plain(self, address: str) -> Opened:
        self.requests.append(address)
        return self.answers.get(address, Opened(REQUEST, error="ConnectError: no such site"))

    def _visit(self, address: str) -> Opened:
        self.visits.append(address)
        return self.seen.get(address, Opened(BROWSER, error="net::ERR_NAME_NOT_RESOLVED"))

    @contextmanager
    def browser(self) -> Iterator[Opener]:
        self.started += 1
        yield self._visit


def _found(**pages: str) -> dict[str, list[Address]]:
    return {page_id: find_addresses(text) for page_id, text in pages.items()}


@pytest.mark.parametrize(("target", "result", "expected"), [
    ("https://example.com/a", _opens("https://www.example.com/a/"), OK),
    ("https://Example.com", _opens("https://www.example.com/he/home"), OK),
    ("https://example.com/a", _opens("https://example.com/a/b?x=1"), OK),
    ("https://example.com/a/b", _opens("https://example.com/c"), MOVED),
    ("https://example.com/a", _opens("https://other.org/a"), ELSEWHERE),
    ("https://example.com", Opened(REQUEST, 404, "https://example.com/"), BROKEN),
    ("https://example.com", Opened(REQUEST, error="ConnectError: refused"), BROKEN),
    ("https://example.com", REFUSED, UNVERIFIED),
    ("https://example.com", Opened(BROWSER, 403, "https://example.com/"), BROKEN),
])
def test_the_verdict_on_an_address(target: str, result: Opened, expected: str) -> None:
    assert verdict(target, result) == expected


def test_a_bare_name_is_tried_behind_www_and_the_browser_only_after_a_plain_failure(tmp_path: Path) -> None:
    web = Web({"https://example.com/page": _opens("https://example.com/page"), "https://www.gov.il": REFUSED,
               "https://refuses.org": REFUSED, "https://www.refuses.org": REFUSED},
              {"https://www.gov.il": _opens("https://www.gov.il/", BROWSER),
               "https://refuses.org": _opens("https://refuses.org/", BROWSER)})
    links = LinkChecks(tmp_path / LINKS_FILE, _found(
        a="האתר gov.il, הדף https://example.com/page וכתובת name@example.com", b="גם refuses.org וגם gov.il."))
    assert links.check(web.plain, web.browser, LOGGER) == 3
    assert sorted(web.requests) == ["https://example.com/page", "https://gov.il", "https://refuses.org",
                                    "https://www.gov.il", "https://www.refuses.org"]
    assert (web.visits, web.started) == (["https://gov.il", "https://www.gov.il", "https://refuses.org"], 1)
    assert links.opens == {"https://gov.il": "https://www.gov.il", "https://example.com/page": "https://example.com/page",
                           "https://refuses.org": "https://refuses.org"}
    assert links.records["https://gov.il"]["pages"] == ["a", "b"]
    assert [links.records[target]["by"] for target in links.pages] == [BROWSER, REQUEST, BROWSER]
    assert links.problems() == [] and links.unchecked() == []


def test_no_browser_is_started_when_every_plain_request_answers(tmp_path: Path) -> None:
    web = Web({"https://example.com": _opens("https://example.com/")})
    links = LinkChecks(tmp_path / LINKS_FILE, _found(a="האתר example.com."))
    links.check(web.plain, web.browser, LOGGER)
    assert (web.started, web.visits, links.opens) == (0, [], {"https://example.com": "https://example.com"})


def test_what_does_not_open_is_a_problem_and_no_link(tmp_path: Path) -> None:
    web = Web({"https://refuses.org": REFUSED, "https://www.refuses.org": REFUSED,
               "https://taken.com": _opens("https://taken.com", final="https://other.org/")})
    links = LinkChecks(tmp_path / LINKS_FILE, _found(a="אתרים: refuses.org, gone.com, https://taken.com ועוד."))
    links.check(web.plain, None, LOGGER)
    assert links.opens == {}
    assert {problem["target"]: problem["verdict"] for problem in links.problems()} == {
        "https://refuses.org": UNVERIFIED, "https://gone.com": BROKEN, "https://taken.com": ELSEWHERE}
    assert links.records["https://gone.com"]["opens"] is None


def test_an_address_that_leads_to_another_site_is_a_link_only_while_that_site_is_approved(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    web = Web({"https://short.co/x": _opens("https://short.co/x", final="https://www.shop.com/item"),
               "https://old-name.com": _opens("https://old-name.com", final="https://new-name.com/")})
    links = LinkChecks(tmp_path / LINKS_FILE, _found(a="הקישור https://short.co/x והאתר https://old-name.com."))
    links.check(web.plain, None, LOGGER)
    assert links.opens == {} and len(links.problems()) == 2
    monkeypatch.setitem(CHECK_CONFIG, "trusted_sites", ["shop.com"])
    monkeypatch.setitem(CHECK_CONFIG, "approved_destinations", {"https://old-name.com": "new-name.com"})
    assert links.opens == {"https://short.co/x": "https://short.co/x", "https://old-name.com": "https://old-name.com"}
    assert links.problems() == []
    web.answers["https://old-name.com"] = _opens("https://old-name.com", final="https://taken-over.net/")
    links.check(web.plain, None, LOGGER, everything=True)
    assert links.opens == {"https://short.co/x": "https://short.co/x"}
    assert [(problem["target"], problem["verdict"]) for problem in links.problems()] == [("https://old-name.com", ELSEWHERE)]


def test_an_address_the_owner_approved_is_a_link_while_this_computer_cannot_open_it(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    web = Web({"https://refuses.org": REFUSED, "https://www.refuses.org": REFUSED})
    links = LinkChecks(tmp_path / LINKS_FILE, _found(a="אתרים: refuses.org וגם gone.com."))
    links.check(web.plain, None, LOGGER)
    assert links.opens == {} and len(links.problems()) == 2
    monkeypatch.setitem(CHECK_CONFIG, "approved_addresses", ["https://refuses.org", "https://gone.com"])
    assert links.opens == {"https://refuses.org": "https://refuses.org", "https://gone.com": "https://gone.com"}
    assert links.problems() == []
    # once it opens here it goes by where it leads: a name someone else took over is no link
    web.answers["https://gone.com"] = _opens("https://gone.com", final="https://taken-over.net/")
    links.check(web.plain, None, LOGGER, everything=True)
    assert links.opens == {"https://refuses.org": "https://refuses.org"}
    assert [(problem["target"], problem["verdict"]) for problem in links.problems()] == [("https://gone.com", ELSEWHERE)]


def test_a_record_is_opened_again_only_after_recheck_days(tmp_path: Path) -> None:
    path = tmp_path / LINKS_FILE
    web = Web({"https://example.com": _opens("https://example.com/")})
    first = LinkChecks(path, _found(a="האתר example.com."))
    assert first.unchecked() == ["https://example.com"] and first.opens == {}
    first.check(web.plain, None, LOGGER)
    assert first.save() and not first.save()
    again = LinkChecks(path, _found(a="האתר example.com."))
    assert again.due() == [] and again.check(web.plain, None, LOGGER) == 0 and not again.save()
    assert web.requests == ["https://example.com", "https://www.example.com"]
    assert again.check(web.plain, None, LOGGER, everything=True) == 1
    stored = json.loads(path.read_text(encoding="utf-8"))
    old = datetime.now(timezone.utc) - timedelta(days=CHECK_CONFIG["recheck_days"] + 1)
    stored["links"]["https://example.com"]["checked_at"] = old.isoformat(timespec="seconds")
    path.write_text(json.dumps(stored), encoding="utf-8")
    assert LinkChecks(path, _found(a="האתר example.com.")).due() == ["https://example.com"]


def test_the_record_of_an_address_no_page_names_any_more_is_dropped(tmp_path: Path) -> None:
    path = tmp_path / LINKS_FILE
    web = Web({"https://example.com": _opens("https://example.com/"), "https://example.org": _opens("https://example.org/")})
    links = LinkChecks(path, _found(a="האתר example.com.", b="האתר example.org."))
    links.check(web.plain, None, LOGGER)
    links.save()
    later = LinkChecks(path, _found(a="האתר example.com."))
    assert later.save()
    assert list(json.loads(path.read_text(encoding="utf-8"))["links"]) == ["https://example.com"]


def test_a_broken_file_is_named(tmp_path: Path) -> None:
    path = tmp_path / LINKS_FILE
    path.write_text(json.dumps({"links": {"https://example.com": {"verdict": OK}}}), encoding="utf-8")
    with pytest.raises(ValueError, match="https://example.com"):
        LinkChecks(path, {})


def test_the_build_links_what_opens_and_warns_about_the_rest(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    plan = make_site_plan()
    body = "## רקע\n\nהאתר example.com טוב, האתר gone.com נסגר, והחנות some.babyshop באינסטגרם.\n"
    web = Web({"https://example.com": _opens("https://example.com/")})
    with caplog.at_level(logging.WARNING, logger="step_12_site.run"):
        result = run_site(tmp_path, plan, {"agencies": make_page(plan, "agencies", body)},
                          openers=(web.plain, web.browser))
    page = (tmp_path / "docs" / "agencies.md").read_text(encoding="utf-8")
    assert "[example.com](<https://example.com>){dir=ltr} טוב, האתר gone.com נסגר" in page
    assert [(problem["target"], problem["verdict"], problem["pages"]) for problem in result["web_link_problems"]] == [
        ("https://gone.com", BROKEN, ["agencies"])]
    assert result["unlinked_names"] == ["agencies: some.babyshop"] and result["web_links_unchecked"] == []
    assert "web address broken: https://gone.com on ['agencies']: net::ERR_NAME_NOT_RESOLVED" in caplog.text
    assert "left as plain text: agencies: some.babyshop" in caplog.text
    assert list(json.loads((tmp_path / LINKS_FILE).read_text(encoding="utf-8"))["links"]) == [
        "https://example.com", "https://gone.com"]


class _Pages(BaseHTTPRequestHandler):
    """A tiny site: ``/ok`` is a page, ``/hop`` sends on to it, anything else is not found."""

    def do_GET(self) -> None:
        if self.path == "/hop":
            self.send_response(302)
            self.send_header("Location", "/ok")
            self.end_headers()
            return
        found = self.path == "/ok"
        body = ("<html><head><title>  דף   בדיקה </title></head><body>שלום</body></html>" if found
                else "<html><head><title>Not Found</title></head><body></body></html>").encode()
        self.send_response(200 if found else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        """Quiet: the test's output stays clean."""


def _closed_port() -> int:
    """A port of this computer that nothing listens on."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.mark.skipif(find_browser() is None, reason="no browser of site.web_links.check.browsers is installed")
def test_the_real_browser_reports_status_final_address_and_title(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(CHECK_CONFIG, "browser_settle_seconds", 0.3)
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Pages)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        with Browser(find_browser()) as look:
            page, hop, gone = look(f"{base}/ok"), look(f"{base}/hop"), look(f"{base}/gone")
            unreachable = look(f"http://127.0.0.1:{_closed_port()}/")
    finally:
        server.shutdown()
        server.server_close()
    assert page == Opened(BROWSER, 200, f"{base}/ok", "דף בדיקה")
    assert hop == page
    assert (gone.ok, gone.http, gone.title) == (False, 404, "Not Found")
    assert not unreachable.ok and unreachable.error
