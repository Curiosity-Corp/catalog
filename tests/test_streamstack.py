"""The StreamStack host wiring: loopback cameras, udev, settings and the install.

The application itself (CLI, panel menu, auto mode, presets) is vendored from
the StreamStack project at roles/developer_workstation/files/streamstack and
tested there; these tests cover how the role installs and configures it.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import jinja2
import yaml


ROOT = Path(__file__).resolve().parents[1]
ROLE = ROOT / "roles/developer_workstation"
DEFAULTS = yaml.safe_load((ROLE / "defaults/main.yml").read_text())


def _flatten(tasks: list[dict]) -> list[dict]:
    """Every task, blocks included: the vendored install sits in a block since catalog#183."""
    found = []
    for task in tasks or []:
        found.append(task)
        for part in ("block", "rescue", "always"):
            found.extend(_flatten(task.get(part, [])))
    return found


TASKS = _flatten(yaml.safe_load((ROLE / "tasks/streamstack.yml").read_text()))
APP = ROLE / "files/streamstack"


def _environment() -> jinja2.Environment:
    from ansible.plugins.filter.core import FilterModule
    from ansible.plugins.test.core import TestModule

    env = jinja2.Environment()
    env.filters.update(FilterModule().filters())
    env.tests.update(TestModule().tests())
    return env


def _task(name: str) -> dict:
    return next(t for t in TASKS if t["name"] == name)


def _render(text: str, **extra) -> str:
    context = {k: v for k, v in DEFAULTS.items() if k.startswith("workstation_streamstack_")}
    context.update(_locations(context.get("workstation_streamstack_source", "vendored")))
    context.update(extra)
    return _environment().from_string(text).render(**context)


def _locations(source: str) -> dict[str, str]:
    """`_streamstack_bin_dir` and `_streamstack_unit_dir` as the role sets them for `source`."""
    facts = _task("Locate the StreamStack commands and packaged user units")["ansible.builtin.set_fact"]
    env = _environment()
    return {key: env.from_string(value).render(workstation_streamstack_source=source) for key, value in facts.items()}


def test_the_install_locations_follow_the_source() -> None:
    assert _locations("vendored") == {"_streamstack_bin_dir": "/usr/local/bin",
                                      "_streamstack_unit_dir": "/etc/systemd/user"}
    assert _locations("apt") == {"_streamstack_bin_dir": "/usr/bin", "_streamstack_unit_dir": "/usr/lib/systemd/user"}


def test_only_deskmeet_opts_in_by_profile() -> None:
    for name in DEFAULTS["workstation_hardware_profiles"]:
        expected = "True" if name == "deskmeet-b760" else "False"
        rendered = _render(
            DEFAULTS["workstation_streamstack_enabled"],
            workstation_hardware_profiles=DEFAULTS["workstation_hardware_profiles"],
            workstation_hardware_profile=name,
        ).strip()
        assert rendered == expected, name


def test_main_includes_streamstack_for_desktops_only() -> None:
    main = yaml.safe_load((ROLE / "tasks/main.yml").read_text())
    (task,) = [
        t for t in main
        if isinstance(t.get("ansible.builtin.include_tasks"), dict)
        and t["ansible.builtin.include_tasks"]["file"] == "streamstack.yml"
    ]
    # `apply` carries the tag into the included tasks, so --tags streamstack works.
    assert "streamstack" in task["tags"]
    assert "streamstack" in task["ansible.builtin.include_tasks"]["apply"]["tags"]
    assert "workstation_streamstack_enabled | bool" in task["when"]
    assert "workstation_profile == 'desktop'" in task["when"]


def test_module_install_covers_the_running_kernel_before_a_reboot() -> None:
    """The flavour metapackage tracks the newest kernel; the running one needs its own."""
    block = next(t for t in TASKS if t.get("name") == "Install the v4l2loopback kernel module")
    names = block["block"][0]["ansible.builtin.apt"]["name"]
    assert "linux-modules-v4l2loopback-generic" in names
    assert "linux-main-modules-v4l2loopback-{{ ansible_facts['kernel'] }}" in names
    assert block["rescue"][0]["ansible.builtin.apt"]["name"] == "v4l2loopback-dkms"


def test_loopback_options_make_two_browser_visible_cameras() -> None:
    content = _render(_task("Configure the StreamStack loopback cameras")["ansible.builtin.copy"]["content"])
    (options,) = [line for line in content.splitlines() if line.startswith("options")]
    assert options == (
        "options v4l2loopback devices=2 video_nr=42,43 "
        'card_label="StreamStack RAW - not for calls,StreamStack Camera" exclusive_caps=1,1 max_buffers=2'
    )
    # The raw node's card name is separate from the camera's name inside StreamStack (settings file, Console).
    assert "STREAMSTACK_CAMERA_LABEL='Canon EOS 50D'" in _env() or "STREAMSTACK_CAMERA_LABEL=Canon EOS 50D" in _env()
    assert len(DEFAULTS["workstation_streamstack_camera_card_label"]) <= 31, "a V4L2 card name is 31 characters at most"


