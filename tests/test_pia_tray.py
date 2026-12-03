"""The PIA tray icon (curiosity-pia-tray), devices/overview#97.

GTK is not imported here: the logic the icon shows and runs is plain Python, and
the GTK part is read back on the workstation itself.
"""

from __future__ import annotations

import configparser
import importlib.machinery
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROLE = Path(__file__).resolve().parents[1] / "roles/developer_workstation"
TRAY = ROLE / "files/curiosity-pia-tray"
ICONS = ROLE / "files/pia-tray"


def _load():
    loader = importlib.machinery.SourceFileLoader("curiosity_pia_tray", str(TRAY))
    spec = importlib.util.spec_from_loader("curiosity_pia_tray", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


tray = _load()


def test_the_tray_only_calls_the_manager_through_sudo_rules_that_exist() -> None:
    sudoers = (ROLE / "templates/pia-tunnel-sudoers.j2").read_text()
    allowed = re.findall(r"/usr/local/sbin/curiosity-pia-tunnel ([^,\n]+)", sudoers)
    source = TRAY.read_text()
    calls = re.findall(r'run_tunnel\(([^)]*)\)', source) + re.findall(r'self\.act\([^,]+, ([^)]*)\)', source)
    used = {" ".join(re.findall(r'"([^"]+)"', call)) for call in calls} - {""}
    assert used == {"status --json", "regions", "resume", "pause", "set-region"}
    for args in used:
        assert args in allowed or f"{args} *" in allowed, args
    assert tray.tunnel_argv("pause") == ["sudo", "-n", "/usr/local/sbin/curiosity-pia-tunnel", "pause"]


def test_the_tray_never_starts_a_vpn_client_of_its_own() -> None:
    source = TRAY.read_text()
    for client in ("piactl", "pia-client", "wg-quick", "openvpn", "ip netns exec", "nmcli"):
        assert client not in source


def test_connected_state_shows_the_region_and_the_green_icon() -> None:
    report = {"connected": True, "paused": False, "region": "ca_montreal", "region_name": "CA Montreal",
              "server_ip": "198.51.100.7", "reason": "handshake 20s ago"}
    stem, line, tooltip = tray.describe(report)
    assert stem == "curiosity-pia-connected" and line == "Connected: CA Montreal"
    assert "CA Montreal" in tooltip and "198.51.100.7" in tooltip


def test_switched_off_and_failed_states_show_the_grey_icon_and_why() -> None:
    stem, line, _ = tray.describe({"connected": False, "paused": True, "reason": "switched off by the user"})
    assert stem == "curiosity-pia-disconnected" and "switched off" in line
    stem, line, tooltip = tray.describe({"connected": False, "paused": False, "reason": "no WireGuard handshake on wgpia"})
    assert stem == "curiosity-pia-disconnected" and line == "Disconnected" and "handshake" in tooltip


def test_an_unreadable_answer_becomes_a_disconnected_state_with_the_error() -> None:
    report = tray.parse_status(1, "", "sudo: a password is required\n")
    assert report["connected"] is False and report["reason"] == "sudo: a password is required"
    report = tray.parse_status(1, "not json", "curiosity-pia-tunnel: error: configuration x is missing\n")
    assert report["reason"] == "configuration x is missing"
    good = json.dumps({"connected": True, "paused": False, "reason": "ok"})
    assert tray.parse_status(0, good, "")["connected"] is True


def test_a_hanging_manager_is_reported_not_waited_for_forever(monkeypatch: pytest.MonkeyPatch) -> None:
    def hang(*_args, **kwargs):
        raise subprocess.TimeoutExpired(cmd="sudo", timeout=kwargs["timeout"])

    monkeypatch.setattr(tray.subprocess, "run", hang)
    code, _out, err = tray.run_tunnel("status", "--json", timeout=3)
    assert code == 124 and "3s" in err


def test_one_instance_per_user_and_a_second_start_wakes_the_first(tmp_path: Path) -> None:
    lock = tmp_path / "tray.lock"
    child = subprocess.Popen(
        [sys.executable, "-I", "-c",
         "import importlib.machinery, signal, sys, time\n"
         f"m = importlib.machinery.SourceFileLoader('t', {str(TRAY)!r}).load_module()\n"
         f"fd = m.claim_instance(__import__('pathlib').Path({str(lock)!r}))\n"
         # os.write in the handler: a print could re-enter the one below (catalog CI flake).
         "signal.signal(signal.SIGUSR1, lambda *_: (__import__('os').write(1, b'woken\\n'), __import__('os')._exit(0)))\n"
         "print('held' if fd is not None else 'free', flush=True)\n"
         "time.sleep(30)\n"],
        stdout=subprocess.PIPE, text=True,
    )
    try:
        assert child.stdout.readline().strip() == "held"
        assert tray.claim_instance(lock) is None
        assert tray.wake_running(lock) is True
        assert child.stdout.readline().strip() == "woken"
        child.wait(timeout=10)
        fd = tray.claim_instance(lock)
        assert fd is not None and lock.read_text().strip() == str(os.getpid())
        os.close(fd)
    finally:
        child.kill()


def test_a_stale_lock_file_does_not_signal_anyone(tmp_path: Path) -> None:
    lock = tmp_path / "tray.lock"
    lock.write_text("not a pid\n")
    assert tray.wake_running(lock) is False


def test_without_the_sudo_rule_the_autostart_exits_quietly(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(tray, "allowed", lambda: False)
    monkeypatch.setattr(tray, "notify", lambda *args: sent.append(args))
    assert tray.main(["--autostart"]) == 0 and sent == []
    assert tray.main([]) == 0 and sent and "may not control" in sent[0][1]


def _desktop(path: Path) -> configparser.SectionProxy:
    parser = configparser.ConfigParser(interpolation=None)
    parser.optionxform = str
    parser.read_string(path.read_text())
    return parser["Desktop Entry"]


def test_the_menu_entry_and_the_autostart_entry_start_the_tray() -> None:
    entry = _desktop(ICONS / "curiosity-pia-vpn.desktop")
    assert entry["Name"] == "PIA VPN" and entry["Exec"] == "/usr/local/bin/curiosity-pia-tray"
    assert entry["Icon"] == "/usr/local/share/curiosity/pia-tray/curiosity-pia-connected.svg"
    assert "NoDisplay" not in entry and entry["Type"] == "Application"
    autostart = _desktop(ICONS / "curiosity-pia-tray-autostart.desktop")
    assert autostart["Exec"] == "/usr/local/bin/curiosity-pia-tray --autostart" and autostart["NoDisplay"] == "true"


def test_every_icon_the_tray_names_ships_as_valid_svg() -> None:
    import xml.etree.ElementTree as ET

    for state in ({"connected": True}, {"connected": False}):
        stem, _line, _tip = tray.describe(state)
        svg = ICONS / f"{stem}.svg"
        assert ET.parse(svg).getroot().tag.endswith("svg")


def test_the_tasks_install_and_remove_every_tray_file() -> None:
    tasks = (ROLE / "tasks/pia-tunnel.yml").read_text()
    yaml.safe_load(tasks)
    for path in (
        "/usr/local/bin/curiosity-pia-tray",
        "/usr/local/share/curiosity/pia-tray",
        "/usr/local/share/applications/curiosity-pia-vpn.desktop",
        "/etc/xdg/autostart/curiosity-pia-tray.desktop",
    ):
        assert tasks.count(path) >= 2, f"{path} is installed and removed"
    for name in os.listdir(ICONS):
        assert name in tasks
    assert "python3-gi" in tasks and "gir1.2-gtk-3.0" in tasks


def test_the_tray_script_is_executable_python() -> None:
    assert TRAY.read_text().startswith("#!/usr/bin/python3\n")
    compile(TRAY.read_text(), str(TRAY), "exec")
