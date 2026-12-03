"""Regression checks for the minimal desktop's tint2 layouts, volume helper and XDG autostart."""

import os
import re
import shutil
import stat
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
LAYOUT_DIR = FILES / "tint2"
LAYOUTS = ("bottom", "top")

# Options tint2 17.0.1 accepts, taken from the two layouts that run on Ubuntu
# 26.04 (the owner's tint2conf-generated bottom panel and the top panel with the
# volume executor). A new option must be checked against a running tint2 first.
TINT2_17_OPTIONS = frozenset(
    """
    autohide autohide_height autohide_hide_timeout autohide_show_timeout
    background_color background_color_hover background_color_pressed
    border_color border_color_hover border_color_pressed border_sides border_width
    button button_background_id button_centered button_font button_font_color
    button_lclick_command button_padding button_text button_tooltip
    clock_background_id clock_dwheel_command clock_font_color clock_lclick_command
    clock_mclick_command clock_padding clock_rclick_command clock_tooltip
    clock_tooltip_timezone clock_uwheel_command
    disable_transparency
    execp execp_command execp_dwheel_command execp_font execp_font_color
    execp_has_icon execp_interval execp_lclick_command execp_padding
    execp_rclick_command execp_tooltip execp_uwheel_command
    font_shadow
    launcher_background_id launcher_icon_size launcher_icon_theme
    launcher_icon_theme_override launcher_item_app launcher_padding launcher_tooltip
    mouse_effects mouse_hover_icon_asb mouse_left mouse_middle mouse_pressed_icon_asb
    mouse_right mouse_scroll_down mouse_scroll_up
    panel_background_id panel_dock panel_items panel_layer panel_margin panel_monitor
    panel_padding panel_position panel_shrink panel_size panel_window_name
    rounded strut_policy
    systray_background_id systray_icon_asb systray_icon_size systray_monitor
    systray_name_filter systray_padding systray_sort
    task_active_background_id task_active_font_color task_align task_background_id
    task_centered task_font task_font_color task_icon task_icon_asb
    task_iconified_background_id task_maximum_size task_padding task_text
    task_tooltip task_urgent_background_id
    taskbar_active_background_id taskbar_always_show_all_desktop_tasks
    taskbar_background_id taskbar_distribute_size taskbar_hide_different_desktop
    taskbar_hide_different_monitor taskbar_hide_if_empty taskbar_hide_inactive_tasks
    taskbar_mode taskbar_name taskbar_name_active_background_id
    taskbar_name_active_font_color taskbar_name_background_id taskbar_name_font
    taskbar_name_font_color taskbar_name_padding taskbar_padding taskbar_sort_order
    time1_font time1_format time1_timezone time2_font time2_format time2_timezone
    tooltip_background_id tooltip_font tooltip_font_color tooltip_hide_timeout
    tooltip_padding tooltip_show_timeout
    urgent_nb_of_blink wm_menu
    """.split()
)
# tint2 17 rejects these ("invalid option"); the retired tint2rc used them.
TINT2_17_REJECTED_OPTIONS = ("taskbar_name_active_color", "taskbar_name_color", "task_icon_size")
BACKGROUND_REFERENCES = re.compile(r"^[a-z_]*background_id$")
HIDDEN_XDG_IDS = {"nm-applet", "blueman", "pasystray", "picom", "light-locker", "xfce4-screensaver"}


def _tasks(name: str) -> list[dict]:
    return yaml.safe_load((TASKS / name).read_text())


def _named(tasks: list[dict], fragment: str) -> dict:
    return next(task for task in tasks if fragment in task.get("name", ""))


def _defaults() -> dict:
    return yaml.safe_load((ROLE / "defaults/main.yml").read_text())


def _options(path: Path) -> list[tuple[str, str]]:
    """Return the (key, value) pairs of a tint2rc in file order."""

    pairs: list[tuple[str, str]] = []
    for line in path.read_text().splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        key, separator, value = stripped.partition("=")
        assert separator, f"{path.name}: not a key = value line: {line!r}"
        pairs.append((key.strip(), value.strip()))
    return pairs