def test_udev_rules_cover_both_nodes_and_the_capture_card() -> None:
    task = _task("Grant the console user the StreamStack cameras")
    dest = task["ansible.builtin.copy"]["dest"]
    number = int(re.search(r"/(\d+)-", dest).group(1))
    assert number <= 70, "uaccess rules must sort before 73-seat-late"
    rules = _render(task["ansible.builtin.copy"]["content"])
    active = [line for line in rules.splitlines() if line and not line.startswith("#")]
    for node in ("video42", "video43"):
        assert any(f'KERNEL=="{node}"' in line and 'TAG+="uaccess"' in line for line in active)
    assert not any("ATTR{name}" in line for line in active)
    assert any('ATTRS{idProduct}=="0066"' in line and "streamstack/camlink" in line for line in active)


def test_settings_reject_labels_modprobe_cannot_carry() -> None:
    checks = _task("Validate the StreamStack settings")["ansible.builtin.assert"]["that"]
    assert "workstation_streamstack_camera_label is not search('[,\"\\n]')" in checks
    assert "workstation_streamstack_canon_bridge in ['gphoto2', 'command', 'none']" in checks


LOOPBACK = ROLE / "files/curiosity-streamstack-loopback"


def test_loopback_reload_never_touches_a_busy_module() -> None:
    script = LOOPBACK.read_text()
    assert script.startswith("#!/usr/bin/env bash")
    # A busy (or externally owned) module only gains missing nodes; it is
    # never unloaded under a call.
    guard = script.index('"$no_reload" == true || "$external" == true || "$(cat /sys/module/v4l2loopback/refcnt)" != "0"')
    assert guard < script.index("modprobe -r v4l2loopback")
    busy_branch = script[guard:script.index("modprobe -r v4l2loopback")]
    assert "add_missing" in busy_branch and "exit 0" in busy_branch
    assert "--no-reload" in script
    assert "v4l2loopback-ctl add" in script
    task = _task("Bring up the StreamStack loopback cameras")
    # A catalog run never reloads the module (StreamStack #198): names change in a planned window.
    assert task["ansible.builtin.command"] == "/usr/local/sbin/curiosity-streamstack-loopback --no-reload"
    assert "reloaded" not in task["changed_when"]
    notice = _task("Report a loopback camera rename that waits for the next planned reload")
    assert "pending" in notice["when"] and "next planned reload" in notice["ansible.builtin.debug"]["msg"]
    assert "--no-reload" not in (ROLE / "files/curiosity-streamstack-loopback.service").read_text()
    unit = (ROLE / "files/curiosity-streamstack-loopback.service").read_text()
    assert "ExecStart=/usr/local/sbin/curiosity-streamstack-loopback" in unit
    assert "After=systemd-modules-load.service" in unit


def _env(**extra) -> str:
    return _render(_task("Render the StreamStack settings")["ansible.builtin.copy"]["content"], **extra)


def test_external_camera_mode_adopts_the_node_another_tool_owns() -> None:
    for name in ("Configure the StreamStack loopback cameras", "Find other v4l2loopback options on this host"):
        assert "not (workstation_streamstack_camera_external | bool)" in str(_task(name)["when"]), name
    removal = _task("Leave the loopback options to the tool that owns the camera")
    assert removal["ansible.builtin.file"]["state"] == "absent"
    assert removal["when"] == "workstation_streamstack_camera_external | bool"
    assert "STREAMSTACK_CAMERA_EXTERNAL=false" in _env()
    assert "STREAMSTACK_CANON_BRIDGE=gphoto2" in _env()
    external = _env(workstation_streamstack_camera_external=True, workstation_streamstack_canon_bridge="command",
                    workstation_streamstack_canon_bridge_command="tool")
    assert "STREAMSTACK_CAMERA_EXTERNAL=true" in external
    assert "STREAMSTACK_CANON_BRIDGE=none" in external
    autostart = _task("Decide whether the Canon bridge starts at login")["ansible.builtin.set_fact"]
    assert "workstation_streamstack_camera_external" in autostart["_streamstack_bridge_autostart"]


def test_loopback_script_adds_only_the_program_node_in_external_mode(tmp_path: Path) -> None:
    # Run the bring-up against a fake sysfs: in external mode it must add the
    # program node and never load, unload or re-create the camera node.
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls"
    for tool in ("modprobe", "v4l2loopback-ctl", "cat"):
        stub = bin_dir / tool
        if tool == "cat":
            stub.write_text('#!/bin/sh\ncase "$1" in */video10/name) echo "Canon EOS 50D Webcam";; '
                            '*/refcnt) echo 1;; *) exit 1;; esac\n')
        else:
            stub.write_text(f'#!/bin/sh\necho "{tool} $*" >> {log}\n')
        stub.chmod(0o755)
    env_file = tmp_path / "streamstack.env"
    env_file.write_text(_env(workstation_streamstack_camera_external=True, workstation_streamstack_camera_video_nr=10,
                             workstation_streamstack_camera_label="Canon EOS 50D Webcam",
                             workstation_streamstack_program_video_nr=99999))
    script = LOOPBACK.read_text().replace("/sys/module/v4l2loopback", str(tmp_path))
    patched = tmp_path / "loopback"
    patched.write_text(script)
    result = subprocess.run(["bash", str(patched)], capture_output=True, text=True, check=False, timeout=30,
                            env=dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}",
                                     STREAMSTACK_ENV_FILE=str(env_file)))
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "added"
    calls = log.read_text().splitlines()
    assert calls == ["v4l2loopback-ctl add -n StreamStack Camera -x 1 -b 2 99999"]


