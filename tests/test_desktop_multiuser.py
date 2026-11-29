"""Regression checks for multi-user desktop convergence, LightDM, pinned VTs, and display setup."""

import copy
import os
import re
import subprocess
import tempfile
from pathlib import Path

import jinja2
import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]
ROLE = ROOT / "roles/developer_workstation"
TASKS = ROLE / "tasks"
FILES = ROLE / "files/minimal-desktop"

# Task files that run once per item of workstation_dev_users. They must address the account
# only through dw_user: ansible-pull passes workstation_dev_user as an extra var, which beats
# every other precedence level and would collapse every iteration onto it.
PER_USER_FILES = (
    "user-preflight.yml",
    "user-home-ownership.yml",
    "user-systemd.yml",
    "minimal-desktop-openbox.yml",
    "minimal-desktop-picom.yml",
    "minimal-desktop-tint2.yml",
    "minimal-desktop-display-scale.yml",
    "minimal-desktop-xdg-autostart.yml",
    "minimal-desktop-dunst.yml",
    "minimal-desktop-rofi.yml",
    "minimal-desktop-gtk-theme.yml",
    "minimal-desktop-firefox.yml",
    "minimal-desktop-locking-user.yml",
    "hardware-pipx.yml",
)
PRIMARY_USER_REFERENCE = re.compile(r"\bdev_user(_home)?\b")


def _tasks(name: str) -> list[dict]:
    return yaml.safe_load((TASKS / name).read_text())


def _named(tasks: list[dict], fragment: str) -> dict:
    return next(task for task in tasks if fragment in task.get("name", ""))


def _includes(tasks: list[dict]) -> dict[str, dict]:
    found: dict[str, dict] = {}
    for task in tasks:
        include = task.get("ansible.builtin.include_tasks")
        if include is None:
            continue
        file_name = include["file"] if isinstance(include, dict) else include
        found[file_name] = task
    return found


def test_dev_users_defaults_to_the_primary_account() -> None:
    defaults = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
    assert defaults["workstation_dev_users"] == [
        {"name": "{{ workstation_dev_user }}", "home": "{{ workstation_dev_user_home }}"}
    ]
    assert defaults["workstation_user_linger"] == []


def test_per_user_files_never_reference_the_primary_account() -> None:
    for name in PER_USER_FILES:
        text = (TASKS / name).read_text()
        assert not PRIMARY_USER_REFERENCE.search(text), f"{name} references workstation_dev_user"
        assert "dw_user" in text, f"{name} does not use dw_user"


def test_per_user_files_are_looped_over_dev_users_with_dw_user() -> None:
    included: dict[str, dict] = {}
    for caller in ("main.yml", "minimal-desktop.yml", "minimal-desktop-locking.yml", "hardware-drivers.yml"):
        included.update(_includes(_tasks(caller)))
    for name in PER_USER_FILES:
        task = included[name]
        assert task["loop"] == "{{ workstation_dev_users }}", name
        assert task["loop_control"]["loop_var"] == "dw_user", name


def test_dev_users_does_not_restrict_account_name_format() -> None:
    # Directory-backed accounts (for example first.last or user@domain) are valid
    # primary accounts on hosts that never set workstation_dev_users.
    validate = _named(_tasks("main.yml"), "Validate the managed user list")
    assert not any("match" in check for check in validate["ansible.builtin.assert"]["that"]
                   if "attribute='name'" in check)


def test_primary_account_must_be_listed_in_dev_users() -> None:
    validate = _named(_tasks("main.yml"), "Validate the managed user list")
    assert "workstation_dev_user in (workstation_dev_users | map(attribute='name') | list)" in validate[
        "ansible.builtin.assert"
    ]["that"]


def test_linger_is_opt_in_and_idempotent() -> None:
    main = _named(_tasks("main.yml"), "Enable systemd lingering")
    assert main["when"] == ["'system' in _workstation_capabilities_active", "workstation_user_linger | length > 0"]
    tasks = _tasks("user-linger.yml")
    enable = _named(tasks, "Enable lingering")
    assert enable["when"] == "not item.stat.exists"
    assert enable["ansible.builtin.command"]["argv"][:2] == ["loginctl", "enable-linger"]
    assert all("failed_when" not in task for task in tasks)


