"""The password-free trigger for the workstation converge (catalog#222).

The listed developer accounts may start ansible-pull.service now and clear its
failure state, without a password. Nothing else: not the timer, not the
credential file, not any other unit or command.
"""

from __future__ import annotations

from pathlib import Path

import jinja2

ROOT = Path(__file__).resolve().parents[1]
ROLE = ROOT / "roles/developer_workstation"
TEMPLATE = ROLE / "templates/ansible-pull-sudoers.j2"
TASKS = ROLE / "tasks/ansible-pull-timer.yml"


def _render(users: list[str]) -> str:
    env = jinja2.Environment(undefined=jinja2.StrictUndefined, keep_trailing_newline=True)
    return env.from_string(TEMPLATE.read_text()).render(
        workstation_dev_users=[{"name": u} for u in users])


def _grant_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if "NOPASSWD" in line]


def test_grants_only_the_pull_unit_start_and_reset() -> None:
    text = _render(["alice"])
    grants = _grant_lines(text)
    assert grants == [
        "alice ALL=(root) NOPASSWD: /usr/bin/systemctl start ansible-pull.service, "
        "/usr/bin/systemctl start --no-block ansible-pull.service, "
        "/usr/bin/systemctl reset-failed ansible-pull.service",
    ]


def test_no_wildcard_or_other_unit_is_granted() -> None:
    text = _render(["alice", "bob"])
    for line in _grant_lines(text):
        assert "ALL)" not in line.split("NOPASSWD:")[1]
        assert "*" not in line
        assert "timer" not in line
        assert "credential" not in line
        assert "/bin/sh" not in line and "bash" not in line


def test_every_listed_account_gets_its_own_grant() -> None:
    text = _render(["alice", "bob"])
    assert len(_grant_lines(text)) == 2
    assert any(line.startswith("bob ") for line in _grant_lines(text))


def test_task_installs_the_drop_in_root_only_and_validated() -> None:
    tasks = TASKS.read_text()
    assert "ansible-pull-sudoers.j2" in tasks
    assert "/etc/sudoers.d/curiosity-ansible-pull" in tasks
    assert 'mode: "0440"' in tasks
    assert 'validate: "visudo -cf %s"' in tasks