def _layout_files() -> list[Path]:
    return sorted(LAYOUT_DIR.glob("*.tint2rc"))


def test_the_broken_single_tint2rc_is_gone_and_both_layouts_ship() -> None:
    assert not (FILES / "tint2rc").exists()
    assert [path.stem for path in _layout_files()] == sorted(LAYOUTS)


@pytest.mark.parametrize("path", _layout_files(), ids=lambda path: path.stem)
def test_background_ids_refer_to_blocks_defined_earlier(path: Path) -> None:
    # tint2 17 segfaults when panel_background_id points at a background that
    # has not been defined yet: every `rounded =` line opens a background block.
    blocks = 0
    for key, value in _options(path):
        if key == "rounded":
            blocks += 1
        elif BACKGROUND_REFERENCES.match(key):
            assert int(value) <= blocks, (
                f"{path.name}: {key} = {value} but only {blocks} background "
                "block(s) are defined above it"
            )
    assert blocks >= 1


@pytest.mark.parametrize("path", _layout_files(), ids=lambda path: path.stem)
def test_only_tint2_17_options_are_used(path: Path) -> None:
    keys = {key for key, _ in _options(path)}
    assert not keys & set(TINT2_17_REJECTED_OPTIONS)
    assert keys <= TINT2_17_OPTIONS, f"{path.name}: unknown options {sorted(keys - TINT2_17_OPTIONS)}"
    assert not set(TINT2_17_REJECTED_OPTIONS) & TINT2_17_OPTIONS
    assert "Managed by Ansible" in path.read_text()


def test_layout_shapes() -> None:
    bottom = dict(_options(LAYOUT_DIR / "bottom.tint2rc"))
    top = dict(_options(LAYOUT_DIR / "top.tint2rc"))
    assert bottom["panel_items"] == "TSCP" and bottom["panel_size"] == "100% 32"
    assert bottom["panel_position"].startswith("bottom")
    assert top["panel_items"] == "LTSECP" and top["panel_size"] == "100% 36"
    assert top["panel_position"].startswith("top")
    assert top["execp_command"] == "/usr/local/bin/tint2-volume-status"
    # Only orage-less, battery-less panels ship; zenity backs the calendar.
    assert bottom["clock_rclick_command"] == ""
    assert "battery" not in (LAYOUT_DIR / "bottom.tint2rc").read_text().replace("battery item", "")
    for path in _layout_files():
        for key, value in _options(path):
            if key == "launcher_item_app":
                assert value.startswith("/usr/share/applications/"), value


def test_launcher_items_and_helpers_come_from_installed_packages() -> None:
    tasks = _tasks("minimal-desktop-packages.yml")
    packages = _named(tasks, "Install minimal desktop packages")["ansible.builtin.apt"]["name"]
    assert {"pulseaudio-utils", "zenity", "arandr", "pcmanfm", "lxterminal", "pavucontrol"} <= set(packages)
    # policykit-1-gnome is absent from Debian trixie, so it must not be required.
    assert "policykit-1-gnome" not in packages
    assert "python3-xdg" not in packages
    # XDG autostart (and the agent it starts) stays off in the single-app kiosk.
    xdg = _named(tasks, "Install XDG autostart support")
    assert set(xdg["ansible.builtin.apt"]["name"]) == {"python3-xdg", "lxpolkit"}
    assert xdg["when"] == "workstation_profile != 'byod-kiosk'"
    top = (LAYOUT_DIR / "top.tint2rc").read_text()
    for desktop_file in ("pcmanfm.desktop", "lxterminal.desktop", "arandr.desktop", "org.pulseaudio.pavucontrol.desktop"):
        assert f"/usr/share/applications/{desktop_file}" in top


def test_layout_default_and_validation() -> None:
    assert _defaults()["workstation_minimal_desktop_tint2_layout"] == "bottom"
    tasks = _tasks("minimal-desktop-tint2.yml")
    validate = _named(tasks, "Validate the tint2 panel layout")
    condition = validate["ansible.builtin.assert"]["that"]
    assert "Unknown tint2 layout" in validate["ansible.builtin.assert"]["fail_msg"]
    assert "bottom, top" in validate["ansible.builtin.assert"]["fail_msg"]

    environment = jinja2.Environment()
    accepts = environment.compile_expression(condition[0])
    for layout in LAYOUTS:
        assert accepts(_minimal_desktop_tint2_layout=layout) is True
    for layout in ("", "side", "Bottom", None):
        assert accepts(_minimal_desktop_tint2_layout=layout) is False
    assert {path.stem for path in _layout_files()} == set(LAYOUTS)