def test_user_defaults_are_seeded_not_overwritten() -> None:
    task = _task("Seed StreamStack defaults for each user")
    assert [_render(arg) for arg in task["ansible.builtin.command"]["argv"]] == \
        ["/usr/local/bin/streamstack", "setup", "--quiet"]
    assert task["become_user"] == "{{ item.item.name }}"
    assert "--force" not in task["ansible.builtin.command"]["argv"]


def test_panel_menu_is_installed_and_the_tray_icon_is_opt_in() -> None:
    assert DEFAULTS["workstation_streamstack_tray_autostart"] is False
    menu = _task("List StreamStack in the application menu")["ansible.builtin.copy"]
    assert menu["src"] == "streamstack/packaging/applications/streamstack.desktop"
    entry = (ROLE / "files" / menu["src"]).read_text()
    assert "Exec=streamstack-console" in entry  # the Console; the old menu stays as a desktop action
    assert "Exec=streamstack-tray --menu" in entry
    autostart = _task("Start the StreamStack panel icon at login")
    assert autostart["when"] == ["workstation_streamstack_tray_autostart | bool", "workstation_streamstack_source == 'vendored'"]
    assert (ROLE / "files" / autostart["ansible.builtin.copy"]["src"]).is_file()
    for package in ("python3-gi", "gir1.2-ayatanaappindicator3-0.1"):
        assert package in DEFAULTS["workstation_streamstack_packages"]


def test_every_vendored_file_the_role_installs_exists() -> None:
    def sources(task: dict) -> list[str]:
        copy = task.get("ansible.builtin.copy", {})
        src = copy.get("src")
        if not src or "{{" not in src:
            return [src] if src else []
        return [re.sub(r"\{\{ item(\.src)? \}\}", str(item["src"] if isinstance(item, dict) else item), src)
                for item in task["loop"]]

    for task in TASKS:
        if task.get("name") == "Install the StreamStack WirePlumber drop-ins":
            continue  # optional by design: guarded by a stat, the release may not ship drop-ins
        for src in sources(task):
            assert (ROLE / "files" / src).exists(), f"{task['name']}: {src}"


def test_the_package_installs_self_contained_and_runs(tmp_path: Path) -> None:
    # Mirror the role's layout: package under lib/streamstack, launchers in bin.
    import shutil

    shutil.copytree(APP / "src/streamstack", tmp_path / "lib/streamstack/streamstack")
    (tmp_path / "bin").mkdir()
    for name in ("streamstack", "streamstack-auto", "streamstack-console", "streamstack-tray"):
        shutil.copy2(APP / "packaging/bin" / name, tmp_path / "bin" / name)
    env_file = tmp_path / "streamstack.env"
    env_file.write_text(_env(workstation_streamstack_program_label="Studio Cam"))
    env = dict(os.environ, HOME=str(tmp_path), STREAMSTACK_ENV_FILE=str(env_file), NO_COLOR="1")
    env.pop("PYTHONPATH", None)
    version = re.search(r'__version__ = "([^"]+)"', (APP / "src/streamstack/__init__.py").read_text()).group(1)
    run = lambda *args: subprocess.run([sys.executable, "-I", str(tmp_path / "bin/streamstack"), *args],  # noqa: E731
                                       capture_output=True, text=True, env=env, check=False, timeout=60)
    assert run("--version").stdout.strip() == f"streamstack {version}"
    settings = run("call-settings")
    assert settings.returncode == 0, settings.stderr
    assert "Studio Cam" in settings.stdout
    assert run("setup", "--quiet").returncode == 0
    assert not (tmp_path / ".config/obs-studio").exists(), "StreamStack no longer seeds OBS"


def test_the_settings_file_is_the_one_the_app_reads() -> None:
    task = _task("Render the StreamStack settings")["ansible.builtin.copy"]
    config = (APP / "src/streamstack/config.py").read_text()
    assert task["dest"] == "/etc/streamstack/streamstack.env"
    assert '"/etc/streamstack/streamstack.env"' in config
    assert "/etc/streamstack/streamstack.env" in (ROLE / "files/curiosity-streamstack-loopback").read_text()
    rendered = {line.split("=", 1)[0] for line in _env().splitlines() if "=" in line and not line.startswith("#")}
    known = set(re.findall(r'"(STREAMSTACK_[A-Z_]+)":', config))
    assert rendered <= known, rendered - known
    assert "STREAMSTACK_MICROPHONE=''" in _env()