def test_lightdm_greeter_vt_wrapper_and_service() -> None:
    defaults = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
    assert defaults["workstation_minimal_desktop_greeter"] == "gtk"
    assert defaults["workstation_minimal_desktop_lightdm_minimum_vt"] == 8
    assert defaults["workstation_minimal_desktop_lightdm_vtswitch_wrapper"] is False
    assert defaults["workstation_minimal_desktop_lightdm_remove_dropins"] == []

    tasks = _tasks("minimal-desktop-lightdm.yml")
    assert _named(tasks, "Configure LightDM GTK greeter")["when"] == (
        "workstation_minimal_desktop_greeter_effective == 'gtk'"
    )
    slick = _named(tasks, "Configure LightDM slick greeter")
    assert slick["ansible.builtin.copy"]["dest"] == "/etc/lightdm/slick-greeter.conf"
    assert _named(tasks, "Install the slick greeter")["ansible.builtin.apt"]["name"] == (
        "slick-greeter"
    )
    assert "user-session=openbox" in _named(tasks, "Openbox session")[
        "ansible.builtin.copy"
    ]["content"]
    assert "minimum-vt={{ workstation_minimal_desktop_lightdm_minimum_vt | int }}" in _named(
        tasks, "VT, leaving lower VTs"
    )["ansible.builtin.copy"]["content"]
    assert "xserver-command=/usr/local/bin/lightdm-xserver-wrapper -core" in _named(
        tasks, "Point LightDM at the X server wrapper"
    )["ansible.builtin.copy"]["content"]
    service = tasks[-1]["ansible.builtin.systemd_service"]
    assert service == {"name": "lightdm", "enabled": True, "state": "started", "daemon_reload": True}
    assert all("failed_when" not in task for task in tasks)

    # A hand-installed wrapper at the same path must survive a default pull.
    find = _named(tasks, "Find a role-managed LightDM X server wrapper")["ansible.builtin.find"]
    assert find["contains"] == "Managed by Ansible"
    assert "Managed by Ansible" in (FILES / "lightdm-xserver-wrapper").read_text()
    assert not any(
        task.get("ansible.builtin.file", {}).get("path") == "/usr/local/bin/lightdm-xserver-wrapper"
        for task in tasks
    )


def test_deskmeet_greeter_is_gtk_even_when_local_vars_ask_for_slick() -> None:
    """catalog#122: slick-greeter at 8K crashes Xorg on deskmeet1; the profile must win."""
    defaults = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
    assert defaults["workstation_hardware_profiles"]["deskmeet-b760"]["greeter"] == "gtk"
    env = jinja2.Environment(undefined=jinja2.StrictUndefined)
    expr = env.from_string(defaults["workstation_minimal_desktop_greeter_effective"])
    for profile, local, want in (("deskmeet-b760", "slick", "gtk"), ("other", "slick", "slick")):
        ctx = {
            "workstation_hardware_profiles": defaults["workstation_hardware_profiles"],
            "workstation_hardware_profile": profile,
            "workstation_minimal_desktop_greeter": local,
        }
        assert expr.render(**ctx) == want
    tasks = _tasks("minimal-desktop-lightdm.yml")
    text = (TASKS / "minimal-desktop-lightdm.yml").read_text()
    assert "workstation_minimal_desktop_greeter ==" not in text
    assert "greeter_effective" in _named(tasks, "Select the LightDM greeter")["ansible.builtin.copy"]["content"]


def test_deskmeet_modesetting_runs_with_glamor() -> None:
    """catalog#144: glamor gives X its DRI3 extension; without it Chrome ran on llvmpipe.

    catalog#122 had turned glamor off for the greeter SIGBUS, whose root cause was
    corrupted RAM in the Xorg binary, so the profile now asks for glamor.
    """
    defaults = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
    assert defaults["workstation_hardware_profiles"]["deskmeet-b760"]["xorg_accel_method"] == "glamor"
    assert not any("xorg_accel_method" in p for n, p in defaults["workstation_hardware_profiles"].items() if n != "deskmeet-b760")
    env = jinja2.Environment(undefined=jinja2.StrictUndefined)
    expr = env.from_string(defaults["workstation_minimal_desktop_xorg_accel_method"])
    for profile, want in (("deskmeet-b760", "glamor"), ("other", "")):
        ctx = {"workstation_hardware_profiles": defaults["workstation_hardware_profiles"], "workstation_hardware_profile": profile}
        assert expr.render(**ctx) == want
    tasks = _tasks("minimal-desktop-lightdm.yml")
    task = _named(tasks, "Set the modesetting driver's acceleration method")["ansible.builtin.copy"]
    assert task["dest"] == "/etc/X11/xorg.conf.d/20-curiosity-modesetting-accel.conf"
    rendered = env.from_string(task["content"]).render(workstation_minimal_desktop_xorg_accel_method="glamor")
    assert 'Option "AccelMethod" "glamor"' in rendered and 'Driver "modesetting"' in rendered
    assert "Managed by Ansible" in rendered
    removal = _named(tasks, "Remove the modesetting acceleration override")["ansible.builtin.file"]
    assert removal["state"] == "absent" and removal["path"] == task["dest"]


def test_deskmeet_x_does_not_auto_add_the_igpu() -> None:
    """catalog#122: X must not drive the display-less iGPU as a second GPU."""
    defaults = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
    assert defaults["workstation_hardware_profiles"]["deskmeet-b760"]["xorg_auto_add_gpu"] is False
    env = jinja2.Environment(undefined=jinja2.StrictUndefined)
    env.filters["bool"] = lambda value: str(value).lower() in ("true", "1", "yes")
    expr = env.from_string(defaults["workstation_minimal_desktop_xorg_auto_add_gpu"])
    for profile, want in (("deskmeet-b760", "False"), ("other", "")):
        ctx = {"workstation_hardware_profiles": defaults["workstation_hardware_profiles"], "workstation_hardware_profile": profile}
        assert expr.render(**ctx) == want
    tasks = _tasks("minimal-desktop-lightdm.yml")
    task = _named(tasks, "Set the X server AutoAddGPU flag")["ansible.builtin.copy"]
    rendered = env.from_string(task["content"]).render(workstation_minimal_desktop_xorg_auto_add_gpu=False)
    assert 'Option "AutoAddGPU" "false"' in rendered and "Managed by Ansible" in rendered
    removal = _named(tasks, "Remove the AutoAddGPU override")["ansible.builtin.file"]
    assert removal["state"] == "absent" and removal["path"] == task["dest"]


