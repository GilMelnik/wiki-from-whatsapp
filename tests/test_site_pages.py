"""Reader-facing pages of step 12: no Material notice, disclaimer on every page, references toggle,
terms and about pages (built with ``mkdocs build --strict``)."""

from __future__ import annotations

import json
import re
from html import unescape
from pathlib import Path

import pytest
import yaml

from step_12_site.info_pages import _step_lines, about_body, config_value
from step_12_site.run import build_config
from step_12_site.share_banner import banner_path, jpeg_size
from step_6_plan import operations
from tests.site_fixtures import IDS, build_html, make_page, make_site_plan, run_site
from utils.config import PROJECT_ROOT, ROOT_CONFIG, section

SITE = section("site")
BODY = f"## רקע\n\nטענה.[^{IDS[1]}]\n\n[^{IDS[1]}]: טקסט ישן.\n"
APPROVED_BANNER = (
    "התוכן באתר זה נוצר באופן אוטומטי בידי בינה מלאכותית, על סמך שיחות בקבוצת וואטסאפ מרובת משתתפים. "
    "הוא משקף דעות, התרשמויות וחוויות אישיות של חברי הקבוצה, שאינן בהכרח מוסכמות על כולם; "
    "הוא לא נבדק ולא אומת, ועלול להיות שגוי, חלקי או לא מעודכן, לרבות בשל טעויות של הבינה המלאכותית. "
    "אין באמור ייעוץ רפואי, משפטי, כלכלי או מקצועי אחר, ואין להסתמך עליו כתחליף לייעוץ כזה או לבדיקה עצמאית. "
    "השימוש במידע הוא באחריות המשתמש בלבד."
)


