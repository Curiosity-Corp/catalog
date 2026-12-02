"""X socket bridge for apps in the PIA namespace (catalog#198, devices/overview#97).

The supervisor is imported and driven tick by tick against a temporary socket
directory, a fake /proc/net/unix and fake loginctl and socat executables, so the
tests prove what it starts, when it steps aside and which files it removes,
without an X server. The unit, tasks and handler are checked as text.
"""

import importlib.machinery
import importlib.util
import os
import stat
import sys
import time
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
ROLE = ROOT / "roles/developer_workstation"
BRIDGE = ROLE / "files/curiosity-x11-socket-bridge"
UNIT = ROLE / "templates/curiosity-x11-socket-bridge.service.j2"
TASKS = ROLE / "tasks/pia-tunnel.yml"

HEADER = "Num       RefCount Protocol Flags    Type St Inode Path\n"
ABSTRACT_LISTEN = "0000000000000000: 00000002 00000000 00010000 0001 01 18142 @/tmp/.X11-unix/X0\n"
FILE_LISTEN = "0000000000000000: 00000002 00000000 00010000 0001 01 18143 /tmp/.X11-unix/X0\n"
ABSTRACT_CONNECTED = "0000000000000000: 00000003 00000000 00000000 0001 03 552438859 @/tmp/.X11-unix/X0\n"


def _load():
    loader = importlib.machinery.SourceFileLoader("curiosity_x11_socket_bridge", str(BRIDGE))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = module
    loader.exec_module(module)
    return module


bridge = _load()

FAKE_SOCAT = """#!{python}
import os, signal, socket, sys, time
listen = sys.argv[1]
assert listen.startswith("UNIX-LISTEN:") and listen.endswith(",fork,mode=0600,unlink-close=0"), listen
assert sys.argv[2].startswith("ABSTRACT-CONNECT:/tmp/.X11-unix/X"), sys.argv[2]
path = listen[len("UNIX-LISTEN:"):].split(",")[0]
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(" ".join(sys.argv[1:]) + "\\n")
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.bind(path)
os.chmod(path, 0o600)
s.listen(1)
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # unlink-close=0: leave the file
while True:
    time.sleep(1)
"""

FAKE_LOGINCTL = """#!/bin/sh
if [ "$1" = list-sessions ]; then cat "$FAKE_SESSIONS"; exit 0; fi
if [ "$1" = show-session ]; then cat "$FAKE_SESSION_DIR/$2"; exit 0; fi
exit 1
"""


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    socat = bin_dir / "socat"
    socat.write_text(FAKE_SOCAT.format(python=sys.executable))
    socat.chmod(0o755)
    loginctl = bin_dir / "loginctl"
    loginctl.write_text(FAKE_LOGINCTL)
    loginctl.chmod(0o755)
    x11 = tmp_path / "x11"
    x11.mkdir()
    proc = tmp_path / "unix"
    proc.write_text(HEADER + ABSTRACT_LISTEN + FILE_LISTEN + ABSTRACT_CONNECTED)
    sessions = tmp_path / "sessions"
    session_dir = tmp_path / "session-props"
    session_dir.mkdir()
    log = tmp_path / "socat.log"
    log.write_text("")

    monkeypatch.setattr(bridge, "X11_DIR", x11)
    monkeypatch.setattr(bridge, "PROC_NET_UNIX", proc)
    monkeypatch.setattr(bridge, "SAFE_PATH", f"{bin_dir}:/usr/bin:/bin")
    # The fakes read their fixtures from the environment the supervisor hands down.
    real_run = bridge.subprocess.run
    real_popen = bridge.subprocess.Popen
    extra = {"FAKE_SESSIONS": str(sessions), "FAKE_SESSION_DIR": str(session_dir), "FAKE_LOG": str(log)}
    monkeypatch.setattr(bridge.subprocess, "run", lambda *a, env=None, **k: real_run(*a, env={**(env or {}), **extra}, **k))
    monkeypatch.setattr(bridge.subprocess, "Popen", lambda *a, env=None, **k: real_popen(*a, env={**(env or {}), **extra}, **k))

    def set_sessions(*entries: tuple[str, int, str, str, str]) -> None:
        sessions.write_text("".join(f"{sid} {uid} user seat0 1 user - no -\n" for sid, uid, *_ in entries))
        for sid, uid, display, kind, klass in entries:
            (session_dir / sid).write_text(f"User={uid}\nDisplay={display}\nType={kind}\nClass={klass}\n")

    set_sessions(("7", os.getuid(), ":0", "x11", "user"))

    class Host:
        pass

    h = Host()
    h.x11, h.proc, h.log, h.set_sessions = x11, proc, log, set_sessions
    supervisor = bridge.Supervisor()
    h.supervisor = supervisor
    yield h
    supervisor.stop_all("test teardown")


def test_only_listening_abstract_x_sockets_count() -> None:
    table = HEADER + ABSTRACT_CONNECTED + FILE_LISTEN + ABSTRACT_LISTEN.replace("X0", "X3")
    assert bridge.listening_abstract_displays(table) == {3}
    assert bridge.listening_abstract_displays(HEADER + ABSTRACT_CONNECTED + FILE_LISTEN) == set()
    assert bridge.listening_abstract_displays(HEADER + "garbage\n" + "0: 2 0 zz 1 1 1 @/tmp/.X11-unix/X1\n") == set()