def test_deskmeet_dp3_starts_at_4k_in_x() -> None:
    """catalog#122 experiment: no 7680x4320 first paint while DP-4 8K60 is down."""
    defaults = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
    assert defaults["workstation_hardware_profiles"]["deskmeet-b760"]["xorg_preferred_modes"] == {"DP-3": "3840x2160"}
    assert not any("xorg_preferred_modes" in p for n, p in defaults["workstation_hardware_profiles"].items() if n != "deskmeet-b760")
    env = jinja2.Environment(undefined=jinja2.StrictUndefined, trim_blocks=True, lstrip_blocks=True)
    tasks = _tasks("minimal-desktop-lightdm.yml")
    task = _named(tasks, "Set the connectors' preferred X modes")["ansible.builtin.copy"]
    rendered = env.from_string(task["content"]).render(workstation_minimal_desktop_xorg_preferred_modes={"DP-3": "3840x2160"})
    assert 'Identifier "DP-3"' in rendered and 'Option "PreferredMode" "3840x2160"' in rendered
    assert "Managed by Ansible" in rendered
    removal = _named(tasks, "Remove the preferred-mode override")["ansible.builtin.file"]
    assert removal["state"] == "absent" and removal["path"] == task["dest"]


def test_gdb_trace_sidecar_is_opt_in_and_reversible() -> None:
    """catalog#122: a persistent Xorg SIGBUS needs the faulting instructions, not config guesses."""
    defaults = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
    assert defaults["workstation_hardware_profiles"]["deskmeet-b760"]["xorg_gdb_trace"] is False
    assert not any("xorg_gdb_trace" in p for n, p in defaults["workstation_hardware_profiles"].items() if n != "deskmeet-b760")
    assert "false" in defaults["workstation_minimal_desktop_xorg_gdb_trace"]
    script = FILES / "curiosity-xserver-gdb"
    assert os.access(script, os.X_OK)
    text = script.read_text()
    assert subprocess.run(["sh", "-n", str(script)], capture_output=True).returncode == 0
    # X must be started with SIGUSR1 ignored and the ready signal forwarded to lightdm.
    assert "trap '' USR1" in text and 'kill -USR1 "$LIGHTDM"' in text
    assert "-novtswitch" in text and "Managed by Ansible" in text
    tasks = _tasks("minimal-desktop-lightdm.yml")
    drop = _named(tasks, "Point LightDM at the diagnostic X server command")["ansible.builtin.copy"]
    assert drop["dest"] == "/etc/lightdm/lightdm.conf.d/45-xserver-gdb.conf"
    assert "xserver-command=/usr/local/bin/curiosity-xserver-gdb" in drop["content"]
    # 45 sorts after the wrapper's 40, so it wins; switching it off removes only the drop-in.
    assert "40-xserver-wrapper.conf" < "45-xserver-gdb.conf"
    removal = _named(tasks, "Remove the diagnostic X server command drop-in")["ansible.builtin.file"]
    assert removal["state"] == "absent" and removal["path"] == drop["dest"]


def test_lightdm_restart_backoff_drop_in() -> None:
    """A crashing X server must not turn lightdm.service into a ~3 s relaunch loop."""
    defaults = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
    assert defaults["workstation_minimal_desktop_lightdm_restart_sec"] >= 5
    assert defaults["workstation_minimal_desktop_lightdm_start_limit_burst"] >= 1
    assert defaults["workstation_minimal_desktop_lightdm_start_limit_interval_sec"] >= (
        defaults["workstation_minimal_desktop_lightdm_restart_sec"]
        * defaults["workstation_minimal_desktop_lightdm_start_limit_burst"]
    ), "the start limit window must cover the burst, or the limit never trips"

    tasks = _tasks("minimal-desktop-lightdm.yml")
    names = [task.get("name", "") for task in tasks]
    dropin = _named(tasks, "Back off LightDM restarts")["ansible.builtin.copy"]
    assert dropin["dest"] == "/etc/systemd/system/lightdm.service.d/10-curiosity-restart-backoff.conf"
    unit = jinja2.Environment(undefined=jinja2.StrictUndefined).from_string(dropin["content"]).render(
        **{key: value for key, value in defaults.items() if key.startswith("workstation_minimal_desktop_lightdm_")}
    )
    assert "RestartSec=10" in unit
    assert "StartLimitBurst=10" in unit
    assert "StartLimitIntervalSec=600" in unit
    assert "Managed by Ansible" in unit

    # The drop-in is read by the daemon-reload of the final start task, so it
    # takes effect without restarting a display manager that is running.
    assert names.index(_named(tasks, "Back off LightDM restarts")["name"]) < len(tasks) - 1
    assert tasks[-1]["ansible.builtin.systemd_service"]["daemon_reload"] is True
    assert "state" not in tasks[-1]["ansible.builtin.systemd_service"] or (
        tasks[-1]["ansible.builtin.systemd_service"]["state"] == "started"
    )


