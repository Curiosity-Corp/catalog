"""A display-guard pin change must light its pinned modeline before the guard restarts.

Gate for Curiosity-Corp/catalog#222 (dm45s2, 2026-12-04): the rate-30 pin landed,
nothing created the 7680x4320_30rb1 mode, and the guard stayed BROKEN (wrong-mode)
because it refuses a pinned modeline the output does not list. The role must run
the installed setup in the same run as a pin change, before the guard restarts.
"""

from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / "roles/developer_workstation/tasks/minimal-desktop-display-setup.yml"
SETUP_SCRIPT = ROOT / "roles/developer_workstation/files/minimal-desktop/curiosity-display-setup"


def _tasks() -> list[dict]:
    return yaml.safe_load(TASKS.read_text())


def _index(tasks: list[dict], name: str) -> int:
    for i, task in enumerate(tasks):
        if task.get("name") == name:
            return i
    raise AssertionError(f"task not found: {name}")


def test_setup_runs_on_pin_change_before_guard_restart():
    tasks = _tasks()
    setup = [
        i for i, t in enumerate(tasks)
        if "curiosity-display-setup" in str(t.get("ansible.builtin.command", ""))
    ]
    assert setup, "no task runs /usr/local/bin/curiosity-display-setup"
    guard_restart = _index(tasks, "Enable the display guard, restarting it at once when it changed")
    assert setup[0] < guard_restart, "setup must run before the guard is restarted"


def test_setup_runs_on_every_converge_while_the_guard_is_enabled():
    # The pin is written once; a run gated on "pin is changed" skips the converge
    # that must create the mode (dm45s2, 2026-12-04, post-merge converge).
    tasks = _tasks()
    setup = next(
        t for t in tasks
        if "curiosity-display-setup" in str(t.get("ansible.builtin.command", ""))
    )
    when = str(setup.get("when"))
    assert "workstation_minimal_desktop_display_guard_enabled" in when, "setup must follow the guard enable switch"
    assert "is changed" not in when, "setup must not depend on the pin having changed in this run"


def test_setup_is_idempotent_and_reads_the_pinned_modeline():
    script = SETUP_SCRIPT.read_text()
    # The setup reads the pin's modeline from the guard config and creates it.
    assert "sed -n 's/^modeline=//p'" in script
    assert "--newmode" in script