@pytest.fixture(scope="module")
def built_site(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The generated site (strict build) with a merged page, a label page and a redirect stub."""
    tmp_path = tmp_path_factory.mktemp("site_pages")
    plan = operations.merge(make_site_plan(), "agencies", ["costs"]).plan
    pages = {
        "agencies": make_page(plan, "agencies", BODY, labels=("usa",)),
        "clinics": make_page(plan, "clinics", "טקסט.\n"),
    }
    build_html(tmp_path, plan, pages)
    return tmp_path


def _html(site: Path, name: str) -> str:
    return (site / "out" / name).read_text(encoding="utf-8")


def _all_html(site: Path) -> dict[str, str]:
    return {
        path.relative_to(site / "out").as_posix(): path.read_text(encoding="utf-8")
        for path in (site / "out").rglob("*.html")
    }


def test_config_text_is_the_approved_banner() -> None:
    disclaimer = SITE["disclaimer"]
    assert disclaimer["text"] == APPROVED_BANNER
    assert disclaimer["label"] == "לתשומת לבך"  # the box's title: no colon
    assert disclaimer["agreement"] == "השימוש באתר מהווה הסכמה ל{terms}."
    assert disclaimer["terms_link_text"] == "תנאי השימוש"
    assert disclaimer["contact"] == "לבקשות לתיקון או הסרה: {email}"
    assert SITE["contact_email"] == "comments@gaysurrogacy.co.il"


def test_generated_config_turns_the_generator_notice_off_and_carries_the_page_settings() -> (
    None
):
    config = build_config(
        [], docs_dir=PROJECT_ROOT / "docs", mkdocs_path=PROJECT_ROOT / "mkdocs.yml"
    )
    extra = config["extra"]
    assert extra["generator"] is False
    assert extra["disclaimer"] == SITE["disclaimer"]
    assert extra["terms_path"] == "terms/"
    assert extra["refs_toggle"]["storage_key"] == SITE["refs_toggle"]["storage_key"]


def test_no_made_with_notice_anywhere(built_site: Path) -> None:
    for name, html in _all_html(built_site).items():
        assert "Made with" not in html, name
        assert 'class="md-copyright__highlight"' not in html, name
    # the about page credits the tool in its text, not as a footer notice
    assert "Material for MkDocs" in _html(built_site, "about/index.html")


def test_disclaimer_is_in_the_html_of_every_page(built_site: Path) -> None:
    pages = _all_html(built_site)
    assert {
        "index.html",
        "agencies/index.html",
        "labels/usa/index.html",
        "costs/index.html",
        "about/index.html",
        "terms/index.html",
        "404.html",
    } <= set(pages)
    for name, html in pages.items():
        if name.startswith("search/"):
            continue
        assert APPROVED_BANNER in html, name
        # Material's own info admonition, inside md-typeset (the theme styles it only there)
        box = re.search(
            r'<aside class="wiki-disclaimer md-grid md-typeset" aria-label="([^"]*)">\s*<div class="admonition info" role="note">\s*'
            r'<p class="admonition-title">([^<]*)</p>\s*<p>(.*?)</p>\s*<p>(.*?)</p>\s*</div>',
            html,
            re.S,
        )
        assert box, name
        name_of_aside, title, banner, note = box.groups()
        assert note == SITE["disclaimer"]["gender_note"], name  # the second paragraph: the note alone
        assert name_of_aside == title == SITE["disclaimer"]["label"] and not title.endswith(":"), name
        assert APPROVED_BANNER in banner, name
        # the ending: only the terms words link the terms page, then the address as a mail link
        terms_href = (
            r"\./" if name == "terms/index.html" else r"(?:\.\./|/)*terms/"
        )  # the terms page links to itself
        email = SITE["contact_email"]
        assert re.search(
            re.escape(APPROVED_BANNER) + r"\s+" + re.escape("השימוש באתר מהווה הסכמה ל")
            + rf'<a href="{terms_href}">' + re.escape("תנאי השימוש") + r"</a>\.\s+"
            + re.escape("לבקשות לתיקון או הסרה: ")
            + re.escape(f'<a href="mailto:{email}">{email}</a>') + r"$",
            banner.strip(),
        ), name
        assert banner.count("<a ") == 2, name
        assert "wiki-disclaimer-bar" not in html and "<strong>" not in banner, name


def test_home_page_opens_with_the_paragraph_ending_in_the_about_link_then_the_scope_note(built_site: Path) -> None:
    html = _html(built_site, "index.html")
    article = html.split('<article class="md-content__inner md-typeset">', 1)[1]
    first, second = re.findall(r"<p>(.*?)</p>", article, re.S)[:2]
    about = SITE["about"]
    intro = SITE["home"]["intro"].format(first="ינואר 2023", last="יוני 2024")
    assert first == f'{intro} <a href="about/">{about["home_link_text"]}</a>.'
    assert second == SITE["home"]["scope_note"]
    assert 'class="admonition' not in article.split("</article>", 1)[0]  # no box in the content


def test_terms_page_carries_the_contact_address_and_is_linked_from_banner_and_footer_not_in_nav(
    built_site: Path,
) -> None:
    html = _html(built_site, "terms/index.html")
    assert SITE["terms"]["title"] in html
    # Markdown writes a mail link as character references; the banner no longer carries one
    assert f'href="mailto:{SITE["contact_email"]}"' in unescape(html)
    assert SITE["contact_placeholder"] not in html
    source = (PROJECT_ROOT / SITE["terms"]["source"]).read_text(encoding="utf-8")
    assert SITE["contact_placeholder"] in source and SITE["contact_email"] not in source
    footer_link = re.compile(
        r'<a href="(?:\.\./|/)*terms/">' + re.escape(SITE["terms"]["footer_link_text"])
    )
    for name in ("index.html", "agencies/index.html", "404.html"):
        assert footer_link.search(_html(built_site, name)), name
    config = yaml.safe_load((built_site / "mkdocs.yml").read_text(encoding="utf-8"))
    assert (
        "terms.md" not in json.dumps(config["nav"])
        and "/terms.md" in config["not_in_nav"]
    )


def test_about_page_is_linked_only_from_the_home_page(built_site: Path) -> None:
    linking = [
        name
        for name, html in _all_html(built_site).items()
        if name != "about/index.html" and re.search(r'href="(?:\.\./)*about/"', html)
    ]
    assert linking == ["index.html"]
    config = yaml.safe_load((built_site / "mkdocs.yml").read_text(encoding="utf-8"))
    assert (
        "about.md" not in json.dumps(config["nav"])
        and "/about.md" in config["not_in_nav"]
    )
    search = json.loads(_html(built_site, "search/search_index.json"))
    assert not any(
        doc["location"].startswith(("about/", "terms/")) for doc in search["docs"]
    )


def test_about_page_names_the_models_of_config_and_the_two_links(
    built_site: Path,
) -> None:
    html = _html(built_site, "about/index.html")
    stages = ROOT_CONFIG["llm_client"]["stages"]
    for stage in ("extract", "plan", "write", "review", "propose"):
        assert f"<code>{stages[stage]['model']}</code>" in html
    for path in (
        "classifier.stages.knowledge.model",
        "classifier.stages.assign.model",
        "embedding.model",
        "entities.analyzer.model",
    ):
        assert f"<code>{config_value(path)}</code>" in html
    for link in SITE["about"]["links"]:
        assert f'href="{link["url"]}"' in html
    assert "https://github.com/GilMelnik/wiki-from-whatsapp" in html
    assert "https://github.com/GilMelnik/whatsapp-group-scraper" in html


def test_about_step_names_a_model_once_when_two_of_its_stages_share_it() -> None:
    """A step may list two stages (step 9: the placement check and the fix-up); when both run
    on one model the line names it once, with the singular label."""
    path = SITE["about"]["steps"][0]["models"][0]
    lines = _step_lines(1, {"title": "a step", "text": "its text", "models": [path, path]}, None)
    assert f"    {SITE['about']['model_label']} `{config_value(path)}`" in lines


def test_about_page_is_one_numbered_list_of_the_steps_with_their_parts_inside(built_site: Path) -> None:
    """Each step: its bold title alone (no period), then the text (with its bullets), the
    numbers and the models as paragraphs of the same item; twelve items, one list."""
    steps = SITE["about"]["steps"]
    article = _html(built_site, "about/index.html").split("<article", 1)[1].split("</article>", 1)[0]
    assert article.count("<ol") == 1  # a list broken by a step's text would restart at 1
    numbered = article.split("<ol>", 1)[1].split("</ol>", 1)[0]
    items = re.split(r"<li>\s*<p><strong>", numbered)[1:]
    assert len(items) == len(steps) == 12
    assert [item.split("</strong></p>", 1)[0] for item in items] == [step["title"] for step in steps]
    assert [number for number, item in enumerate(items, 1) if "<ul>" in item] == [1, 7, 8, 12]
    for item, step in zip(items, steps):
        paragraphs = re.findall(r"<p>(.*?)</p>", item, re.S)
        named = list(dict.fromkeys(f"<code>{config_value(path)}</code>" for path in step["models"]))
        label = SITE["about"]["models_label" if len(named) > 1 else "model_label"]
        assert paragraphs[-1] == f"{label} {', '.join(named)}", step["title"]  # the models close the item
    plan = json.loads((built_site / "plan.json").read_text(encoding="utf-8"))
    counts = {"plan_claims": "1,234", "plan_prompt_claims": "1,000", "plan_prompt_percent": "81",
              "plan_pages": len(plan["pages"]), "plan_labels": len(plan["labels"])}
    expected = [part.strip() for part in steps[5]["numbers"].format(**counts).split("\n\n")]
    assert len(expected) == 2 and re.findall(r"<p>(.*?)</p>", items[5], re.S)[-3:-1] == expected


def test_about_page_percents_are_plain_numbers_before_the_sign(built_site: Path) -> None:
    """The sign stands right of the number on the right-to-left page only when nothing wraps
    the number: no tag between them, no isolation around it."""
    article = _html(built_site, "about/index.html").split("<article", 1)[1].split("</article>", 1)[0]
    signs = [match.start() for match in re.finditer("%", article)]
    assert len(signs) == sum(step["numbers"].count("%") for step in SITE["about"]["steps"]) == 7
    assert all(article[sign - 1].isdigit() for sign in signs)
    assert "(81%)" in article  # 1,000 of 1,234 claims, no decimal from 10 up
    assert "<bdi" not in article and " dir=" not in article


def test_about_step_10_is_the_owner_s_item_and_proofreading_opens_with_the_approved_words() -> None:
    """The owner's wording (2026-12-16, with the changes approved on 2026-12-18), byte for byte,
    between the placement check and proofreading; the numbers line says what the owner asked
    for on 2026-12-18 (suggestions, the applied ones and their share, the average page, the
    whole wiki; no count of sections)."""
    steps = SITE["about"]["steps"]
    assert steps[9] == {
        "title": "קיצור הדפים וחידוד הניסוח",
        "text": "בשלב הזה ה-LLM מקבל דף שלם ומציע בו עריכות קטנות. הוא מוחק חזרות, מאחד דיווחים שאומרים כמעט אותו דבר למשפט אחד, ומשאיר מכל טענה את עיקרה. כשיש כמה מחירים לאותו דבר, נשאר רק העדכני, עם התאריך שלו. הקוד בודק שלא נוספו מספר, שם, קישור או הפניה שלא היו בדף, ושכל טענה שהושמטה נרשמה. כל עריכה נבדקה בידי שלושה קוראים, גם הם LLM, ונכנסה לדף רק אם לא נמצא בה פגם.",
        "numbers": "הוצעו {refine_suggestions} עריכות, ומהן התקבלו {refine_applied} ({refine_applied_percent}%). דף התקצר בממוצע ב-{refined_page_percent}%, והוויקי כולו התקצר ב-{refined_percent}%.",
        "models": ["llm_client.stages.refine.model"],
    }
    assert steps[8]["models"] == ["llm_client.stages.review.model", "llm_client.stages.update.model"]
    assert steps[10]["models"] == ["llm_client.stages.proofread.model"]
    assert steps[10]["text"].startswith("אחרי שההעברות, התיקונים והעריכה הושלמו, ")
    assert "אחרי שההעברות והתיקונים הושלמו" not in json.dumps(SITE, ensure_ascii=False)


def test_about_page_follows_a_model_change_in_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(
        ROOT_CONFIG["llm_client"]["stages"]["plan"], "model", "model-after-a-change"
    )
    body = about_body()
    assert body.count("`model-after-a-change`") == 1


def test_no_stylesheet_lets_a_block_s_first_letter_choose_its_direction() -> None:
    """A Hebrew paragraph or bullet that starts with a Latin word must stay right-to-left."""
    for sheet in ("docs/stylesheets/hebrew.css", "overrides/assets/wiki/wiki.css"):
        assert "plaintext" not in (PROJECT_ROOT / sheet).read_text(encoding="utf-8"), sheet


def test_a_reference_mark_is_isolated_from_the_direction_of_the_text() -> None:
    """After a Latin word or a number, the period stays with its sentence and the mark follows."""
    sheet = (PROJECT_ROOT / "overrides/assets/wiki/wiki.css").read_text(encoding="utf-8")
    assert '.md-typeset sup[id^="fnref"] {\n  unicode-bidi: isolate;\n}' in sheet


def test_about_page_states_its_principles_before_the_steps() -> None:
    about = SITE["about"]
    body = about_body()
    headings = [f"## {about[key]}" for key in ("principles_heading", "steps_heading", "links_heading")]
    assert [body.index(heading) for heading in headings] == sorted(body.index(heading) for heading in headings)
    assert all(f"- {principle}" in body for principle in about["principles"])
    # step 1 uses the embedder since the new splitter; step 5 asks its own LLM stage
    assert about["steps"][0]["models"] == ["embedding.model"]
    assert about["steps"][4]["models"] == ["llm_client.stages.same_complaint.model"]
    assert "reviewed_text" not in about and not any("reviewed" in step for step in about["steps"])


def test_about_page_names_every_model_of_the_name_matching_step() -> None:
    """Step 4 asks the analyzer, the embedder, a classifier stage and an LLM stage."""
    match = ROOT_CONFIG["entities"]["match"]
    step = next(step for step in SITE["about"]["steps"] if "entities.analyzer.model" in step["models"])
    assert step["models"] == [
        "entities.analyzer.model",
        "embedding.model",
        f"classifier.stages.{match['screen']['stage']}.model",
        f"llm_client.stages.{match['judge']['stage']}.model",
    ]
    for path in step["models"]:
        assert f"`{config_value(path)}`" in about_body()


def test_config_value_names_the_missing_part() -> None:
    with pytest.raises(KeyError, match="llm_client.stages.nothing.model"):
        config_value("llm_client.stages.nothing.model")


def test_wiki_pages_get_the_references_toggle_other_pages_do_not(
    built_site: Path,
) -> None:
    for name in ("agencies/index.html", "clinics/index.html"):
        html = _html(built_site, name)
        assert 'class="wiki-refs-toggle"' in html and 'aria-pressed="false"' in html, (
            name
        )
        assert SITE["refs_toggle"]["label"] in html
    for name in (
        "index.html",
        "labels/usa/index.html",
        "about/index.html",
        "terms/index.html",
        "404.html",
    ):
        assert "wiki-refs-toggle" not in _html(built_site, name).replace(
            "assets/wiki/refs-toggle.js", ""
        ), name


def test_toggle_assets_are_shipped_and_wired_with_the_configured_storage_key(
    built_site: Path,
) -> None:
    css = (built_site / "out" / "assets" / "wiki" / "wiki.css").read_text(
        encoding="utf-8"
    )
    script = (built_site / "out" / "assets" / "wiki" / "refs-toggle.js").read_text(
        encoding="utf-8"
    )
    # the selectors the references markup relies on (python-markdown footnotes)
    assert 'html:not(.wiki-refs-on) .md-typeset sup[id^="fnref"]' in css
    assert "html:not(.wiki-refs-on) .md-typeset .footnote" in css
    assert (
        "wiki-refs-on" in script
        and "document.currentScript.dataset.storageKey" in script
    )
    assert (
        SITE["refs_toggle"]["storage_key"] not in script
    )  # the key comes from config, not from the file
    for name in ("index.html", "agencies/index.html", "404.html"):
        html = _html(built_site, name)
        assert 'href="' in html and "assets/wiki/wiki.css" in html
        assert (
            f'refs-toggle.js" data-storage-key="{SITE["refs_toggle"]["storage_key"]}"'
            in html
        )
    # no page markdown carries the toggle: the footnotes stay plain markdown
    assert "wiki-refs" not in (built_site / "docs" / "agencies.md").read_text(
        encoding="utf-8"
    )


def test_the_new_pages_are_not_wiki_content(built_site: Path) -> None:
    index = json.loads(
        (built_site / "docs" / "wiki_index.json").read_text(encoding="utf-8")
    )
    assert {page["id"] for page in index["pages"]} == {"agencies", "clinics"}


def test_a_wiki_page_may_not_take_the_id_of_a_generated_page(tmp_path: Path) -> None:
    plan = operations.add_page(
        make_site_plan(),
        "about",
        parent_id="choosing",
        title_he="אודות",
        description="ת",
        scope="ה",
    ).plan
    with pytest.raises(ValueError, match="generated page 'about.md'"):
        run_site(tmp_path, plan, {"about": make_page(plan, "about", "x\n")})


def _preview_tags(html: str) -> dict[str, str]:
    """The link-preview tags of a page: ``og:*`` (property) and ``twitter:*`` (name) -> content."""
    return {
        key: unescape(content)
        for key, content in re.findall(r'<meta (?:property|name)="((?:og|twitter):[^"]+)" content="([^"]*)">', html)
    }


def test_every_page_carries_the_link_preview_with_its_own_title_and_description(built_site: Path) -> None:
    banner, site_url = SITE["share_banner"], SITE["url"]
    image = site_url + banner["file"]
    agencies = operations.merge(make_site_plan(), "agencies", ["costs"]).plan["pages"]["agencies"]
    expected = {
        "index.html": (SITE["mkdocs"]["site_name"], SITE["mkdocs"]["site_description"], site_url),
        "agencies/index.html": (agencies["title_he"], agencies["description"], site_url + "agencies/"),
    }
    for name, html in _all_html(built_site).items():
        if name.startswith("search/"):
            continue
        tags = _preview_tags(html)
        assert tags["og:image"] == image and image.startswith("https://"), name
        assert tags["og:image:width"] == str(banner["width"]), name
        assert tags["og:image:height"] == str(banner["height"]), name
        assert tags["og:image:type"] == banner["type"], name
        assert tags["og:image:alt"] == banner["alt"] != "", name
        assert tags["og:site_name"] == SITE["mkdocs"]["site_name"], name
        assert tags["og:locale"] == banner["locale"] == "he_IL", name
        assert tags["og:type"] == "website", name
        assert tags["twitter:card"] == "summary_large_image", name
        assert tags["og:title"] and tags["og:description"], name
        if name != "404.html":
            assert tags["og:url"].startswith(site_url), name
        if name in expected:
            assert (tags["og:title"], tags["og:description"], tags["og:url"]) == expected[name], name


def test_the_preview_image_is_in_the_built_site_at_its_address_with_the_declared_size(built_site: Path) -> None:
    banner = SITE["share_banner"]
    built = built_site / "out" / banner["file"]
    assert built.read_bytes() == banner_path().read_bytes()
    assert jpeg_size(built) == (banner["width"], banner["height"]) == (1200, 630)
    assert built.stat().st_size <= banner["max_bytes"] <= 300_000  # WhatsApp drops heavier images
    assert built.suffix == ".jpg" and banner["type"] == "image/jpeg"