def test_layout_is_selected_per_user_and_deployed_with_user_ownership() -> None:
    tasks = _tasks("minimal-desktop-tint2.yml")
    select = _named(tasks, "Select the tint2 panel layout")["ansible.builtin.set_fact"]
    template = jinja2.Environment().from_string(select["_minimal_desktop_tint2_layout"])
    default_layout = _defaults()["workstation_minimal_desktop_tint2_layout"]
    plain_user = {"name": "a", "home": "/home/a"}
    top_user = {"name": "b", "home": "/home/b", "tint2_layout": "top"}
    assert template.render(dw_user=plain_user, workstation_minimal_desktop_tint2_layout=default_layout) == "bottom"
    assert template.render(dw_user=top_user, workstation_minimal_desktop_tint2_layout=default_layout) == "top"
    assert template.render(dw_user=plain_user, workstation_minimal_desktop_tint2_layout="top") == "top"

    deploy = _named(tasks, "Deploy the selected tint2 panel layout")["ansible.builtin.copy"]
    assert deploy["src"] == "minimal-desktop/tint2/{{ _minimal_desktop_tint2_layout }}.tint2rc"
    assert deploy["dest"] == "{{ dw_user.home }}/.config/tint2/tint2rc"
    assert deploy["owner"] == "{{ dw_user.name }}"
    assert deploy["group"] == "{{ dw_user.name }}"
    assert deploy["mode"] == "0644"
    assert not any("tint2rc" == task.get("ansible.builtin.copy", {}).get("src") for task in tasks)
    assert "28px" not in (TASKS / "minimal-desktop-tint2.yml").read_text()


def test_volume_helper_is_installed_root_owned_and_executable() -> None:
    install = _named(_tasks("minimal-desktop.yml"), "Install the tint2 volume status helper")[
        "ansible.builtin.copy"
    ]
    assert install["src"] == "minimal-desktop/tint2-volume-status"
    assert install["dest"] == "/usr/local/bin/tint2-volume-status"
    assert (install["owner"], install["group"], install["mode"]) == ("root", "root", "0755")
    helper = FILES / "tint2-volume-status"
    assert "Managed by Ansible" in helper.read_text()
    assert helper.stat().st_mode & stat.S_IXUSR
    assert subprocess.run(["sh", "-n", str(helper)], capture_output=True).returncode == 0
    top = dict(_options(LAYOUT_DIR / "top.tint2rc"))
    assert top["execp_command"] == install["dest"]


def _run_volume_helper(pactl_mute: str, pactl_volume: str) -> str:
    with tempfile.TemporaryDirectory(prefix="tint2-volume-") as temp_dir:
        bin_dir = Path(temp_dir)
        pactl = bin_dir / "pactl"
        pactl.write_text(
            "#!/bin/sh\n"
            'case "$1" in\n'
            f"  get-sink-mute) printf '%s\\n' '{pactl_mute}' ;;\n"
            f"  get-sink-volume) printf '%s\\n' '{pactl_volume}' ;;\n"
            "esac\n"
        )
        pactl.chmod(0o755)
        environment = os.environ.copy()
        environment["PATH"] = f"{bin_dir}:{environment['PATH']}"
        result = subprocess.run(
            ["sh", str(FILES / "tint2-volume-status")], text=True, capture_output=True, env=environment, timeout=10
        )
        assert result.returncode == 0
        return result.stdout


