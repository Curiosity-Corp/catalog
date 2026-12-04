"""DeskMeet 8K display: patched i915 (RGB 4:4:4 over a PCON), Broadcast RGB and 2.25x scaling."""

import grp
import hashlib
import os
import pwd
import re
import shutil
import subprocess
import tempfile
import textwrap
from pathlib import Path

import jinja2
import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]
ROLE = ROOT / "roles/developer_workstation"
TASKS = ROLE / "tasks"
FILES = ROLE / "files"
I915 = FILES / "i915-pcon-frl-444"
DEFAULTS = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
PROFILES = DEFAULTS["workstation_hardware_profiles"]
BUILD_SCRIPT = I915 / "i915-pcon-frl-444-build"



def _include_file(task: dict) -> str | None:
    """The file an include_tasks loads, in its plain or `file:`/`apply:` form."""
    include = task.get("ansible.builtin.include_tasks")
    return include.get("file") if isinstance(include, dict) else include

def _tasks(name: str) -> list[dict]:
    return yaml.safe_load((TASKS / name).read_text())


def _flatten(tasks: list[dict]) -> list[dict]:
    flat = []
    for task in tasks:
        flat.append(task)
        for key in ("block", "rescue", "always"):
            flat.extend(_flatten(task.get(key, [])))
    return flat


def _named(tasks: list[dict], fragment: str) -> dict:
    return next(task for task in _flatten(tasks) if fragment in task.get("name", ""))


def _derived(variable: str, profiles: dict, workstation_hardware_profile: str) -> str:
    from ansible.plugins.filter.core import FilterModule

    env = jinja2.Environment()
    env.filters.update(FilterModule().filters())
    rendered = env.from_string(DEFAULTS[variable]).render(
        workstation_hardware_profiles=profiles, workstation_hardware_profile=workstation_hardware_profile
    )
    return rendered.strip()


# --- hardware profile opt-ins -------------------------------------------------


def test_only_the_deskmeet_b760_profile_opts_in() -> None:
    deskmeet = PROFILES["deskmeet-b760"]
    assert deskmeet["i915_pcon_frl_444"] is True
    assert deskmeet["display_scale"] == 2.25
    assert deskmeet["broadcast_rgb"] == "Full"
    # The A380 DP-4 output (8K30 CVT-RB1, decision 0012) wins over the 8K30 PCON
    # fallback (DP-3).
    assert deskmeet["display_outputs"] == ["DP-4"]
    for name, profile in PROFILES.items():
        if name == "deskmeet-b760":
            continue
        for key in ("i915_pcon_frl_444", "display_scale", "broadcast_rgb", "display_outputs"):
            assert key not in profile, f"{name} must not set {key}"


def test_the_retired_i915_modprobe_option_is_removed_not_written() -> None:
    # The 7.0.0-42 i915 rejects pcon_frl_444 and pcon_max_frl_gbps as unknown
    # parameters at every boot, so no profile may write them any more and the
    # role must delete the file earlier runs left on the host.
    for name, profile in PROFILES.items():
        for option in profile.get("modprobe_options") or []:
            assert "i915" not in option["content"], f"{name} still sets i915 options"
            assert "pcon_frl_444" not in option["content"]
            assert "pcon_max_frl_gbps" not in option["content"]
            assert option["name"] != "curiosity-i915-pcon-frl-444"
    assert "curiosity-i915-pcon-frl-444" in DEFAULTS["workstation_retired_modprobe_options"]
    removal = next(
        task for task in _tasks("hardware-drivers.yml")
        if task.get("name") == "Remove retired modprobe options"
    )
    assert removal["ansible.builtin.file"] == {
        "path": "/etc/modprobe.d/{{ item }}.conf",
        "state": "absent",
    }
    assert removal["loop"] == "{{ workstation_retired_modprobe_options | default([]) }}"
    # It must run before the options are (re)installed.
    names = [task.get("name", "") for task in _tasks("hardware-drivers.yml")]
    assert names.index("Remove retired modprobe options") < names.index(
        "Load hardware-specific kernel modules at boot ({{ workstation_hardware_profile }})"
    )


def test_the_role_no_longer_references_the_unknown_i915_parameters_outside_the_patch() -> None:
    needles = ("pcon_frl_444=", "pcon_max_frl_gbps=")
    for path in [ROLE / "defaults/main.yml", *TASKS.glob("*.yml"), *(ROLE / "templates").glob("*")]:
        text = path.read_text()
        for needle in needles:
            assert needle not in text, f"{path.name} still sets {needle}"


def test_the_patch_still_defines_its_module_parameters() -> None:
    patch = (I915 / "i915-pcon-frl-444.patch").read_text()
    assert "module_param_named(pcon_frl_444, pcon_frl_444, bool" in patch
    assert "module_param_named(pcon_max_frl_gbps, pcon_max_frl_gbps, int, 0600)" in patch


def test_the_frl_rate_cap_clamps_pcon_frl_training() -> None:
    # The cap must act where the PCON is told which FRL rate to train at, right
    # after the upstream min(sink EDID max, PCON max), and be rounded down to
    # a rate intel_dp_pcon_set_frl_mask() knows (it only maps exact rates).
    patch = (I915 / "i915-pcon-frl-444.patch").read_text()
    hunks = patch.split("\n@@ ")
    training = [
        hunk for hunk in hunks
        if hunk.split("\n", 1)[0].split("@@", 1)[-1].strip().startswith("static int intel_dp_pcon_start_frl_train")
    ]
    added = "\n".join(
        line[1:] for hunk in training for line in hunk.splitlines() if line.startswith("+")
    )
    context = "\n".join(hunk for hunk in training)
    assert "max_frl_bw = min(max_edid_frl_bw, max_pcon_frl_bw);" in context
    assert "frl_cap_gbps = intel_dp_pcon_max_frl_gbps_cap();" in added
    assert "max_frl_bw = min(max_frl_bw, frl_cap_gbps);" in added
    assert "drm_dbg(" in added
    # A link the PCON already trained above the cap (say 40G at boot) must be
    # retrained instead of kept by the "already trained" fast path.
    assert "!(frl_cap_gbps && frl_trained_mask > max_frl_bw_mask))" in added
    assert "static const int frl_rates_gbps[] = { 48, 40, 32, 24, 18, 9 };" in patch
    assert "static int pcon_max_frl_gbps;" in patch  # default 0 = no cap


