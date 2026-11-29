"""Capabilities of the workstation role (catalog#26, decision 0009).

workstation_capabilities selects the parts of developer_workstation a host
takes, and each capability brings the ones it needs. These checks keep the
capability list, its dependency map, the argument spec, the gates in the
tasks, the thin capability roles, the examples and docs/capabilities.md in
agreement, so a new include cannot run outside every capability and a
capability cannot be selected without what it needs.
tests/capabilities/play-fixture.yml (config-validation job) runs the
resolution in Ansible.
"""

import re
from pathlib import Path

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]
DW = ROOT / "roles/developer_workstation"


class _Loader(yaml.SafeLoader):
    """SafeLoader that reads Ansible's `!unsafe` scalars as plain strings."""


_Loader.add_constructor("!unsafe", lambda loader, node: loader.construct_scalar(node))


def _yaml(path: Path):
    return yaml.load(path.read_text(encoding="utf-8"), Loader=_Loader)


REQUIRES = _yaml(DW / "vars/main.yml")["_workstation_capability_requires"]
CAPABILITIES = list(REQUIRES)
DEFAULTS = _yaml(DW / "defaults/main.yml")
SPEC = _yaml(DW / "meta/argument_specs.yml")["argument_specs"]["main"]["options"]
GATE = re.compile(r"'(\w+)' in _workstation_capabilities_active")

# Top-level tasks of tasks/main.yml that run whatever the selection: the
# checks every run needs, the capability resolution itself, the update control
# plane and the update transaction, whose components managed-updates.yml gates.
ALWAYS = {
    "Check for local workstation vars file",
    "Load local workstation vars",
    "Derive workstation_dev_user_home when only workstation_dev_user was locally overridden",
    "Verify running as root",
    "Validate the managed user list",
    "Verify every managed user exists and has a home directory",
    "Verify workstation profile is valid",
    "Ensure every managed user owns their home directory",
    "Initialize workstation update control plane",
    "Validate the public configuration",
    "Report deprecated variable names",
    "Resolve the selected capabilities",
    "Resolve upstream releases and evaluate the update ring",
    "Run workstation software update transaction",
}


def _gate(task: dict) -> str | None:
    when = task.get("when")
    first = when[0] if isinstance(when, list) and when else when
    match = GATE.fullmatch(first) if isinstance(first, str) else None
    return match.group(1) if match else None


def test_the_default_selects_every_capability_in_order() -> None:
    assert DEFAULTS["workstation_capabilities"] == CAPABILITIES


def test_the_spec_allows_exactly_the_capabilities() -> None:
    option = SPEC["workstation_capabilities"]
    assert option["type"] == "list" and option["elements"] == "str"
    assert option["choices"] == CAPABILITIES


@pytest.mark.parametrize("capability", CAPABILITIES)
def test_needs_are_complete_and_come_first(capability: str) -> None:
    """One lookup resolves a selection, and the map order is a dependency order."""
    needs = REQUIRES[capability]
    assert capability not in needs
    for need in needs:
        assert need in REQUIRES, f"{capability} needs {need}, which is not a capability"
        assert CAPABILITIES.index(need) < CAPABILITIES.index(capability), (
            f"{need} must come before {capability} in _workstation_capability_requires"
        )
        missing = set(REQUIRES[need]) - set(needs)
        assert not missing, f"{capability} needs {need}, so it must list {sorted(missing)} too"


def test_every_main_task_is_gated_or_always_runs() -> None:
    tasks = _yaml(DW / "tasks/main.yml")
    names = [task["name"] for task in tasks]
    assert ALWAYS <= set(names), f"stale ALWAYS entries: {sorted(ALWAYS - set(names))}"
    resolve = names.index("Resolve the selected capabilities")
    for index, task in enumerate(tasks):
        gate = _gate(task)
        if task["name"] in ALWAYS:
            assert gate is None, f"{task['name']} always runs, but is gated on {gate}"
            continue
        assert gate in REQUIRES, (
            f"tasks/main.yml: '{task['name']}' must name its capability first in its when: "
            f"\"'<capability>' in _workstation_capabilities_active\" (docs/capabilities.md)"
        )
        assert index > resolve, f"{task['name']} is gated before the capabilities are resolved"


