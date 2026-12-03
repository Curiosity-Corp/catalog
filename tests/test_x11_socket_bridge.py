"""X socket bridge for apps in the PIA namespace (catalog#198, devices/overview#97).

The supervisor is imported and driven tick by tick against a temporary socket
directory, a fake /proc/net/unix and a fake loginctl, and it starts its real
relay, so the tests prove what it starts, when it steps aside and which files
it removes without an X server. A fake X server on its own abstract name proves
the relay carries bytes and passed file descriptors both ways (the GPU path that
socat broke, devices/overview#97). The unit, tasks and handler are checked as text.
"""

import array
import importlib.machinery
import importlib.util
import os
import socket
import stat
import sys
import tempfile
import threading
import uuid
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

FAKE_LOGINCTL = """#!/bin/sh
if [ "$1" = list-sessions ]; then cat "$FAKE_SESSIONS"; exit 0; fi
if [ "$1" = show-session ]; then cat "$FAKE_SESSION_DIR/$2"; exit 0; fi
exit 1
"""


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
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

    monkeypatch.setattr(bridge, "X11_DIR", x11)
    monkeypatch.setattr(bridge, "PROC_NET_UNIX", proc)
    monkeypatch.setattr(bridge, "ABSTRACT_DIR", f"/curiosity-x11-test-{uuid.uuid4().hex}")
    monkeypatch.setattr(bridge, "SAFE_PATH", f"{bin_dir}:/usr/bin:/bin")
    # The fakes read their fixtures from the environment the supervisor hands down.
    real_run = bridge.subprocess.run
    real_popen = bridge.subprocess.Popen
    extra = {"FAKE_SESSIONS": str(sessions), "FAKE_SESSION_DIR": str(session_dir)}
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
    h.x11, h.proc, h.set_sessions = x11, proc, set_sessions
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
    process = host.supervisor.bridges[0].process
    assert process.args[-3:] == ["--relay", str(host.x11 / "X0"), f"{bridge.ABSTRACT_DIR}/X0"]
    host.supervisor.tick()
    assert list(host.supervisor.bridges) == [0] and host.supervisor.bridges[0].process is process


def test_never_touches_a_path_that_exists(host) -> None:
    (host.x11 / "X0").write_text("")  # anything at the path, even a plain file
    for _ in range(3):
        host.supervisor.tick()
    assert host.supervisor.bridges == {}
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


def _fds(ancillary) -> list[int]:
    fds: list[int] = []
    for level, kind, data in ancillary:
        if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
            fds.extend(array.array("i", data[: len(data) - len(data) % 4]))
    return fds


def _recv_exact(sock: socket.socket, size: int) -> tuple[bytes, list[int]]:
    data, fds = b"", []
    while len(data) < size:
        chunk, ancillary, _, _ = sock.recvmsg(size - len(data), socket.CMSG_SPACE(16 * 4))
        assert chunk, "connection closed early"
        data += chunk
        fds += _fds(ancillary)
    return data, fds


def test_the_relay_carries_bytes_and_file_descriptors_both_ways(host) -> None:
    """DRI3, Present and MIT-SHM pass descriptors over the X connection; a byte-only
    relay drops them and GPU clients draw a blank window (devices/overview#97)."""
    x_server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    x_server.bind(f"\0{bridge.ABSTRACT_DIR}/X0")
    x_server.listen(1)
    big = os.urandom(3 * 1024 * 1024)  # more than one relay chunk
    seen: dict[str, object] = {}

    def fake_x_server() -> None:
        conn, _ = x_server.accept()
        with conn:
            data, fds = _recv_exact(conn, 4)
            seen["request"], seen["inode"] = data, os.fstat(fds[0]).st_ino
            for fd in fds:
                os.close(fd)
            seen["big"] = _recv_exact(conn, len(big))[0] == big
            with tempfile.TemporaryFile() as reply_file:
                reply_file.write(b"from the server")
                reply_file.flush()
                conn.sendmsg([b"pong"], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [reply_file.fileno()]))])
                seen["reply_inode"] = os.fstat(reply_file.fileno()).st_ino
                conn.sendall(big)
                conn.recv(1)  # hold the file open until the client has read the reply

    server_thread = threading.Thread(target=fake_x_server, daemon=True)
    server_thread.start()
    host.supervisor.tick()
    host.supervisor.tick()
    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    client.settimeout(20)
    client.connect(str(host.x11 / "X0"))
    with tempfile.TemporaryFile() as request_file, client:
        client.sendmsg([b"ping"], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [request_file.fileno()]))])
        client.sendall(big)
        data, fds = _recv_exact(client, 4)
        assert data == b"pong" and len(fds) == 1
        os.lseek(fds[0], 0, os.SEEK_SET)
        assert os.read(fds[0], 64) == b"from the server"
        reply_inode = os.fstat(fds[0]).st_ino
        os.close(fds[0])
        assert _recv_exact(client, len(big))[0] == big
        client.sendall(b"x")
        server_thread.join(10)
        assert seen["request"] == b"ping" and seen["inode"] == os.fstat(request_file.fileno()).st_ino
        assert seen["big"] is True and seen["reply_inode"] == reply_inode
    x_server.close()


def test_the_relay_closes_the_client_when_the_x_server_is_gone(host) -> None:
    host.supervisor.tick()
    host.supervisor.tick()
    client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    client.settimeout(10)
    client.connect(str(host.x11 / "X0"))  # nothing listens on the abstract name
    assert client.recv(1) == b""
    client.close()
    assert host.supervisor.bridges[0].process.poll() is None  # the relay itself keeps serving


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
    assert "socat" not in text  # a byte-only relay drops the descriptors GPU clients pass
    assert "dest: /usr/local/sbin/curiosity-x11-socket-bridge" in install
    assert "dest: /etc/systemd/system/curiosity-x11-socket-bridge.service" in install
    assert install.count("notify: Restart the X socket bridge") == 2
    assert "name: curiosity-x11-socket-bridge.service" in remove
    assert "'/usr/local/sbin/curiosity-x11-socket-bridge'," in remove
    assert "'/etc/systemd/system/curiosity-x11-socket-bridge.service'," in remove
    handlers = yaml.safe_load((ROLE / "handlers/main.yml").read_text())
    assert any(h["name"] == "Restart the X socket bridge" for h in handlers)
