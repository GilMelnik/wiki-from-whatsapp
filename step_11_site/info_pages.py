"""The pages step 11 adds that are not wiki content: the terms page, the accessibility statement and
the about page.

All are plain Hebrew markdown. The terms text and the statement live in source files of the
repository (``site.terms.source``, ``site.accessibility.source``) that are copied with their
placeholders filled (the contact address, the statement's date); the about page is generated
from ``site.about``, and the model of every step is read from ``config.json`` (the dotted paths
in each step's ``models``), so the page stays true when a model changes. The same goes for the
process in numbers: a step's ``numbers`` sentence is filled with counts made from the
pipeline's own files (``step_11_site.process_numbers``) and shown as a paragraph under its text.

The about page from what exists so far, for a look before the pipeline has run to the end (a
sentence whose numbers cannot be counted yet is left out and logged)::

    python -m step_11_site.info_pages --out FILE
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path
from typing import Any

from step_11_site.process_numbers import PipelineFiles, ProcessNumbers
from utils.config import PROJECT_ROOT, ROOT_CONFIG, section
from utils.logging_setup import setup_step_logging
from utils.paths import STEP_11

logger = logging.getLogger(__name__)
SITE_CONFIG = section("site")
ABOUT_CONFIG = SITE_CONFIG["about"]
TERMS_CONFIG = SITE_CONFIG["terms"]
STATEMENT_CONFIG = SITE_CONFIG["accessibility"]


def config_value(path: str) -> Any:
    """The value at a dotted path of ``config.json``, e.g. ``llm_client.stages.plan.model``."""
    value: Any = ROOT_CONFIG
    for part in path.split("."):
        if not isinstance(value, dict) or part not in value:
            raise KeyError(f"config.json has nothing at {path!r} (stopped at {part!r})")
        value = value[part]
    return value


def _source_text(page: dict[str, Any]) -> str:
    """A page's text from its source file (``page["source"]``), with ``{contact_email}`` filled
    from ``site.contact_email`` (the address lives in config.json only)."""
    source = PROJECT_ROOT / page["source"]
    if not source.is_file():
        raise FileNotFoundError(f"the source of the page {page['title']!r} is missing: {source}")
    text = source.read_text(encoding="utf-8")
    return text.replace(SITE_CONFIG["contact_placeholder"], SITE_CONFIG["contact_email"])


def terms_body() -> str:
    """The terms page."""
    return _source_text(TERMS_CONFIG)


def statement_body() -> str:
    """The accessibility statement, dated ``site.accessibility.updated``."""
    return _source_text(STATEMENT_CONFIG).replace(STATEMENT_CONFIG["updated_placeholder"], STATEMENT_CONFIG["updated"])


def _step_lines(number: int, step: dict[str, Any], numbers: ProcessNumbers | None) -> list[str]:
    """One item of the numbered list: the bold title alone on its line (no period: the owner's
    choice), then the text, the numbers and the models as paragraphs indented into the item. A
    text or a sentence of several paragraphs (or with a nested list) carries the indentation of
    its later lines itself."""
    lines = [f"{number}. **{step['title']}**", "", f"    {step['text']}", ""]
    sentence = numbers.sentence(step["numbers"]) if numbers and "numbers" in step else None
    if sentence:
        lines += [f"    {sentence}", ""]
    models = list(dict.fromkeys(f"`{config_value(path)}`" for path in step["models"]))  # two stages on one model: named once
    if models:
        label = ABOUT_CONFIG["models_label" if len(models) > 1 else "model_label"]
        lines += [f"    {label} {', '.join(models)}", ""]
    return lines


def about_body(numbers: ProcessNumbers | None = None) -> str:
    """The "how this wiki was made" page: the principles, the steps with their numbers and
    models, the links. ``numbers`` fills the steps' ``numbers`` sentences; with ``None`` the
    page shows none (step 11's build always passes its strict numbers)."""
    principles = [f"- {principle}" for principle in ABOUT_CONFIG["principles"]]
    steps = [line for number, step in enumerate(ABOUT_CONFIG["steps"], 1) for line in _step_lines(number, step, numbers)]
    links = [f"- [{link['text']}]({link['url']})" for link in ABOUT_CONFIG["links"]]
    return "\n".join(
        [
            ABOUT_CONFIG["intro"],
            "",
            f"## {ABOUT_CONFIG['principles_heading']}",
            "",
            *principles,
            "",
            f"## {ABOUT_CONFIG['steps_heading']}",
            "",
            *steps,
            f"## {ABOUT_CONFIG['links_heading']}",
            "",
            *links,
            "",
            f"## {ABOUT_CONFIG['tools_heading']}",
            "",
            ABOUT_CONFIG["tools_text"],
        ]
    )


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Write the about page (markdown) from the pipeline's files as they are now; "
        "a sentence whose numbers cannot be counted yet is left out and logged."
    )
    parser.add_argument("--out", type=Path, required=True, help="the markdown file to write")
    args = parser.parse_args(argv)
    setup_step_logging(STEP_11)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(about_body(ProcessNumbers(PipelineFiles(), strict=False)) + "\n", encoding="utf-8")
    logger.info(f"about page preview written to {args.out}")


if __name__ == "__main__":
    main()
