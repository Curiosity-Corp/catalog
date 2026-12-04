"""curiosity-display-guard: the TV-wake path, rate limiting and the never-4K rules."""

import importlib.machinery
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import ModuleType

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
ROLE = ROOT / "roles/developer_workstation"
GUARD = ROLE / "files/minimal-desktop/curiosity-display-guard"
HELPER = ROLE / "files/minimal-desktop/curiosity-display-setup"
DEFAULTS = yaml.safe_load((ROLE / "defaults/main.yml").read_text())
TASKS = yaml.safe_load((ROLE / "tasks/minimal-desktop-display-setup.yml").read_text())


os.environ["CURIOSITY_LIB"] = str(ROLE / "files")


def _load() -> ModuleType:
    loader = importlib.machinery.SourceFileLoader("curiosity_display_guard", str(GUARD))
    spec = importlib.util.spec_from_loader("curiosity_display_guard", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["curiosity_display_guard"] = module
    loader.exec_module(module)
    return module


guard = _load()


class FakeX:
    """A tiny stand-in for X + the helper: records every command the guard runs."""

    def __init__(self, active: tuple[str, str] | None, listed_8k60: bool = True, recovers: bool = True) -> None:
        self.active = active  # (mode, rate) or None
        self.listed_8k60 = listed_8k60
        self.recovers = recovers
        self.calls: list[list[str]] = []

    def render(self) -> str:
        rates = "60.00 " if self.listed_8k60 else ""
        if self.active:
            mode, rate = self.active
            head = f"DP-4 connected primary {mode}+0+0 (normal left inverted right x axis y axis) 1872mm x 1053mm\n"
        else:
            head = "DP-4 connected (normal left inverted right x axis y axis)\n"
        lines = [head]
        marker = {"60": "60.00*", "30": "30.00*"}
        if self.active and self.active[0] == "7680x4320":
            lines.append(f"   7680x4320     {marker.get(self.active[1], '60.00')}   30.00\n" if self.listed_8k60
                         else "   7680x4320     30.00*\n")
        else:
            lines.append(f"   7680x4320     {rates}30.00\n")
        is_4k = bool(self.active and self.active[0] == "3840x2160")
        lines.append("   3840x2160     60.00*+\n" if is_4k else "   3840x2160     60.00 +\n")
        lines.append("DP-3 connected (normal left inverted right x axis y axis)\n   7680x4320     30.00\n")
        return "Screen 0: minimum 320 x 200, current 7680 x 4320, maximum 16384 x 16384\n" + "".join(lines)

    def run(self, cmd, cfg, timeout=60):
        self.calls.append(list(cmd))
        if cmd[0] == "xrandr" and cmd[1:] in ([], ["--query"], ["--current"]):
            return 0, self.render()
        if cmd[:2] == ["xrandr", "--output"] and "--off" in cmd:
            self.active = None
            return 0, ""
        if cmd[0] == guard.HELPER:
            if self.listed_8k60 and self.recovers:
                self.active = ("7680x4320", "60")
            return 0, ""
        if cmd[:2] == ["xrandr", "--output"] and "--mode" in cmd:
            if cmd[cmd.index("--mode") + 1] == "7680x4320" and self.listed_8k60 and self.recovers:
                self.active = ("7680x4320", "60")
            return 0, ""
        if cmd[:2] == ["xset", "q"]:
            return 0, "DPMS is Disabled"
        return 0, ""

    def offs(self) -> int:
        return len([c for c in self.calls if "--off" in c])

    def applied_modes(self) -> set[str]:
        modes = set()
        for call in self.calls:
            if "--mode" in call:
                modes.add(call[call.index("--mode") + 1])
        return modes


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("CURIOSITY_DISPLAY_GUARD_NOSLEEP", "1")
    monkeypatch.setattr(guard, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(guard, "SYSFS_DRM", str(tmp_path / "drm"))
    monkeypatch.setattr(guard, "DEBUGFS_DRI", str(tmp_path / "dri"))
    monkeypatch.setattr(guard, "DEV_DIR", str(tmp_path / "dev"))
    monkeypatch.setattr(guard, "KMSG", str(tmp_path / "kmsg"))
    monkeypatch.setattr(guard, "CONF_PATH", str(tmp_path / "display-guard.conf"))  # never the host's
    (tmp_path / "dev").mkdir()
    (tmp_path / "kmsg").write_text("")
    return tmp_path


def _cfg() -> "guard.Config":
    return guard.Config(output="DP-4", mode="7680x4320", rate=60.0, tv_host="")


def _kernel_connector(root: Path, link: bytes | None = bytes([0x77, 0x77, 0x01])) -> Path:
    conn = root / "drm/card2-DP-4"
    conn.mkdir(parents=True)
    (conn / "status").write_text("connected\n")
    (conn / "enabled").write_text("enabled\n")
    (conn / "dpms").write_text("On\n")
    (conn / "drm_dp_aux3").mkdir()
    if link is not None:
        aux = root / "dev/drm_dp_aux3"
        aux.write_bytes(b"\0" * 0x202 + link)
    return conn


def _retrain_node(root: Path) -> Path:
    node = root / "dri/0000:03:00.0/DP-4/i915_dp_force_link_retrain"
    node.parent.mkdir(parents=True)
    node.write_text("0")
    return node


# --- health ---------------------------------------------------------------------


def test_healthy_8k60_is_ok(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _kernel_connector(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    result = guard.assess(_cfg())
    assert result.ok, result.summary()
    assert result.facts["link"] == "locked"


def test_connected_but_mode_lost_is_broken(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _kernel_connector(env)
    monkeypatch.setattr(guard, "run", FakeX(None).run)
    assert guard.assess(_cfg()).problems == ["no-mode"]


def test_x_up_but_link_dead_is_broken(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # X says 8K60 is active; DisplayPort lane status says the link is gone.
    _kernel_connector(env, link=bytes([0x00, 0x00, 0x00]))
    monkeypatch.setattr(guard, "run", FakeX(("7680x4320", "60")).run)
    result = guard.assess(_cfg())
    assert "link-lost" in result.problems and not result.ok


def test_wrong_mode_and_other_output_are_broken(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(guard, "run", FakeX(("7680x4320", "30")).run)
    assert "wrong-rate" in guard.assess(_cfg()).problems
    monkeypatch.setattr(guard, "run", FakeX(("3840x2160", "60")).run)
    assert "wrong-mode" in guard.assess(_cfg()).problems


# --- the TV-wake repair path ----------------------------------------------------


def test_tv_wake_forces_link_retrain_and_reapplies_8k60_never_4k(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # After a TV wake everything LOOKS fine (the DP side stayed trained), and the
    # forced repair must still retrain the link and re-apply 7680x4320@60.
    _kernel_connector(env, link=None)  # no lane read: a wake still forces (catalog#195)
    node = _retrain_node(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    assert guard.repair(_cfg(), "tv-wake") == 0
    assert node.read_text() == "1"
    assert x.offs() == 1  # a real modeset: output off, then the helper re-applies
    assert [guard.HELPER] in x.calls
    assert x.applied_modes() <= {"7680x4320"}
    assert x.active == ("7680x4320", "60")


def test_hotplug_with_lost_mode_reapplies_8k60(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _kernel_connector(env)
    x = FakeX(None)
    monkeypatch.setattr(guard, "run", x.run)
    assert guard.repair(_cfg(), "hotplug") == 0
    assert x.active == ("7680x4320", "60")
    assert not any("3840x2160" in " ".join(c) for c in x.calls)


def test_a_healthy_hotplug_does_nothing(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Our own modesets raise hotplug uevents; they must not start another repair.
    _kernel_connector(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    assert guard.repair(_cfg(), "hotplug") == 0
    assert x.offs() == 0 and [guard.HELPER] not in x.calls


def test_hotplug_right_after_our_modeset_is_ignored(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    x = FakeX(None)
    monkeypatch.setattr(guard, "run", x.run)
    guard.STATE_DIR.mkdir(parents=True)
    guard.save_state({"last_modeset": time.time()})
    assert guard.repair(_cfg(), "hotplug") == 0
    assert x.calls == []


def test_mode_missing_never_turns_the_output_off_or_falls_back_to_4k(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The TV just woke and lists no 8K60 mode: do not blank it and never apply 4K.
    x = FakeX(("7680x4320", "30"), listed_8k60=False)
    monkeypatch.setattr(guard, "run", x.run)
    assert guard.repair(_cfg(), "tv-wake") == 1
    assert x.offs() == 0
    assert x.applied_modes() == set()
    assert not any("3840x2160" in " ".join(c) for c in x.calls)


def _x_without_the_pinned_output(cmds: list[list[str]]):
    """X answers, but only the DP-3 fallback is connected (deskmeet1, 2026-10-29)."""

    def run(cmd, cfg, timeout=60):
        cmds.append(list(cmd))
        if cmd[0] == "xrandr" and cmd[1:] in ([], ["--query"], ["--current"]):
            return 0, ("Screen 0: minimum 320 x 200, current 7680 x 4320, maximum 16384 x 16384\n"
                       "DP-3 connected primary 7680x4320+0+0 (normal left inverted right x axis y axis)\n"
                       "   7680x4320     30.00*+\n"
                       "DP-4 disconnected (normal left inverted right x axis y axis)\n")
        return 0, ""

    return run


@pytest.mark.parametrize("kernel", ["missing", "disconnected"])
def test_watchdog_does_not_probe_when_the_pinned_output_has_no_sink(
    env: Path, monkeypatch: pytest.MonkeyPatch, kernel: str
) -> None:
    """Crash loop 2026-10-29: the guard's full xrandr probe killed Xorg under the greeter."""
    if kernel == "disconnected":
        _kernel_connector(env).joinpath("status").write_text("disconnected\n")
    cmds: list[list[str]] = []
    monkeypatch.setattr(guard, "run", _x_without_the_pinned_output(cmds))
    guard.save_state({"disconnected_since": time.time() - 3600})  # grace long expired
    for _ in range(3):
        assert guard.repair(_cfg(), "watchdog") == 0
    assert ["xrandr"] not in cmds
    assert not any("--output" in c for c in cmds)


def test_watchdog_still_repairs_when_the_kernel_sees_the_sink_but_x_does_not(
    env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _kernel_connector(env)  # kernel: connected
    cmds: list[list[str]] = []
    monkeypatch.setattr(guard, "run", _x_without_the_pinned_output(cmds))
    guard.save_state({"disconnected_since": time.time() - 3600})
    guard.repair(_cfg(), "watchdog")
    assert ["xrandr"] in cmds


def test_a_wake_edge_is_not_skipped_with_the_pinned_output_missing(
    env: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(guard, "run", _x_without_the_pinned_output([]))
    guard.save_state({"disconnected_since": time.time() - 3600})
    guard.repair(_cfg(), "tv-wake")
    captured = capsys.readouterr()
    assert "no sink; not probing" not in captured.out + captured.err


# --- rate limiting: no modeset loops --------------------------------------------


def test_an_unrecoverable_output_is_modeset_a_bounded_number_of_times(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _kernel_connector(env)
    x = FakeX(None, recovers=False)
    monkeypatch.setattr(guard, "run", x.run)
    results = [guard.repair(_cfg(), "watchdog") for _ in range(40)]
    assert results[0] == 1
    assert set(results[1:]) <= {0, 2}  # coalesced into the min gap, or cooling down; never retried
    assert x.offs() <= guard.MAX_MODESETS_IN_WINDOW


def test_the_modeset_window_limit_holds_back_a_repair(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    x = FakeX(None)
    monkeypatch.setattr(guard, "run", x.run)
    guard.STATE_DIR.mkdir(parents=True)
    now = time.time()
    guard.save_state({"modesets": [now - 60] * guard.MAX_MODESETS_IN_WINDOW})
    assert guard.repair(_cfg(), "tv-wake") == 2
    assert x.offs() == 0


def test_the_last_nights_8k30_user_mode_loop_cannot_recur(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 2026-10-27 21:12-21:49: probes every 12.5 s. The guard never polls with a
    # probing call: its assessment reads X's cached state (`xrandr --current`),
    # and the probing steps (`xrandr`, `--query`) are part of the bounded ladder.
    _kernel_connector(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    for _ in range(50):
        guard.assess(_cfg())
    assert all(c == ["xrandr", "--current"] or c[:1] == ["xset"] for c in x.calls)


def test_routine_assess_reads_no_edid_over_ddc(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """catalog#194: an EDID read every 5 s into the TV's HDMI 2.1 converter, ~17,000 a day."""
    _kernel_connector(env)
    monkeypatch.setattr(guard, "run", FakeX(("7680x4320", "60")).run)

    def no_ddc(conn: str) -> bool:
        raise AssertionError("routine assess read the EDID over DDC")

    monkeypatch.setattr(guard, "edid_readable", no_ddc)
    assert guard.assess(_cfg()).ok


def test_concurrent_triggers_coalesce(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import fcntl

    x = FakeX(None)
    monkeypatch.setattr(guard, "run", x.run)
    guard.STATE_DIR.mkdir(parents=True)
    with open(guard.STATE_DIR / "lock", "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert guard.repair(_cfg(), "hotplug") == guard.BUSY
    assert x.calls == []


# --- a forced-off connector must never be left behind ---------------------------


def test_hotplug_restores_detect_even_if_the_modeset_stage_is_interrupted(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    conn = _kernel_connector(env)
    monkeypatch.setattr(guard, "run", FakeX(None).run)

    def killed(_seconds: float) -> None:
        raise SystemExit(143)  # SIGTERM while sleeping with the connector forced off

    monkeypatch.setattr(guard, "sleep", killed)
    with pytest.raises(SystemExit):
        guard.stage_hotplug(_cfg())
    assert (conn / "status").read_text() == "detect"
    assert not (guard.STATE_DIR / "forced-off").exists()


def test_an_oserror_on_the_detect_write_is_retried_and_logged_loudly(env: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    conn = _kernel_connector(env)
    monkeypatch.setattr(guard, "run", FakeX(None).run)
    real_write = Path.write_text
    failures = {"detect": 2}

    def flaky(self: Path, data: str, *args: object, **kwargs: object) -> int:
        if self.name == "status" and data == "detect" and failures["detect"] > 0:
            failures["detect"] -= 1
            raise OSError(5, "I/O error")
        return real_write(self, data, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", flaky)
    guard.stage_hotplug(_cfg())
    assert (conn / "status").read_text() == "detect"
    assert "CRITICAL: cannot restore connector status to detect" in capsys.readouterr().out


def test_a_permanently_failing_detect_write_is_logged_and_the_marker_kept(env: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _kernel_connector(env)
    monkeypatch.setattr(guard, "run", FakeX(None).run)
    real_write = Path.write_text

    def broken(self: Path, data: str, *args: object, **kwargs: object) -> int:
        if self.name == "status" and data == "detect":
            raise OSError(5, "I/O error")
        return real_write(self, data, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", broken)
    guard.stage_hotplug(_cfg())
    assert "CRITICAL: connector may stay forced off" in capsys.readouterr().out
    assert (guard.STATE_DIR / "forced-off").exists()  # the next tick heals it


def test_guard_start_restores_a_connector_left_forced_off(env: Path) -> None:
    conn = _kernel_connector(env)
    (conn / "status").write_text("off")  # a previous run was killed mid-hotplug
    assert guard.heal_forced_off(_cfg(), force_check=True) is True
    assert (conn / "status").read_text() == "detect"


def test_watchdog_tick_heals_when_our_marker_says_it_was_forced_off(env: Path) -> None:
    conn = _kernel_connector(env)
    (conn / "status").write_text("off")
    guard.STATE_DIR.mkdir(parents=True)
    (guard.STATE_DIR / "forced-off").write_text("1")
    assert guard.heal_forced_off(_cfg()) is True
    assert (conn / "status").read_text() == "detect"
    assert not (guard.STATE_DIR / "forced-off").exists()
    # A healthy, connected output with no marker is left alone.
    (conn / "status").write_text("connected")
    assert guard.heal_forced_off(_cfg(), force_check=True) is False
    assert (conn / "status").read_text() == "connected"


def test_hotplug_echo_of_our_own_probe_does_not_retrigger_a_repair(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 2026-10-28 22:14: every reprobe raised a drm uevent, which started the next
    # hotplug repair about every 12 s. Inside the quiet window they are deferred.
    _kernel_connector(env)
    x = FakeX(None)
    monkeypatch.setattr(guard, "run", x.run)
    assert guard.repair(_cfg(), "hotplug") == 0
    assert x.active == ("7680x4320", "60")
    x2 = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x2.run)
    for _ in range(10):
        assert guard.repair(_cfg(), "hotplug") == 0
    assert x2.calls == []
    assert guard.load_state().get("deferred_at")


def _open_quiet_window() -> None:
    now = time.time()
    guard.STATE_DIR.mkdir(parents=True, exist_ok=True)
    guard.save_state({"last_repair_end": now - 5, "last_modeset": now - 30})


def _window_closes() -> None:
    state = guard.load_state()
    state["last_repair_end"] = time.time() - guard.HOTPLUG_QUIET - 1
    guard.save_state(state)


def _run_one_watch_tick(monkeypatch: pytest.MonkeyPatch) -> None:
    class Stop(Exception):
        pass

    def stop(seconds: float) -> None:
        if seconds == 0.123:  # the watch loop's own end-of-tick sleep
            raise Stop

    monkeypatch.setattr(guard, "sleep", stop)
    monkeypatch.setattr(guard, "idle_ms", lambda: None)
    with pytest.raises(Stop):
        guard.watch(_cfg(), interval=0.123)


def test_a_hotplug_in_the_window_with_the_mode_wrong_at_the_end_repairs_exactly_once(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _kernel_connector(env)
    _open_quiet_window()
    x = FakeX(None)  # the TV changed mode / was replugged inside the window
    monkeypatch.setattr(guard, "run", x.run)
    assert guard.repair(_cfg(), "hotplug") == 0
    assert x.calls == []  # deferred, nothing touched yet
    _window_closes()
    _run_one_watch_tick(monkeypatch)
    assert x.active == ("7680x4320", "60")
    assert [guard.HELPER] in x.calls and x.calls.count([guard.HELPER]) == 1
    assert not any("3840x2160" in " ".join(c) for c in x.calls)
    # the deferred marker is spent: a second tick does not repair again
    before = len(x.calls)
    _run_one_watch_tick(monkeypatch)
    assert x.calls.count([guard.HELPER]) == 1
    assert not guard.load_state().get("deferred_at")
    assert len(x.calls) >= before


def test_a_hotplug_in_the_window_with_the_mode_correct_repairs_nothing_and_keeps_the_window_closed(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _kernel_connector(env)
    _open_quiet_window()
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    assert guard.repair(_cfg(), "hotplug") == 0
    _window_closes()
    closed_at = guard.load_state()["last_repair_end"]
    _run_one_watch_tick(monkeypatch)
    assert x.offs() == 0 and [guard.HELPER] not in x.calls
    assert guard.load_state()["last_repair_end"] == closed_at  # no new suppression window
    assert not guard.load_state().get("deferred_at")


# --- wake detection -------------------------------------------------------------


def _unanswered(d: "guard.WakeDetector", polls: int) -> list[str]:
    events: list[str] = []
    for _ in range(polls):
        events += d.feed("off", None, None, None)
    return events


def test_tv_power_edge_off_to_on_is_a_wake_and_startup_is_not() -> None:
    d = guard.WakeDetector()
    assert d.feed("on", None, None, None) == []  # already on at start
    assert _unanswered(d, d.UNREACHABLE_CONFIRM_SAMPLES) == []
    assert d.tv == "off"
    assert d.feed("on", None, None, None) == ["tv-wake"]
    assert d.feed("standby", None, None, None) == []  # the TV's own answer counts at once
    assert d.feed("on", None, None, None) == ["tv-wake"]
    assert d.feed("on", None, None, None) == []


def test_unanswered_polls_shorter_than_the_confirm_window_are_not_a_wake() -> None:
    """catalog#138: one missed Wi-Fi poll made a running TV look like it powered on,
    and the forced repair blanked a healthy 8K60 picture (2026-11-04, four times)."""
    d = guard.WakeDetector()
    d.feed("on", None, None, None)
    for _ in range(3):
        assert _unanswered(d, d.UNREACHABLE_CONFIRM_SAMPLES - 1) == []
        assert d.tv == "on"
        assert d.feed("on", None, None, None) == []
    assert d.tv_unanswered == 0


def test_an_unanswered_first_poll_is_not_a_known_off_state() -> None:
    d = guard.WakeDetector()
    assert d.feed("off", None, None, None) == []
    assert d.tv is None
    assert d.feed("on", None, None, None) == []


def test_a_short_api_gap_during_idle_does_not_reapply_on_return() -> None:
    d = guard.WakeDetector()
    d.feed("on", None, None, 400_000)
    _unanswered(d, 2)
    assert d.feed("on", None, None, 500) == []


def test_a_sink_returning_and_dpms_unblank_are_wakes() -> None:
    d = guard.WakeDetector()
    assert d.feed(None, "connected", "On", None) == []
    assert d.feed(None, "disconnected", "Off", None) == []
    assert sorted(d.feed(None, "connected", "On", None)) == ["dpms-on", "sink-return"]
    assert d.feed(None, "connected", "On", None) == []


def test_input_after_long_idle_reapplies_only_if_the_tv_could_have_slept() -> None:
    d = guard.WakeDetector()
    d.feed("on", None, None, 400_000)
    assert d.feed("on", None, None, 500) == []  # TV was on the whole time
    d = guard.WakeDetector()
    d.feed("on", None, None, 400_000)
    for _ in range(d.UNREACHABLE_CONFIRM_SAMPLES):
        d.feed("off", None, None, 410_000)
    events = d.feed("off", None, None, 500)
    assert events == ["idle-wake"]
    d = guard.WakeDetector()  # an unwatched TV could always have slept
    d.feed(None, None, None, 400_000)
    assert d.feed(None, None, None, 500) == ["idle-wake"]


def test_tv_power_test_seam(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seam = tmp_path / "tv"
    monkeypatch.setenv("CURIOSITY_DISPLAY_GUARD_TV_FILE", str(seam))
    seam.write_text("standby\n")
    assert guard.tv_power("203.0.113.9") == "standby"
    seam.write_text("on\n")
    assert guard.tv_power("203.0.113.9") == "on"


def test_guard_locates_the_tv_through_the_shared_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, str]] = []

    class Reply:
        def __enter__(self) -> "Reply":
            return self

        def __exit__(self, *exc: object) -> None:
            return None

        def read(self) -> bytes:
            return b'{"device": {"PowerState": "standby"}}'

    monkeypatch.setattr(guard.tvlocate, "resolve_tv_host", lambda host, mac: seen.append((host, mac)) or "192.168.1.5")
    monkeypatch.setattr(guard.urllib.request, "urlopen", lambda url, timeout: (seen.append((url, "")), Reply())[1])
    monkeypatch.delenv("CURIOSITY_DISPLAY_GUARD_TV_FILE", raising=False)
    assert guard.tv_power("192.168.1.250", "70:09:71:93:5a:20") == "standby"
    assert seen[0] == ("192.168.1.250", "70:09:71:93:5a:20")
    assert seen[1][0] == "http://192.168.1.5:8001/api/v2/"


def test_x_coming_up_triggers_one_startup_check() -> None:
    down = guard.Assessment(True, [], {"x": "unavailable"})
    up = guard.Assessment(False, ["no-mode"], {})
    assert guard.x_came_up(False, down) == (False, False)  # greeter/X not up yet
    assert guard.x_came_up(False, up) == (True, True)      # first answer after boot
    assert guard.x_came_up(True, up) == (True, False)      # steady state: no repeat
    assert guard.x_came_up(True, down) == (False, False)   # X died...
    assert guard.x_came_up(False, up) == (True, True)      # ...and came back: check again


def test_watch_queues_a_startup_repair_when_x_first_answers(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(guard, "KMSG", str(tmp_path / "no-kmsg"))
    calls: list[tuple[str, bool]] = []
    clock = [1000.0]
    monkeypatch.setattr(guard.time, "time", lambda: clock[0])
    monkeypatch.setattr(guard, "heal_forced_off", lambda *a, **k: False)
    monkeypatch.setattr(guard, "connector_dir", lambda output: None)
    monkeypatch.setattr(guard, "idle_ms", lambda: None)
    monkeypatch.setattr(guard, "assess", lambda cfg, deep=False: guard.Assessment(True, [], {}))

    def fake_repair(cfg: object, reason: str, force: bool = False) -> int:
        calls.append((reason, force))
        return 0

    def fake_sleep(seconds: float) -> None:
        clock[0] += 3
        if clock[0] > 1020:
            raise SystemExit(0)

    monkeypatch.setattr(guard, "repair", fake_repair)
    monkeypatch.setattr(guard, "sleep", fake_sleep)
    with pytest.raises(SystemExit):
        guard.watch(guard.Config(output="DP-4", mode="7680x4320", rate=60.0))
    assert calls == [("startup", False)]  # once, and not a forced modeset on a healthy boot


def test_startup_repair_runs_the_ladder_when_the_boot_came_up_broken(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(guard, "STATE_DIR", tmp_path)
    monkeypatch.setenv("CURIOSITY_DISPLAY_GUARD_NOSLEEP", "1")
    stages: list[str] = []
    verdicts = iter([guard.Assessment(False, ["no-mode"], {"target_listed": 1})])
    healthy = guard.Assessment(True, [], {"mode": "7680x4320@60"})
    monkeypatch.setattr(guard, "assess", lambda cfg, deep=False: next(verdicts, healthy))
    monkeypatch.setattr(guard, "LADDER", [("reprobe", lambda c: stages.append("reprobe"), False),
                                          ("reapply", lambda c: stages.append("reapply"), True)])
    assert guard.repair(guard.Config(output="DP-4", mode="7680x4320", rate=60.0), "startup") == 0
    assert stages == ["reprobe"]  # a plain (unforced) start: cheapest stage first, then verified


def test_profile_pins_the_tv_mac() -> None:
    pin = DEFAULTS["workstation_hardware_profiles"]["deskmeet-b760"]["display_guard"]
    assert pin["tv_mac"] == "70:09:71:93:5A:20" and pin["tv_host"] != "192.168.1.250"


# --- the shared helper never falls back to 4K -----------------------------------

PROP = "Screen 0: minimum 16 x 16, current 7680 x 4320, maximum 32767 x 32767\n"


def _run_helper(query: str, conf: str | None, outputs: str = "DP-4\nDP-3\n") -> list[str]:
    with tempfile.TemporaryDirectory(prefix="guard-helper-") as temp_dir:
        root = Path(temp_dir)
        (root / "bin").mkdir()
        (root / "query").write_text(query)
        fake = root / "bin/xrandr"
        fake.write_text(
            "#!/bin/sh\n"
            'if [ "$1" = "--query" ]; then cat "$FAKE_ROOT/query"; exit 0; fi\n'
            'printf "%s\\n" "$*" >>"$FAKE_ROOT/calls"\n'
        )
        fake.chmod(0o755)
        (root / "outputs").write_text(outputs)
        if conf is not None:
            (root / "guard.conf").write_text(conf)
        env = {
            "PATH": f"{root / 'bin'}:/usr/bin:/bin",
            "FAKE_ROOT": str(root),
            "CURIOSITY_DISPLAY_OUTPUTS": str(root / "outputs"),
            "CURIOSITY_DISPLAY_BROADCAST_RGB": str(root / "none"),
            "CURIOSITY_DISPLAY_GUARD_CONF": str(root / "guard.conf"),
            "CURIOSITY_DISPLAY_RETRY_SLEEP": "0",
        }
        result = subprocess.run(["sh", str(HELPER)], text=True, capture_output=True, env=env)
        assert result.returncode == 0, result.stderr
        calls = root / "calls"
        out = [l for l in (calls.read_text().splitlines() if calls.exists() else []) if l != ""]
        return out + [f"stderr: {result.stderr.strip()}"]


PIN = "output=DP-4\nmode=7680x4320\nrate=60\n"


def test_helper_applies_the_pinned_8k60_mode() -> None:
    query = PROP + (
        "DP-4 connected (normal left inverted right x axis y axis)\n"
        "   3840x2160     60.00 +\n   7680x4320     30.00    60.00\n"
        "DP-3 connected (normal left inverted right x axis y axis)\n   7680x4320     30.00\n"
    )
    calls = _run_helper(query, PIN)
    assert calls[0] == "--output DP-4 --mode 7680x4320 --rate 60.00 --primary --output DP-3 --off"


def test_helper_leaves_a_working_display_alone_when_the_pinned_mode_is_missing() -> None:
    query = PROP + (
        "DP-4 connected primary 3840x2160+0+0 (normal left inverted right x axis y axis)\n"
        "   3840x2160     60.00*+\n   7680x4320     30.00\n"
    )
    calls = _run_helper(query, PIN)
    assert calls[:-1] == []
    assert "pinned mode 7680x4320@60 is not listed" in calls[-1]


def test_helper_without_a_pin_keeps_its_old_behaviour() -> None:
    query = PROP + "DP-4 connected (normal left inverted right x axis y axis)\n   3840x2160     60.00 +\n"
    assert _run_helper(query, None)[0] == "--output DP-4 --mode 3840x2160 --rate 60.00 --primary"


# --- role wiring ----------------------------------------------------------------


def _task(name: str) -> dict:
    return next(t for t in TASKS if name in t.get("name", ""))


def test_scripts_are_executable_and_valid() -> None:
    assert GUARD.stat().st_mode & stat.S_IXUSR
    subprocess.run(["python3", "-m", "py_compile", str(GUARD)], check=True)
    subprocess.run(["sh", "-n", str(HELPER)], check=True)


def test_deskmeet_profile_pins_dp4_8k60_consistently_with_console_video() -> None:
    profile = DEFAULTS["workstation_hardware_profiles"]["deskmeet-b760"]
    pin = profile["display_guard"]
    assert profile["console_video"] == f"{pin['output']}:{pin['mode']}@{pin['rate']}"
    assert profile["display_outputs"][0] == pin["output"]
    assert pin["lane_count"] == 4 and pin["tv_host"]
    for name, other in DEFAULTS["workstation_hardware_profiles"].items():
        if name != "deskmeet-b760":
            assert "display_guard" not in other


def test_guard_files_units_and_triggers_are_installed() -> None:
    conf = _task("Pin the display output and mode")["ansible.builtin.copy"]
    assert "output={{ workstation_minimal_desktop_display_guard.output }}" in conf["content"]
    udev = _task("udev trigger")["ansible.builtin.copy"]["content"]
    assert 'ENV{HOTPLUG}=="1"' in udev and "curiosity-display-guard@hotplug.service" in udev
    sleep_hook = _task("resume hook")["ansible.builtin.copy"]
    assert sleep_hook["dest"] == "/usr/lib/systemd/system-sleep/curiosity-display-guard"
    assert "curiosity-display-guard@resume.service" in sleep_hook["content"]
    assert sleep_hook["mode"] == "0755" and "exit 0" in sleep_hook["content"]
    units = {i["name"]: i["content"] for i in _task("guard units")["ansible.builtin.copy"] and _task("guard units")["loop"]}
    assert "watch" in units["curiosity-display-guard.service"]
    assert "Restart=always" in units["curiosity-display-guard.service"]
    assert "repair --reason %i" in units["curiosity-display-guard@.service"]
    for task in TASKS:
        if "guard" in task.get("name", "").lower() and "Remove" not in task["name"] and "Validate" not in task["name"]:
            assert "workstation_minimal_desktop_display_guard_enabled" in str(task["when"])


def test_console_tuning_udev_cannot_amplify_a_probe_loop() -> None:
    # A systemd start limit used to bound a probe loop, but it did so by failing
    # the unit (start-limit-hit, deskmeet1 2026-11-03). The helper now bounds
    # it: a start within DEFAULT_DEBOUNCE_SECONDS of an apply is a cheap exit 0
    # that touches neither the font nor the framebuffer.
    text = (ROLE / "tasks/console-tuning.yml").read_text()
    assert "StartLimitIntervalSec=0" in text and "StartLimitBurst" not in text
    helper = (ROLE / "files/curiosity-console-tuning").read_text()
    assert "DEFAULT_DEBOUNCE_SECONDS = 10" in helper
    assert helper.index("recently_applied(args.stamp") < helper.index("apply_font(cfg, args.dry_run)")


# --- catalog#194: no dark intervals ----------------------------------------------
# A sink that renegotiates or comes back after a disconnect leaves X reading
# 7680x4320@60, connected and On while the TV can be dark (dm45s2, 2026-11-30
# 18:15Z and 18:30Z). The guard reads the kernel log for the sink's CEC
# re-registration, and its routine assess no longer re-probes the sink.
# BOOT_LINE_WARNING is what drm prints on every connector probe while the
# video=DP-4:7680x4320@60 boot argument fails validation: not a refused modeset.

BOOT_LINE_WARNING = ('i915 0000:03:00.0: [drm] User-defined mode not supported: "7680x4320": 60 2376000 '
           '7680 8232 8408 9000 4320 4336 4356 4400 0x60 0x5')
CEC = "rc rc0: DP-4 as /devices/pci0000:00/0000:00:01.0/0000:01:00.0/0000:02:01.0/0000:03:00.0/rc/rc0"


def _gpu(root: Path, pci: str = "0000:03:00.0") -> None:
    """card2/device points at the GPU's PCI device, as in sysfs."""
    target = root / "devices" / pci
    target.mkdir(parents=True)
    (root / "drm/card2").mkdir(parents=True, exist_ok=True)
    (root / "drm/card2/device").symlink_to(target)


def _kmsg_append(root: Path, message: str, seq: int = 1) -> None:
    with (root / "kmsg").open("a") as handle:
        handle.write(f"3,{seq},580877367000,-;{message}\n")


def test_only_the_cec_reregistration_on_the_pinned_output_is_a_kernel_event() -> None:
    cfg = _cfg()
    assert guard.kernel_events([CEC], cfg) == ["sink-wake"]
    assert guard.kernel_events([CEC.replace("DP-4", "DP-3")], cfg) == []
    assert guard.kernel_events(["i915 0000:03:00.0: [drm] GT0: HuC: authenticated"], cfg) == []
    # catalog#194: the boot-line validation warning is not a refused modeset,
    # whatever mode or rate it names, and least of all the pinned one.
    assert cfg.rate == 60.0 and '"7680x4320": 60' in BOOT_LINE_WARNING
    assert guard.kernel_events([BOOT_LINE_WARNING], cfg) == []
    assert guard.kernel_events([BOOT_LINE_WARNING.replace('": 60', '": 30')], cfg) == []


def test_the_kernel_log_follower_reads_only_new_records(tmp_path: Path) -> None:
    kmsg = tmp_path / "kmsg"
    kmsg.write_text(f"3,1,1,-;{BOOT_LINE_WARNING}\n")  # before the guard started: history, not news
    follower = guard.KernelLog(str(kmsg))
    assert follower.messages() == []
    with kmsg.open("a") as handle:
        handle.write(f"3,2,2,-;{BOOT_LINE_WARNING}\n SUBSYSTEM=drm\n6,3,3,-;{CEC}\n")
    assert follower.messages() == [BOOT_LINE_WARNING, CEC]
    assert follower.messages() == []


def test_a_missing_kernel_log_is_logged_once_and_not_fatal(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    follower = guard.KernelLog(str(tmp_path / "absent"))
    assert follower.messages() == [] and follower.messages() == []
    assert capsys.readouterr().out.count("cannot read the kernel log") == 1


class Clock:
    """Drives watch(): every sleep advances time; the loop's own sleep ends a tick."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, ticks: int, on_tick=None) -> None:
        self.now = 1_000_000.0
        self.tick = 0
        self.ticks = ticks
        self.on_tick = on_tick or (lambda tick: None)
        monkeypatch.setattr(guard.time, "time", lambda: self.now)
        monkeypatch.setattr(guard, "sleep", self.sleep)
        monkeypatch.setattr(guard, "idle_ms", lambda: None)

    def sleep(self, seconds: float) -> None:
        self.now += seconds
        if seconds == 5.0:  # the watch loop's interval
            self.tick += 1
            if self.tick >= self.ticks:
                raise SystemExit(0)
            self.on_tick(self.tick)


def _watch(cfg: "guard.Config | None" = None) -> None:
    with pytest.raises(SystemExit):
        guard.watch(cfg or _cfg(), interval=5.0)


def test_a_healthy_watch_loop_runs_no_probe_and_reads_no_edid(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Acceptance (d) of catalog#194: no `xrandr --query`, no DDC EDID read while healthy."""
    _kernel_connector(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    monkeypatch.setattr(guard, "edid_readable", lambda conn: (_ for _ in ()).throw(AssertionError("DDC read")))
    Clock(monkeypatch, ticks=60)
    _watch()
    xrandr = [c for c in x.calls if c[:1] == ["xrandr"]]
    assert xrandr and all(c == ["xrandr", "--current"] for c in xrandr), xrandr
    assert x.offs() == 0 and [guard.HELPER] not in x.calls


def test_the_boot_line_warning_on_every_probe_forces_no_reapply(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """catalog#194: with the pin at 7680x4320@60 and video=DP-4:7680x4320@60 on the
    kernel command line, drm prints the warning on every connector probe (here on
    every tick, for 10 minutes). A healthy picture gets zero forced re-applies."""
    _kernel_connector(env)
    node = _retrain_node(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    Clock(monkeypatch, ticks=120, on_tick=lambda t: _kmsg_append(env, BOOT_LINE_WARNING, seq=t))
    _watch(guard.Config(output="DP-4", mode="7680x4320", rate=60.0, tv_host=""))
    assert x.offs() == 0, x.calls
    assert [guard.HELPER] not in x.calls
    assert node.read_text() != "1"  # no link retrain either


def test_a_cec_reregistration_among_boot_line_warnings_is_one_reapply(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A hotplug probe prints the boot-line warning around the sink's CEC
    # re-registration; only the CEC line counts, once.
    _kernel_connector(env, link=None)  # no lane read: a wake still forces (catalog#195)
    _retrain_node(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    script = {2: BOOT_LINE_WARNING, 3: CEC, 4: BOOT_LINE_WARNING}
    Clock(monkeypatch, ticks=40, on_tick=lambda t: t in script and _kmsg_append(env, script[t], seq=t))
    _watch()
    assert x.offs() == 1, x.calls


def test_a_sink_that_returns_right_after_a_disconnect_gets_a_forced_reapply(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 18:15:56 the sink dropped, 18:16:08 it came back; X then read 8K60 and the
    # guard did nothing, so the TV stayed dark (catalog#194).
    conn = _kernel_connector(env)
    _retrain_node(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    status = {2: "disconnected\n", 4: "connected\n"}
    Clock(monkeypatch, ticks=40, on_tick=lambda t: t in status and (conn / "status").write_text(status[t]))
    _watch()
    assert x.offs() == 1, x.calls


def _x_disconnected(x: FakeX):
    def run(cmd, cfg, timeout=60):
        if cmd[0] == "xrandr" and cmd[1:] in ([], ["--query"], ["--current"]):
            x.calls.append(list(cmd))
            return 0, ("Screen 0: minimum 320 x 200, current 320 x 200, maximum 16384 x 16384\n"
                       "DP-4 disconnected (normal left inverted right x axis y axis)\n")
        return x.run(cmd, cfg, timeout)

    return run


def test_waiting_out_a_disconnect_does_not_open_the_quiet_window(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The no-op "waiting before acting" path wrote last_repair_end, so the sink's
    return was deferred and later assessed unforced (dm45s2, 2026-11-30 18:16Z)."""
    _kernel_connector(env, link=None)  # no lane read: a wake still forces (catalog#195)
    _retrain_node(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", _x_disconnected(x))
    assert guard.repair(_cfg(), "hotplug") == 0
    state = guard.load_state()
    assert "last_repair_end" not in state and state["disconnected_since"]
    assert x.offs() == 0
    # the sink is back and X reads 8K60: a forced re-apply, not a deferral
    monkeypatch.setattr(guard, "run", x.run)
    assert guard.repair(_cfg(), "hotplug") == 0
    assert x.offs() == 1
    assert "disconnected_since" not in guard.load_state()


def test_a_deferred_return_keeps_its_force(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A return inside the quiet window of a real repair is deferred, and the
    # deferred assess still re-applies because the disconnect is remembered.
    _kernel_connector(env, link=None)  # no lane read: a wake still forces (catalog#195)
    _retrain_node(env)
    _open_quiet_window()
    state = guard.load_state()
    state["disconnected_since"] = time.time() - 20
    guard.save_state(state)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    assert guard.repair(_cfg(), "hotplug") == 0
    assert x.calls == []
    _window_closes()
    assert guard.repair(_cfg(), "deferred") == 0
    assert x.offs() == 1


def test_a_repair_after_the_trigger_already_answered_it(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The udev hotplug run re-applied the mode after the sink came back; the watch
    # loop's own forced run for the same event must not blank the TV again.
    _kernel_connector(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    trigger = time.time() - 10
    guard.STATE_DIR.mkdir(parents=True)
    guard.save_state({"last_repair_end": trigger + 3, "last_modeset": trigger + 1})
    assert guard.repair(_cfg(), "sink-return", force=True, since=trigger) == 0
    assert x.calls == []


def test_one_tv_wake_is_one_forced_reapply(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # 2026-11-30 14:45:50: tv-wake and sink-wake each forced two repairs, four
    # blanks in 75 s on a picture that was already back.
    _kernel_connector(env, link=None)  # no lane read: a wake still forces (catalog#195)
    _retrain_node(env)
    tv = env / "tv"
    tv.write_text("standby\n")
    monkeypatch.setenv("CURIOSITY_DISPLAY_GUARD_TV_FILE", str(tv))
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)

    def on_tick(t: int) -> None:
        if t == 3:
            tv.write_text("on\n")
        if t == 4:
            _kmsg_append(env, CEC)

    Clock(monkeypatch, ticks=40, on_tick=on_tick)
    _watch()
    assert x.offs() == 1, x.calls


def test_a_wake_episode_is_one_forced_repair(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Acceptance (f) of catalog#194: a tv-wake plus sink-wake pair, each delivered
    twice within 60 s, is exactly one `output off`. The later edges are echoes of
    the same wake: assessed, not re-applied (19:46-19:47Z: three blanks of a good picture)."""
    _kernel_connector(env, link=None)  # no lane read: a wake still forces (catalog#195)
    _retrain_node(env)
    tv = env / "tv"
    tv.write_text("standby\n")
    monkeypatch.setenv("CURIOSITY_DISPLAY_GUARD_TV_FILE", str(tv))
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    script = {2: "on", 3: CEC, 6: "standby", 7: "on", 8: CEC}

    def on_tick(t: int) -> None:
        step = script.get(t)
        if step in ("on", "standby"):
            tv.write_text(step + "\n")
        elif step:
            _kmsg_append(env, step, seq=t)

    clock = Clock(monkeypatch, ticks=40, on_tick=on_tick)
    _watch()
    assert x.offs() == 1, x.calls
    del clock


def test_a_wake_edge_right_after_a_forced_repair_only_assesses(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _kernel_connector(env, link=None)  # no lane read: a wake still forces (catalog#195)
    _retrain_node(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    assert guard.repair(_cfg(), "tv-wake") == 0
    assert x.offs() == 1
    state = guard.load_state()
    state["last_modeset"] = time.time() - 30  # past the minimum gap, inside the quiet window
    guard.save_state(state)
    for reason in ("sink-wake", "tv-wake"):
        assert guard.repair(_cfg(), reason) == 0
    assert x.offs() == 1
    # ... but a sink that came back in the same window is a dark screen: it re-applies
    assert guard.repair(_cfg(), "sink-return") == 0
    assert x.offs() == 2


def test_an_echo_that_finds_the_picture_broken_still_repairs(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _kernel_connector(env)
    _retrain_node(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    guard.STATE_DIR.mkdir(parents=True)
    now = time.time()
    guard.save_state({"last_repair_end": now - 10, "last_modeset": now - 30})
    x.active = None  # the mode really is gone
    assert guard.repair(_cfg(), "tv-wake") == 0
    assert x.active == ("7680x4320", "60")


def test_deskmeet_pins_8k60_on_dp4() -> None:
    """catalog#194: 7680x4320@30 never trained through the DP-4 converter (the sink
    dropped hotplug every ~10 s, no picture); 8K60 with DSC holds. Pin and console agree."""
    profile = DEFAULTS["workstation_hardware_profiles"]["deskmeet-b760"]
    pin = profile["display_guard"]
    assert (pin["output"], pin["mode"], pin["rate"]) == ("DP-4", "7680x4320", 60)
    assert profile["console_video"] == "DP-4:7680x4320@60"


PIN30 = "output=DP-4\nmode=7680x4320\nrate=30\n"


def test_helper_applies_a_pinned_8k30_not_the_listed_8k60() -> None:
    query = PROP + (
        "DP-4 connected primary 7680x4320+0+0 (normal left inverted right x axis y axis)\n"
        "   3840x2160     60.00 +\n   7680x4320     60.00*   50.00    59.94    30.00\n"
    )
    calls = _run_helper(query, PIN30)
    assert calls[0] == "--output DP-4 --mode 7680x4320 --rate 30.00 --primary"


# --- catalog#194 part 2: a forced repair is not lost to the lock, and a sink that
# keeps dropping while the TV is on is a fault ---------------------------------------
# 2026-11-30 23:05-23:13Z: every sink-return forced repair met the unforced udev
# hotplug run holding the lock, was logged "coalesced" and dropped; ~15 were lost
# before one won. Meanwhile the sink dropped hotplug every ~10 s with the TV on
# and every assess still read ok.


def _hold_lock() -> "object":
    guard.STATE_DIR.mkdir(parents=True, exist_ok=True)
    handle = open(guard.STATE_DIR / "lock", "w")  # noqa: SIM115 - held across ticks
    guard.fcntl.flock(handle, guard.fcntl.LOCK_EX | guard.fcntl.LOCK_NB)
    return handle


def test_a_repair_that_meets_a_running_one_says_busy(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _kernel_connector(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    holder = _hold_lock()
    try:
        assert guard.repair(_cfg(), "sink-return", force=True) == guard.BUSY
    finally:
        holder.close()
    assert x.offs() == 0


def test_the_cli_keeps_exit_0_for_a_coalesced_udev_run(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The udev hotplug unit must not read "failed" because the watch loop's repair
    # held the lock.
    _kernel_connector(env)
    monkeypatch.setattr(guard, "run", FakeX(("7680x4320", "60")).run)
    monkeypatch.setattr(guard, "load_config", _cfg)
    monkeypatch.setattr(guard.signal, "signal", lambda *a: None)
    holder = _hold_lock()
    try:
        assert guard.main(["repair", "--reason", "hotplug"]) == 0
    finally:
        holder.close()


def test_a_forced_repair_that_meets_the_lock_runs_when_it_frees(
    env: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    conn = _kernel_connector(env, link=None)  # no lane read: a wake still forces (catalog#195)
    _retrain_node(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    held: dict[str, object] = {}

    def tick(t: int) -> None:
        if t == 8:
            (conn / "status").write_text("disconnected\n")
        if t == 9:
            (conn / "status").write_text("connected\n")  # sink-return: forced, due in 5 s
            held["lock"] = _hold_lock()  # the udev hotplug run takes the lock
        if t == 13:
            held.pop("lock").close()  # ... and finishes, verdict ok, no modeset

    Clock(monkeypatch, ticks=30, on_tick=tick)
    _watch()
    assert x.offs() == 1, x.calls
    out = capsys.readouterr().out
    assert "another repair is running" in out
    assert "kept pending" in out


def test_a_forced_repair_answered_by_the_lock_holder_is_not_repeated(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The holder was a real repair that ended after the trigger: it answered it.
    conn = _kernel_connector(env)
    _retrain_node(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    held: dict[str, object] = {}

    def tick(t: int) -> None:
        if t == 8:
            (conn / "status").write_text("disconnected\n")
        if t == 9:
            (conn / "status").write_text("connected\n")
            held["lock"] = _hold_lock()
        if t == 12:
            state = guard.load_state()
            state["last_repair_end"] = guard.time.time()
            guard.save_state(state)
            held.pop("lock").close()

    Clock(monkeypatch, ticks=30, on_tick=tick)
    _watch()
    assert x.offs() == 0, x.calls


def test_sink_flap_counts_a_sustained_run_of_returns_with_the_tv_on() -> None:
    flap = guard.SinkFlap()
    now = 1_000.0
    verdicts = []
    for i in range(12):  # a hotplug pair every ~10 s for two minutes
        verdicts.append(flap.feed(now + 10 * i, returned=True, tv_on=True))
    assert verdicts.count("fault") == 1
    assert verdicts.index("fault") == guard.SINK_FLAP_COUNT - 1
    assert flap.fault_since is not None
    # the sink holds again: the fault clears once the window has no returns
    assert flap.feed(now + 120 + guard.SINK_FLAP_WINDOW + 1, returned=False, tv_on=True) == "cleared"
    assert flap.fault_since is None


def test_sink_flap_ignores_the_tv_off_sparse_returns_and_double_reports() -> None:
    off = guard.SinkFlap()
    assert all(off.feed(1_000.0 + 10 * i, returned=True, tv_on=False) is None for i in range(20))
    sparse = guard.SinkFlap()  # 3-4 an hour is what 8K60 did on a good day
    assert all(sparse.feed(1_000.0 + 900 * i, returned=True, tv_on=True) is None for i in range(20))
    double = guard.SinkFlap()  # sysfs and X report the same return
    for i in range(guard.SINK_FLAP_COUNT - 1):
        assert double.feed(1_000.0 + 10 * i, returned=True, tv_on=True) is None
        assert double.feed(1_000.0 + 10 * i + 1, returned=True, tv_on=True) is None
    # a TV that goes off ends a fault
    on = guard.SinkFlap()
    for i in range(guard.SINK_FLAP_COUNT):
        on.feed(1_000.0 + 10 * i, returned=True, tv_on=True)
    assert on.fault_since is not None
    assert on.feed(1_100.0, returned=False, tv_on=False) == "cleared"


def test_a_flapping_sink_with_the_tv_on_is_a_fault_not_ok(
    env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    conn = _kernel_connector(env)
    _retrain_node(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    tv = tmp_path / "tv"
    tv.write_text("on\n")
    monkeypatch.setenv("CURIOSITY_DISPLAY_GUARD_TV_FILE", str(tv))
    # disconnected on odd ticks, connected on even ones: a return every 10 s
    Clock(monkeypatch, ticks=30, on_tick=lambda t: (conn / "status").write_text(
        "disconnected\n" if t % 2 else "connected\n"))
    _watch()
    out = capsys.readouterr().out
    assert out.count("FAULT: the sink is not locking") == 1, out
    assert guard.load_state().get("sink_not_locking_since")
    (conn / "status").write_text("connected\n")
    verdict = guard.verdict(_cfg())
    assert not verdict.ok and "sink-not-locking" in verdict.problems


def test_a_healthy_sink_with_the_tv_on_stays_ok(env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _kernel_connector(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    tv = tmp_path / "tv"
    tv.write_text("on\n")
    monkeypatch.setenv("CURIOSITY_DISPLAY_GUARD_TV_FILE", str(tv))
    Clock(monkeypatch, ticks=30)
    _watch()
    assert "sink_not_locking_since" not in guard.load_state()
    assert guard.verdict(_cfg()).ok


# --- catalog#195: the guard never acts on a stale config ----------------------------
# 2026-12-01 00:28:59Z the conf moved from rate 30 to 60 (catalog!301), but the
# running guard kept rate=30 until the play's end handler restarted it at 00:35:43Z,
# judged the new 8K60 picture wrong-rate and modeset 7 times: the owner's flickers.


def _conf(rate: str) -> str:
    return f"output=DP-4\nmode=7680x4320\nrate={rate}\nlane_count=4\ntv_host=\n"


def test_a_pin_change_under_a_running_watch_loop_is_followed_not_fought(
    env: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _kernel_connector(env)
    _retrain_node(env)
    conf = Path(guard.CONF_PATH)
    conf.write_text(_conf("30"))
    x = FakeX(("7680x4320", "30"))
    monkeypatch.setattr(guard, "run", x.run)

    def tick(t: int) -> None:
        if t == 6:
            conf.write_text(_conf("60"))  # the role writes the new pin ...
            x.active = ("7680x4320", "60")  # ... and the new pin is applied

    Clock(monkeypatch, ticks=60, on_tick=tick)
    _watch(guard.load_config(guard.CONF_PATH))
    assert x.offs() == 0, x.calls  # never a re-apply against the old pin or the new one
    out = capsys.readouterr().out
    assert "config changed on disk" in out
    assert "wrong-rate" not in out


def test_a_pin_change_with_the_old_mode_still_on_screen_applies_the_new_pin(
    env: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _kernel_connector(env)
    _retrain_node(env)
    conf = Path(guard.CONF_PATH)
    conf.write_text(_conf("60"))
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    Clock(monkeypatch, ticks=40, on_tick=lambda t: t == 6 and conf.write_text(_conf("30")))
    _watch(guard.load_config(guard.CONF_PATH))
    out = capsys.readouterr().out
    assert "old=DP-4:7680x4320@60 new=DP-4:7680x4320@30" in out
    after = out.split("config changed on disk", 1)[1]
    # judged against the new pin: 60 on screen is now the wrong rate, so it re-applies
    assert "BROKEN wrong-rate" in after and x.offs() >= 1
    before = out.split("config changed on disk", 1)[0]
    assert "wrong-rate" not in before and "output off" not in before


def test_an_invalid_config_stops_the_guard_instead_of_acting_on_the_old_one(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _kernel_connector(env)
    conf = Path(guard.CONF_PATH)
    conf.write_text(_conf("60"))
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    Clock(monkeypatch, ticks=40, on_tick=lambda t: t == 4 and conf.write_text("output=DP-4\n"))
    with pytest.raises(SystemExit) as stopped:
        guard.watch(guard.load_config(guard.CONF_PATH), interval=5.0)
    assert "must set output, mode and a numeric rate" in str(stopped.value)
    assert x.offs() == 0


def test_the_role_restarts_the_guard_in_the_same_run_when_its_files_change() -> None:
    """Not at the end of the play: the conf landed 7 minutes before the handler fired."""
    names = [task.get("name", "") for task in TASKS]
    guard_files = {
        "Install the shared TV locator module": "_display_guard_locate",
        "Install the display guard": "_display_guard_program",
        "Pin the display output and mode": "_display_guard_pin",
        "Install the display guard units": "_display_guard_units",
    }
    by_name = {task.get("name"): task for task in TASKS}
    for name, register in guard_files.items():
        task = by_name[name]
        assert task.get("register") == register, name
        assert "Restart the display guard" not in str(task.get("notify", "")), name
    enable = next(t for t in TASKS if str(t.get("name", "")).startswith("Enable the display guard"))
    assert names.index(enable["name"]) > max(names.index(n) for n in guard_files)
    state = enable["ansible.builtin.systemd"]["state"]
    assert "restarted" in state and "started" in state
    for register in guard_files.values():
        assert register in state, register
    handlers = yaml.safe_load((ROLE / "handlers/main.yml").read_text())
    assert "Restart the display guard" not in [h.get("name") for h in handlers]


# --- catalog#195: a sink return while the TV powers down is not a re-apply -----------
# 2026-12-01 00:49:13Z the udev hotplug run forced a retrain and re-apply on a sink
# return 45 s after the TV said standby; the TV was off 8 s later. A TV that is not
# on shows no picture to restore, and its tv-wake edge forces the re-apply anyway.


@pytest.mark.parametrize("power", ["standby", "off"])
def test_sink_drop_and_return_with_the_tv_not_on_gives_zero_modesets(
    env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], power: str
) -> None:
    conn = _kernel_connector(env)
    _retrain_node(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    tv = tmp_path / "tv"
    tv.write_text(f"{power}\n")
    monkeypatch.setenv("CURIOSITY_DISPLAY_GUARD_TV_FILE", str(tv))

    def tick(t: int) -> None:
        # the TV state is settled (an unanswered "off" needs 6 polls) before the sink drops
        if t in (12, 20):
            (conn / "status").write_text("disconnected\n")
        elif t in (14, 22):
            (conn / "status").write_text("connected\n")

    Clock(monkeypatch, ticks=40, on_tick=tick)
    _watch()
    assert x.offs() == 0, x.calls
    assert not any("--retrain" in " ".join(c) for c in x.calls)
    assert "not re-applying" in capsys.readouterr().out


@pytest.mark.parametrize("power", ["standby", "off"])
def test_the_hotplug_run_does_not_force_a_return_while_the_tv_is_not_on(
    env: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], power: str
) -> None:
    _kernel_connector(env)
    _retrain_node(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    guard.STATE_DIR.mkdir(parents=True)
    guard.save_state({"disconnected_since": time.time() - 20, "tv_power": power})
    assert guard.repair(_cfg(), "hotplug") == 0
    assert x.offs() == 0, x.calls
    assert "disconnected_since" not in guard.load_state()
    assert "sink returned while the TV is " + power in capsys.readouterr().out


def test_the_hotplug_run_still_forces_a_return_with_the_tv_on(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _kernel_connector(env, link=None)  # no lane read: a wake still forces (catalog#195)
    _retrain_node(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    guard.STATE_DIR.mkdir(parents=True)
    guard.save_state({"disconnected_since": time.time() - 20, "tv_power": "on"})
    assert guard.repair(_cfg(), "hotplug") == 0
    assert x.offs() == 1


def test_the_watch_loop_records_the_tv_power_for_the_hotplug_run(
    env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _kernel_connector(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    guard.STATE_DIR.mkdir(parents=True)
    guard.save_state({"tv_power": "standby"})  # left by an earlier run: not trusted
    tv = tmp_path / "tv"
    tv.write_text("on\n")
    monkeypatch.setenv("CURIOSITY_DISPLAY_GUARD_TV_FILE", str(tv))
    Clock(monkeypatch, ticks=10, on_tick=lambda t: t == 5 and tv.write_text("standby\n"))
    _watch()
    assert guard.load_state()["tv_power"] == "standby"


# --- catalog#195: a wake with a healthy picture path is not a re-apply ---------------
# 2026-12-01 02:42:50Z the TV came on, the guard assessed tv-wake verdict=ok
# link=locked mode=7680x4320@60, and still retrained and re-applied: an 11 s blank
# right after the CEO turned the TV on. A forced re-apply on wake needs evidence
# of no picture: the link not locked, a wrong mode, or the sink not locking.


def test_tv_off_to_on_with_verdict_ok_gives_zero_modesets(
    env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    conn = _kernel_connector(env)
    _retrain_node(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    tv = tmp_path / "tv"
    tv.write_text("standby\n")
    monkeypatch.setenv("CURIOSITY_DISPLAY_GUARD_TV_FILE", str(tv))

    def tick(t: int) -> None:
        if t == 10:  # the TV powers on; its sink drops and comes back with it
            tv.write_text("on\n")
            (conn / "status").write_text("disconnected\n")
        elif t == 11:
            (conn / "status").write_text("connected\n")

    Clock(monkeypatch, ticks=40, on_tick=tick)
    _watch()
    assert x.offs() == 0, x.calls
    assert not any("--retrain" in " ".join(c) for c in x.calls)
    assert "link locked; not re-applying" in capsys.readouterr().out


@pytest.mark.parametrize("reason", ["tv-wake", "sink-wake", "sink-return", "idle-wake", "resume"])
def test_a_wake_with_verdict_ok_and_a_locked_link_is_not_a_reapply(
    env: Path, monkeypatch: pytest.MonkeyPatch, reason: str
) -> None:
    _kernel_connector(env)
    node = _retrain_node(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    assert guard.repair(_cfg(), reason) == 0
    assert x.offs() == 0 and node.read_text() == "0"


def test_a_sink_return_after_a_disconnect_with_a_locked_link_is_not_a_reapply(
    env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _kernel_connector(env)
    _retrain_node(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    guard.STATE_DIR.mkdir(parents=True)
    guard.save_state({"disconnected_since": time.time() - 20, "tv_power": "on"})
    assert guard.repair(_cfg(), "hotplug") == 0
    assert x.offs() == 0
    assert "disconnected_since" not in guard.load_state()


def test_a_wake_with_the_link_lost_still_reapplies(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _kernel_connector(env, link=bytes([0x00, 0x00, 0x00]))
    _retrain_node(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    guard.repair(_cfg(), "tv-wake")
    assert x.offs() >= 1


def test_a_wake_with_the_link_state_unknown_still_reapplies(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _kernel_connector(env, link=None)
    _retrain_node(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    assert guard.repair(_cfg(), "tv-wake") == 0
    assert x.offs() == 1


def test_a_wake_while_the_sink_is_not_locking_still_reapplies(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _kernel_connector(env)
    _retrain_node(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    guard.STATE_DIR.mkdir(parents=True)
    guard.save_state({"sink_not_locking_since": time.time() - 60})
    assert guard.repair(_cfg(), "tv-wake") == 0
    assert x.offs() == 1


def test_a_manual_force_still_reapplies_a_healthy_output(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _kernel_connector(env)
    _retrain_node(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    assert guard.repair(_cfg(), "manual-force") == 0
    assert x.offs() == 1


# --- catalog#222: input with the TV asleep wakes the TV ------------------------------
# dm45s2 2026-12-01..04: after the 60-min DPMS blank the TV drops to standby or
# off, and nothing turned it back on when the CEO came back: input un-blanked X
# (dpms-on) but the TV stayed dark 20 to 379 minutes. Input while the TV is not
# on now sends Wake-on-LAN to the TV's MAC, rate-limited.

MAC = "70:09:71:93:5a:20"


def test_the_magic_packet_is_six_ff_then_sixteen_macs() -> None:
    packet = guard.magic_packet(MAC)
    assert packet == b"\xff" * 6 + bytes.fromhex("700971935a20") * 16


def test_wake_tv_test_seam_records_each_send(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seam = tmp_path / "wol"
    monkeypatch.setenv("CURIOSITY_DISPLAY_GUARD_WOL_FILE", str(seam))
    assert guard.wake_tv(MAC) is True
    assert seam.read_text().split() == [MAC]


def _wake_watch(env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, tv_state: str,
                idle: "list[int | None]", ticks: int = 30) -> list[str]:
    _kernel_connector(env)
    x = FakeX(("7680x4320", "60"))
    monkeypatch.setattr(guard, "run", x.run)
    tv = tmp_path / "tv"
    tv.write_text(tv_state + "\n")
    wol = tmp_path / "wol"
    monkeypatch.setenv("CURIOSITY_DISPLAY_GUARD_TV_FILE", str(tv))
    monkeypatch.setenv("CURIOSITY_DISPLAY_GUARD_WOL_FILE", str(wol))
    clock = Clock(monkeypatch, ticks=ticks)
    monkeypatch.setattr(guard, "idle_ms", lambda: idle[min(clock.tick, len(idle) - 1)])
    cfg = _cfg()
    cfg.tv_mac = MAC
    _watch(cfg)
    return wol.read_text().split() if wol.exists() else []


def test_input_while_the_tv_is_in_standby_sends_one_wake(
    env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Away an hour, then keys pressed for 30 s (six ticks of fresh input).
    idle = [3_600_000] * 4 + [500] * 6 + [60_000] * 20
    assert _wake_watch(env, tmp_path, monkeypatch, "standby", idle) == [MAC]


def test_input_with_the_tv_still_asleep_is_retried_after_the_gap(
    env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Someone keeps pressing keys for two minutes and the TV never answers.
    idle = [3_600_000] * 2 + [500] * 28
    sent = _wake_watch(env, tmp_path, monkeypatch, "standby", idle)
    assert 2 <= len(sent) <= 1 + (28 * 5) // guard.TV_WAKE_GAP


def test_no_wake_without_input(env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # The CEO turned the TV off and walked away: never turn it back on by itself.
    assert _wake_watch(env, tmp_path, monkeypatch, "standby", [3_600_000]) == []


def test_no_wake_with_the_tv_on(env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert _wake_watch(env, tmp_path, monkeypatch, "on", [500]) == []


def test_no_wake_without_a_tv_mac(env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _kernel_connector(env)
    monkeypatch.setattr(guard, "run", FakeX(("7680x4320", "60")).run)
    tv = tmp_path / "tv"
    tv.write_text("standby\n")
    wol = tmp_path / "wol"
    monkeypatch.setenv("CURIOSITY_DISPLAY_GUARD_TV_FILE", str(tv))
    monkeypatch.setenv("CURIOSITY_DISPLAY_GUARD_WOL_FILE", str(wol))
    Clock(monkeypatch, ticks=10)
    monkeypatch.setattr(guard, "idle_ms", lambda: 500)
    _watch()
    assert not wol.exists()


# --- catalog#222: a TV in standby is not a BROKEN picture -----------------------------
# 1122 of 1178 BROKEN verdicts on dm45s2 (Nov 28 - Dec 4) were output-disconnected
# with the TV in standby or off: the sink is asleep, not the link. The verdict
# names the TV state so the three-day check counts only real faults.


def test_a_lost_picture_is_broken_whatever_the_tv_api_says() -> None:
    # The CEO sees the TV on with no picture while its API reads standby:
    # the API reading is a logged fact, never a reason to soften BROKEN.
    result = guard.Assessment(ok=False, problems=["output-disconnected", "kernel-disconnected"], facts={})
    for tv in ("standby", "off", "on"):
        line = result.summary(tv=tv)
        assert line.startswith("BROKEN output-disconnected,kernel-disconnected")
        assert f"tv_api={tv}" in line
    assert result.summary() == "BROKEN output-disconnected,kernel-disconnected"


def test_a_wrong_mode_with_the_tv_asleep_is_still_broken() -> None:
    result = guard.Assessment(ok=False, problems=["output-disconnected", "wrong-mode"], facts={})
    assert result.summary(tv="standby").startswith("BROKEN ")


def test_wol_goes_to_the_tv_network_broadcast_and_the_tv() -> None:
    addrs = [{"ifname": "enp0s31f6", "addr_info": [{"local": "10.254.77.1", "prefixlen": 30}]},
             {"ifname": "wlp8s0", "addr_info": [{"local": "192.168.1.12", "prefixlen": 24}]}]
    assert guard.wol_targets("192.168.1.23", addrs) == ["255.255.255.255", "192.168.1.255", "192.168.1.23"]
    assert guard.wol_targets("", addrs) == ["255.255.255.255"]


def test_the_tv_power_line_carries_dpms_and_idle(
    env: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _kernel_connector(env)
    monkeypatch.setattr(guard, "run", FakeX(("7680x4320", "60")).run)
    tv = tmp_path / "tv"
    tv.write_text("on\n")
    monkeypatch.setenv("CURIOSITY_DISPLAY_GUARD_TV_FILE", str(tv))
    Clock(monkeypatch, ticks=6, on_tick=lambda t: t == 3 and tv.write_text("standby\n"))
    monkeypatch.setattr(guard, "idle_ms", lambda: 1234)
    _watch()
    lines = [line for line in capsys.readouterr().out.splitlines() if "tv power state=standby" in line]
    assert lines and "idle_ms=1234" in lines[0] and "dpms=" in lines[0]