def test_the_patch_leaves_the_sink_dsc_frl_limit_to_upstream() -> None:
    """linux 7.0.0-42 applies the sink's DSC FRL limit only behind a PCON with a
    DSC 1.2 encoder, which is what the patch's old hunk did; carrying it made
    the patch fail to apply (catalog#140)."""
    patch = (I915 / "i915-pcon-frl-444.patch").read_text()
    changed = [
        line for hunk in patch.split("\n@@ ")[1:]
        if "intel_dp_hdmi_sink_max_frl" in hunk.split("\n", 1)[0]
        for line in hunk.splitlines()[1:] if line.startswith(("+", "-"))
    ]
    assert changed == []
    assert "drm_dp_pcon_enc_is_dsc_1_2" not in patch


def test_derived_variables_follow_the_profile_and_default_off() -> None:
    assert _derived("workstation_i915_pcon_frl_444_enabled", PROFILES, "deskmeet-b760") == "True"
    assert _derived("workstation_minimal_desktop_display_scale", PROFILES, "deskmeet-b760") == "2.25"
    assert _derived("workstation_minimal_desktop_display_broadcast_rgb", PROFILES, "deskmeet-b760") == "Full"
    assert _derived("workstation_minimal_desktop_display_outputs_preferred", PROFILES, "deskmeet-b760") == "['DP-4']"
    for name in set(PROFILES) - {"deskmeet-b760"} | {"no-such-profile"}:
        assert _derived("workstation_minimal_desktop_display_outputs_preferred", PROFILES, name) == "[]", name
        assert _derived("workstation_i915_pcon_frl_444_enabled", PROFILES, name) == "False", name
        assert _derived("workstation_minimal_desktop_display_scale", PROFILES, name) == "1", name
        assert _derived("workstation_minimal_desktop_display_broadcast_rgb", PROFILES, name) == "", name


def test_the_i915_tasks_are_included_for_hardware_workstations() -> None:
    include = _named(_tasks("main.yml"), "Include the patched i915 module")
    assert include["ansible.builtin.include_tasks"]["file"] == "i915-pcon-frl-444.yml"
    assert include["when"] == [
        "'hardware' in _workstation_capabilities_active",
        "workstation_profile in ['desktop', 'thin-client', 'byod-kiosk']",
    ]


# --- build script, hooks and Ansible tasks ------------------------------------


@pytest.mark.parametrize("name", ["i915-pcon-frl-444-build", "zz-i915-pcon-frl-444", "zz-i915-pcon-frl-444.postrm"])
def test_scripts_are_executable_and_valid_shell(name: str) -> None:
    path = I915 / name
    assert os.access(path, os.X_OK)
    shell = "bash" if name.endswith("build") else "sh"
    assert subprocess.run([shell, "-n", str(path)], capture_output=True).returncode == 0
    assert "Managed by Ansible" in path.read_text()
    if shutil.which("shellcheck"):
        result = subprocess.run(["shellcheck", "-s", shell, str(path)], text=True, capture_output=True)
        assert result.returncode == 0, result.stdout


def test_patch_records_its_base_kernel() -> None:
    patch = (I915 / "i915-pcon-frl-444.patch").read_text()
    header = patch.split("--- a/", 1)[0]
    assert "Base kernel: Ubuntu 7.0.0-42" in header


def test_the_patch_touches_only_intel_dp_and_applies_with_p1() -> None:
    patch = (I915 / "i915-pcon-frl-444.patch").read_text()
    files = {line.split()[1] for line in patch.splitlines() if line.startswith(("--- ", "+++ "))}
    assert files == {
        "a/drivers/gpu/drm/i915/display/intel_dp.c",
        "b/drivers/gpu/drm/i915/display/intel_dp.c",
    }


def test_build_script_fails_loud_and_keeps_the_stock_module() -> None:
    script = BUILD_SCRIPT.read_text()
    # Nothing is installed before the patch, build and ABI checks pass.
    assert script.index("--dry-run") < script.index("make -C") < script.index("modversions differ")
    assert script.index("modversions differ") < script.index('mv -f -- "$updates_dir/.i915.ko.new"')
    assert script.index("vermagic differs") < script.index('mv -f -- "$updates_dir/.i915.ko.new"')
    assert "logger -t i915-pcon-frl-444 -p user.err" in script
    assert 'trap \'on_error $? $LINENO\' ERR' in script
    # No debugfs force-DSC and no live reload from the build.
    for forbidden in ("i915_dsc", "debugfs", "rmmod", "modprobe i915", "systemctl", "lightdm"):
        assert forbidden not in script.replace("--dump-modversions", ""), forbidden


def _run_build(*args: str, modules_root: Path, patch: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(BUILD_SCRIPT), *args],
        text=True,
        capture_output=True,
        env={
            "PATH": os.environ["PATH"],
            "I915_PCON_MODULES_ROOT": str(modules_root),
            "I915_PCON_PATCH": str(patch),
        },
    )