def test_auto_mode_is_off_until_turned_on_and_installed_for_everyone() -> None:
    assert DEFAULTS["workstation_streamstack_auto_autostart"] is False
    assert DEFAULTS["workstation_streamstack_auto_backend"] == "claude-cli"
    assert DEFAULTS["workstation_streamstack_auto_ai_interval"] >= 60
    assert _task("Leave StreamStack auto mode to `streamstack auto on`")["when"] == \
        "not (workstation_streamstack_auto_autostart | bool)"
    unit = (APP / "packaging/systemd/user/streamstack-auto.service").read_text()
    assert "ExecStart=streamstack-auto run" in unit
    env = _env()
    for key in ("BACKEND", "MODEL", "INTERVAL", "AI_INTERVAL", "VIDEO", "AUDIO", "NOTIFY"):
        assert f"STREAMSTACK_AUTO_{key}=" in env


def test_lights_follow_the_camera_at_login_for_every_desktop_user() -> None:
    assert DEFAULTS["workstation_streamstack_lights_autostart"] is True
    unit = (APP / "src/streamstack/data/systemd/streamstack-lights.service").read_text()
    assert "ExecStart=@STREAMSTACK@ lights run" in unit
    assert "WantedBy=graphical-session.target" in unit
    install = _task("Install the StreamStack lights user service")["ansible.builtin.copy"]
    assert install["dest"] == "/etc/systemd/user/streamstack-lights.service"
    assert "replace('@STREAMSTACK@', '/usr/local/bin/streamstack')" in install["content"]
    link = _task("Start StreamStack camera follow and the light schedule at login")
    assert _render(link["ansible.builtin.file"]["src"]) == "/etc/systemd/user/streamstack-lights.service"
    assert link["when"] == "workstation_streamstack_lights_autostart | bool"
    wants = _task("Ensure the global user graphical-session.target.wants directory exists")
    assert "workstation_streamstack_lights_autostart" in wants["when"]
    assert _task("Leave StreamStack camera follow to `streamstack lights enable`")["when"] == \
        "not (workstation_streamstack_lights_autostart | bool)"


def test_a_package_replacement_try_restarts_the_lights_and_deck_services() -> None:
    # StreamStack #185: the lights service kept running pre-fix code after the
    # 0.0.28 upgrade because only the Console was restarted.
    managers = _task("Check which desktop users have a running user manager")
    # gated through the loop (an empty list otherwise), not `when: ... is changed`, which ansible-lint's no-handler rejects
    assert "workstation_dev_users" in managers["loop"]
    assert managers["loop"].endswith("if _streamstack_package_replaced is changed else [] }}")
    assert "when" not in managers
    task = _task("Try-restart the StreamStack lights and deck user services after a package replacement")
    assert "when" not in task
    argv = task["ansible.builtin.command"]["argv"]
    assert argv[:3] == ["runuser", "-u", "{{ item.0.item.name }}"]
    assert any(a.startswith("XDG_RUNTIME_DIR=/run/user/") for a in argv)
    assert argv[argv.index("--user") + 1] == "try-restart"  # never start: `lights disable` must stick
    assert "streamstack-lights.service" in task["loop"]
    assert "streamstack-deck.service" in task["loop"]
    # only units that never touch the camera loopback or the audio graph
    for unit in ("console", "audio-chain", "auto", "canon", "camera-publish"):
        assert f"streamstack-{unit}.service" not in task["loop"]


def _location_ok(**values) -> bool:
    checks = _task("Validate the StreamStack settings")["ansible.builtin.assert"]["that"]
    rules = [c for c in checks if "workstation_streamstack_latitude" in c or "workstation_streamstack_longitude" in c or "workstation_streamstack_property" in c]
    assert len(rules) == 4
    return all(_render("{{ " + rule + " }}", **values).strip() == "True" for rule in rules)


def test_the_property_location_reaches_the_settings_and_is_validated() -> None:
    assert DEFAULTS["workstation_streamstack_latitude"] == DEFAULTS["workstation_streamstack_longitude"] == ""
    env = _env(workstation_streamstack_property="Main office", workstation_streamstack_latitude="40.7128", workstation_streamstack_longitude="-74.006")
    assert "STREAMSTACK_PROPERTY='Main office'" in env
    assert "STREAMSTACK_LATITUDE=40.7128" in env
    assert "STREAMSTACK_LONGITUDE=-74.006" in env
    assert "STREAMSTACK_LATITUDE=\n" in _env()
    assert _location_ok()
    assert _location_ok(workstation_streamstack_latitude="40.7128", workstation_streamstack_longitude="-74.006")
    assert _location_ok(workstation_streamstack_latitude=-33.9, workstation_streamstack_longitude=151.2)
    assert not _location_ok(workstation_streamstack_latitude="40.7")  # half a location
    assert not _location_ok(workstation_streamstack_latitude="91", workstation_streamstack_longitude="0")
    assert not _location_ok(workstation_streamstack_latitude="0", workstation_streamstack_longitude="-181")
    assert not _location_ok(workstation_streamstack_latitude="40N", workstation_streamstack_longitude="74W")
    assert not _location_ok(workstation_streamstack_property="Bob's place")


