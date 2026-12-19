"""Step 12's links for the web and e-mail addresses a page names in plain text."""

from __future__ import annotations

from pathlib import Path

import pytest

from step_12_site.web_links import find_addresses, unlinked_names, with_web_links
from tests.site_fixtures import IDS, build_html, make_page, make_site_plan
from utils.config import section

AGENT = section("site")["agent_markdown"]
BODY = (
    f"## רקע\n\nההודעה באתר הממשלה: https://www.gov.il/he/pages/some_report_2024 [^{IDS[1]}] "
    f"ואפשר לכתוב אל unit-c@example.gov.il.[^{IDS[1]}]\n\n- הטופס באתר btl.gov.il, של ביטוח לאומי.\n"
)


def _all_open(text: str) -> dict[str, str]:
    """The link check's answer when every web address of ``text`` opens as written."""
    return {address.target: address.target for address in find_addresses(text)}


@pytest.mark.parametrize(("text", "linked"), [
    ("באתר: https://www.example.com/heb/page.[^g-0000000a]",
     "באתר: [https://www.example.com/heb/page](<https://www.example.com/heb/page>){dir=ltr}.[^g-0000000a]"),
    ("הטופס: https://www.example.co.il/baby_registration.aspx[^g-0000000a] ועוד",
     "הטופס: [https://www.example.co.il/baby\\_registration.aspx](<https://www.example.co.il/baby_registration.aspx>)"
     "{dir=ltr}[^g-0000000a] ועוד"),
    ("אתר נוסף (https://example.co.il).", "אתר נוסף ([https://example.co.il](<https://example.co.il>){dir=ltr})."),
    ("ערך (https://en.wikipedia.org/wiki/Foo_(bar)), ועוד",
     "ערך ([https://en.wikipedia.org/wiki/Foo\\_(bar)](<https://en.wikipedia.org/wiki/Foo_(bar)>){dir=ltr}), ועוד"),
    ("בכתובת www.example.com, אבל", "בכתובת [www.example.com](<https://www.example.com>){dir=ltr}, אבל"),
    ("באתר GOV.IL יש", "באתר [GOV.IL](<https://GOV.IL>){dir=ltr} יש"),
    ("הפודקאסט באתר my-example.com/podcast ובספוטיפי",
     "הפודקאסט באתר [my-example.com/podcast](<https://my-example.com/podcast>){dir=ltr} ובספוטיפי"),
    ("דרך example.org ו-sample.org של", "דרך [example.org](<https://example.org>){dir=ltr} ו-[sample.org](<https://sample.org>){dir=ltr} של"),
    ("לכתובת First.Last-Name@office.gov.il, שאמרה",
     "לכתובת [First.Last-Name@office.gov.il](<mailto:First.Last-Name@office.gov.il>){dir=ltr}, שאמרה"),
    ("**www.example.com**", "**[www.example.com](<https://www.example.com>){dir=ltr}**"),
])
def test_an_address_that_opens_becomes_a_link_with_its_text_as_written(text: str, linked: str) -> None:
    assert with_web_links(text, _all_open(text)) == linked


@pytest.mark.parametrize("text", [
    "חנות האינסטגרם some.babyshop הומלצה",  # a dotted name that ends in no known ending
    "גרסה 2.5 של הטופס DS-11, בשעה 10.30",
    "ראו [האתר https://example.com](https://example.com/page) וגם ![תמונה](example.com/a.png)",
    "קוד: `https://example.com` ועוד\n\n```\nwww.example.com\n```\n",
    "קישור <https://example.com> ותג <a href=\"https://example.com\">example.com</a>",
    "## האתר example.com\n\nטקסט.",
    "שם קובץ report.gov.pdf ושם מלא example.com.travel",
])
def test_what_is_no_address_or_is_already_marked_up_stays_as_it_is(text: str) -> None:
    assert find_addresses(text) == []
    assert with_web_links(text, {}) == text


def test_a_footnote_mark_before_a_bracket_is_no_link_text() -> None:
    text = "טענה[^g-0000000a](www.example.com)"
    assert with_web_links(text, _all_open(text)) == (
        "טענה[^g-0000000a]([www.example.com](<https://www.example.com>){dir=ltr})")


def test_a_web_address_the_check_did_not_open_stays_plain_and_a_mail_address_is_always_a_link() -> None:
    text = "האתר example.com, או www.example.org, או name@example.com."
    assert with_web_links(text, {}) == "האתר example.com, או www.example.org, או [name@example.com](<mailto:name@example.com>){dir=ltr}."
    assert with_web_links(text, {"https://example.com": "https://www.example.com"}) == (
        "האתר [example.com](<https://www.example.com>){dir=ltr}, או www.example.org, "
        "או [name@example.com](<mailto:name@example.com>){dir=ltr}.")


def test_a_wiki_link_holds_no_address() -> None:
    assert find_addresses("ראו [[agencies|האתר example.com]] וגם [[label:usa]]") == []


def test_the_dotted_names_the_endings_leave_out_are_listed() -> None:
    text = "החנות some.babyshop, האתר example.com, הקובץ report.gov.pdf, גרסה 2.5 וגם `code.thing`."
    assert unlinked_names(text) == ["some.babyshop", "report.gov.pdf"]


def test_the_site_links_the_addresses_and_the_twin_keeps_them_plain(tmp_path: Path) -> None:
    plan = make_site_plan()
    build_html(tmp_path, plan, {"agencies": make_page(plan, "agencies", BODY)})
    page = (tmp_path / "docs" / "agencies.md").read_text(encoding="utf-8")
    assert "[btl.gov.il](<https://btl.gov.il>){dir=ltr}, של" in page
    html = (tmp_path / "out" / "agencies" / "index.html").read_text(encoding="utf-8")
    for target, text in (("https://www.gov.il/he/pages/some_report_2024", "https://www.gov.il/he/pages/some_report_2024"),
                         ("mailto:unit-c@example.gov.il", "unit-c@example.gov.il"), ("https://btl.gov.il", "btl.gov.il")):
        assert f'<a dir="ltr" href="{target}">{text}</a>' in html
    twin = (tmp_path / "docs" / AGENT["dir"] / "agencies" / AGENT["twin_file"]).read_text(encoding="utf-8")
    assert "https://www.gov.il/he/pages/some_report_2024 " in twin
    assert "](<" not in twin and "dir=ltr" not in twin
