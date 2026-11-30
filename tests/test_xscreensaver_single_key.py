"""Each XScreenSaver key the role manages appears once in ~/.xscreensaver (catalog#187).

The managed block used to be appended below XScreenSaver's own prefs body, so a
host whose file already said lock: True kept that line and gained lock: False in
the block. XScreenSaver takes the last value, so it worked, but the file said two
things. The role now removes, outside the block, every line for a key the block
sets. These tests run the real tasks against a scratch home.
"""

import copy
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import jinja2
import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]
LOCK = yaml.safe_load((ROOT / "roles/developer_workstation/tasks/minimal-desktop-locking-user.yml").read_text())

KEYS_TASK = "Name the XScreenSaver keys the managed block sets"
BLOCK_TASK = "Configure XScreenSaver to blank and lock after the configured idle period"
REMOVE_TASK = "Remove XScreenSaver lines outside the managed block for keys it sets"
ANSIBLE_PLAYBOOK = shutil.which("ansible-playbook")

# A stock XScreenSaver 6.08 prefs body with the keys the block also sets, as on
# dm313red before the fix, plus keys the role does not manage.
STOCK = """\
# XScreenSaver Preferences File
# Written by xscreensaver-settings 6.08 for mrh on Sat Nov 28 2026.

timeout:\t\t0:10:00
lock:\t\tTrue
lockTimeout:\t0:00:00
cycle:\t\t0:10:00
mode:\t\trandom
splash:\t\tTrue
dpmsEnabled:\tFalse
dpmsQuickOff:\tFalse
dpmsStandby:\t2:00:00
dpmsSuspend:\t2:00:00
dpmsOff:\t4:00:00
fade:\t\tTrue
programs:\t\t\t\t\t\t\t\t      \\
  maze -root\t\t\t\t\t\t\t      \\n\\
- qix -root\t\t\t\t\t\t\t      \\n\\

"""


def _task(name: str) -> dict:
    for task in LOCK:
        if task.get("name") == name:
            return task
    raise AssertionError(name)


def _environment() -> jinja2.Environment:
    from ansible.plugins.filter.core import FilterModule
    from ansible.plugins.test.core import TestModule

    env = jinja2.Environment(trim_blocks=True, undefined=jinja2.StrictUndefined)
    env.filters.update(FilterModule().filters())
    env.tests.update(TestModule().tests())
    return env


def _keys(monitor_sleep: str) -> list[str]:
    expression = _task(KEYS_TASK)["ansible.builtin.set_fact"]["_minimal_desktop_xscreensaver_keys"]
    inner = expression.strip().removeprefix("{{").removesuffix("}}")
    rendered = _environment().from_string("{{ (" + inner + ") | join(',') }}").render(
        workstation_monitor_sleep_minutes=monitor_sleep
    )
    return rendered.strip().split(",")


def _block_keys(monitor_sleep: str) -> list[str]:
    rendered = _environment().from_string(_task(BLOCK_TASK)["ansible.builtin.blockinfile"]["block"]).render(
        workstation_minimal_desktop_idle_lock_minutes="10",
        workstation_monitor_sleep_minutes=monitor_sleep,
        _minimal_desktop_screen_lock=False,
    )
    return [line.split(":", 1)[0] for line in rendered.splitlines() if line.strip()]


@pytest.mark.parametrize("monitor_sleep", ["0", "60"])
def test_removal_names_exactly_the_keys_the_block_sets(monitor_sleep: str) -> None:
    assert _keys(monitor_sleep) == _block_keys(monitor_sleep)


def test_removal_brackets_the_block_by_its_own_markers() -> None:
    marker = _task(BLOCK_TASK)["ansible.builtin.blockinfile"]["marker"]
    remove = _task(REMOVE_TASK)
    assert remove["loop"] == [{"before": marker.replace("{mark}", "BEGIN")}, {"after": marker.replace("{mark}", "END")}]
    names = [task.get("name") for task in LOCK]
    assert names.index(KEYS_TASK) < names.index(BLOCK_TASK) < names.index(REMOVE_TASK)