def test_call_users_join_the_video_group_without_creating_accounts() -> None:
    assert DEFAULTS["workstation_streamstack_video_group_users"] == ["mrh", "seantech"]
    task = _task("Let the call users open the StreamStack cameras")
    user = task["ansible.builtin.user"]
    assert user["groups"] == "video"
    assert user["append"] is True, "append keeps every other group of the account"
    # Only accounts that exist: ansible.builtin.user would create the others.
    assert "select('in', getent_passwd.keys())" in task["loop"]
    lookup = _task("Look up the accounts on this host")["ansible.builtin.getent"]
    assert lookup["database"] == "passwd"


def test_obs_and_easy_effects_are_retired_not_installed() -> None:
    for retired in ("obs-studio", "easyeffects", "obs-backgroundremoval"):
        assert retired in DEFAULTS["workstation_streamstack_retired_packages"]
        assert retired not in DEFAULTS["workstation_streamstack_packages"]
    for package in ("lsp-plugins-lv2", "calf-plugins", "python3-websocket"):
        assert package not in DEFAULTS["workstation_streamstack_packages"]
    assert "zam-plugins" in DEFAULTS["workstation_streamstack_packages"]  # the voice chain's gate, de-esser, compressor, limiter
    removal = _task("Remove OBS Studio, Easy Effects and the OBS background plugin")["ansible.builtin.apt"]
    assert removal["state"] == "absent"
    assert removal["name"] == "{{ workstation_streamstack_retired_packages }}"
    cleanup = _task("Remove the OBS background plugin links and the Easy Effects autostart")
    assert "/etc/xdg/autostart/streamstack-easyeffects.desktop" in cleanup["loop"]
    assert not any("easyeffects.desktop" in str(t.get("ansible.builtin.copy", "")) for t in TASKS)
    assert not any("streamstack_easyeffects_autostart" in str(t) for t in TASKS)
    assert not any(key.startswith("streamstack_easyeffects") for key in DEFAULTS)


def test_the_console_runs_headless_for_the_studio_account_only() -> None:
    assert DEFAULTS["workstation_streamstack_console_users"] == ["mrh"]
    unit = _render((ROLE / "templates/streamstack-console.service.j2").read_text())
    assert "ExecStart=/usr/local/bin/streamstack console --no-window" in unit
    assert "ConditionUser=|mrh" in unit
    assert "WantedBy=graphical-session.target" in unit
    assert "/dev/video43" in unit
    link = _task("Start the StreamStack Console (video engine and voice chain) at login")
    assert link["ansible.builtin.file"]["src"] == "/etc/systemd/user/streamstack-console.service"
    assert link["when"] == "workstation_streamstack_console_users | length > 0"
    assert _task("Leave the StreamStack Console to `streamstack console`")["when"] == \
        "workstation_streamstack_console_users | length == 0"
    # the headless Console must be something the installed app can do
    assert '"--no-window"' in (APP / "src/streamstack/cli.py").read_text()


def test_the_program_camera_is_published_to_pipewire_after_the_console_feeds_it() -> None:
    # WirePlumber probes the exclusive_caps loopback at module load and never again (StreamStack#176)
    unit = _render((ROLE / "templates/streamstack-camera-publish.service.j2").read_text())
    assert "After=graphical-session.target pipewire.service wireplumber.service streamstack-console.service" in unit
    assert "ExecStart=/usr/local/bin/streamstack camera-publish --wait 120" in unit
    assert "ExecCondition=/usr/local/bin/streamstack camera-publish --help" in unit  # old releases: skipped, not failed
    assert "SuccessExitStatus=3" in unit  # an app holds the camera or captures audio: never interrupt a call
    assert "ConditionUser=|mrh" in unit and "Type=oneshot" in unit and "WantedBy=graphical-session.target" in unit
    assert "--force" not in unit
    link = _task("Publish StreamStack Camera to PipeWire at login")
    assert link["ansible.builtin.file"]["src"] == "/etc/systemd/user/streamstack-camera-publish.service"
    assert link["when"] == "workstation_streamstack_console_users | length > 0"
    assert _task("Leave PipeWire's camera list to the Console")["when"] == "workstation_streamstack_console_users | length == 0"


def test_the_voice_chain_is_not_enabled_beside_the_console() -> None:
    # The Console starts the chain host itself; a second supervisor would restart it against the first.
    install = _task("Install the StreamStack voice chain and deck user services")
    loop = _environment().compile_expression(install["loop"].strip("{} "))
    assert loop(workstation_streamstack_source="vendored") == ["streamstack-audio-chain", "streamstack-deck"]
    assert loop(workstation_streamstack_source="apt") == ["streamstack-deck"]  # the package ships the voice chain unit
    assert not any("wants" in str(t.get("ansible.builtin.file", {}).get("path", "")) and "audio-chain" in str(t) for t in TASKS)
    for item in loop(workstation_streamstack_source="vendored"):
        assert (APP / f"packaging/systemd/user/{item}.service").is_file()