def test_volume_helper_reports_volume_and_mute() -> None:
    volume = "Volume: front-left: 32768 /  50% / -18.06 dB,   front-right: 32768 /  50% / -18.06 dB"
    assert _run_volume_helper("Mute: no", volume) == "Sound 50%"
    full = "Volume: front-left: 65536 / 100% / 0.00 dB,   front-right: 65536 / 100% / 0.00 dB"
    assert _run_volume_helper("Mute: no", full) == "Sound 100%"
    quiet = "Volume: mono: 3277 /   5% / -78.00 dB"
    assert _run_volume_helper("Mute: no", quiet) == "Sound 5%"
    assert _run_volume_helper("Mute: yes", volume) == "Muted"
    assert _run_volume_helper("Mute: no", "") == "Sound unavailable"


def test_screens_off_helper_is_installed_root_owned_and_executable() -> None:
    install = _named(_tasks("minimal-desktop.yml"), "Install the tint2 screens-off helper")
    copy = install["ansible.builtin.copy"]
    assert copy["src"] == "minimal-desktop/screens-off"
    assert copy["dest"] == "/usr/local/bin/screens-off"
    assert (copy["owner"], copy["group"], copy["mode"]) == ("root", "root", "0755")
    assert install["tags"] == ["minimal-desktop", "tint2"]
    helper = FILES / "screens-off"
    assert "Managed by Ansible" in helper.read_text()
    assert helper.stat().st_mode & stat.S_IXUSR
    assert subprocess.run(["sh", "-n", str(helper)], capture_output=True).returncode == 0


def test_both_layouts_carry_the_same_screens_off_button() -> None:
    # catalog#161: every deskmeet shows the same button whichever layout it uses.
    buttons = []
    for path in _layout_files():
        options = _options(path)
        keys = [key for key, _ in options]
        assert keys.count("button") == 1, path.name
        assert dict(options)["button"] == "new"
        # Every button_* option belongs to the button opened above it.
        assert all(keys.index("button") < index for index, key in enumerate(keys) if key.startswith("button_")), path.name
        settings = dict(options)
        assert settings["panel_items"].endswith("P"), path.name
        buttons.append((settings["button_text"], settings["button_tooltip"], settings["button_lclick_command"]))
    assert len(set(buttons)) == 1, buttons
    text, tooltip, command = buttons[0]
    assert text == "Screens off"
    assert "wakes" in tooltip
    assert command == "/usr/local/bin/screens-off"


def _run_screens_off(xset_query: str | None, display: str | None = ":0") -> tuple[int, list[str], str]:
    """Run the helper against a stub xset; returns (exit code, xset calls, stderr)."""
    with tempfile.TemporaryDirectory(prefix="screens-off-") as temp_dir:
        bin_dir = Path(temp_dir)
        log = bin_dir / "xset.log"
        xset = bin_dir / "xset"
        query = "exit 1" if xset_query is None else f"printf '%s\\n' '{xset_query}'"
        xset.write_text(
            "#!/bin/sh\n"
            f"printf '%s\\n' \"$*\" >> '{log}'\n"
            f'if [ "$1" = q ]; then {query}; fi\n'
        )
        xset.chmod(0o755)
        environment = {key: value for key, value in os.environ.items() if key != "DISPLAY"}
        environment["PATH"] = f"{bin_dir}:{environment['PATH']}"
        environment["SCREENS_OFF_DELAY"] = "0"
        if display is not None:
            environment["DISPLAY"] = display
        result = subprocess.run(
            ["sh", str(FILES / "screens-off")], text=True, capture_output=True, env=environment, timeout=10
        )
        calls = log.read_text().splitlines() if log.exists() else []
        return result.returncode, calls, result.stderr


def test_screens_off_keeps_declared_dpms_timeouts_when_dpms_is_enabled() -> None:
    # XScreenSaver's dpmsEnabled (monitor_off_minutes) owns the timeouts: only force off.
    query = "DPMS (Display Power Management Signaling):\n  Standby: 3600    Suspend: 3600    Off: 3600\n  DPMS is Enabled"
    code, calls, _ = _run_screens_off(query)
    assert code == 0
    assert calls == ["q", "dpms force off"]


def test_screens_off_enables_dpms_without_automatic_blanking_when_disabled() -> None:
    query = "DPMS (Display Power Management Signaling):\n  Standby: 600    Suspend: 600    Off: 600\n  DPMS is Disabled"
    code, calls, _ = _run_screens_off(query)
    assert code == 0
    assert calls == ["q", "dpms 0 0 0", "+dpms", "dpms force off"]