def _converge(root: Path, home: Path, monitor_sleep: str) -> str:
    tasks = [copy.deepcopy(_task(name)) for name in (KEYS_TASK, BLOCK_TASK, REMOVE_TASK)]
    # The scratch file belongs to whoever runs the test.
    tasks[1]["ansible.builtin.blockinfile"].pop("owner")
    tasks[1]["ansible.builtin.blockinfile"].pop("group")
    playbook = root / "play.yml"
    playbook.write_text(
        yaml.safe_dump(
            [
                {
                    "hosts": "localhost",
                    "connection": "local",
                    "gather_facts": False,
                    "vars": {
                        "dw_user": {"name": "mrh", "home": str(home)},
                        "workstation_minimal_desktop_idle_lock_minutes": 60,
                        "workstation_monitor_sleep_minutes": int(monitor_sleep),
                        "_minimal_desktop_screen_lock": False,
                    },
                    "tasks": tasks,
                }
            ]
        )
    )
    result = subprocess.run(
        [ANSIBLE_PLAYBOOK, "-i", "localhost,", str(playbook)],
        text=True,
        capture_output=True,
        cwd=root,
        timeout=120,
        env={**os.environ, "ANSIBLE_NOCOLOR": "1"},
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def _values(text: str, key: str) -> list[str]:
    return [line.split(":", 1)[1].strip() for line in text.splitlines() if re.match(rf"{key}\s*:", line)]


@pytest.mark.skipif(ANSIBLE_PLAYBOOK is None, reason="ansible-playbook is not installed")
@pytest.mark.parametrize("monitor_sleep", ["0", "60"])
def test_converge_leaves_one_line_per_managed_key(monitor_sleep: str) -> None:
    with tempfile.TemporaryDirectory(prefix="xscreensaver-") as temp_dir:
        root = Path(temp_dir)
        home = root / "home"
        home.mkdir()
        prefs = home / ".xscreensaver"
        prefs.write_text(STOCK)

        _converge(root, home, monitor_sleep)
        converged = prefs.read_text()

        # One lock: line, and it is the block's.
        assert _values(converged, "lock") == ["False"]
        for key in _keys(monitor_sleep):
            assert len(_values(converged, key)) == 1, (key, converged)
        assert _values(converged, "timeout") == ["1:00:00"]
        assert _values(converged, "mode") == ["blank"]
        if monitor_sleep == "0":
            # The block does not set DPMS, so the user's DPMS lines stay.
            assert _values(converged, "dpmsOff") == ["4:00:00"]

        # Keys the role does not manage, the comments and the programs list stay as they were.
        managed = set(_keys(monitor_sleep))
        kept = [
            line
            for line in STOCK.splitlines()
            if not re.match(r"([A-Za-z]+)\s*:", line) or re.match(r"([A-Za-z]+)\s*:", line).group(1) not in managed
        ]
        outside = converged.split("! BEGIN ANSIBLE MANAGED OPENBOX LOCK SETTINGS")[0].splitlines()
        assert outside == kept

        # A second converge changes nothing.
        assert "changed=0" in _converge(root, home, monitor_sleep)
        assert prefs.read_text() == converged


@pytest.mark.skipif(ANSIBLE_PLAYBOOK is None, reason="ansible-playbook is not installed")
def test_a_key_written_below_the_block_is_removed_too() -> None:
    with tempfile.TemporaryDirectory(prefix="xscreensaver-") as temp_dir:
        root = Path(temp_dir)
        home = root / "home"
        home.mkdir()
        prefs = home / ".xscreensaver"
        prefs.write_text(STOCK)
        _converge(root, home, "0")
        prefs.write_text(prefs.read_text() + "lock:\t\tTrue\nfade:\t\tFalse\n")

        _converge(root, home, "0")
        converged = prefs.read_text()
        assert _values(converged, "lock") == ["False"]
        assert converged.endswith("fade:\t\tFalse\n")
