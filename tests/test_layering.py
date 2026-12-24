"""The code's four layers, checked on every tracked ``*.py`` file (the owner's rules, task 63
and task 104).

1. ``utils/`` is infrastructure: it imports no step, no ``page_engine``, no ``review_tool`` and
   no ``update_run``.
2. A step (``step_1_…`` to ``step_12_…``) imports ``utils``, itself and EARLIER steps only:
   never a later step, ``update_run`` or ``review_tool``. What a step uses
   first lives in that step; later steps import it from there. Steps 1 to 7 never import
   ``page_engine``.
3. ``page_engine/``, the page model and the engine that updates a written page by fixes, which
   several steps use: it imports ``utils`` and steps 1 to 7 only (never steps 8 to 12,
   ``update_run`` or ``review_tool``), and inside it the dependencies go one way:
   ``runs`` -> ``fixes`` -> ``model``. Steps 8 to 12 may import it.
4. ``update_run``, ``review_tool`` and ``proposal_readers`` (the readers' stage) work over the steps
   and may import them and ``page_engine``; no layer below imports them.

The web app has the same kind of guard (``review_tool/web/scripts/check-imports.mjs``).
"""

from __future__ import annotations

import ast
import re
import subprocess
from pathlib import Path

from utils.config import PROJECT_ROOT

ORCHESTRATION = ("update_run", "review_tool", "proposal_readers")
PACKAGE = "page_engine"
# The package's parts, each importing only itself and the parts before it.
PACKAGE_PARTS = ("model", "fixes", "runs")
# The last step that comes before the package (steps after it may import it).
BEFORE_PACKAGE = 7
STEP = re.compile(r"step_(\d+)_")
# (importing file, imported module): why it is allowed.
EXCEPTIONS = {
    ("step_4_entities/evaluate.py", "review_tool.tools.entities.store"): (
        "step 4's measurement replays reviewer edits through the entities tool's store; it is "
        "a command of its own (python -m step_4_entities.evaluate), on no run path"
    ),
}


def _tracked_python_files() -> list[str]:
    listed = subprocess.run(["git", "ls-files", "*.py"], cwd=PROJECT_ROOT, capture_output=True,
                            text=True, check=True)
    return listed.stdout.split()


def _imported_modules(path: Path) -> list[str]:
    modules = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.append(node.module)
    return modules


def _step_number(top: str) -> int | None:
    match = STEP.match(top)
    return int(match.group(1)) if match and top not in ORCHESTRATION else None


def _package_part(dotted: str) -> int:
    """The index in ``PACKAGE_PARTS`` of a package module or file (``.`` or ``/`` separated)."""
    return PACKAGE_PARTS.index(re.split(r"[./]", dotted)[1])


def _breaks_layer(file: str, module: str) -> bool:
    layer, top = file.split("/")[0], module.split(".")[0]
    imported = _step_number(top)
    if layer == "utils":
        return imported is not None or top in ORCHESTRATION or top == PACKAGE
    if layer == PACKAGE:
        return (top in ORCHESTRATION or (imported is not None and imported > BEFORE_PACKAGE)
                or (top == PACKAGE and _package_part(module) > _package_part(file)))
    importer = _step_number(layer)
    if importer is None:
        return False
    if top == PACKAGE:
        return importer <= BEFORE_PACKAGE
    return top in ORCHESTRATION or (imported is not None and imported > importer)


def test_no_import_breaks_the_layers() -> None:
    offending = [
        f"{file}: imports {module}"
        for file in _tracked_python_files()
        for module in _imported_modules(PROJECT_ROOT / file)
        if _breaks_layer(file, module) and (file, module) not in EXCEPTIONS
    ]
    assert not offending, "imports that break the layers:\n" + "\n".join(offending)


def test_every_exception_is_still_needed() -> None:
    for file, module in EXCEPTIONS:
        assert module in _imported_modules(PROJECT_ROOT / file), f"{file} no longer imports {module}"