def test_screens_off_fails_clearly_without_dpms_or_display() -> None:
    code, calls, stderr = _run_screens_off("Keyboard Control:\n  auto repeat:  on")
    assert code == 1 and calls == ["q"] and "no DPMS extension" in stderr
    code, calls, stderr = _run_screens_off(None)
    assert code == 1 and calls == ["q"] and "cannot query" in stderr
    code, calls, stderr = _run_screens_off("DPMS is Enabled", display=None)
    assert code == 2 and calls == [] and "DISPLAY is not set" in stderr


def test_xdg_autostart_overrides_are_configurable_and_cover_the_required_ids() -> None:
    hidden = _defaults()["workstation_minimal_desktop_xdg_autostart_hidden"]
    assert set(hidden) == HIDDEN_XDG_IDS
    assert len(hidden) == len(set(hidden))


def test_xdg_autostart_overrides_are_deployed_per_user_and_hidden() -> None:
    tasks = _tasks("minimal-desktop-xdg-autostart.yml")
    directory = _named(tasks, "Ensure the XDG autostart directory exists")["ansible.builtin.file"]
    assert directory["path"] == "{{ dw_user.home }}/.config/autostart"
    assert directory["state"] == "directory"
    assert directory["owner"] == directory["group"] == "{{ dw_user.name }}"

    hide = _named(tasks, "Hide XDG autostart entries")
    assert hide["loop"] == "{{ workstation_minimal_desktop_xdg_autostart_hidden }}"
    copy = hide["ansible.builtin.copy"]
    assert copy["dest"] == "{{ dw_user.home }}/.config/autostart/{{ item }}.desktop"
    assert copy["owner"] == copy["group"] == "{{ dw_user.name }}"
    assert copy["mode"] == "0644"
    for hidden_id in sorted(HIDDEN_XDG_IDS):
        rendered = jinja2.Environment().from_string(copy["content"]).render(item=hidden_id)
        lines = rendered.splitlines()
        assert "# Managed by Ansible" in lines[0]
        assert lines[1:] == [
            "[Desktop Entry]",
            "Type=Application",
            f"Name={hidden_id} (started by the Openbox autostart)",
            "Hidden=true",
        ]

    validate = _named(tasks, "Validate the hidden XDG autostart ids")["ansible.builtin.assert"]
    environment = jinja2.Environment()
    environment.tests["match"] = lambda value, pattern: re.match(pattern, value) is not None  # Ansible's test
    accepts = environment.compile_expression(validate["that"][-1])
    assert accepts(workstation_minimal_desktop_xdg_autostart_hidden=["nm-applet", "org.example.App"]) is True
    assert accepts(workstation_minimal_desktop_xdg_autostart_hidden=["../evil"]) is False


def test_xdg_autostart_is_looped_over_dev_users_and_never_references_the_primary_account() -> None:
    text = (TASKS / "minimal-desktop-xdg-autostart.yml").read_text()
    assert re.search(r"\bdev_user(_home)?\b", text) is None
    includes = {
        task["ansible.builtin.include_tasks"]["file"]: task for task in _tasks("minimal-desktop.yml") if "ansible.builtin.include_tasks" in task
    }
    task = includes["minimal-desktop-xdg-autostart.yml"]
    assert task["loop"] == "{{ workstation_dev_users }}"
    assert task["when"] == "workstation_profile != 'byod-kiosk'"
    assert task["loop_control"]["loop_var"] == "dw_user"