def test_lightdm_xserver_wrapper_strips_only_novtswitch() -> None:
    script = (FILES / "lightdm-xserver-wrapper").read_text()
    assert subprocess.run(["sh", "-n"], input=script, text=True).returncode == 0
    with tempfile.TemporaryDirectory(prefix="lightdm-wrapper-") as temp_dir:
        fake_x = Path(temp_dir) / "X"
        fake_x.write_text('#!/bin/sh\nprintf "%s\\n" "$@"\n')
        fake_x.chmod(0o755)
        wrapper = Path(temp_dir) / "wrapper"
        wrapper.write_text(script.replace("/usr/bin/X", str(fake_x)))
        wrapper.chmod(0o755)
        result = subprocess.run(
            [str(wrapper), "-core", ":0", "-novtswitch", "vt8", "-seat", "seat0"],
            text=True,
            capture_output=True,
            check=True,
        )
    assert result.stdout.split() == ["-core", ":0", "vt8", "-seat", "seat0"]


def _render_pinned_profile(sessions: list[dict]) -> str:
    template = (ROLE / "templates/curiosity-pinned-x.sh.j2").read_text()
    environment = jinja2.Environment(trim_blocks=True, keep_trailing_newline=True)
    return environment.from_string(template).render(
        workstation_minimal_desktop_pinned_vt_sessions=sessions
    )


def _run_pinned_profile(profile: str, *, user: str, tty: str, env: dict[str, str]) -> str:
    with tempfile.TemporaryDirectory(prefix="pinned-vt-") as temp_dir:
        bin_dir = Path(temp_dir) / "bin"
        bin_dir.mkdir()
        for name, body in {
            "tty": f'echo "{tty}"',
            "id": f'echo "{user}"',
            "startx": 'echo "startx $*"',
        }.items():
            command = bin_dir / name
            command.write_text(f"#!/bin/sh\n{body}\n")
            command.chmod(0o755)
        profile_path = Path(temp_dir) / "profile.sh"
        profile_path.write_text(profile)
        result = subprocess.run(
            ["sh", "-c", f'. "{profile_path}"; echo fell-through'],
            text=True,
            capture_output=True,
            check=True,
            env={"PATH": f"{bin_dir}:/usr/bin:/bin", **env},
        )
    return result.stdout


def test_pinned_vt_profile_hook_only_fires_for_the_pinned_user_on_their_vt() -> None:
    profile = _render_pinned_profile(
        [{"user": "user-a", "vt": 9}, {"user": "user-b", "vt": 7}]
    )
    assert subprocess.run(["sh", "-n"], input=profile, text=True).returncode == 0

    started = _run_pinned_profile(profile, user="user-a", tty="/dev/tty9", env={})
    assert started == "startx /usr/bin/openbox-session -- vt9 -keeptty\n"
    other_vt = _run_pinned_profile(profile, user="user-a", tty="/dev/tty3", env={})
    assert other_vt == "fell-through\n"
    other_user = _run_pinned_profile(profile, user="user-b", tty="/dev/tty9", env={})
    assert other_user == "fell-through\n"
    second_user = _run_pinned_profile(profile, user="user-b", tty="/dev/tty7", env={})
    assert second_user == "startx /usr/bin/openbox-session -- vt7 -keeptty\n"
    in_x = _run_pinned_profile(profile, user="user-a", tty="/dev/tty9", env={"DISPLAY": ":0"})
    assert in_x == "fell-through\n"
    over_ssh = _run_pinned_profile(
        profile, user="user-a", tty="/dev/tty9", env={"SSH_CONNECTION": "a b c d"}
    )
    assert over_ssh == "fell-through\n"


def test_pinned_vt_tasks_enforce_vt_ordering_and_user_membership() -> None:
    defaults = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
    assert defaults["workstation_minimal_desktop_pinned_vt_sessions"] == []

    tasks = _tasks("minimal-desktop-pinned-vt.yml")
    checks = " ".join(_named(tasks, "Validate pinned VT sessions")["ansible.builtin.assert"]["that"])
    assert "select('lt', workstation_minimal_desktop_lightdm_minimum_vt | int)" in checks
    assert "difference(workstation_dev_users | map(attribute='name') | list)" in checks
    assert _named(tasks, "Install xinit")["ansible.builtin.apt"]["name"] == "xinit"
    dropin = _named(tasks, "Prefill the pinned user name")["ansible.builtin.copy"]
    assert "getty@tty{{ item.vt | int }}.service.d" in dropin["dest"]
    assert "--login-options '-p -- {{ item.user }}'" in dropin["content"]
    assert "--autologin" not in dropin["content"]
    assert "ExecStart=-/usr/sbin/agetty " in dropin["content"]
    enable = _named(tasks, "Enable getty on the pinned VTs")["ansible.builtin.systemd_service"]
    assert enable["name"] == "getty@tty{{ item.vt | int }}.service"
    assert enable["enabled"] is True
    assert all("failed_when" not in task for task in tasks)

    desktop = [task.get("name", "") for task in _tasks("minimal-desktop.yml")]
    assert desktop.index("Deploy Openbox configuration") < desktop.index(
        "Configure pinned per-user VT sessions"
    )


