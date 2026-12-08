"""Step 8's synthetic wiki (``pages_fixtures``) written with longer pages, for the steps after it.

Pages (plan ``agencies`` / ``costs`` under ``before`` > ``choosing``, ``clinics`` / ``hospital``
under ``during`` > ``medical``): a lead, then one section with two sentences of its own for
every claim of the page and a sentence with links. Nothing here comes from real data.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from tests.pages_fixtures import FakeWriter, PagesWorkspace, claim_ids_in, main_ids_in, page_id_in, points_of
from utils.llm_client import _flatten

_BODY = re.compile(r"<body>\n(.*?)\n</body>", re.DOTALL)


def long_article(system: Any, user: Any, task: str) -> dict[str, Any]:
    """A write answer: a lead, then two sentences per claim and a sentence with links."""
    page_id = page_id_in(user)
    ids = claim_ids_in(user)
    other = "costs" if page_id != "costs" else "agencies"
    lines = [f"פתיח קצר על הדף {page_id}.[^{ids[0]}]", "", "## חלק ראשון", ""]
    for sid in ids:
        lines.append(f"הטענה {sid} מספרת על הניסיון הראשון.[^{sid}] עוד פרט על {sid} מאותה "
                     f"שיחה.[^{sid}]")
    lines.append(f"ראו גם [[{other}|דף אחר]] ו[[label:usa|ארה\"ב]].[^{ids[0]}]")
    answer = {**points_of(main_ids_in(user)), "body": "\n".join(lines),
              "questions": ["שאלה?"],
              "related": [{"page_id": other, "relation": "see_also"}]}
    if task.startswith("update:"):
        answer["no_change"] = False
    return answer


def current_body(user: Any) -> str:
    """The <current_article> body of an update prompt."""
    return _BODY.search(_flatten(user)).group(1)


def count_tokens(system: str, user: str) -> int:
    return (len(system) + len(user)) // 4


class WrittenWorkspace(PagesWorkspace):
    """The step-8 workspace with its pages written (``long_article``)."""

    def __init__(self, root: Path) -> None:
        super().__init__(root)
        self.run(llm=FakeWriter(respond=long_article))
