"""curiosity-display-chain: read-only DP -> PCON -> HDMI evidence (catalog#196).

The collector reads a DRM sysfs tree, a DP AUX device and i915 debugfs. The
tests build a fake of each (a regular file stands in for /dev/drm_dp_auxN,
since the collector only preads it) and run the real script against them.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import jinja2
import yaml

ROOT = Path(__file__).resolve().parents[1]
ROLE = ROOT / "roles/developer_workstation"
SCRIPT = ROLE / "files/curiosity-display-chain"
TASKS = ROLE / "tasks/display-chain-evidence.yml"
SERVICE = ROLE / "templates/curiosity-display-chain.service.j2"
TIMER = ROLE / "templates/curiosity-display-chain.timer.j2"

# A live-like snapshot: HBR3 x4 trained and locked, DSC on, FEC ready, a PCON
# branch with FRL trained at 40G, HDMI TX link active, lane 2 has 10+ errors.
DPCD = {
    0x000: 0x14, 0x001: 0x1E, 0x002: 0xC4, 0x005: 0x01,
    0x060: 0x01, 0x080: 0x0A, 0x081: 0xF0, 0x082: 0x14, 0x092: 0x01,
    0x100: 0x1E, 0x101: 0x84, 0x120: 0x01, 0x160: 0x01,
    0x200: 0x41, 0x201: 0x00, 0x202: 0x77, 0x203: 0x77, 0x204: 0x81,
    0x210: 0x05, 0x211: 0x80, 0x212: 0x00, 0x213: 0x00, 0x214: 0x00, 0x215: 0x80,
    0x216: 0x10, 0x217: 0x00,
    0x500: 0x00, 0x501: 0x1C, 0x502: 0xF8, 0x503: ord("P"), 0x504: ord("C"), 0x505: ord("O"),
    0x506: ord("N"), 0x507: 0, 0x508: 0, 0x509: 0x10, 0x50A: 0x07, 0x50B: 0x02,
    0x3036: 0x21, 0x3037: 0x00, 0x3038: 0x00, 0x3039: 0x02, 0x303A: 0x00, 0x303B: 0x03,
    0x3051: 0x00, 0x3052: 0x00, 0x305A: 0xE5,
}


def _fake(root: Path, dpcd: dict[int, int] = DPCD, debugfs: bool = True) -> dict[str, str]:
    drm = root / "sys/class/drm"
    connector = drm / "card2-DP-4"
    (connector / "drm_dp_aux3").mkdir(parents=True)
    (connector / "status").write_text("connected\n")
    (connector / "dpms").write_text("Off\n")
    pci = root / "sys/devices/pci0000:00/0000:03:00.0"
    pci.mkdir(parents=True)
    (drm / "card2").mkdir()
    (drm / "card2" / "device").symlink_to(pci)
    dev = root / "dev"
    dev.mkdir()
    image = bytearray(0x3100)
    for address, value in dpcd.items():
        image[address] = value
    aux = dev / "drm_dp_aux3"
    aux.write_bytes(bytes(image))
    aux.chmod(0o444)  # the collector must never open it for writing
    dri = root / "debug/dri"
    if debugfs:
        other = dri / "1"
        (other / "DP-4").mkdir(parents=True)
        (other / "name").write_text("i915 dev=0000:00:02.0 unique=0000:00:02.0\n")
        card = dri / "2"
        (card / "DP-4").mkdir(parents=True)
        (card / "name").write_text("i915 dev=0000:03:00.0 unique=0000:03:00.0\n")
        (card / "i915_display_info").write_text("CRTC info\n")
        (card / "DP-4" / "i915_dsc_fec_support").write_text("DSC_Enabled: yes\n")
        (card / "DP-4" / "i915_dsc_bpc").write_text("Input_BPC: 12\n")
        (card / "DP-4" / "crc_control").write_text("never read\n")
    else:
        dri.mkdir(parents=True)
    return {
        "CURIOSITY_DISPLAY_CHAIN_SYSFS_DRM": str(drm),
        "CURIOSITY_DISPLAY_CHAIN_DEBUGFS": str(dri),
        "CURIOSITY_DISPLAY_CHAIN_DEV": str(dev),
        "CURIOSITY_DISPLAY_CHAIN_STATE": str(root / "state"),
    }


def _run(env: dict[str, str], *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), *args],
        capture_output=True, text=True, check=False, timeout=30, env={**os.environ, **env},
    )


def test_decodes_every_link_of_the_chain(tmp_path: Path) -> None:
    result = _run(_fake(tmp_path), "--output", "DP-4", "--print")
    assert result.returncode == 0, result.stdout + result.stderr
    snap = json.loads(result.stdout)
    s = snap["summary"]
    assert snap["pci"] == "0000:03:00.0"
    assert (s["link_gbps"], s["lanes"], s["max_link_gbps"], s["max_lanes"]) == (8.1, 4, 8.1, 4)
    assert s["receiver_caps_at"] == "0x0000" and s["dpcd_rev"] == "1.4"
    assert snap["trigger"] == "timer"
    assert s["lane_lock"] == "LLLL" and s["aligned"] is True
    assert s["symbol_errors_since_last"] == [5, 0, 0, 0]  # lane 3 count lacks its valid bit
    assert s["dsc_enabled"] is True and s["fec_ready"] is True and s["dsc_sink_support"] is True
    assert (s["branch_oui"], s["branch_id"], s["branch_hw_rev"], s["branch_fw_rev"]) == ("001cf8", "PCON", "1.0", "7.2")
    assert s["pcon_max_frl_gbps"] == 40 and s["pcon_dsc_encoder"] is True
    assert (s["hdmi_link_mode"], s["hdmi_frl_trained_gbps"]) == ("FRL", 40)
    assert s["hdmi_lane_errors"] == ["0", "0", "10+", "0"]
    assert s["hdmi_tx_active"] is True and s["hdmi_frl_ready"] is True
    assert s["pcon_frl_cap_requested_gbps"] == 40 and s["pcon_frl_mode"] is True
    assert s["pcon_dsc_encoding"] is False and s["pcon_ycbcr420_conversion"] is False
    # i915 debugfs of the right card only, never a CRC file.
    assert snap["debugfs"]["DP-4/i915_dsc_bpc"] == "Input_BPC: 12\n"
    assert "i915_display_info" in snap["debugfs"]
    assert not any("crc" in key for key in snap["debugfs"])


def test_lane_that_lost_lock_is_named(tmp_path: Path) -> None:
    # lane 0 locked, lane 1 CR+EQ without symbol lock, lane 2 no clock recovery, lane 3 locked
    dpcd = {**DPCD, 0x202: 0x37, 0x203: 0x70, 0x204: 0x80}
    s = json.loads(_run(_fake(tmp_path, dpcd), "--output", "DP-4", "--print").stdout)["summary"]
    assert s["lane_lock"] == "LscL" and s["aligned"] is False


def test_writes_world_readable_state_and_one_journal_line(tmp_path: Path) -> None:
    env = _fake(tmp_path)
    for _ in range(2):
        result = _run(env, "--output", "DP-4")
        assert result.returncode == 0, result.stdout + result.stderr
    state = tmp_path / "state"
    latest = json.loads((state / "latest.json").read_text())
    assert latest["summary"]["hdmi_frl_trained_gbps"] == 40
    assert (state / "latest.json").stat().st_mode & 0o004
    history = (state / "history.jsonl").read_text().splitlines()
    assert len(history) == 2 and "dpcd" not in json.loads(history[0])
    line = result.stdout.strip()
    assert line.startswith(
        "curiosity-display-chain: output=DP-4 trigger=timer status=connected link_gbps=8.1 lanes=4 lane_lock=LLLL"
    )
    assert "hdmi_frl_trained_gbps=40" in line and "branch_id=PCON" in line and "\n" not in line


def test_extended_receiver_caps_win_over_the_dpcd_1_2_copy(tmp_path: Path) -> None:
    # The live VMM7100 PCON: 0x000 says DPCD 1.2 / HBR2 for old sources, 0x00E
    # bit 7 points at 0x2200, which says DPCD 1.4 / HBR3 (what i915 trains).
    dpcd = {**DPCD, 0x000: 0x12, 0x001: 0x14, 0x00E: 0x84, 0x2200: 0x14, 0x2201: 0x1E, 0x2202: 0xC4,
            0x080: 0x08}
    s = json.loads(_run(_fake(tmp_path, dpcd), "--output", "DP-4", "--print").stdout)["summary"]
    assert (s["receiver_caps_at"], s["dpcd_rev"], s["max_link_gbps"], s["max_lanes"]) == ("0x2200", "1.4", 8.1, 4)
    assert s["dfp_type"] == "DP"  # what firmware 7.1 reports for its HDMI port


def test_hotplug_trigger_is_recorded(tmp_path: Path) -> None:
    env = _fake(tmp_path)
    result = _run(env, "--output", "DP-4", "--trigger", "hotplug")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "trigger=hotplug" in result.stdout
    record = json.loads((tmp_path / "state" / "history.jsonl").read_text().splitlines()[-1])
    assert record["trigger"] == "hotplug"
    # catalog#222: a link down with the screen blanked is planned, so each
    # sample records the connector's own DPMS state.
    assert record["dpms"] == "Off"
    assert _run(env, "--output", "DP-4", "--trigger", "cron").returncode == 2


def test_missing_debugfs_is_recorded_not_fatal(tmp_path: Path) -> None:
    result = _run(_fake(tmp_path, debugfs=False), "--output", "DP-4", "--print")
    assert result.returncode == 0
    assert "no i915 debugfs directory" in json.loads(result.stdout)["debugfs_errors"]["*"]


def test_unknown_output_fails_with_a_clear_message(tmp_path: Path) -> None:
    result = _run(_fake(tmp_path), "--output", "HDMI-A-9")
    assert result.returncode == 1
    assert "no DRM connector named HDMI-A-9" in result.stdout
    assert not (tmp_path / "state" / "latest.json").exists()


def test_short_aux_window_is_reported(tmp_path: Path) -> None:
    env = _fake(tmp_path)
    aux = Path(env["CURIOSITY_DISPLAY_CHAIN_DEV"]) / "drm_dp_aux3"
    aux.chmod(0o644)
    aux.write_bytes(aux.read_bytes()[:0x3040])
    aux.chmod(0o444)
    snap = json.loads(_run(env, "--output", "DP-4", "--print").stdout)
    assert "0x305a" in snap["dpcd_errors"]
    assert snap["summary"]["hdmi_frl_trained_gbps"] == 40


# --- role wiring -------------------------------------------------------------


def _render(path: Path, output: str, **extra: str) -> str:
    return jinja2.Environment(undefined=jinja2.StrictUndefined).from_string(path.read_text()).render(
        workstation_minimal_desktop_display_guard={"output": output}, **extra
    )


def test_unit_runs_the_collector_for_the_pinned_output_as_a_sandboxed_oneshot() -> None:
    unit = _render(SERVICE, "DP-4")
    assert "ExecStart=/usr/local/sbin/curiosity-display-chain --output DP-4 --trigger timer\n" in unit
    hotplug = _render(SERVICE, "DP-4", display_chain_trigger="hotplug")
    assert "--output DP-4 --trigger hotplug\n" in hotplug
    for line in ("Type=oneshot", "StateDirectory=curiosity-display-chain", "ProtectSystem=strict",
                 "PrivateNetwork=yes", "NoNewPrivileges=yes", "SyslogIdentifier=curiosity-display-chain"):
        assert line in unit
    timer = TIMER.read_text()
    assert "OnUnitActiveSec=10min" in timer and "WantedBy=timers.target" in timer


def test_tasks_install_only_for_a_pinned_dp_output_and_remove_otherwise() -> None:
    tasks = yaml.safe_load(TASKS.read_text())
    install, remove = tasks
    assert "workstation_minimal_desktop_display_guard_enabled | bool" in install["when"]
    assert any("^(e)?DP-" in cond for cond in install["when"])
    assert "not (workstation_minimal_desktop_display_guard_enabled | bool)" in remove["when"]
    removed = remove["block"][-1]["loop"]
    assert "/usr/local/sbin/curiosity-display-chain" in removed
    assert "/etc/systemd/system/curiosity-display-chain.timer" in removed
    assert "/etc/systemd/system/curiosity-display-chain-hotplug.service" in removed
    rule = next(t for t in install["block"] if t["name"].startswith("Take a display chain snapshot"))
    content = rule["ansible.builtin.copy"]["content"]
    assert 'SUBSYSTEM=="drm"' in content and 'ENV{HOTPLUG}=="1"' in content
    assert "systemctl --no-block start curiosity-display-chain-hotplug.service" in content
    assert any(t["ansible.builtin.file"].get("path") == "/etc/udev/rules.d/90-curiosity-display-chain.rules"
               for t in remove["block"] if "ansible.builtin.file" in t)
    include = yaml.safe_load((ROLE / "tasks/minimal-desktop.yml").read_text())
    assert any(t.get("ansible.builtin.include_tasks", {}).get("file") == "display-chain-evidence.yml" for t in include)


def test_deskmeet_pins_a_dp_output_so_it_gets_the_collector() -> None:
    defaults = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
    guard = defaults["workstation_hardware_profiles"]["deskmeet-b760"]["display_guard"]
    assert guard["output"].startswith("DP-")
