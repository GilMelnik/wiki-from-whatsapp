"""A page's OKF front matter, built in code with ``utils.okf.build_front_matter``.

Where each value comes from: ``title`` / ``description`` / ``aliases`` from the C7 page;
``path`` = the page's breadcrumb ``[{id, title}]``; ``labels`` by ``LabelRule``; ``sources`` =
the CITED claims (each footnote has its source: ``id`` = the short id, ``resource`` =
``pages.source_resource_prefix`` + the short id; ``usage_count`` = supporters + opposers,
``last_modified`` = the claim's last date); ``claims`` over all the page's claims;
``entities`` = ``page_entities``: the canonical names of the entities of the cited claims that
the body names (by one of the entity's names, ``step_8_write_pages.names_in_text``), the most
frequent first, at most ``pages.max_entities`` after that filter; ``summary`` = the body's lead
as plain text (``lead_summary``: marks removed, each link as its visible text; left out when
the lead is empty; the model writes no summary); ``questions`` /
``related`` from the model after validation (``related`` kept to planned pages); ``generated`` = ``pages.generated_by`` / write-stage model, ``at`` = when
the text last changed (the caller keeps it when the text did not change).

The label rule (``pages.labels``, chosen on the dev corpus): a page carries label L when at
least ``min_claims`` of its claims carry L, L is at least ``min_lift`` times more frequent on
the page than in the corpus, and either ``min_page_share`` of the page's claims carry L or
the page holds ``min_label_share`` of all claims carrying L. A label that no page carries by
that rule goes to the page with most of its claims (if it has ``min_claims`` there), so
every label with enough material has a label page. A label on 29 % of all claims therefore
lands only on the pages where it is concentrated.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from step_6_plan.model import find_node
from step_8_write_pages.checks import cited_ids, lead, plain
from step_8_write_pages.inputs import PAGES_CONFIG, Corpus, PageContext
from step_8_write_pages.names_in_text import TextNames, link_text
from utils.okf import build_front_matter

LABEL_RULE = PAGES_CONFIG["labels"]


class LabelRule:
    """The labels of every page of one plan (the rule in the module docstring)."""

    def __init__(self, corpus: Corpus, page_ids: Sequence[str]) -> None:
        placed = corpus.placed()
        totals = corpus.label_shares()
        claim_count = max(len(placed), 1)
        counts = {pid: Counter(lab for sid in corpus.page_claims(pid) for lab in placed[sid]["labels"])
                  for pid in page_ids}
        sizes = {pid: len(corpus.page_claims(pid)) for pid in page_ids}
        carried: dict[str, list[str]] = {pid: [] for pid in page_ids}
        for pid in page_ids:
            for label_id in corpus.plan["labels"]:
                count = counts[pid][label_id]
                if count < LABEL_RULE["min_claims"] or not totals[label_id]:
                    continue
                page_share = count / sizes[pid]
                lift = page_share / (totals[label_id] / claim_count)
                if lift >= LABEL_RULE["min_lift"] and (
                        page_share >= LABEL_RULE["min_page_share"]
                        or count / totals[label_id] >= LABEL_RULE["min_label_share"]):
                    carried[pid].append(label_id)
        homeless = [lab for lab in corpus.plan["labels"]
                    if not any(lab in labels for labels in carried.values())]
        for label_id in homeless:
            best = max(page_ids, key=lambda pid: (counts[pid][label_id],
                                                  counts[pid][label_id] / max(sizes[pid], 1)),
                       default=None)
            if best is not None and counts[best][label_id] >= LABEL_RULE["min_claims"]:
                carried[best].append(label_id)
        order = list(corpus.plan["labels"])
        self.labels = {pid: sorted(labels, key=order.index) for pid, labels in carried.items()}
        self.plan = corpus.plan

    def __call__(self, page_id: str) -> list[dict[str, str]]:
        return [{"id": lab, "kind": self.plan["labels"][lab]["kind"]}
                for lab in self.labels.get(page_id, [])]


def _cited(context: PageContext, body: str) -> list[str]:
    """The short ids ``body`` cites that are claims of the page, in the order of the marks."""
    own = context.ids
    return [sid for sid in cited_ids(body) if sid in own]


def page_entities(context: PageContext, corpus: Corpus, body: str) -> list[str]:
    """The page's ``entities``: the canonical name of every entity of a cited claim whose
    names (``corpus.entity_names``) ``body`` holds (``TextNames``), by the number of cited
    claims naming it, at most ``pages.max_entities``."""
    text = TextNames(body, corpus.plan)
    counts: Counter[str] = Counter()
    for short_id in _cited(context, body):
        claim = corpus.claims[short_id]
        counts.update(list(dict.fromkeys(
            name for entity_id, name in zip(claim["entity_ids"], claim["entity_names"])
            if text.holds(corpus.entity_names.get(entity_id, [name])))))
    return [name for name, _ in counts.most_common(PAGES_CONFIG["max_entities"])]


def lead_summary(body: str, plan: Mapping[str, Any]) -> str:
    """The page's summary: the lead of ``body`` (``checks.lead``) with its marks removed and
    each link replaced by the text a reader sees (``names_in_text.link_text``: its own text,
    else the title of the planned page or label it points to), white space normalised."""
    return plain(lead(body), lambda link: link_text(link, plan))


def page_front_matter(context: PageContext, corpus: Corpus, *, body: str,
                      questions: list[str], related: list[dict[str, str]],
                      labels: list[dict[str, str]], model: str, generated_at: str) -> dict[str, Any]:
    """The validated front matter of one page (see the module docstring)."""
    plan = corpus.plan
    page = plan["pages"][context.page_id]
    records = {record["id"]: record for record in context.records}
    cited = [records[sid] for sid in _cited(context, body)]
    all_records = list(context.records)
    prefix = PAGES_CONFIG["source_resource_prefix"]
    return build_front_matter(
        title=page["title_he"],
        description=" ".join(page["description"].split()),
        tags=[],
        generated_by=f"{PAGES_CONFIG['generated_by']}/{model}",
        generated_at=generated_at,
        sources=[{"id": r["id"], "resource": f"{prefix}{r['id']}",
                  "usage_count": r["supporters"] + r["opposers"], "last_modified": r["last"]}
                 for r in cited],
        aliases={"he": list(page.get("aliases", {}).get("he", [])),
                 "en": list(page.get("aliases", {}).get("en", []))},
        entities=page_entities(context, corpus, body),
        claims={
            "total": len(all_records),
            "supporting": sum(r["supporters"] for r in all_records),
            "opposing": sum(r["opposers"] for r in all_records),
            "first_claim_at": min(r["first"] for r in all_records),
            "last_claim_at": max(r["last"] for r in all_records),
        },
        related=[r for r in related if r["slug"] in plan["pages"] and r["slug"] != context.page_id],
        path=[{"id": node_id, "title": find_node(plan, node_id)[0]["title_he"]}
              for node_id in page["path"]],
        summary=lead_summary(body, plan) or None,
        questions=questions or None,
        labels=labels or None,
    )
