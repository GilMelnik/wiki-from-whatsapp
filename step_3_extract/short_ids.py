"""A claim's short id (contract C6): the only name a claim has from step 5 on.

``short_id`` = ``claim_records.short_id_prefix`` + the first ``short_id_hash_chars`` hex digits
of ``sha1(claim_id)``; on a collision the claim id is hashed again with a ``#<n>`` suffix, in the
order of the claims file. The claims a hand edit deleted (the entities' ``deleted_claims``) take
no short id; a claim the repair dropped keeps its own, so a drop or a restore never changes
another claim's short id. Here because the repair (step 3) needs it first: it never drops a
claim the owner placed by hand, and step 7's file names claims by short id.
"""

from __future__ import annotations

import hashlib
from collections.abc import Collection, Iterable, Mapping
from typing import Any

from utils.config import section

CLAIM_RECORDS_CONFIG = section("claim_records")
SHORT_ID_PREFIX = str(CLAIM_RECORDS_CONFIG["short_id_prefix"])
SHORT_ID_HASH_CHARS = int(CLAIM_RECORDS_CONFIG["short_id_hash_chars"])


def allocate_short_id(claim_id: str, used: Collection[str]) -> str:
    """The short id of ``claim_id`` that is not in ``used`` (see the module docstring)."""

    key, attempt = claim_id, 0
    while True:
        digest = hashlib.sha1(key.encode("utf-8")).hexdigest()
        short_id = SHORT_ID_PREFIX + digest[:SHORT_ID_HASH_CHARS]
        if short_id not in used:
            return short_id
        attempt += 1
        key = f"{claim_id}#{attempt}"


def short_ids(claim_ids: Iterable[str]) -> dict[str, str]:
    """``claim_id -> short_id`` for claims in file order (a collision suffixes the later one)."""

    out: dict[str, str] = {}
    used: set[str] = set()
    for claim_id in claim_ids:
        out[claim_id] = allocate_short_id(claim_id, used)
        used.add(out[claim_id])
    return out


def file_short_ids(claims: Iterable[Mapping[str, Any]], deleted: Collection[str]) -> dict[str, str]:
    """``claim_id -> short_id`` of the claims of a claims file (in its order), the ``deleted``
    claim ids left out."""

    return short_ids(c["claim_id"] for c in claims if c["claim_id"] not in deleted)