def test_bridges_a_missing_socket_file_as_the_session_user_after_two_ticks(host) -> None:
    host.supervisor.tick()
    assert not (host.x11 / "X0").exists()  # one tick never races an X server that is starting
    host.supervisor.tick()
    info = (host.x11 / "X0").lstat()
    assert stat.S_ISSOCK(info.st_mode) and stat.S_IMODE(info.st_mode) == 0o600 and info.st_uid == os.getuid()
    assert host.log.read_text().split() == [
        f"UNIX-LISTEN:{host.x11 / 'X0'},fork,mode=0600,unlink-close=0",
        "ABSTRACT-CONNECT:/tmp/.X11-unix/X0",
    ]
    host.supervisor.tick()
    assert list(host.supervisor.bridges) == [0] and host.log.read_text().count("\n") == 1


def test_never_touches_a_path_that_exists(host) -> None:
    (host.x11 / "X0").write_text("")  # anything at the path, even a plain file
    for _ in range(3):
        host.supervisor.tick()
    assert host.supervisor.bridges == {} and host.log.read_text() == ""
    assert (host.x11 / "X0").read_text() == ""


def test_needs_one_logged_in_x11_user_on_that_display(host) -> None:
    for sessions in (
        [],
        [("7", os.getuid(), ":1", "x11", "user")],
        [("7", os.getuid(), ":0", "wayland", "user")],
        [("7", os.getuid(), ":0", "x11", "greeter")],
        [("7", os.getuid(), ":0", "x11", "user"), ("8", os.getuid() + 1, ":0", "x11", "user")],
    ):
        host.set_sessions(*sessions)
        for _ in range(3):
            host.supervisor.tick()
        assert host.supervisor.bridges == {}, sessions
    assert not (host.x11 / "X0").exists()


def test_steps_aside_without_deleting_when_the_x_server_binds_its_own_socket(host) -> None:
    host.supervisor.tick()
    host.supervisor.tick()
    process = host.supervisor.bridges[0].process
    (host.x11 / "X0").unlink()
    (host.x11 / "X0").write_text("the X server's")  # a new inode at the path
    host.supervisor.tick()
    assert host.supervisor.bridges == {}
    assert process.poll() is not None
    assert (host.x11 / "X0").read_text() == "the X server's"


def test_removes_its_file_when_the_x_server_stops(host) -> None:
    host.supervisor.tick()
    host.supervisor.tick()
    process = host.supervisor.bridges[0].process
    host.proc.write_text(HEADER + FILE_LISTEN)
    host.supervisor.tick()
    assert host.supervisor.bridges == {} and process.poll() is not None
    assert not (host.x11 / "X0").exists()


def test_a_bridge_that_dies_is_cleaned_up_and_started_again(host) -> None:
    host.supervisor.tick()
    host.supervisor.tick()
    process = host.supervisor.bridges[0].process
    process.kill()
    process.wait()
    host.supervisor.tick()  # cleaned up: its file removed
    assert host.supervisor.bridges == {} and not (host.x11 / "X0").exists()
    host.supervisor.tick()
    host.supervisor.tick()
    assert list(host.supervisor.bridges) == [0] and (host.x11 / "X0").exists()


def test_stop_all_removes_only_its_own_files(host) -> None:
    host.supervisor.tick()
    host.supervisor.tick()
    host.supervisor.stop_all("test")
    assert not (host.x11 / "X0").exists()


def test_script_is_executable_python_with_a_fixed_interpreter() -> None:
    text = BRIDGE.read_text()
    assert text.startswith("#!/usr/bin/python3\n") and BRIDGE.stat().st_mode & stat.S_IXUSR
    compile(text, str(BRIDGE), "exec")


def test_unit_runs_in_the_host_network_namespace_with_a_narrow_sandbox() -> None:
    text = UNIT.read_text()
    assert "ExecStart=/usr/local/sbin/curiosity-x11-socket-bridge\n" in text
    # Abstract sockets are per network namespace and the file must land in the real /tmp.
    assert "PrivateNetwork=yes" not in text and "PrivateTmp=yes" not in text
    assert "ReadWritePaths=/tmp/.X11-unix\n" in text and "ProtectSystem=strict\n" in text
    assert "RestrictAddressFamilies=AF_UNIX\n" in text
    assert "CapabilityBoundingSet=CAP_SETUID CAP_SETGID CAP_KILL CAP_FOWNER\n" in text
    assert "Restart=on-failure\n" in text and "WantedBy=multi-user.target\n" in text


def test_tasks_install_and_remove_the_bridge_with_the_tunnel() -> None:
    text = TASKS.read_text()
    install, _, remove = text.partition("Remove the PIA tunnel when no app is routed through it")
    assert "- socat\n" in install
    assert "dest: /usr/local/sbin/curiosity-x11-socket-bridge" in install
    assert "dest: /etc/systemd/system/curiosity-x11-socket-bridge.service" in install
    assert install.count("notify: Restart the X socket bridge") == 2
    assert "name: curiosity-x11-socket-bridge.service" in remove
    assert "'/usr/local/sbin/curiosity-x11-socket-bridge'," in remove
    assert "'/etc/systemd/system/curiosity-x11-socket-bridge.service'," in remove
    handlers = yaml.safe_load((ROLE / "handlers/main.yml").read_text())
    assert any(h["name"] == "Restart the X socket bridge" for h in handlers)