def test_pinned_vt_cleanup_keeps_current_dropins_and_removes_stale_ones() -> None:
    # Render the real `when:` with Ansible's own filters. The first version used
    # a '\1' backreference inside a Jinja string literal, which is U+0001, so it
    # deleted every drop-in it had just written (seen on DeskMeet1).
    from ansible.plugins.filter.core import FilterModule

    env = jinja2.Environment()
    env.filters.update(FilterModule().filters())
    tasks = _tasks("minimal-desktop-pinned-vt.yml")
    cleanup = _named(tasks, "Remove getty drop-ins for VTs that are no longer pinned")
    condition = env.compile_expression(cleanup["when"])
    sessions = [{"user": "mrh", "vt": 8}, {"user": "seantech", "vt": "9"}]

    def stale(vt: int) -> bool:
        path = f"/etc/systemd/system/getty@tty{vt}.service.d/curiosity-pinned-user.conf"
        return bool(condition(item={"path": path}, workstation_minimal_desktop_pinned_vt_sessions=sessions))

    assert not stale(8)
    assert not stale(9)
    assert stale(7)
    assert stale(18)
    assert "'\\1'" not in cleanup["when"]


PINNED_VT_KEYRING_TASKS = (
    "Install the gnome-keyring PAM module",
    "Read the console login PAM stack",
    "Require the stock includes",
    "Unlock gnome-keyring from the console login password (auth)",
    "Start and unlock gnome-keyring for the console login session",
)

STOCK_LOGIN_PAM = """\
#%PAM-1.0
auth       requisite  pam_nologin.so
@include common-auth
auth       optional   pam_group.so
session    required   pam_limits.so
@include common-account
@include common-session
session    optional   pam_mail.so standard
@include common-password
"""


def test_pinned_vt_console_login_unlocks_gnome_keyring_only_when_pinned() -> None:
    tasks = _tasks("minimal-desktop-pinned-vt.yml")
    pinned = "workstation_minimal_desktop_pinned_vt_sessions | length > 0"
    unpinned = "workstation_minimal_desktop_pinned_vt_sessions | length == 0"

    install = _named(tasks, "Install the gnome-keyring PAM module")
    assert install["ansible.builtin.apt"]["name"] == "libpam-gnome-keyring"
    assert install["when"] == pinned

    auth = _named(tasks, "Unlock gnome-keyring from the console login password (auth)")
    session = _named(tasks, "Start and unlock gnome-keyring for the console login")
    for task, line, anchor in (
        (auth, "auth optional pam_gnome_keyring.so\n", "common-auth"),
        (session, "session optional pam_gnome_keyring.so auto_start\n", "common-session"),
    ):
        module = task["ansible.builtin.blockinfile"]
        assert module["path"] == "/etc/pam.d/login"
        # `optional`: a missing or failing keyring must never block a login.
        assert module["block"] == line
        assert module["insertafter"] == f"^@include +{anchor} *$"
        assert "state" not in module
        assert task["when"] == pinned

    # Each stack has its own marker, so the two blocks never overwrite each other.
    assert auth["ansible.builtin.blockinfile"]["marker"] != session[
        "ansible.builtin.blockinfile"
    ]["marker"]

    removal = _named(tasks, "Remove the gnome-keyring console login PAM lines")
    module = removal["ansible.builtin.blockinfile"]
    assert module["state"] == "absent"
    assert module["path"] == "/etc/pam.d/login"
    assert removal["when"] == unpinned
    assert removal["loop"] == ["auth", "session"]
    for task in (auth, session):
        marker = task["ansible.builtin.blockinfile"]["marker"]
        kind = "auth" if task is auth else "session"
        assert marker == module["marker"].replace("{{ item }}", kind)

    # Only /etc/pam.d/login is touched, and only through the tasks above (the
    # assert merely names the file in its message).
    pam_writers = [
        task for task in tasks if "/etc/pam.d" in yaml.safe_dump(task)
    ]
    assert {task["name"] for task in pam_writers} <= {
        "Read the console login PAM stack",
        "Require the stock includes that anchor the gnome-keyring PAM lines",
        "Unlock gnome-keyring from the console login password (auth)",
        "Start and unlock gnome-keyring for the console login session",
        "Remove the gnome-keyring console login PAM lines when no VT is pinned",
    }


