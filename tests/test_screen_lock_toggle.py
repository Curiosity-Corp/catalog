"""Per-user screen lock toggle for XScreenSaver (catalog#186).

workstation_minimal_desktop_screen_lock (default true) and a workstation_dev_users item's
screen_lock decide whether ~/.xscreensaver's managed block locks. Off keeps
blanking and DPMS, skips the shadow read and the unlockable-password assert,
and never starts another locker.
"""

from pathlib import Path

import jinja2
import yaml


ROOT = Path(__file__).resolve().parents[1]
ROLE = ROOT / "roles/developer_workstation"
DEFAULTS = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
SPECS = yaml.safe_load((ROLE / "meta/argument_specs.yml").read_text())
LOCK = yaml.safe_load((ROLE / "tasks/minimal-desktop-locking-user.yml").read_text())
AUTOSTART = yaml.safe_load((ROLE / "tasks/minimal-desktop-xdg-autostart.yml").read_text())

BLOCK_TASK = "Configure XScreenSaver to blank and lock after the configured idle period"
SELECT_TASK = "Select whether XScreenSaver locks for the graphical session user"
VALIDATE_TASK = "Validate the graphical session user's screen_lock override"
SHADOW_TASKS = (
    "Read the graphical session user's shadow entry",
    "Determine whether the graphical session user has an unlockable password",
    "Require an unlockable account credential before enabling automatic locking",
)


def _environment() -> jinja2.Environment:
    from ansible.plugins.filter.core import FilterModule
    from ansible.plugins.test.core import TestModule

    env = jinja2.Environment(trim_blocks=True, undefined=jinja2.StrictUndefined)
    # Add Ansible's filters and tests without replacing Jinja's own: newer
    # ansible-core ships a `default` that does not accept a plain Jinja
    # Undefined, which Ansible's templar never hands it (catalog#187).
    env.filters.update({k: v for k, v in FilterModule().filters().items() if k not in env.filters})
    env.tests.update({k: v for k, v in TestModule().tests().items() if k not in env.tests})
    return env


def _render(template: str, **context: object) -> str:
    return _environment().from_string(template).render(**context)


def _expr(expression: str, **context: object) -> str:
    return _render("{{ " + expression + " }}", **context).strip()


def _task(name: str) -> dict:
    for task in LOCK:
        if task.get("name") == name:
            return task
    raise AssertionError(name)


def _selected(user: dict, default: object = None) -> str:
    """The per-user lock decision as the select task renders it."""
    facts = _task(SELECT_TASK)["ansible.builtin.set_fact"]
    role_default = DEFAULTS["workstation_minimal_desktop_screen_lock"] if default is None else default
    return _expr(
        facts["_minimal_desktop_screen_lock"].strip().removeprefix("{{").removesuffix("}}"),
        dw_user=user,
        workstation_minimal_desktop_screen_lock=role_default,
    )


def _block(lock: bool, monitor_sleep: str = "0") -> list[str]:
    rendered = _render(
        _task(BLOCK_TASK)["ansible.builtin.blockinfile"]["block"],
        workstation_minimal_desktop_idle_lock_minutes="10",
        workstation_monitor_sleep_minutes=monitor_sleep,
        _minimal_desktop_screen_lock=lock,
    )
    return [line for line in rendered.splitlines() if line.strip()]


def test_default_is_locked_and_typed() -> None:
    assert DEFAULTS["workstation_minimal_desktop_screen_lock"] is True
    options = SPECS["argument_specs"]["main"]["options"]
    assert options["workstation_minimal_desktop_screen_lock"] == {"type": "bool"}


def test_user_without_override_follows_the_role_default() -> None:
    plain = {"name": "a", "home": "/home/a"}
    assert _selected(plain) == "True"
    assert _selected(plain, default=False) == "False"


def test_dev_users_item_overrides_the_role_default() -> None:
    assert _selected({"name": "mrh", "home": "/home/mrh", "screen_lock": False}) == "False"
    assert _selected({"name": "b", "home": "/home/b", "screen_lock": True}, default=False) == "True"


def test_override_must_be_a_boolean() -> None:
    checks = _task(VALIDATE_TASK)["ansible.builtin.assert"]["that"]

    def ok(user: dict) -> bool:
        return all(
            _expr(check, dw_user=user, workstation_minimal_desktop_screen_lock=True) == "True" for check in checks
        )

    assert ok({"name": "a", "home": "/home/a"})
    assert ok({"name": "a", "home": "/home/a", "screen_lock": False})
    assert not ok({"name": "a", "home": "/home/a", "screen_lock": "no"})
    assert not ok({"name": "a", "home": "/home/a", "screen_lock": 0})


def test_default_block_locks() -> None:
    assert _block(True) == [
        "timeout: 0:10:00",
        "lock: True",
        "lockTimeout: 0:00:00",
        "mode: blank",
        "splash: False",
    ]


def test_override_block_writes_lock_false_and_keeps_blanking_and_dpms() -> None:
    locked, unlocked = _block(True, "60"), _block(False, "60")
    assert "lock: False" in unlocked and "lock: True" not in unlocked
    # Only the lock line differs: timeout, blank mode and DPMS stay as they are.
    assert [line for line in locked if line != "lock: True"] == [
        line for line in unlocked if line != "lock: False"
    ]
    assert "mode: blank" in unlocked and "dpmsOff: 1:00:00" in unlocked


def test_password_assert_and_shadow_read_run_only_when_locking() -> None:
    for name in SHADOW_TASKS:
        when = _task(name)["when"]
        assert _expr(when, _minimal_desktop_screen_lock=True) == "True", name
        assert _expr(when, _minimal_desktop_screen_lock=False) == "False", name
    # The decision is made before anything reads the shadow entry.
    names = [task.get("name") for task in LOCK]
    assert names.index(VALIDATE_TASK) < names.index(SELECT_TASK)
    assert names.index(SELECT_TASK) < min(names.index(name) for name in SHADOW_TASKS)
    # The block itself is written either way, so blanking and DPMS still apply.
    assert "when" not in _task(BLOCK_TASK)


def test_no_other_locker_starts_when_the_lock_is_off() -> None:
    hidden = DEFAULTS["workstation_minimal_desktop_xdg_autostart_hidden"]
    assert {"light-locker", "xfce4-screensaver"} <= set(hidden)
    for task in AUTOSTART:
        assert "screen_lock" not in str(task.get("when", "")), task.get("name")
