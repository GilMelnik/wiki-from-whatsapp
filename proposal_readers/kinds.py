"""The kinds of proposal the readers judge, by the name the commands take."""

from __future__ import annotations

from proposal_readers.fixes import FixesKind
from proposal_readers.kind import Kind
from proposal_readers.language import LanguageKind
from proposal_readers.refine import RefineKind

KINDS: dict[str, Kind] = {kind.name: kind
                          for kind in (LanguageKind(), RefineKind(), FixesKind())}