def _run_autostart(
    *, live_panel_display: str | None, live_agent_display: str | None = None
) -> tuple[subprocess.CompletedProcess[str], list[str], bool]:
    """Run the autostart with stub commands, an optional pre-existing panel and
    an optional PolicyKit agent already running on a display."""

    autostart = (FILES / "autostart").read_text()
    with tempfile.TemporaryDirectory(prefix="panel-autostart-") as temp_dir:
        root = Path(temp_dir)
        bin_dir = root / "bin"
        proc_dir = root / "proc"
        bin_dir.mkdir()
        log = root / "log"
        log.write_text("")
        previous_panel = subprocess.Popen(["sleep", "30"])
        try:
            if live_panel_display is not None:
                (proc_dir / str(previous_panel.pid)).mkdir(parents=True)
                (proc_dir / str(previous_panel.pid) / "environ").write_bytes(
                    f"DISPLAY={live_panel_display}\0".encode()
                )
            if live_agent_display is not None:
                (proc_dir / "4242424").mkdir(parents=True)
                (proc_dir / "4242424" / "environ").write_bytes(
                    f"DISPLAY={live_agent_display}\0".encode()
                )
            stubs = {
                "pgrep": (
                    '#!/bin/sh\ncase "$*" in\n  *tint2*) echo "$HARNESS_PANEL_PID" ;;\n'
                    '  *lxpolkit*) [ -n "$HARNESS_AGENT_PID" ] && echo "$HARNESS_AGENT_PID" ;;\n'
                    '  *) exit 1 ;;\nesac\n'
                ),
                "tint2": '#!/bin/sh\nprintf "tint2 %s\\n" "$*" >>"$HARNESS_LOG"\n',
            }
            for name in (
                "xsetroot", "feh", "picom", "dunst", "nm-applet", "pasystray",
                "blueman-applet", "flameshot", "xscreensaver", "lxpolkit",
            ):
                stubs[name] = f'#!/bin/sh\nprintf "{name}\\n" >>"$HARNESS_LOG"\n'
            for name, content in stubs.items():
                script = bin_dir / name
                script.write_text(content)
                script.chmod(0o755)
            # The PATH holds only the stubs and the plain utilities the script
            # uses, so a real focuspass-screenlock or tint2 on the host is
            # never started or signalled.
            for tool in ("id", "tr", "sed", "head", "sleep", "stat", "readlink"):
                found = shutil.which(tool)
                assert found is not None, tool
                (bin_dir / tool).symlink_to(found)
            environment = os.environ.copy()
            environment.update(
                {
                    "PATH": str(bin_dir),
                    "DISPLAY": ":test",
                    "HOME": str(root / "home"),
                    "FOCUSPASS_PROC_ROOT": str(proc_dir),
                    "HARNESS_LOG": str(log),
                    "HARNESS_PANEL_PID": str(previous_panel.pid),
                    "HARNESS_AGENT_PID": "4242424" if live_agent_display is not None else "",
                    "CURIOSITY_POLKIT_AGENT_GRACE": "0",
                }
            )
            result = subprocess.run(["/bin/sh", "-c", autostart], text=True, capture_output=True, env=environment, timeout=20)
            previous_panel.poll()
            still_alive = previous_panel.returncode is None
            # Background stubs may still be flushing their log lines.
            subprocess.run(["sleep", "0.3"], check=False)
            return result, log.read_text().splitlines(), still_alive
        finally:
            if previous_panel.poll() is None:
                previous_panel.kill()
            previous_panel.wait()


def test_autostart_launches_tint2_with_the_deployed_config() -> None:
    result, log, _ = _run_autostart(live_panel_display=None)
    assert result.returncode == 0, result.stderr
    assert any(line.startswith("tint2 -c ") and line.endswith("/home/.config/tint2/tint2rc") for line in log), log


def test_autostart_replaces_the_panel_on_this_display_only() -> None:
    same_display, _, alive = _run_autostart(live_panel_display=":test")
    assert same_display.returncode == 0, same_display.stderr
    assert alive is False
    other_display, _, alive = _run_autostart(live_panel_display=":other")
    assert other_display.returncode == 0, other_display.stderr
    assert alive is True


def test_autostart_never_starts_the_polkit_agent_unconditionally() -> None:
    """XDG autostart owns the agent; the autostart only backs it up when absent."""

    autostart = (FILES / "autostart").read_text()
    commands = [line.strip() for line in autostart.splitlines() if not line.lstrip().startswith("#")]
    assert not any(command.startswith("/usr/lib/policykit-1-gnome") for command in commands)
    assert "pkill" not in autostart
    launches = [index for index, command in enumerate(commands) if command == "lxpolkit &"]
    assert len(launches) == 1, commands
    guard = next(index for index, command in enumerate(commands) if command.startswith('if [ -z "$(display_polkit_agent_pids)"'))
    assert guard < launches[0]
    # It runs before the screen-lock block, whose early `exit 1` must not skip it.
    assert launches[0] < next(index for index, command in enumerate(commands) if command.startswith("display_xscreensaver_pids()"))


