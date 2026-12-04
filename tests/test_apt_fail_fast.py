"""CI apt fetches fail fast and name the unreachable archive host (catalog#197).

apt-get update exits 0 when every source fails, so a dead archive used to show
up later as a misleading "Unable to locate package", and a stalled fetch held a
job to its one-hour timeout. These tests pin the bounded fetch options, and run
the aide job's script against an apt stub to show that an unreachable archive
fails it at once and names the host.
"""

import os
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AIDE_SCRIPT = ROOT / "scripts/aide_config_check.sh"
QUICKSTART = ROOT / "scripts/debian_quickstart_run.sh"
VM_RUN = ROOT / "scripts/debian13_vm_run.sh"
PROBE_SOURCE = ROOT / "tools/catalog-tools/src/packages/apt.rs"

ERROR_MODE = "APT::Update::Error-Mode=any"
HTTP_TIMEOUT = "Acquire::http::Timeout=30"

# Stands in for apt-get. It records its arguments; for an update it behaves as
# apt does when the archive is unreachable (STUB_MODE=unreachable): the failed
# source is reported on stderr, and apt exits 100 only with Error-Mode=any.
# STUB_MODE=hang never returns from an update, so the deadline must stop it.
APT_STUB = """#!/bin/sh
printf '%s\\n' "$*" >> "$STUB_LOG"
case "$*" in
  *" update") ;;
  *) exit 0 ;;
esac
case "$STUB_MODE" in
  unreachable)
    printf '%s\\n' 'Err:1 https://security.ubuntu.com/ubuntu noble-security InRelease' '  Could not connect to security.ubuntu.com:443' >&2
    case "$*" in *Error-Mode=any*) exit 100 ;; esac
    exit 0 ;;
  hang) sleep 30 ;;
esac
exit 0
"""


def _run_aide(tmp_path: Path, mode: str, deadline: int | None = None):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    stub = bindir / "apt-get"
    stub.write_text(APT_STUB)
    stub.chmod(0o755)
    log = tmp_path / "argv.log"
    env = {
        **os.environ,
        "PATH": f"{bindir}{os.pathsep}{os.environ['PATH']}",
        "STUB_LOG": str(log),
        "STUB_MODE": mode,
        "AIDE_CHECK_WORK": str(tmp_path / "work"),
        "AIDE_CHECK_OUT": str(tmp_path / "out"),
    }
    if deadline is not None:
        env["AIDE_APT_DEADLINE"] = str(deadline)
    started = time.monotonic()
    result = subprocess.run(
        ["bash", str(AIDE_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    return result, log, time.monotonic() - started


def test_unreachable_archive_fails_the_job_naming_the_host(tmp_path: Path) -> None:
    result, _, _ = _run_aide(tmp_path, "unreachable")
    assert result.returncode != 0, result.stderr
    assert "archive host(s): security.ubuntu.com" in result.stderr, result.stderr
    assert "Unable to locate" not in result.stderr


def test_a_stalled_update_is_stopped_at_its_deadline(tmp_path: Path) -> None:
    result, _, elapsed = _run_aide(tmp_path, "hang", deadline=2)
    assert result.returncode != 0, result.stderr
    assert "stopped after 2s" in result.stderr, result.stderr
    assert elapsed < 60, f"the stalled update held the script for {elapsed:.0f}s"


def test_update_asks_apt_to_fail_on_a_failed_source_and_to_time_out(tmp_path: Path) -> None:
    _, log, _ = _run_aide(tmp_path, "ok")
    update = [line for line in log.read_text().splitlines() if line.endswith(" update")]
    assert update, log.read_text()
    assert ERROR_MODE in update[0], update[0]
    assert HTTP_TIMEOUT in update[0], update[0]


def test_the_other_apt_update_steps_use_the_same_bounds() -> None:
    for script in (QUICKSTART, VM_RUN):
        text = script.read_text()
        assert ERROR_MODE in text, f"{script.name} must set {ERROR_MODE}"
        assert HTTP_TIMEOUT in text, f"{script.name} must set {HTTP_TIMEOUT}"


def test_the_probe_bounds_its_update_and_names_the_host() -> None:
    text = PROBE_SOURCE.read_text()
    assert ERROR_MODE in text
    assert "Acquire::http::Timeout" in text
    assert "UPDATE_DEADLINE" in text
    assert "archive host:" in text
