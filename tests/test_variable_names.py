"""Collection-scoped variable names and their deprecation (catalog#32, decision 0008).

docs/variable-names.md maps every variable of both roles to its collection-scoped
name, and roles/developer_workstation/meta/variable_renames.yml lists the
families that have moved. These checks keep the mapping, the renames file, the
defaults, the argument spec and the tasks and templates in agreement, so a moved
variable cannot lose its old name early or keep being read under it.
tests/variable_names/play-fixture.yml (config-validation job) runs the
precedence and the warnings in Ansible.
"""

import re
from pathlib import Path

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]
ROLES = ("developer_workstation", "workstation_storage")
DW = ROOT / "roles/developer_workstation"
MAPPING = ROOT / "docs/variable-names.md"
RENAMES_FILE = DW / "meta/variable_renames.yml"
SEMVER = re.compile(r"(\d+)\.(\d+)\.(\d+)")


class _Loader(yaml.SafeLoader):
    """SafeLoader that reads Ansible's `!unsafe` scalars as plain strings."""


_Loader.add_constructor("!unsafe", lambda loader, node: loader.construct_scalar(node))


def _yaml(path: Path):
    return yaml.load(path.read_text(encoding="utf-8"), Loader=_Loader)


def scoped(name: str) -> str:
    """The collection-scoped name the rule in docs/variable-names.md gives."""
    if name.startswith("workstation_"):
        return name
    if name.startswith("developer_workstation_"):
        return "workstation_" + name[len("developer_workstation_"):]
    return "workstation_" + name


def _defaults(role: str) -> dict:
    return _yaml(ROOT / "roles" / role / "defaults/main.yml") or {}


def _spec(role: str) -> dict:
    return _yaml(ROOT / "roles" / role / "meta/argument_specs.yml")["argument_specs"]["main"]["options"]


RENAMES = _yaml(RENAMES_FILE)["renames"]
BY_OLD = {entry["old"]: entry for entry in RENAMES}
BY_NEW = {entry["new"]: entry for entry in RENAMES}


def _mapping() -> dict[str, list[tuple[str, str, str, str]]]:
    """Role to its mapping rows: (current name, scoped name, stability, state)."""
    tables: dict[str, list[tuple[str, str, str, str]]] = {}
    role = None
    for line in MAPPING.read_text(encoding="utf-8").splitlines():
        heading = re.fullmatch(r"### (\w+)", line)
        if heading:
            role = heading.group(1)
            tables[role] = []
            continue
        row = re.fullmatch(r"\| `(\w+)` \| `(\w+)` \| ([\w-]+) \| (\w+) \|", line)
        if row and role:
            tables[role].append(row.groups())
    return tables


MAPPING_ROWS = _mapping()


def _reference_status() -> dict[str, str]:
    status = {}
    for line in (ROOT / "docs/reference.md").read_text(encoding="utf-8").splitlines():
        row = re.match(r"\| `(\w+)` \|.*\| (supported|experimental|internal|private-hook) \|", line)
        if row:
            status.setdefault(row.group(1), row.group(2))
    return status


REFERENCE_STATUS = _reference_status()


def test_scoped_name_rule() -> None:
    assert scoped("ziti_enabled") == "workstation_ziti_enabled"
    assert scoped("developer_workstation_local_vars_file") == "workstation_local_vars_file"
    assert scoped("workstation_profile") == "workstation_profile"
    assert scoped("workstation_storage_enabled") == "workstation_storage_enabled"


@pytest.mark.parametrize("role", ROLES)
def test_mapping_lists_every_variable_once(role: str) -> None:
    rows = MAPPING_ROWS.get(role)
    assert rows, f"docs/variable-names.md has no table for {role}"
    current = [row[0] for row in rows]
    assert len(current) == len(set(current)), "a variable is listed twice"
    expected = [BY_NEW[name]["old"] if name in BY_NEW else name for name in _defaults(role)]
    assert current == expected, (
        f"docs/variable-names.md ({role}) must list every variable of defaults/main.yml in its order, "
        f"under its current (old) name; missing {sorted(set(expected) - set(current))}, "
        f"stale {sorted(set(current) - set(expected))}"
    )


@pytest.mark.parametrize("role", ROLES)
def test_mapping_rows_follow_the_rule(role: str) -> None:
    for current, new, stability, state in MAPPING_ROWS[role]:
        assert new == scoped(current), f"{current} maps to {scoped(current)}, not {new}"
        if current in BY_OLD:
            want = "renamed"
        elif new == current:
            want = "scoped"
        else:
            want = "planned"
        assert state == want, f"{current} is {want}, the mapping says {state}"
        held = new if state == "renamed" else current
        assert stability == REFERENCE_STATUS.get(held, "supported"), (
            f"{current}: stability {stability} differs from docs/reference.md"
        )