def test_build_script_check_mode_tracks_the_patch_hash(tmp_path: Path) -> None:
    patch = tmp_path / "i915.patch"
    patch.write_text("one\n")
    updates = tmp_path / "modules/6.1.0-test/updates"
    updates.mkdir(parents=True)
    (updates / "i915.ko").write_bytes(b"module")

    # No marker yet: a build is needed.
    assert _run_build("--check", "6.1.0-test", modules_root=tmp_path / "modules", patch=patch).returncode == 3

    digest = hashlib.sha256(patch.read_bytes()).hexdigest()
    marker = updates / "i915.ko.pcon-frl-444"
    marker.write_text(f"patch_sha256={digest}\nkernel=6.1.0-test\n")
    assert _run_build("--check", "6.1.0-test", modules_root=tmp_path / "modules", patch=patch).returncode == 0

    # A refreshed patch or a missing module needs a rebuild.
    patch.write_text("two\n")
    assert _run_build("--check", "6.1.0-test", modules_root=tmp_path / "modules", patch=patch).returncode == 3
    patch.write_text("one\n")
    (updates / "i915.ko").unlink()
    assert _run_build("--check", "6.1.0-test", modules_root=tmp_path / "modules", patch=patch).returncode == 3


def test_build_script_rejects_bad_input_without_touching_anything(tmp_path: Path) -> None:
    patch = tmp_path / "i915.patch"
    patch.write_text("x\n")
    missing_kernel = _run_build("--destdir", str(tmp_path / "out"), "9.9.9-none", modules_root=tmp_path, patch=patch)
    assert missing_kernel.returncode == 1
    assert "not installed" in missing_kernel.stderr
    bad_name = _run_build("--check", "../etc", modules_root=tmp_path, patch=patch)
    assert bad_name.returncode == 1
    assert "invalid kernel release" in bad_name.stderr
    no_patch = _run_build("--check", "6.1.0-test", modules_root=tmp_path, patch=tmp_path / "absent.patch")
    assert no_patch.returncode == 1
    assert "patch not found" in no_patch.stderr
    assert not (tmp_path / "out").exists()


def test_postinst_hook_never_fails_the_kernel_install() -> None:
    hook = I915 / "zz-i915-pcon-frl-444"
    text = hook.read_text()
    assert text.rstrip().endswith("exit 0")
    assert "systemd-run" in text and "--no-block" in text
    # Without a kernel argument, or without the build script, it is a no-op.
    assert subprocess.run(["sh", str(hook)], capture_output=True).returncode == 0
    postrm = subprocess.run(["sh", str(I915 / "zz-i915-pcon-frl-444.postrm")], capture_output=True)
    assert postrm.returncode == 0


def test_ansible_tasks_install_gate_and_stay_non_fatal() -> None:
    tasks = _tasks("i915-pcon-frl-444.yml")
    block = next(task for task in tasks if task.get("block"))
    assert block["when"] == "workstation_i915_pcon_frl_444_enabled | bool"
    flat = _flatten(tasks)
    destinations = {
        task["ansible.builtin.copy"]["dest"]
        for task in flat
        if "ansible.builtin.copy" in task
    }
    assert "/usr/local/share/i915-pcon-frl-444/i915-pcon-frl-444.patch" in destinations
    assert "/etc/kernel/postinst.d/zz-i915-pcon-frl-444" in destinations
    assert "/etc/kernel/postrm.d/zz-i915-pcon-frl-444" in destinations
    loop_dests = _named(tasks, "Install the i915 PCON 4:4:4 build script")["loop"]
    assert {item["dest"] for item in loop_dests} == {"i915-pcon-frl-444-build", "i915-reload"}

    check = _named(tasks, "Check whether the patched i915 is current")
    assert check["changed_when"] is False
    assert check["check_mode"] is False
    build = _named(tasks, "Run the i915 PCON 4:4:4 build")
    assert build["async"] and build["poll"]
    # A build failure is reported, not fatal, and Ansible never reloads i915.
    parent = next(task for task in flat if "rescue" in task)
    assert any("ATTENTION" in str(task) for task in parent["rescue"])
    text = (TASKS / "i915-pcon-frl-444.yml").read_text()
    for forbidden in ("i915-reload \"", "rmmod", "modprobe:", "community.general.modprobe", "reboot:"):
        assert forbidden not in text, forbidden
    # Disabling removes the hooks and the build script.
    removal = _named(tasks, "Remove the i915 PCON 4:4:4 hooks")
    assert removal["when"] == "not (workstation_i915_pcon_frl_444_enabled | bool)"
    assert "/etc/kernel/postinst.d/zz-i915-pcon-frl-444" in removal["loop"]


# --- Broadcast RGB ------------------------------------------------------------

DISPLAY_SETUP = FILES / "minimal-desktop/curiosity-display-setup"
XRANDR_QUERY = """\
Screen 0: minimum 16 x 16, current 7680 x 4320, maximum 32767 x 32767
DP-3 connected primary 7680x4320+0+0 (normal left inverted right x axis y axis) 1600mm x 900mm
   7680x4320     30.00*+
HDMI-1 disconnected (normal left inverted right x axis y axis)
"""
XRANDR_PROP = """\
Screen 0: minimum 16 x 16, current 7680 x 4320, maximum 32767 x 32767
DP-3 connected primary 7680x4320+0+0 (normal left inverted right x axis y axis) 1600mm x 900mm
\tBroadcast RGB: Automatic
\t\tsupported: Automatic, Full, Limited 16:235
   7680x4320     30.00*+
HDMI-1 disconnected (normal left inverted right x axis y axis)
\tBroadcast RGB: Automatic
"""
XRANDR_PROP_ABSENT = XRANDR_PROP.replace("\tBroadcast RGB: Automatic\n\t\tsupported: Automatic, Full, Limited 16:235\n", "", 1)