def test_the_processed_voice_becomes_the_default_microphone_and_the_sink_is_left_alone() -> None:
    task = _task("Make StreamStack Mic the default microphone for each Console account")
    script = task["ansible.builtin.shell"]["cmd"]
    assert "pactl set-default-source streamstack_mic" in script
    assert "set-default-sink" not in script
    assert 'STREAMSTACK_STREAM_AUDIO": "streamstack_mic"' in (APP / "src/streamstack/config.py").read_text()


def test_streamstack_wireplumber_dropins_are_installed_from_the_release() -> None:
    copy = _task("Install the StreamStack WirePlumber drop-ins")["ansible.builtin.copy"]
    assert copy["src"] == "streamstack/packaging/wireplumber/wireplumber.conf.d/"
    assert copy["dest"] == "/etc/wireplumber/wireplumber.conf.d/"
    assert not [t for t in TASKS if "wireplumber" in str(t.get("ansible.builtin.systemd", ""))]


def _run_loopback(tmp_path: Path, args: list[str], live_name: str, refcnt: str = "0") -> tuple[str, list[str]]:
    """Run the bring-up against a fake sysfs and /etc: an idle module whose camera node has `live_name`."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "calls"
    log.touch()
    for tool in ("modprobe", "v4l2loopback-ctl", "cat"):
        stub = bin_dir / tool
        if tool == "cat":
            stub.write_text(f'#!/bin/sh\ncase "$1" in */video42/name) echo "{live_name}";; '
                            f'*/video43/name) echo "StreamStack Camera";; */refcnt) echo {refcnt};; *) exit 1;; esac\n')
        else:
            stub.write_text(f'#!/bin/sh\necho "{tool} $*" >> {log}\n')
        stub.chmod(0o755)
    (tmp_path / "dev").mkdir()
    for node in ("video42", "video43"):
        (tmp_path / "dev" / node).touch()
    conf = tmp_path / "loopback.conf"
    conf.write_text(_render(_task("Configure the StreamStack loopback cameras")["ansible.builtin.copy"]["content"]))
    env_file = tmp_path / "streamstack.env"
    env_file.write_text(_env())
    script = (LOOPBACK.read_text().replace("/sys/module/v4l2loopback", str(tmp_path))
              .replace('"/dev/video', f'"{tmp_path}/dev/video'))
    patched = tmp_path / "loopback"
    patched.write_text(script)
    result = subprocess.run(["bash", str(patched), *args], capture_output=True, text=True, check=False, timeout=30,
                            env=dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}",
                                     STREAMSTACK_ENV_FILE=str(env_file), STREAMSTACK_LOOPBACK_CONF=str(conf)))
    assert result.returncode == 0, result.stderr
    return result.stdout.strip(), log.read_text().splitlines()


def test_a_catalog_run_never_reloads_an_idle_module_and_reports_the_rename_as_pending(tmp_path: Path) -> None:
    # The live camera node still has its old name and nothing holds the module (refcnt 0): the old script reloaded here.
    out, calls = _run_loopback(tmp_path, ["--no-reload"], live_name="Canon EOS 50D")
    assert out == "pending"
    assert calls == []


def test_a_catalog_run_is_current_once_the_module_carries_the_new_name(tmp_path: Path) -> None:
    out, calls = _run_loopback(tmp_path, ["--no-reload"], live_name="StreamStack RAW - not for calls")
    assert (out, calls) == ("current", [])


def test_boot_still_reloads_an_idle_module_so_the_options_apply(tmp_path: Path) -> None:
    # Boot (the oneshot unit, no flag) is not a live desk; this is the only path that unloads the module.
    _out, calls = _run_loopback(tmp_path, [], live_name="Canon EOS 50D")
    assert calls[:2] == ["modprobe -r v4l2loopback", "modprobe v4l2loopback"]


# --- catalog#137: the Console restart after a package replacement never drops a live call ---------------------------

CONSOLE_RESTART = ROLE / "files/curiosity-streamstack-console-restart"


def _console_restart_module():
    import importlib.machinery
    import importlib.util

    loader = importlib.machinery.SourceFileLoader("console_restart", str(CONSOLE_RESTART))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = module  # dataclasses resolve annotations through the module's sys.modules entry
    loader.exec_module(module)
    return module


class _FakeSystemctl:
    """`systemctl --user` for one session: records every call, answers is-active from `console_running`."""

    def __init__(self, console_running: bool = True) -> None:
        self.console_running = console_running
        self.calls: list[tuple[str, ...]] = []

    def __call__(self, *args: str) -> subprocess.CompletedProcess:
        self.calls.append(args)
        if args[0] == "is-active":
            return subprocess.CompletedProcess(args, 0 if self.console_running else 3, "", "")
        if args[0] in ("start", "restart") and args[-1] == "streamstack-console.service":
            self.console_running = True
        return subprocess.CompletedProcess(args, 0, "", "")

    def verbs(self, unit: str) -> list[str]:
        return [c[0] for c in self.calls if c[-1] == unit and c[0] != "is-active"]


def _restarter(tmp_path: Path, looks: list, console_running: bool = True):
    module = _console_restart_module()
    systemctl, said, answers = _FakeSystemctl(console_running), [], iter(looks)
    restarter = module.Restarter(
        look=lambda: next(answers), systemctl=systemctl, marker=tmp_path / "streamstack/console-restart-pending",
        say=said.append, sleep=lambda _s: None, recheck_s=0,
    )
    return module, restarter, systemctl, said


def test_an_idle_console_is_restarted_at_once_after_a_package_replacement(tmp_path: Path) -> None:
    module = _console_restart_module()
    idle = module.Look(False)
    module, restarter, systemctl, said = _restarter(tmp_path, [idle, idle])
    assert restarter.restart() == module.DONE
    assert systemctl.verbs(module.CONSOLE) == ["restart"]
    assert said[-1].startswith("restarted:")
    assert not (tmp_path / "streamstack/console-restart-pending").exists()
    assert systemctl.verbs(module.TIMER) == ["stop"]  # nothing left armed


def test_a_live_call_defers_the_restart_and_marks_it_pending(tmp_path: Path) -> None:
    module = _console_restart_module()
    call = module.Look(True, "Google Meet in Brave has the camera and the microphone open")
    module, restarter, systemctl, said = _restarter(tmp_path, [call])
    assert restarter.restart() == module.DEFERRED == 3
    assert "restart" not in systemctl.verbs(module.CONSOLE)  # the call keeps its camera and microphone
    assert systemctl.verbs(module.TIMER) == ["start"]
    marker = tmp_path / "streamstack/console-restart-pending"
    assert "Google Meet in Brave" in marker.read_text()
    assert said[-1].startswith("deferred: Google Meet in Brave")


def test_one_quiet_look_is_not_the_end_of_a_call(tmp_path: Path) -> None:
    # A browser closes one capture stream and opens the next: idle must be seen twice before anything restarts.
    module = _console_restart_module()
    module, restarter, systemctl, _said = _restarter(tmp_path, [module.Look(False), module.Look(True, "Teams has the camera open")])
    assert restarter.restart() == module.DEFERRED
    assert "restart" not in systemctl.verbs(module.CONSOLE)


def test_an_unknown_call_state_defers_like_a_call(tmp_path: Path) -> None:
    module = _console_restart_module()
    unknown = module.Look(True, "the audio server does not say whether a call app is capturing the microphone")
    module, restarter, systemctl, said = _restarter(tmp_path, [unknown])
    assert restarter.restart() == module.DEFERRED
    assert "restart" not in systemctl.verbs(module.CONSOLE)
    assert "audio server" in said[-1]


def test_the_pending_restart_waits_out_the_call_then_runs_once(tmp_path: Path) -> None:
    module = _console_restart_module()
    call, idle = module.Look(True, "Zoom has the microphone open"), module.Look(False)
    module, restarter, systemctl, said = _restarter(tmp_path, [call, call, idle, idle])
    assert restarter.restart() == module.DEFERRED
    assert restarter.pending() == module.DONE  # timer run during the call: still waiting
    assert said[-1].startswith("waiting: Zoom")
    assert "restart" not in systemctl.verbs(module.CONSOLE)
    assert restarter.pending() == module.DONE  # the call is over
    assert systemctl.verbs(module.CONSOLE) == ["restart"]
    assert said[-1].startswith("restarted:") and "the call is over" in said[-1]
    assert not (tmp_path / "streamstack/console-restart-pending").exists()
    assert systemctl.verbs(module.TIMER) == ["start", "stop"]
    assert restarter.pending() == module.DONE  # a late timer run finds nothing to do and restarts nothing
    assert systemctl.verbs(module.CONSOLE) == ["restart"]


def test_a_stopped_console_is_started_not_restarted_and_a_pending_restart_on_it_is_dropped(tmp_path: Path) -> None:
    module = _console_restart_module()
    module, restarter, systemctl, said = _restarter(tmp_path, [], console_running=False)
    assert restarter.restart() == module.DONE  # no call can depend on a Console that is not running
    assert systemctl.verbs(module.CONSOLE) == ["start"]
    module, restarter, systemctl, said = _restarter(tmp_path, [], console_running=False)
    (tmp_path / "streamstack").mkdir(exist_ok=True)
    (tmp_path / "streamstack/console-restart-pending").write_text("2026-11-22T10:00:00-0500 Teams\n")
    assert restarter.pending() == module.DONE
    assert systemctl.verbs(module.CONSOLE) == []  # someone stopped it: leave it stopped
    assert said[-1].startswith("dropped:")


def test_start_mode_never_restarts_a_running_console(tmp_path: Path) -> None:
    module = _console_restart_module()
    module, restarter, systemctl, said = _restarter(tmp_path, [])
    assert restarter.start() == module.DONE
    assert systemctl.verbs(module.CONSOLE) == []
    assert said == ["running: streamstack-console.service is already running"]


def _run_console_restart(tmp_path: Path, mode: str, source_outputs: list[dict]) -> tuple[int, str, list[str]]:
    """Run the installed helper against the vendored StreamStack's real call detection, with stub pactl and systemctl."""
    import json

    bin_dir, runtime = tmp_path / "bin", tmp_path / "run"
    bin_dir.mkdir(exist_ok=True)
    runtime.mkdir(exist_ok=True)
    calls = tmp_path / "systemctl.calls"
    (tmp_path / "source-outputs.json").write_text(json.dumps(source_outputs))
    (bin_dir / "pactl").write_text(f'#!/bin/sh\ncat {tmp_path / "source-outputs.json"}\n')
    (bin_dir / "systemctl").write_text(f'#!/bin/sh\n[ "$1" = --user ] || exit 64\nshift\necho "$*" >> {calls}\nexit 0\n')
    (bin_dir / "wmctrl").write_text("#!/bin/sh\nexit 1\n")
    for stub in bin_dir.iterdir():
        stub.chmod(0o755)
    env_file = tmp_path / "streamstack.env"
    env_file.write_text(_env())
    env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", HOME=str(tmp_path), XDG_RUNTIME_DIR=str(runtime),
               XDG_CONFIG_HOME=str(tmp_path / "config"), STREAMSTACK_ENV_FILE=str(env_file),
               STREAMSTACK_LIB=str(APP / "src"), CURIOSITY_STREAMSTACK_CONSOLE_RESTART_RECHECK_S="0")
    env.pop("PYTHONPATH", None)
    done = subprocess.run([sys.executable, "-I", str(CONSOLE_RESTART), mode], capture_output=True, text=True,
                          env=env, check=False, timeout=60)
    return done.returncode, done.stdout + done.stderr, calls.read_text().splitlines() if calls.exists() else []