def test_pinned_vt_keyring_pam_refuses_an_unrecognised_login_stack() -> None:
    from ansible.plugins.filter.core import FilterModule

    env = jinja2.Environment()
    env.filters.update(FilterModule().filters())
    env.tests.update(
        {"match": lambda value, pattern: re.match(pattern, value) is not None}
    )
    tasks = _tasks("minimal-desktop-pinned-vt.yml")
    check = _named(tasks, "Require the stock includes")
    conditions = [
        env.compile_expression(condition)
        for condition in check["ansible.builtin.assert"]["that"]
    ]

    def accepted(login_pam: str) -> bool:
        import base64

        registered = {"content": base64.b64encode(login_pam.encode()).decode()}
        return all(
            condition(_pinned_vt_login_pam=registered) for condition in conditions
        )

    assert accepted(STOCK_LOGIN_PAM)
    assert not accepted(STOCK_LOGIN_PAM.replace("@include common-auth\n", ""))
    assert not accepted(STOCK_LOGIN_PAM.replace("@include common-session\n", ""))
    assert not accepted(STOCK_LOGIN_PAM + "@include common-auth\n")
    assert not accepted(
        STOCK_LOGIN_PAM.replace("@include common-auth", "# @include common-auth")
    )


def test_pinned_vt_keyring_pam_edit_is_idempotent_positioned_and_reversible() -> None:
    import shutil

    ansible_playbook = shutil.which("ansible-playbook") or "/usr/bin/ansible-playbook"
    if not os.access(ansible_playbook, os.X_OK):
        pytest.skip("ansible-playbook is not installed")

    tasks = _tasks("minimal-desktop-pinned-vt.yml")
    selected = [
        copy.deepcopy(task)
        for task in tasks
        if task["name"].startswith(PINNED_VT_KEYRING_TASKS)
        or task["name"].startswith("Remove the gnome-keyring console login PAM lines")
    ]
    assert len(selected) == 6
    with tempfile.TemporaryDirectory(prefix="pinned-vt-pam-") as temp_dir:
        root = Path(temp_dir)
        login = root / "login"
        login.write_text(STOCK_LOGIN_PAM)
        # Run the real tasks against a scratch copy of the login stack. apt is
        # dropped: only the PAM edits are exercised.
        selected = [t for t in selected if "ansible.builtin.apt" not in t]
        for task in selected:
            if "ansible.builtin.slurp" in task:
                task["ansible.builtin.slurp"]["src"] = str(login)
            if "ansible.builtin.blockinfile" in task:
                task["ansible.builtin.blockinfile"]["path"] = str(login)

        def converge(sessions: list[dict]) -> str:
            playbook = root / "play.yml"
            playbook.write_text(
                yaml.safe_dump(
                    [
                        {
                            "hosts": "localhost",
                            "connection": "local",
                            "gather_facts": False,
                            "vars": {"workstation_minimal_desktop_pinned_vt_sessions": sessions},
                            "tasks": selected,
                        }
                    ]
                )
            )
            result = subprocess.run(
                [ansible_playbook, "-i", "localhost,", str(playbook)],
                text=True,
                capture_output=True,
                cwd=root,
                timeout=120,
                env={**os.environ, "ANSIBLE_NOCOLOR": "1"},
            )
            assert result.returncode == 0, result.stdout + result.stderr
            return result.stdout

        pinned = [{"user": "mrh", "vt": 8}]
        converge(pinned)
        lines = [
            line
            for line in login.read_text().splitlines()
            if line and not line.startswith("#")
        ]
        auth_at = lines.index("auth optional pam_gnome_keyring.so")
        session_at = lines.index("session optional pam_gnome_keyring.so auto_start")
        assert lines[auth_at - 1] == "@include common-auth"
        assert lines[session_at - 1] == "@include common-session"
        assert lines.count("auth optional pam_gnome_keyring.so") == 1

        # A second run changes nothing, and no stock line was altered.
        converged = login.read_text()
        assert "changed=0" in converge(pinned)
        assert login.read_text() == converged
        stock_lines = [
            line for line in converged.splitlines() if "gnome_keyring" not in line
            and "ANSIBLE MANAGED BLOCK" not in line
        ]
        assert stock_lines == STOCK_LOGIN_PAM.splitlines()

        # With no pinned session the lines go away and the stock stack returns.
        converge([])
        assert login.read_text() == STOCK_LOGIN_PAM


XRANDR_SAMPLE = """\
Screen 0: minimum 320 x 200, current 3840 x 1080, maximum 16384 x 16384
eDP-1 connected primary 1920x1080+0+0 (normal left inverted right x axis y axis) 344mm x 193mm
   1920x1080     60.01*+  59.97    59.96    48.01
   1600x900      60.00
HDMI-1 connected 1920x1080+1920+0 (normal left inverted right x axis y axis) 527mm x 296mm
   1920x1080     60.00*+  50.00
   1920x1080i    60.00    50.00
DP-1 connected (normal left inverted right x axis y axis)
   3840x2160     60.00 +  30.00
   2560x1440    144.00    59.95
   1920x1080    240.00
DP-2 disconnected (normal left inverted right x axis y axis)
"""