def _run_display_setup(broadcast: str | None, prop: str = XRANDR_PROP) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    with tempfile.TemporaryDirectory(prefix="display-rgb-") as temp_dir:
        root = Path(temp_dir)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        (root / "query").write_text(XRANDR_QUERY)
        (root / "prop").write_text(prop)
        fake = bin_dir / "xrandr"
        fake.write_text(
            "#!/bin/sh\n"
            'if [ "$1" = "--query" ]; then cat "$FAKE_ROOT/query"; exit 0; fi\n'
            'if [ "$1" = "--prop" ]; then cat "$FAKE_ROOT/prop"; exit 0; fi\n'
            'printf "%s\\n" "$*" >>"$FAKE_ROOT/calls"\n'
        )
        fake.chmod(0o755)
        env = {
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "FAKE_ROOT": str(root),
            "CURIOSITY_DISPLAY_OUTPUTS": str(root / "display-outputs"),
            "CURIOSITY_DISPLAY_BROADCAST_RGB": str(root / "display-broadcast-rgb"),
            # never the host's own pin (these tests also run on dm45s2)
            "CURIOSITY_DISPLAY_GUARD_CONF": str(root / "no-guard.conf"),
        }
        (root / "display-outputs").write_text("DP-3\n")
        if broadcast is not None:
            (root / "display-broadcast-rgb").write_text(broadcast)
        result = subprocess.run(["sh", str(DISPLAY_SETUP)], text=True, capture_output=True, env=env)
        calls_file = root / "calls"
        calls = calls_file.read_text().splitlines() if calls_file.exists() else []
    return result, calls


# xrandr --query on deskmeet1, 2026-10-27: both cables connected, DP-4 at 8K60.
XRANDR_QUERY_DUAL = """\
Screen 0: minimum 320 x 200, current 7680 x 4320, maximum 16384 x 16384
DP-1 disconnected (normal left inverted right x axis y axis)
DP-2 disconnected (normal left inverted right x axis y axis)
DP-3 connected (normal left inverted right x axis y axis)
   3840x2160     60.00 + 120.00   100.00   119.88    50.00    59.94    30.00    25.00    24.00    29.97    23.98
   7680x4320     30.00    25.00    24.00    29.97    23.98
   4096x2160    120.00   100.00   119.88    60.00    50.00    59.94    30.00    24.00    29.97    23.98
   3840x1600    119.93    59.96
DP-4 connected primary 7680x4320+0+0 (normal left inverted right x axis y axis) 1872mm x 1053mm
   3840x2160     60.00 + 120.00   100.00   119.88    50.00    59.94    30.00    25.00    24.00    29.97    23.98
   7680x4320     60.00*   50.00    59.94    30.00    25.00    24.00    29.97    23.98
   4096x2160    120.00   100.00   119.88    60.00    50.00    59.94    30.00    24.00    29.97    23.98
   3840x1600    119.93    59.96
DP-5 disconnected (normal left inverted right x axis y axis)
"""
XRANDR_PROP_DUAL = """\
Screen 0: minimum 320 x 200, current 7680 x 4320, maximum 16384 x 16384
DP-3 connected (normal left inverted right x axis y axis)
\tBroadcast RGB: Automatic
\t\tsupported: Automatic, Full, Limited 16:235
DP-4 connected primary 7680x4320+0+0 (normal left inverted right x axis y axis) 1872mm x 1053mm
\tBroadcast RGB: Full
\t\tsupported: Automatic, Full, Limited 16:235
   7680x4320     60.00*
"""


def _display_outputs_file(preferred: list[str], outputs: list[str]) -> str:
    from ansible.plugins.filter.core import FilterModule

    copy = _named(_tasks("minimal-desktop-display-setup.yml"), "Record the preferred display outputs")
    env = jinja2.Environment(keep_trailing_newline=True, trim_blocks=True)
    env.filters.update(FilterModule().filters())
    return env.from_string(copy["ansible.builtin.copy"]["content"]).render(
        workstation_minimal_desktop_display_outputs_preferred=preferred,
        workstation_minimal_desktop_display_outputs=outputs,
    )


def test_the_profile_outputs_go_first_and_other_hosts_are_unchanged() -> None:
    host = ["DP-1", "DP-2", "DP-3", "DP-4"]
    names = [line for line in _display_outputs_file(["DP-4"], host).splitlines() if line and not line.startswith("#")]
    assert names == ["DP-4", "DP-1", "DP-2", "DP-3"]
    # No profile preference: exactly the host's list, duplicates and all.
    for outputs in (host, [], ["HDMI-A-1", "DP-1", "HDMI-A-1"]):
        names = [line for line in _display_outputs_file([], outputs).splitlines() if line and not line.startswith("#")]
        assert names == outputs


def test_display_setup_drives_dp4_at_8k60_with_full_range_and_turns_dp3_off() -> None:
    with tempfile.TemporaryDirectory(prefix="display-dual-") as temp_dir:
        root = Path(temp_dir)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        (root / "query").write_text(XRANDR_QUERY_DUAL)
        (root / "prop").write_text(XRANDR_PROP_DUAL)
        fake = bin_dir / "xrandr"
        fake.write_text(
            "#!/bin/sh\n"
            'if [ "$1" = "--query" ]; then cat "$FAKE_ROOT/query"; exit 0; fi\n'
            'if [ "$1" = "--prop" ]; then cat "$FAKE_ROOT/prop"; exit 0; fi\n'
            'printf "%s\\n" "$*" >>"$FAKE_ROOT/calls"\n'
        )
        fake.chmod(0o755)
        (root / "display-outputs").write_text(
            _display_outputs_file(PROFILES["deskmeet-b760"]["display_outputs"], ["DP-1", "DP-2", "DP-3", "DP-4"])
        )
        (root / "display-broadcast-rgb").write_text("# Managed by Ansible.\nFull\n")
        env = {
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "FAKE_ROOT": str(root),
            "CURIOSITY_DISPLAY_OUTPUTS": str(root / "display-outputs"),
            "CURIOSITY_DISPLAY_BROADCAST_RGB": str(root / "display-broadcast-rgb"),
            # never the host's own pin (these tests also run on dm45s2)
            "CURIOSITY_DISPLAY_GUARD_CONF": str(root / "no-guard.conf"),
        }
        result = subprocess.run(["sh", str(DISPLAY_SETUP)], text=True, capture_output=True, env=env)
        calls = (root / "calls").read_text().splitlines()
    assert result.returncode == 0 and result.stderr == "", result.stderr
    assert calls == [
        "--output DP-4 --mode 7680x4320 --rate 60.00 --primary --output DP-3 --off",
        "--output DP-4 --set Broadcast RGB Full",
    ]