def test_the_helper_restarts_an_idle_console_using_streamstack_call_detection(tmp_path: Path) -> None:
    # OBS capturing audio is not a call (StreamStack counts only call apps).
    obs = {"properties": {"application.process.binary": "obs", "application.name": "OBS"}, "corked": False, "mute": False}
    code, out, calls = _run_console_restart(tmp_path, "restart", [obs])
    assert code == 0, out
    assert out.startswith("restarted:"), out
    assert "restart streamstack-console.service" in calls
    assert not (tmp_path / "run/streamstack/console-restart-pending").exists()


def test_the_helper_defers_while_a_meet_tab_in_brave_captures_the_microphone(tmp_path: Path) -> None:
    # streamstack#204: Brave is a Meet browser on the desks; StreamStack's call detection counts it.
    brave = {"properties": {"application.process.binary": "brave", "application.name": "Brave",
                            "application.process.id": "4242"}, "corked": False, "mute": False}
    code, out, calls = _run_console_restart(tmp_path, "restart", [brave])
    assert code == 3, out
    assert out.startswith("deferred:") and "Brave" in out, out
    assert "restart streamstack-console.service" not in calls
    assert "start curiosity-streamstack-console-restart.timer" in calls
    assert (tmp_path / "run/streamstack/console-restart-pending").is_file()
    # The call ends: the timer's run restarts the Console once and disarms itself.
    code, out, calls = _run_console_restart(tmp_path, "--pending", [])
    assert code == 0, out
    assert out.startswith("restarted:"), out
    assert calls.count("restart streamstack-console.service") == 1
    assert calls[-1] == "stop curiosity-streamstack-console-restart.timer"
    assert not (tmp_path / "run/streamstack/console-restart-pending").exists()