def test_autostart_starts_the_polkit_agent_when_none_runs_on_this_display() -> None:
    result, log, _ = _run_autostart(live_panel_display=None)
    assert result.returncode == 0, result.stderr
    assert log.count("lxpolkit") == 1, log
    assert "No PolicyKit agent on :test after XDG autostart; starting lxpolkit." in result.stderr


def test_autostart_leaves_a_running_polkit_agent_alone() -> None:
    result, log, _ = _run_autostart(live_panel_display=None, live_agent_display=":test")
    assert result.returncode == 0, result.stderr
    assert "lxpolkit" not in log, log
    assert "No PolicyKit agent" not in result.stderr


def test_an_agent_on_another_display_does_not_count() -> None:
    result, log, _ = _run_autostart(live_panel_display=None, live_agent_display=":other")
    assert result.returncode == 0, result.stderr
    assert log.count("lxpolkit") == 1, log


# --- One-click icons for the PIA-routed apps ---


def _ansible_environment() -> jinja2.Environment:
    """A Jinja environment with the Ansible filters, test and lookup the panel tasks use."""

    environment = jinja2.Environment()
    environment.filters["regex_replace"] = lambda value, pattern, replacement="": re.sub(pattern, replacement, value)
    environment.filters["extract"] = lambda item, container: container[item]
    environment.tests["search"] = lambda value, pattern: re.search(pattern, value) is not None
    environment.globals["lookup"] = lambda _plugin, relative: (FILES / relative.removeprefix("minimal-desktop/")).read_text().rstrip("\n")
    return environment


ROUTED = {"brave-browser": {"display_name": "Brave", "desktop_ids": ["brave-browser.desktop", "com.brave.Browser.desktop"]}}
BRAVE_ENTRY = "/usr/local/share/applications/brave-browser.desktop"
PIA_VPN_ENTRY = "/usr/local/share/applications/curiosity-pia-vpn.desktop"


def test_routed_apps_become_panel_launcher_icons_by_default() -> None:
    expression = _defaults()["workstation_minimal_desktop_tint2_launcher_apps"]
    render = _ansible_environment().from_string(expression).render
    assert render(workstation_pia_tunnel_apps=["brave-browser"], workstation_pia_tunnel_app_definitions=ROUTED) == str([BRAVE_ENTRY, PIA_VPN_ENTRY])
    assert render(workstation_pia_tunnel_apps=[], workstation_pia_tunnel_app_definitions=ROUTED) == "[]"
    # An unknown name is the PIA task's assert to report, not a crash here.
    assert render(workstation_pia_tunnel_apps=["nope"], workstation_pia_tunnel_app_definitions=ROUTED) == "[]"


def _panel_with_launcher_apps(layout: str, apps: list[str]) -> str:
    tasks = _tasks("minimal-desktop-tint2.yml")
    source = _named(tasks, "add the extra launcher icons")["ansible.builtin.set_fact"]["_minimal_desktop_tint2_source"]
    return _ansible_environment().from_string(source).render(
        _minimal_desktop_tint2_layout=layout, workstation_minimal_desktop_tint2_launcher_apps=apps
    )