def _run_display_setup(
    outputs: str | None, xrandr_query: str = XRANDR_SAMPLE
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    with tempfile.TemporaryDirectory(prefix="display-setup-") as temp_dir:
        root = Path(temp_dir)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        (root / "query").write_text(xrandr_query)
        fake = bin_dir / "xrandr"
        fake.write_text(
            '#!/bin/sh\n'
            'if [ "$1" = "--query" ]; then cat "$FAKE_ROOT/query"; exit 0; fi\n'
            'printf "%s\\n" "$*" >>"$FAKE_ROOT/calls"\n'
        )
        fake.chmod(0o755)
        env = {
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "FAKE_ROOT": str(root),
            "CURIOSITY_DISPLAY_OUTPUTS": str(root / "display-outputs"),
        }
        if outputs is not None:
            (root / "display-outputs").write_text(outputs)
        result = subprocess.run(
            ["sh", str(FILES / "curiosity-display-setup")],
            text=True,
            capture_output=True,
            env=env,
        )
        calls_file = root / "calls"
        calls = calls_file.read_text().splitlines() if calls_file.exists() else []
    return result, calls


def test_display_setup_is_valid_posix_shell() -> None:
    script = (FILES / "curiosity-display-setup").read_text()
    assert subprocess.run(["sh", "-n"], input=script, text=True).returncode == 0
    assert os.access(FILES / "curiosity-display-setup", os.X_OK)


def test_display_setup_prefers_listed_output_at_best_mode_and_turns_others_off() -> None:
    result, calls = _run_display_setup("# preferred first\nDP-2\nDP-1\nHDMI-1\n")
    assert result.returncode == 0, result.stderr
    assert calls == [
        "--output DP-1 --mode 3840x2160 --rate 60.00 --primary "
        "--output eDP-1 --off --output HDMI-1 --off"
    ]


def test_display_setup_picks_highest_refresh_for_the_largest_mode() -> None:
    query = (
        "eDP-1 connected primary 1920x1080+0+0 (normal) 344mm x 193mm\n"
        "   1920x1080     60.01*+  144.00 +  59.97\n"
        "   1920x1080i   200.00\n"
        "   1280x720     240.00\n"
    )
    result, calls = _run_display_setup(None, query)
    assert result.returncode == 0, result.stderr
    assert calls == ["--output eDP-1 --mode 1920x1080 --rate 144.00 --primary"]


UHD_TV_QUERY = (
    "DP-1 disconnected primary (normal left inverted right x axis y axis)\n"
    "HDMI-1 connected 3840x2160+0+0 (normal left inverted right x axis y axis) 1872mm x 1053mm\n"
    "   3840x2160     30.00*+  25.00    24.00    29.97    23.98\n"
    "   4096x2160     30.00    24.00    29.97    23.98\n"
    "   2560x1440     59.95\n"
    "   1920x1080    120.00   100.00   119.88    60.00    50.00\n"
)


def test_display_setup_keeps_a_uhd_panel_off_the_dci_mode() -> None:
    # deskmeet1's Samsung UHD lists DCI 4096x2160, larger than its native mode.
    result, calls = _run_display_setup("DP-1\n", UHD_TV_QUERY)
    assert result.returncode == 0, result.stderr
    assert calls == ["--output HDMI-1 --mode 3840x2160 --rate 30.00 --primary"]


def test_display_setup_reaches_uhd_when_the_preferred_mode_is_1080p() -> None:
    query = UHD_TV_QUERY.replace("30.00*+", "30.00* ").replace("60.00    50.00", "60.00 +  50.00")
    result, calls = _run_display_setup(None, query)
    assert result.returncode == 0, result.stderr
    assert calls == ["--output HDMI-1 --mode 3840x2160 --rate 30.00 --primary"]


def test_display_setup_without_a_preferred_mode_uses_the_largest() -> None:
    query = UHD_TV_QUERY.replace("30.00*+", "30.00* ")
    result, calls = _run_display_setup(None, query)
    assert result.returncode == 0, result.stderr
    assert calls == ["--output HDMI-1 --mode 4096x2160 --rate 30.00 --primary"]


def test_display_setup_without_a_match_keeps_other_outputs_on() -> None:
    for outputs in (None, "", "# nothing\nDP-9\n"):
        result, calls = _run_display_setup(outputs)
        assert result.returncode == 0, result.stderr
        assert calls == ["--output eDP-1 --mode 1920x1080 --rate 60.01 --primary"]


def test_display_setup_never_blocks_login_but_reports_problems() -> None:
    # LightDM stops the display when its display-setup-script fails.
    with tempfile.TemporaryDirectory(prefix="display-setup-") as temp_dir:
        bin_dir = Path(temp_dir) / "bin"
        bin_dir.mkdir()
        broken = bin_dir / "xrandr"
        broken.write_text("#!/bin/sh\necho 'Can not open display' >&2\nexit 1\n")
        broken.chmod(0o755)
        result = subprocess.run(
            ["sh", str(FILES / "curiosity-display-setup")],
            text=True,
            capture_output=True,
            env={"PATH": f"{bin_dir}:/usr/bin:/bin"},
        )
    assert result.returncode == 0
    assert "cannot query the display" in result.stderr

    result, calls = _run_display_setup("DP-1\n", "DP-1 disconnected (normal)\n")
    assert result.returncode == 0
    assert calls == []
    assert "no connected output" in result.stderr

    result, calls = _run_display_setup("bad name;rm\nDP-1\n")
    assert result.returncode == 0
    assert "ignoring invalid output name" in result.stderr
    assert calls and calls[0].startswith("--output DP-1 ")


def test_display_setup_hooks_and_defaults() -> None:
    defaults = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
    assert defaults["workstation_minimal_desktop_display_setup_enabled"] is False
    assert defaults["workstation_minimal_desktop_display_outputs"] == []

    tasks = _tasks("minimal-desktop-display-setup.yml")
    hook = _named(tasks, "Run the display setup helper before the LightDM greeter")
    assert "display-setup-script=/usr/local/bin/curiosity-display-setup" in hook[
        "ansible.builtin.copy"
    ]["content"]
    assert hook["when"] == "workstation_minimal_desktop_display_setup_enabled | bool"
    # Disabling removes only the role's own hook and marker-carrying files, so
    # a hand-installed helper at the same path survives a default pull.
    assert _named(tasks, "Remove the display setup LightDM hook")["when"] == (
        "not (workstation_minimal_desktop_display_setup_enabled | bool)"
    )
    find = _named(tasks, "Find role-managed display setup files")["ansible.builtin.find"]
    assert find["contains"] == "Managed by Ansible"
    assert "Managed by Ansible" in (FILES / "curiosity-display-setup").read_text()
    assert not any(
        task.get("ansible.builtin.file", {}).get("path") in (
            "/usr/local/bin/curiosity-display-setup", "/etc/curiosity/display-outputs"
        )
        for task in tasks
    )
    assert all("failed_when" not in task for task in tasks)

    autostart = (FILES / "autostart").read_text()
    assert "command -v curiosity-display-setup" in autostart
    assert autostart.index("curiosity-display-setup") < autostart.index("picom --config")


def test_hardware_pipx_is_per_user_and_keeps_path_and_error_behaviour() -> None:
    tasks = _tasks("hardware-pipx.yml")
    install = _named(tasks, "Install hardware-specific pipx packages")
    assert install["become_user"] == "{{ dw_user.name }}"
    assert install["environment"]["PATH"] == (
        "/usr/local/bin:{{ dw_user.home }}/.local/bin:/usr/bin:/bin"
    )
    assert "failed_when" not in install and "ignore_errors" not in install


def test_lightdm_takes_display_manager_from_gdm3() -> None:
    """A server install that gains gdm3 as a recommend must still end on LightDM."""
    tasks = _tasks("minimal-desktop-lightdm.yml")
    names = [t.get("name") for t in tasks]
    select = _named(tasks, "Select LightDM as the shared display manager")
    assert select["ansible.builtin.debconf"]["question"] == "shared/default-x-display-manager"
    assert select["ansible.builtin.debconf"]["value"] == "lightdm"
    alias = _named(tasks, "Point display-manager.service at LightDM")["ansible.builtin.file"]
    assert alias["dest"] == "/etc/systemd/system/display-manager.service"
    assert alias["src"].endswith("/systemd/system/lightdm.service")
    assert alias["state"] == "link" and alias["force"] is True
    enable = names.index("Enable and start LightDM")
    assert names.index(select["name"]) < names.index("Set LightDM as default display manager")
    assert names.index("Point display-manager.service at LightDM") < enable
    assert tasks[enable]["ansible.builtin.systemd_service"]["daemon_reload"] is True


def test_compositor_is_a_profile_flag_default_on_and_off_for_deskmeet() -> None:
    from ansible.plugins.filter.core import FilterModule
    from ansible.plugins.test.core import TestModule

    defaults = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
    env = jinja2.Environment()
    env.filters.update(FilterModule().filters())
    env.tests.update(TestModule().tests())

    def derived(profile: str) -> str:
        return env.from_string(defaults["workstation_minimal_desktop_compositor_enabled"]).render(
            workstation_hardware_profiles=defaults["workstation_hardware_profiles"], workstation_hardware_profile=profile
        ).strip()

    assert defaults["workstation_hardware_profiles"]["deskmeet-b760"]["compositor_enabled"] is False
    assert derived("deskmeet-b760") == "False"
    for name in set(defaults["workstation_hardware_profiles"]) - {"deskmeet-b760"} | {"no-such-profile"}:
        assert derived(name) == "True", name


def test_autostart_skips_picom_when_the_role_marks_the_compositor_disabled() -> None:
    autostart = (ROLE / "files/minimal-desktop/autostart").read_text()
    guard = 'if [ ! -e "$HOME/.config/picom/compositor-disabled" ]; then'
    assert guard in autostart
    assert autostart.index(guard) < autostart.index("picom --config") < autostart.index("\nfi\n", autostart.index(guard))
    tasks = (ROLE / "tasks/minimal-desktop-picom.yml").read_text()
    assert "compositor-disabled" in tasks
    assert "workstation_minimal_desktop_compositor_enabled" in tasks
