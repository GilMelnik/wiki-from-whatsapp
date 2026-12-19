"""What a run of ``step_12_site.repo_edits`` says: each page's lines (``log_outcome``), the
problems, what of the owner's the next publish would undo on the site (``problems_of``), and the
code that accepts exactly those problems at the publish check (``accept_code``)."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Mapping, Sequence
from typing import Any

from step_12_site.repo_own import HEADING_IN_OPENING
from step_12_site.repo_take import FAILED, GONE, LEFT_OUT, PROBLEMS, Outcome

logger = logging.getLogger("step_12_site.repo_edits")
# The pages whose owner's edit is not in the store (or the source) after the run.
NOT_TAKEN = (*PROBLEMS, LEFT_OUT, GONE)


def log_outcome(outcome: Outcome) -> None:
    """What became of one page, line by line: a warning (an error for ``failed``) for a page
    whose edit, or part of it, the next publish would undo on the site."""
    level = (logging.ERROR if outcome.status == FAILED
             else logging.WARNING if (outcome.status in NOT_TAKEN or outcome.front_matter or outcome.lost_anchors
                                      or outcome.undone)
             else logging.INFO)
    logger.log(level, f"{outcome.page_id}: {outcome.status}" + (f" (save {outcome.save})" if outcome.save else ""))
    where = outcome.source or "the Editor"
    lines = [f"  replace «{edit['old']}» with «{edit['new']}»" for edit in outcome.edits]
    lines += [f"  {why}" for why in outcome.reasons]
    if outcome.status == GONE:
        lines.append("  the next publish puts the file back" + ("" if outcome.source else
                                                                 ": a page is removed or renamed in the plan"))
    elif outcome.status == LEFT_OUT:
        lines.append(f"  the next publish puts the {'source' if outcome.source else 'store'}'s text on the site")
    elif outcome.status in NOT_TAKEN and outcome.save is None and HEADING_IN_OPENING not in outcome.reasons:
        lines.append(f"  the next publish takes this edit off the site unless it is made in {where} first")
    lines += [f"  {undone}; the next publish undoes it on the site" for undone in outcome.undone]
    lines += [f"  warning: {warning}" for warning in outcome.warnings]
    lines += [f"  the claim {claim} leaves the page (its last mark is deleted)" for claim in outcome.leaving]
    if outcome.front_matter:
        where = ("site.mkdocs.site_name and site_description in config.json (the home page's title and description; "
                 "the other keys are step 12's own)" if outcome.source else "the plan (the Plan tool)")
        lines.append(f"  the front matter changed ({', '.join(outcome.front_matter)}) and is not taken in: make the "
                     f"change in {where}, or the next publish puts the line back on the published branch")
    lines += [f"  the owner's anchor is kept: {anchor}" for anchor in outcome.anchors]
    lines += [f"  the owner's anchor is not kept: {anchor} (the page's text has no such heading after the take-in, "
              "or the heading's text holds a link, which the anchors cannot follow): a link to it breaks at the "
              "next publish" for anchor in outcome.lost_anchors]
    lines += [f"  a heading without an anchor (the next step 12 asks the model for one): «{heading}»"
              for heading in outcome.unanchored]
    for line in lines:
        logger.log(level, line)


def problems_of(outcomes: Sequence[Outcome], others: Sequence[str], check: Mapping[str, Any]) -> list[str]:
    """What of the owner's the next publish would undo on the site, each named in a line: the
    pages ``failed``, ``refused``, ``not placed`` or ``gone``, each page's front matter change,
    each page's owner's anchors not kept, each part of an own page's edit not taken in
    (``undone``), each other changed file (``RepoEdits._others``, ``RepoEdits.sources_changed``)
    and each other page taken in that a step 12 build would not write as taken in (``check``)."""
    lost = {outcome.page_id for outcome in outcomes if outcome.lost_anchors}
    return ([f"{outcome.page_id}: {outcome.status}" for outcome in outcomes if outcome.status in (*PROBLEMS, GONE)]
            + [f"{outcome.page_id}: front matter {', '.join(outcome.front_matter)}"
               for outcome in outcomes if outcome.front_matter]
            + [f"{outcome.page_id}: anchors not kept {', '.join(outcome.lost_anchors)}"
               for outcome in outcomes if outcome.lost_anchors]
            + [f"{outcome.page_id}: {undone}" for outcome in outcomes for undone in outcome.undone]
            + [f"{path}: another file changed" for path in others]
            + [f"{page_id}: not built as taken in" for page_id in check if page_id not in lost])


def accept_code(commit: str, problems: Sequence[str]) -> str:
    """The code that accepts exactly these problems of a run on THEIRS ``commit`` at the publish
    check (``""``: there are none)."""
    return digest("\n".join([commit, *sorted(problems)]))[:8] if problems else ""


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