def test_display_setup_sets_broadcast_rgb_full_on_the_chosen_output() -> None:
    result, calls = _run_display_setup("# Managed by Ansible.\nFull\n")
    assert result.returncode == 0, result.stderr
    assert calls == [
        "--output DP-3 --mode 7680x4320 --rate 30.00 --primary",
        "--output DP-3 --set Broadcast RGB Full",
    ]


def test_display_setup_accepts_the_limited_value_with_a_space() -> None:
    result, calls = _run_display_setup("Limited 16:235\n")
    assert result.returncode == 0, result.stderr
    assert calls[-1] == "--output DP-3 --set Broadcast RGB Limited 16:235"


def test_display_setup_leaves_broadcast_rgb_alone_without_config_or_property() -> None:
    result, calls = _run_display_setup(None)
    assert result.returncode == 0 and len(calls) == 1, calls
    result, calls = _run_display_setup("")
    assert result.returncode == 0 and len(calls) == 1, calls
    result, calls = _run_display_setup("Full\n", XRANDR_PROP_ABSENT)
    assert result.returncode == 0 and len(calls) == 1, calls
    assert result.stderr == ""


def test_display_setup_rejects_an_invalid_broadcast_value_without_failing() -> None:
    result, calls = _run_display_setup("Full; reboot\n")
    assert result.returncode == 0
    assert "invalid Broadcast RGB value" in result.stderr
    assert len(calls) == 1


def test_display_setup_tasks_manage_the_broadcast_config() -> None:
    tasks = _tasks("minimal-desktop-display-setup.yml")
    record = _named(tasks, "Record the output range")
    assert record["ansible.builtin.copy"]["dest"] == "/etc/curiosity/display-broadcast-rgb"
    assert "Managed by Ansible" in record["ansible.builtin.copy"]["content"]
    assert "workstation_minimal_desktop_display_broadcast_rgb | length > 0" in record["when"]
    assert "workstation_minimal_desktop_display_broadcast_rgb | length == 0" in _named(tasks, "Remove the output range")["when"]
    find = _named(tasks, "Find role-managed display setup files")["ansible.builtin.find"]
    assert "display-broadcast-rgb" in find["patterns"]


# --- desktop scaling (1 to 4 in steps of 0.25) --------------------------------


def test_autostart_merges_xresources_before_anything_draws() -> None:
    autostart = (FILES / "minimal-desktop/autostart").read_text()
    assert 'xrdb -merge "$HOME/.Xresources"' in autostart
    assert autostart.index("xrdb -merge") < autostart.index("xsetroot -cursor_name") < autostart.index("tint2 -c")


def test_display_scale_is_wired_per_user() -> None:
    include = next(
        task for task in _tasks("minimal-desktop.yml")
        if _include_file(task) == "minimal-desktop-display-scale.yml"
    )
    assert include["loop"] == "{{ workstation_dev_users }}"
    assert include["loop_control"]["loop_var"] == "dw_user"
    text = (TASKS / "minimal-desktop-display-scale.yml").read_text()
    assert "workstation_dev_user" not in text.replace("workstation_dev_users", "")
    assert "dw_user" in text