@pytest.mark.parametrize("layout", LAYOUTS)
def test_launcher_apps_render_a_valid_panel_for_each_layout(layout: str, tmp_path: Path) -> None:
    rendered = tmp_path / f"{layout}.tint2rc"
    rendered.write_text(_panel_with_launcher_apps(layout, [BRAVE_ENTRY]) + "\n")
    options = _options(rendered)
    settings = dict(options)
    items = [value for key, value in options if key == "launcher_item_app"]
    assert items[-1] == BRAVE_ENTRY and items.count(BRAVE_ENTRY) == 1
    assert settings["panel_items"].startswith("L") and settings["panel_items"].count("L") == 1
    assert {key for key, _ in options} <= TINT2_17_OPTIONS
    # Launcher options follow the panel's background blocks (tint2 17 crashes otherwise).
    blocks = sum(1 for key, _ in options if key == "rounded")
    assert all(int(value) <= blocks for key, value in options if BACKGROUND_REFERENCES.match(key))
    original = dict(_options(LAYOUT_DIR / f"{layout}.tint2rc"))
    if layout == "bottom":
        assert settings["panel_items"] == "L" + original["panel_items"]
        assert settings["launcher_icon_size"] == "24"
    else:
        assert settings["panel_items"] == original["panel_items"]
        assert items[:-1] == [value for key, value in _options(LAYOUT_DIR / f"{layout}.tint2rc") if key == "launcher_item_app"]


@pytest.mark.parametrize("layout", LAYOUTS)
def test_no_launcher_apps_leave_the_layout_untouched(layout: str) -> None:
    assert _panel_with_launcher_apps(layout, []) == (LAYOUT_DIR / f"{layout}.tint2rc").read_text().rstrip("\n")


def test_the_plain_copy_runs_only_without_scale_or_launcher_apps() -> None:
    tasks = _tasks("minimal-desktop-tint2.yml")
    plain = _named(tasks, "Deploy the selected tint2 panel layout")
    assert "workstation_minimal_desktop_tint2_launcher_apps | length == 0" in plain["when"]
    rendered = _named(tasks, "scaled for the display")
    assert "workstation_minimal_desktop_tint2_launcher_apps | length > 0" in rendered["when"]


def test_openbox_menu_starts_routed_apps_through_the_tunnel() -> None:
    import xml.etree.ElementTree as ET

    menu = (ROLE / "templates/minimal-desktop-menu.xml.j2").read_text()
    environment = jinja2.Environment()
    environment.filters["bool"] = bool
    ns = {"o": "http://openbox.org/3.4/menu"}

    def commands(**variables: object) -> dict[str, list[str]]:
        root = ET.fromstring(environment.from_string(menu).render(**variables))
        return {
            menu_id: [item.findtext(".//o:command", default="", namespaces=ns) for item in root.find(f"o:menu[@id='{menu_id}']", ns).findall("o:item", ns)]
            for menu_id in ("apps-menu", "root-menu")
        }

    routed = commands(workstation_pia_tunnel_apps=["brave-browser"], workstation_pia_tunnel_app_definitions=ROUTED)
    for menu_id in ("apps-menu", "root-menu"):
        assert routed[menu_id][:3] == [
            "firefox", "/usr/local/bin/curiosity-pia-run brave-browser", "/usr/local/bin/curiosity-pia-tray"
        ]
    assert not any("curiosity-pia" in command for items in commands().values() for command in items)


def test_a_changed_panel_or_menu_reaches_the_running_session_without_a_logout() -> None:
    """devices/overview#97: the PIA VPN launcher stayed hidden until the next login."""
    tint2 = _tasks("minimal-desktop-tint2.yml")
    for name in ("Deploy the selected tint2 panel layout", "scaled for the display"):
        assert _named(tint2, name)["notify"] == "Reload the tint2 panels"
    openbox = _tasks("minimal-desktop-openbox.yml")
    assert _named(openbox, "Deploy Openbox menu.xml")["notify"] == "Reconfigure the running Openbox sessions"
    handlers = {h["name"]: h for h in yaml.safe_load((ROLE / "handlers/main.yml").read_text())}
    # SIGUSR1 reloads tint2's config and SIGUSR2 is Openbox's reconfigure; the
    # other signals restart them, which these must never do.
    assert handlers["Reload the tint2 panels"]["ansible.builtin.command"] == "pkill --signal USR1 --exact tint2"
    assert handlers["Reconfigure the running Openbox sessions"]["ansible.builtin.command"] == "pkill --signal USR2 --exact openbox"
    for name in ("Reload the tint2 panels", "Reconfigure the running Openbox sessions"):
        assert handlers[name]["failed_when"].endswith(".rc > 1")