def test_the_role_restarts_the_console_only_through_the_call_safe_helper() -> None:
    task = _task("Start the StreamStack Console, restarting it after a package replacement unless a call is on")
    argv = task["ansible.builtin.command"]["argv"]
    assert argv[:3] == ["runuser", "-u", "{{ item.item }}"]
    assert any(a.startswith("XDG_RUNTIME_DIR=/run/user/") for a in argv)  # the marker and the timer live in the session
    assert argv[-2] == "/usr/local/sbin/curiosity-streamstack-console-restart"
    assert argv[-1] == "{{ 'restart' if _streamstack_package_replaced is changed else 'start' }}"
    assert task["failed_when"] == "_streamstack_console_restart.rc not in [0, 3]"  # 3 = deferred by a call, not a failure
    assert "deferred" in task["changed_when"]
    # no task restarts the Console behind the helper's back
    for t in TASKS:
        cmd = t.get("ansible.builtin.command", {})
        words = cmd.get("argv", []) if isinstance(cmd, dict) else []
        if "streamstack-console.service" in words:
            assert "restart" not in " ".join(words), t["name"]
    report = _task("Report a StreamStack Console restart deferred by a live call")
    assert "equalto', 3" in report["loop"]
    install = _task("Install the call-safe StreamStack Console restart")["ansible.builtin.copy"]
    assert install["dest"] == argv[-2] and install["mode"] == "0755"
    units = _task("Install the deferred StreamStack Console restart user units")
    assert units["loop"] == ["service", "timer"]
    service = (ROLE / "files/curiosity-streamstack-console-restart.service").read_text()
    assert f"ExecStart={argv[-2]} --pending" in service
    timer = (ROLE / "files/curiosity-streamstack-console-restart.timer").read_text()
    assert "OnUnitInactiveSec=" in timer and "[Install]" not in timer  # armed only by a deferral, never at login