@pytest.mark.skipif(shutil.which("ansible-playbook") is None, reason="ansible-playbook not installed")
def test_scaled_desktop_matches_the_hand_made_files_and_is_idempotent(tmp_path: Path) -> None:
    # The tasks chown to the account name for both owner and group, so the test
    # needs an account whose group has the same name (not $USER: CI containers
    # often leave it unset or run under an arbitrary uid).
    try:
        user = pwd.getpwuid(os.getuid()).pw_name
        group = grp.getgrgid(os.getgid()).gr_name
    except KeyError:
        pytest.skip("the current uid has no passwd or group entry")
    if group != user:
        pytest.skip("the current account's primary group is not named after it")
    homes = {
        name: tmp_path / name
        for name in ("top", "bottom", "plain", "top225", "bottom225", "top125")
    }
    for home in homes.values():
        home.mkdir()
    playbook = tmp_path / "play.yml"
    playbook.write_text(
        textwrap.dedent(
            f"""\
            - hosts: localhost
              gather_facts: false
              vars:
                workstation_minimal_desktop_tint2_layout: bottom
              tasks:
                - ansible.builtin.include_role:
                    name: developer_workstation
                    tasks_from: "{{{{ item.file }}}}"
                  vars:
                    workstation_minimal_desktop_display_scale: "{{{{ item.scale }}}}"
                    dw_user: "{{{{ item.user }}}}"
                  loop:
                    - {{file: minimal-desktop-display-scale.yml, scale: 2, user: {{name: {user}, home: {homes['top']}, tint2_layout: top}}}}
                    - {{file: minimal-desktop-tint2.yml, scale: 2, user: {{name: {user}, home: {homes['top']}, tint2_layout: top}}}}
                    - {{file: minimal-desktop-display-scale.yml, scale: 2, user: {{name: {user}, home: {homes['bottom']}}}}}
                    - {{file: minimal-desktop-tint2.yml, scale: 2, user: {{name: {user}, home: {homes['bottom']}}}}}
                    - {{file: minimal-desktop-display-scale.yml, scale: 1, user: {{name: {user}, home: {homes['plain']}}}}}
                    - {{file: minimal-desktop-tint2.yml, scale: 1, user: {{name: {user}, home: {homes['plain']}}}}}
                    - {{file: minimal-desktop-display-scale.yml, scale: 2.25, user: {{name: {user}, home: {homes['top225']}, tint2_layout: top}}}}
                    - {{file: minimal-desktop-tint2.yml, scale: 2.25, user: {{name: {user}, home: {homes['top225']}, tint2_layout: top}}}}
                    - {{file: minimal-desktop-display-scale.yml, scale: "2.25", user: {{name: {user}, home: {homes['bottom225']}}}}}
                    - {{file: minimal-desktop-tint2.yml, scale: "2.25", user: {{name: {user}, home: {homes['bottom225']}}}}}
                    - {{file: minimal-desktop-display-scale.yml, scale: 1.25, user: {{name: {user}, home: {homes['top125']}, tint2_layout: top}}}}
                    - {{file: minimal-desktop-tint2.yml, scale: 1.25, user: {{name: {user}, home: {homes['top125']}, tint2_layout: top}}}}
            """
        )
    )
    env = {**os.environ, "ANSIBLE_ROLES_PATH": str(ROOT / "roles"), "ANSIBLE_LOCALHOST_WARNING": "False"}

    def converge() -> str:
        result = subprocess.run(
            [shutil.which("ansible-playbook"), "-i", "localhost,", str(playbook)],
            text=True,
            capture_output=True,
            env=env,
            cwd=tmp_path,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        return result.stdout

    converge()
    assert "changed=0" in converge()

    xresources = (homes["top"] / ".Xresources").read_text().splitlines()
    assert xresources[1:] == [
        "Xft.dpi: 192",
        "Xcursor.size: 48",
        "Xft.antialias: 1",
        "Xft.hinting: 1",
        "Xft.hintstyle: hintslight",
        "Xft.rgba: none",
        "Xft.lcdfilter: lcddefault",
    ]
    assert xresources[0] == "! Managed by Ansible: 2x UI scale (hardware profile display_scale)."

    # 2.25x (deskmeet-b760): 96 * 2.25 and 24 * 2.25, whole numbers at every
    # 0.25 step. A quoted "2.25" (an extra var or host var) renders the same.
    for home in (homes["top225"], homes["bottom225"]):
        scaled = (home / ".Xresources").read_text().splitlines()
        assert scaled[0] == "! Managed by Ansible: 2.25x UI scale (hardware profile display_scale)."
        assert scaled[1:3] == ["Xft.dpi: 216", "Xcursor.size: 54"]
        assert scaled[3:] == xresources[3:]
    assert (homes["top125"] / ".Xresources").read_text().splitlines()[1:3] == [
        "Xft.dpi: 120",
        "Xcursor.size: 30",
    ]

    def options(path: Path) -> dict[str, str]:
        found: dict[str, str] = {}
        for line in path.read_text().splitlines():
            if " = " in line and not line.startswith("#"):
                key, value = line.split(" = ", 1)
                found.setdefault(key, value)
        return found

    layouts = ROLE / "files/minimal-desktop/tint2"
    top = options(homes["top"] / ".config/tint2/tint2rc")
    assert top["panel_size"] == "100% 72" and top["launcher_icon_size"] == "50"
    bottom = options(homes["bottom"] / ".config/tint2/tint2rc")
    assert bottom["panel_size"] == "100% 64" and "launcher_icon_size" not in bottom
    # Fractional scales round to whole pixels: 36 * 2.25 = 81, 25 * 2.25 = 56.25,
    # 32 * 2.25 = 72, 36 * 1.25 = 45, 25 * 1.25 = 31.25.
    top225 = options(homes["top225"] / ".config/tint2/tint2rc")
    assert top225["panel_size"] == "100% 81" and top225["launcher_icon_size"] == "56"
    bottom225 = options(homes["bottom225"] / ".config/tint2/tint2rc")
    assert bottom225["panel_size"] == "100% 72" and "launcher_icon_size" not in bottom225
    top125 = options(homes["top125"] / ".config/tint2/tint2rc")
    assert top125["panel_size"] == "100% 45" and top125["launcher_icon_size"] == "31"

    # Everything else in the layout is untouched, and scale 1 changes nothing.
    for home, layout in (
        (homes["top"], "top"),
        (homes["bottom"], "bottom"),
        (homes["top225"], "top"),
        (homes["bottom225"], "bottom"),
        (homes["top125"], "top"),
    ):
        original = (layouts / f"{layout}.tint2rc").read_text().splitlines()
        scaled = (home / ".config/tint2/tint2rc").read_text().splitlines()
        assert len(scaled) == len(original)
        changed = [(a, b) for a, b in zip(original, scaled) if a != b]
        assert all(a.startswith(("panel_size", "launcher_icon_size")) for a, _ in changed)
    assert (homes["plain"] / ".config/tint2/tint2rc").read_bytes() == (layouts / "bottom.tint2rc").read_bytes()
    assert not (homes["plain"] / ".Xresources").exists()


def _scale_template(expression: str, scale: object) -> str:
    """Render a display-scale template with Ansible's own filters and tests."""
    from ansible.plugins.filter.core import FilterModule
    from ansible.plugins.test.core import TestModule

    env = jinja2.Environment()
    env.filters.update(FilterModule().filters())
    env.tests.update(TestModule().tests())
    return env.from_string(expression).render(workstation_minimal_desktop_display_scale=scale).strip()


def _scale_is_valid(scale: object) -> bool:
    checks = _named(_tasks("minimal-desktop-display-scale.yml"), "Validate the display scale")
    return all(
        _scale_template("{{ " + check + " }}", scale) == "True"
        for check in checks["ansible.builtin.assert"]["that"]
    )


@pytest.mark.parametrize(
    "scale",
    [1, 1.25, 1.5, 1.75, 2, 2.25, 2.5, 3, 3.75, 4, "1", "2", "2.25", "2.50"],
)
def test_display_scale_accepts_quarter_steps_from_1_to_4(scale: object) -> None:
    assert _scale_is_valid(scale)


@pytest.mark.parametrize(
    "scale",
    [0, 0.75, 2.1, 2.3, 4.25, 5, -2, "2x", "abc", "", True, None, "1e0"],
)
def test_display_scale_rejects_other_values(scale: object) -> None:
    assert not _scale_is_valid(scale)


def test_whole_number_scales_render_what_they_always_did() -> None:
    # Before fractional scales: Xft.dpi = 96 * n, Xcursor.size = 24 * n and an
    # "<n>x" header. Every whole number must still render exactly that.
    copy = _named(_tasks("minimal-desktop-display-scale.yml"), "Render X resources")
    content = copy["ansible.builtin.copy"]["content"]
    for scale in (2, 3, 4, "2", "3"):
        lines = _scale_template(content, scale).splitlines()
        n = int(scale)
        assert lines[0] == f"! Managed by Ansible: {n}x UI scale (hardware profile display_scale).", scale
        assert lines[1:3] == [f"Xft.dpi: {96 * n}", f"Xcursor.size: {24 * n}"], scale
    # Every 0.25 step gives whole-number DPI and cursor sizes.
    for step in range(4, 17):
        lines = _scale_template(content, step / 4).splitlines()
        assert lines[1] == f"Xft.dpi: {24 * step}", step
        assert lines[2] == f"Xcursor.size: {6 * step}", step


# --- console video (kernel video= argument) and readable fbcon font ------------

CONSOLE_VIDEO = TASKS / "console-video.yml"
CONSOLE_VIDEO_VALUE = "DP-4:7680x4320@60"
CONSOLE_VIDEO_RE = re.compile(r"^[A-Za-z0-9-]+:[0-9]{3,5}x[0-9]{3,5}@[0-9]{1,3}\Z")


def _console_video_dropin(value: str = CONSOLE_VIDEO_VALUE) -> str:
    copy = next(t for t in _flatten(_tasks("console-video.yml")) if "ansible.builtin.copy" in t)
    content = copy["ansible.builtin.copy"]["content"]
    return jinja2.Environment(keep_trailing_newline=True).from_string(content).render(workstation_console_video=value)


def _grub_cmdline_after(dropin: str, earlier: str | None) -> str:
    """Source an /etc/default/grub stand-in and then the drop-in, as grub-mkconfig does."""
    with tempfile.TemporaryDirectory(prefix="grub-dropin-") as temp_dir:
        root = Path(temp_dir)
        (root / "grub").write_text("" if earlier is None else f'GRUB_CMDLINE_LINUX_DEFAULT="{earlier}"\n')
        (root / "92.cfg").write_text(dropin)
        script = '. "$1"; . "$2"; printf %s "$GRUB_CMDLINE_LINUX_DEFAULT"'
        result = subprocess.run(["sh", "-c", script, "sh", str(root / "grub"), str(root / "92.cfg")], text=True, capture_output=True)
        assert result.returncode == 0, result.stderr
        return result.stdout


def test_only_the_deskmeet_b760_profile_sets_console_video_and_tuning() -> None:
    deskmeet = PROFILES["deskmeet-b760"]
    assert deskmeet["console_video"] == CONSOLE_VIDEO_VALUE
    assert CONSOLE_VIDEO_RE.match(deskmeet["console_video"])
    tuning = deskmeet["console_tuning"]
    assert tuning["font"] == "Uni3-Terminus32x16.psf.gz"
    assert tuning["ttys"] == list(range(1, 10))
    for name, profile in PROFILES.items():
        if name != "deskmeet-b760":
            assert "console_video" not in profile, name
            assert "console_tuning" not in profile, name


def test_console_video_is_a_cta_8k_mode_on_the_8k60_output() -> None:
    # CTA-861 defines 7680x4320 (16:9) only at these rates (VIC 194-201); the
    # TV's EDID on DP-4 lists VIC 199 (60 Hz, 2376 MHz). 8K30 (VIC 196) never
    # trained through the DP-4 converter (catalog#194). Anything else would be a
    # custom timing, which the TV rejects ("mode not supported").
    connector, mode = CONSOLE_VIDEO_VALUE.split(":")
    size, rate = mode.split("@")
    assert connector == "DP-4"
    assert size == "7680x4320"
    assert int(rate) in {24, 25, 30, 48, 50, 60, 100, 120}
    assert int(rate) == 60
    # The console output is the one the display helper prefers.
    assert PROFILES["deskmeet-b760"]["display_outputs"][0] == connector


def test_console_video_and_tuning_are_derived_and_default_off() -> None:
    assert _derived("workstation_console_video", PROFILES, "deskmeet-b760") == CONSOLE_VIDEO_VALUE
    assert _derived("workstation_console_tuning_enabled", PROFILES, "deskmeet-b760") == "True"
    assert _derived("workstation_console_tuning_font", PROFILES, "deskmeet-b760") == "Uni3-Terminus32x16.psf.gz"
    assert _derived("workstation_console_tuning_ttys", PROFILES, "deskmeet-b760") == "[1, 2, 3, 4, 5, 6, 7, 8, 9]"
    assert _derived("workstation_console_tuning_manage_console_setup", PROFILES, "deskmeet-b760") == "True"
    for name in set(PROFILES) - {"deskmeet-b760"} | {"no-such-profile"}:
        assert _derived("workstation_console_video", PROFILES, name) == "", name
        assert _derived("workstation_console_tuning_enabled", PROFILES, name) == "False", name
        assert _derived("workstation_console_tuning_font", PROFILES, name) == "", name
        assert _derived("workstation_console_tuning_ttys", PROFILES, name) == "[1, 2, 3, 4, 5, 6]", name
        assert _derived("workstation_console_tuning_manage_console_setup", PROFILES, name) == "False", name


def test_the_console_font_exists_in_the_distribution_and_is_a_512_glyph_psf2() -> None:
    import gzip
    import struct

    font = Path("/usr/share/consolefonts") / PROFILES["deskmeet-b760"]["console_tuning"]["font"]
    if not font.exists():
        pytest.skip("console fonts are not installed on this machine")
    header = gzip.decompress(font.read_bytes())[:32]
    magic, _version, _size, _flags, length, _charsize, height, width = struct.unpack("<8I", header)
    assert magic == 0x864AB572
    assert length in (256, 512)
    assert (width, height) == (16, 32)


@pytest.mark.parametrize("value", ["DP-3:7680x4320@30", "HDMI-A-1:3840x2160@60", "eDP-1:1920x1080@60"])
def test_console_video_regex_accepts_connector_mode_hz(value: str) -> None:
    assert CONSOLE_VIDEO_RE.match(value)


@pytest.mark.parametrize(
    "value",
    [
        "DP-3:7680x4320@30R",  # reduced blanking
        "DP-3:7680x4320R@30",
        "DP-3:7680x4320@30 e",  # spaces and force flags
        "DP-3:7680x4320@30,e",
        "DP-3:7680x4320",  # no refresh
        "7680x4320@30",  # no connector
        "DP-3:7680x4320@30.00",
        "DP-3:7680x4320@30 video=DP-1:d",  # injection
        'DP-3:7680x4320@30"; reboot; "',
        "DP-3:7680x4320@30\n",
        "DP-3:7680x4320@30margins",
    ],
)
def test_console_video_regex_rejects_reduced_blanking_and_custom_timing(value: str) -> None:
    assert not CONSOLE_VIDEO_RE.match(value)


def test_the_task_validates_with_the_same_regex_and_fails_loudly() -> None:
    tasks = _tasks("console-video.yml")
    validate = _named(tasks, "Validate the console video mode")
    pattern = re.search(r"match\('([^']+)'\)", " ".join(validate["ansible.builtin.assert"]["that"]))
    assert pattern and pattern.group(1) == CONSOLE_VIDEO_RE.pattern
    assert "fail_msg" in validate["ansible.builtin.assert"]
    assert "reduced-blanking" in validate["ansible.builtin.assert"]["fail_msg"]
    assert validate["when"] == "workstation_console_video | string | length > 0"
    # Validation precedes any change to the system.
    assert tasks.index(validate) == 0


def test_the_dropin_appends_and_preserves_earlier_command_line_arguments() -> None:
    dropin = _console_video_dropin()
    assigned = [line for line in dropin.splitlines() if line and not line.startswith("#")]
    assert assigned == [
        'GRUB_CMDLINE_LINUX_DEFAULT="${GRUB_CMDLINE_LINUX_DEFAULT:+$GRUB_CMDLINE_LINUX_DEFAULT }video=DP-4:7680x4320@60"'
    ]
    assert _grub_cmdline_after(dropin, "quiet splash") == "quiet splash video=DP-4:7680x4320@60"
    assert _grub_cmdline_after(dropin, "") == "video=DP-4:7680x4320@60"
    assert _grub_cmdline_after(dropin, None) == "video=DP-4:7680x4320@60"
    # Never reduced blanking, custom timings or other mode flags.
    assert "R" not in dropin.split("video=")[1].split('"')[0]


def test_the_dropin_sorts_after_the_autoboot_dropin_and_never_touches_etc_default_grub() -> None:
    assert DEFAULTS["workstation_console_video_dropin_path"] == "/etc/default/grub.d/92-curiosity-console-video.cfg"
    assert DEFAULTS["workstation_grub_autoboot_dropin_path"] < DEFAULTS["workstation_console_video_dropin_path"]
    text = CONSOLE_VIDEO.read_text()
    for task in _flatten(_tasks("console-video.yml")):
        for module in ("ansible.builtin.copy", "ansible.builtin.file", "ansible.builtin.lineinfile", "ansible.builtin.blockinfile"):
            if module in task:
                assert task[module].get("path", task[module].get("dest")) != "/etc/default/grub", task["name"]
    assert "lineinfile" not in text and "blockinfile" not in text


def test_grub_is_regenerated_only_on_change_and_the_dropin_is_removed_when_disabled() -> None:
    tasks = _tasks("console-video.yml")
    install_block = next(task for task in tasks if "Install the console video GRUB drop-in" == task["name"] and "block" in task)
    assert "workstation_console_video | string | length > 0" in install_block["when"]
    copy = _named(install_block["block"], "Install the console video GRUB drop-in")
    assert copy["register"] == "_console_video_installed"
    assert copy["ansible.builtin.copy"]["dest"] == "{{ workstation_console_video_dropin_path }}"
    assert copy["ansible.builtin.copy"]["mode"] == "0644"

    removal = _named(tasks, "Remove the console video GRUB drop-in")
    assert removal["ansible.builtin.file"] == {"path": "{{ workstation_console_video_dropin_path }}", "state": "absent"}
    assert removal["when"] == "workstation_console_video | string | length == 0"
    assert removal["register"] == "_console_video_removed"

    regenerate = next(task for task in tasks if task.get("name", "").startswith("Regenerate GRUB after"))
    assert regenerate["when"] == "(_console_video_installed is changed) or (_console_video_removed is changed)"
    commands = {task["ansible.builtin.command"] for task in _flatten(regenerate["block"]) if "ansible.builtin.command" in task}
    assert commands == {"/usr/sbin/update-grub", "/usr/sbin/grub-mkconfig -o /boot/grub/grub.cfg"}
    # The generated config is checked, like the autoboot drop-in.
    assert any("grub.cfg exists" in task.get("name", "") for task in _flatten(regenerate["block"]))
    # No command task runs outside the change-gated block.
    assert not [task for task in tasks if "ansible.builtin.command" in task]


def test_the_dropin_is_idempotent_for_a_fixed_value() -> None:
    assert _console_video_dropin() == _console_video_dropin()
    assert _console_video_dropin().endswith("\n")


def test_main_includes_console_video_on_the_same_hosts_as_grub_autoboot() -> None:
    tasks = _tasks("main.yml")
    include = _named(tasks, "Include console video")
    autoboot = _named(tasks, "Include GRUB autoboot")
    assert include["ansible.builtin.include_tasks"]["file"] == "console-video.yml"
    # Not gated on workstation_console_video itself: an empty value must reach the removal task.
    assert not any("workstation_console_video" in str(condition) for condition in include["when"])
    assert [c for c in include["when"]] == [c for c in autoboot["when"] if "workstation_grub_autoboot_enabled" not in c]