def test_every_update_component_is_gated() -> None:
    for task in _yaml(DW / "tasks/managed-updates.yml"):
        assert _gate(task) in REQUIRES, (
            f"tasks/managed-updates.yml: '{task['name']}' must name its capability first in its when"
        )


def test_every_capability_has_tasks() -> None:
    gated = {
        _gate(task)
        for path in ("tasks/main.yml", "tasks/managed-updates.yml")
        for task in _yaml(DW / path)
    }
    assert set(CAPABILITIES) <= gated, f"capabilities with no task: {sorted(set(CAPABILITIES) - gated)}"


def test_the_resolution_runs_under_every_tag() -> None:
    task = next(t for t in _yaml(DW / "tasks/main.yml") if t["name"] == "Resolve the selected capabilities")
    assert task["ansible.builtin.include_tasks"]["file"] == "capabilities.yml"
    assert "always" in task["tags"] and "always" in task["ansible.builtin.include_tasks"]["apply"]["tags"]


@pytest.mark.parametrize("capability", CAPABILITIES)
def test_each_capability_has_a_thin_role(capability: str) -> None:
    role = ROOT / "roles" / f"workstation_{capability}"
    tasks = _yaml(role / "tasks/main.yml")
    assert len(tasks) == 1, f"{role.name} only runs developer_workstation"
    include = tasks[0]
    assert include["ansible.builtin.include_role"] == {"name": "developer_workstation"}
    assert include["vars"] == {"workstation_capabilities": [capability]}
    assert not (role / "defaults").exists(), f"{role.name} must not define variables of its own"
    assert (role / "meta/main.yml").is_file()


def test_examples_select_known_capabilities() -> None:
    seen = set()
    for path in sorted((ROOT / "examples").glob("*.yml")):
        data = _yaml(path)
        if isinstance(data, dict) and "workstation_capabilities" in data:
            selection = data["workstation_capabilities"]
            assert set(selection) <= set(CAPABILITIES), f"{path.name}: unknown capability"
            assert set(selection) < set(CAPABILITIES), f"{path.name} should select a subset"
            seen.add(path.name)
        if isinstance(data, list):
            for play in data:
                for role in play.get("roles", []):
                    name = role["role"] if isinstance(role, dict) else role
                    if name.startswith("workstation_") and name != "workstation_storage":
                        assert name.removeprefix("workstation_") in CAPABILITIES, f"{path.name}: {name}"
                        seen.add(path.name)
    assert len(seen) >= 2, "examples/ must show selecting a capability, as a variable and as a role"


def test_the_doc_describes_every_capability() -> None:
    doc = (ROOT / "docs/capabilities.md").read_text(encoding="utf-8")
    for capability in CAPABILITIES:
        assert f"### {capability}" in doc, f"docs/capabilities.md has no section for {capability}"
        needs = ", ".join(REQUIRES[capability]) or "nothing"
        assert f"Needs: {needs}." in doc, f"docs/capabilities.md must say {capability} needs {needs}"


def test_the_fixture_runs_in_ci() -> None:
    script = (ROOT / "scripts/config_validation_check.sh").read_text(encoding="utf-8")
    assert "tests/capabilities/play-fixture.yml" in script


def test_the_fixture_is_valid_yaml_for_localhost_only() -> None:
    """The policy job fails first on a fixture that cannot parse, not config-validation."""
    text = (ROOT / "tests/capabilities/play-fixture.yml").read_text(encoding="utf-8")
    plays = yaml.safe_load(text.replace("!unsafe", ""))
    assert plays and all(play["hosts"] == "localhost" for play in plays)
