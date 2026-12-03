"""Paths THIRD_PARTY.md leaves out of the built collection stay in build_ignore (catalog#211).

The "## Left out of the built collection" section names files with unresolved
provenance that stay in git. Each one must be listed in galaxy.yml build_ignore,
or the artifact redistributes them (catalog#166). Dropping the line by mistake
must fail here, not in a release.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SECTION = "## Left out of the built collection"
# A bullet that opens with a backticked path: "- `path/`: why it is left out".
BULLET_PATH = re.compile(r"^- `([^`]+)`:", re.MULTILINE)


def _section_body() -> str:
    text = (ROOT / "THIRD_PARTY.md").read_text(encoding="utf-8")
    assert SECTION in text, f"THIRD_PARTY.md has no '{SECTION}' section"
    body = text.split(SECTION, 1)[1]
    next_heading = re.search(r"^## ", body, re.MULTILINE)
    return body[: next_heading.start()] if next_heading else body


def _left_out_paths() -> list[str]:
    return [path.rstrip("/") for path in BULLET_PATH.findall(_section_body())]


def _build_ignore() -> set[str]:
    galaxy = yaml.safe_load((ROOT / "galaxy.yml").read_text(encoding="utf-8"))
    return {str(entry).rstrip("/") for entry in galaxy["build_ignore"]}


def test_left_out_section_names_at_least_one_path() -> None:
    assert _left_out_paths(), f"'{SECTION}' lists no backticked path bullet"


def test_left_out_paths_stay_in_build_ignore() -> None:
    missing = [path for path in _left_out_paths() if path not in _build_ignore()]
    assert not missing, (
        "THIRD_PARTY.md leaves these out of the collection, but galaxy.yml build_ignore "
        f"does not list them, so the artifact would ship them: {missing}"
    )