def test_scoped_names_do_not_collide() -> None:
    names = [row[1] for rows in MAPPING_ROWS.values() for row in rows]
    duplicates = sorted({name for name in names if names.count(name) > 1})
    assert not duplicates, f"two variables would share a collection-scoped name: {duplicates}"


def test_renames_are_well_formed() -> None:
    assert RENAMES, "meta/variable_renames.yml lists no renamed variable"
    assert len(BY_OLD) == len(RENAMES) and len(BY_NEW) == len(RENAMES), "an old or new name is listed twice"
    for entry in RENAMES:
        assert set(entry) == {"old", "new", "family", "deprecated_in", "removed_in"}, entry
        assert entry["new"] == scoped(entry["old"]) != entry["old"], entry
        since = SEMVER.fullmatch(entry["deprecated_in"])
        until = SEMVER.fullmatch(entry["removed_in"])
        assert since and until, entry
        assert until.group(2) == until.group(3) == "0", f"old names go only at a major release: {entry}"
        assert int(until.group(1)) > int(since.group(1)), f"removal must be a later major release: {entry}"


def test_renamed_defaults_fall_back_to_the_old_name() -> None:
    """New name wins, then the old one, then the default (decision 0008)."""
    defaults = _defaults("developer_workstation")
    for entry in RENAMES:
        old, new = entry["old"], entry["new"]
        assert old not in defaults, f"{old} must lose its default, or the role cannot tell when a host sets it"
        value = defaults.get(new)
        assert isinstance(value, str) and re.fullmatch(
            r"\{\{ " + re.escape(old) + r" \| default\(.+\) \}\}", value
        ), f"defaults/main.yml must define {new}: \"{{{{ {old} | default(<value>) }}}}\", not {value!r}"


def test_renamed_variables_are_typed_under_the_new_name() -> None:
    spec = _spec("developer_workstation")
    for entry in RENAMES:
        assert entry["new"] in spec, f"meta/argument_specs.yml must type {entry['new']}"
        assert entry["old"] not in spec, f"meta/argument_specs.yml must not type the old name {entry['old']}"


def test_tasks_and_templates_read_only_the_new_names() -> None:
    files = [
        path for path in sorted(DW.rglob("*"))
        if path.is_file()
        and "files/streamstack" not in path.as_posix()
        and path not in (RENAMES_FILE, DW / "defaults/main.yml")
        and path.suffix in {".yml", ".yaml", ".j2", ""}
    ]
    for entry in RENAMES:
        pattern = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(entry["old"]) + r"(?![A-Za-z0-9_])")
        readers = [
            str(path.relative_to(ROOT)) for path in files
            if pattern.search(path.read_text(encoding="utf-8", errors="replace"))
        ]
        assert not readers, f"{entry['old']} was renamed to {entry['new']}; still read in {readers}"


def test_the_role_warns_before_validation_under_every_tag() -> None:
    tasks = _yaml(DW / "tasks/main.yml")
    names = [
        (task.get("ansible.builtin.include_tasks") or {}).get("file")
        if isinstance(task.get("ansible.builtin.include_tasks"), dict) else None
        for task in tasks
    ]
    assert "deprecated-variables.yml" in names, "tasks/main.yml must include deprecated-variables.yml"
    assert names.index("deprecated-variables.yml") < names.index("validate-config.yml"), (
        "the deprecation warnings must come before the validation can stop the run"
    )
    task = tasks[names.index("deprecated-variables.yml")]
    assert "always" in task["tags"] and "always" in task["ansible.builtin.include_tasks"]["apply"]["tags"], task
    check = (DW / "tasks/deprecated-variables.yml").read_text(encoding="utf-8")
    assert "meta/variable_renames.yml" in check and "DEPRECATED:" in check


def test_the_fixture_runs_in_ci() -> None:
    script = (ROOT / "scripts/config_validation_check.sh").read_text(encoding="utf-8")
    assert "tests/variable_names/play-fixture.yml" in script


def test_the_fixture_is_valid_yaml_for_localhost_only() -> None:
    """The policy job fails first on a fixture that cannot parse, not config-validation."""
    plays = _yaml(ROOT / "tests/variable_names/play-fixture.yml")
    assert plays and all(play["hosts"] == "localhost" for play in plays)
