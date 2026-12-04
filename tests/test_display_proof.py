"""curiosity-display-proof: the model-free picture-dropout proof (catalog#222).

A dropout is a lost picture while the screen is meant to be showing one
(DPMS On): a BROKEN guard verdict, a guard repair that switched the output off,
or a collector sample with the DP link down. A TV power reading never excuses
one: the TV reports standby while its screen is on and losing picture.
"""

from __future__ import annotations

import datetime as dt
import importlib.machinery
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
ROLE = ROOT / "roles/developer_workstation"
SCRIPT = ROLE / "files/curiosity-display-proof"
TASKS = ROLE / "tasks/display-proof.yml"
SERVICE = ROLE / "templates/curiosity-display-proof.service.j2"
TIMER = ROLE / "templates/curiosity-display-proof.timer.j2"

TZ = dt.timezone(dt.timedelta(hours=-5))


def _load() -> ModuleType:
    loader = importlib.machinery.SourceFileLoader("curiosity_display_proof", str(SCRIPT))
    spec = importlib.util.spec_from_loader("curiosity_display_proof", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = module  # dataclasses resolve annotations through sys.modules
    loader.exec_module(module)
    return module


proof = _load()


def g(ts: str, msg: str) -> str:
    return f"{ts} dm45s2 curiosity-display-guard[1]: curiosity-display-guard: {msg}"


OK_ON = "assessed reason=hotplug forced=False verdict=ok dpms=On enabled=enabled link=locked mode=3840x2160@60"
OK_OFF = "assessed reason=hotplug forced=False verdict=ok dpms=Off enabled=enabled mode=3840x2160@60"
BROKEN = "assessed reason=hotplug forced=False verdict=BROKEN output-disconnected x=disconnected"


def test_a_broken_verdict_with_the_screen_on_is_a_dropout() -> None:
    lines = [g("2026-12-05T09:00:00-05:00", "watching output=DP-4"),
             g("2026-12-05T09:00:05-05:00", OK_ON),
             g("2026-12-05T10:00:00-05:00", BROKEN)]
    events = proof.dropouts(proof.parse_guard(lines), [])
    assert [e.when.isoformat() for e in events] == ["2026-12-05T10:00:00-05:00"]


def test_the_tv_api_reading_never_excuses_a_dropout() -> None:
    lines = [g("2026-12-05T09:00:05-05:00", OK_ON),
             g("2026-12-05T09:30:00-05:00", "tv power state=standby previous=on"),
             g("2026-12-05T10:00:00-05:00", BROKEN + " tv_api=standby"),
             g("2026-12-05T11:00:00-05:00", "assessed reason=hotplug verdict=tv-standby output-disconnected")]
    assert len(proof.dropouts(proof.parse_guard(lines), [])) == 2


def test_a_drop_with_the_screen_blanked_is_planned_not_a_dropout() -> None:
    lines = [g("2026-12-05T09:00:05-05:00", OK_OFF),
             g("2026-12-05T10:00:00-05:00", BROKEN)]
    assert proof.dropouts(proof.parse_guard(lines), []) == []


def test_a_guard_output_off_is_a_dropout_it_caused() -> None:
    lines = [g("2026-12-05T09:00:05-05:00", OK_ON),
             g("2026-12-05T10:00:00-05:00", "stage reapply: output off rc=0 detail=")]
    events = proof.dropouts(proof.parse_guard(lines), [])
    assert len(events) == 1 and events[0].kind == "guard-output-off"


def test_a_collector_sample_with_the_link_down_is_a_dropout() -> None:
    lines = [g("2026-12-05T09:00:05-05:00", OK_ON)]
    records = [{"time": "2026-12-05T15:00:00Z", "status": "connected", "summary": {"lane_lock": "LLLL"}},
               {"time": "2026-12-05T16:00:00Z", "status": "disconnected", "summary": {}},
               {"time": "2026-12-05T17:00:00Z", "status": "connected", "summary": {"lane_lock": "cccc"}}]
    events = proof.dropouts(proof.parse_guard(lines), records)
    assert [e.kind for e in events] == ["link-down", "link-down"]


def test_a_burst_counts_as_one_episode() -> None:
    lines = [g("2026-12-05T09:00:05-05:00", OK_ON)]
    lines += [g(f"2026-12-05T10:00:{s:02d}-05:00", BROKEN) for s in (0, 12, 24, 36, 48)]
    lines += [g("2026-12-05T11:00:00-05:00", BROKEN)]
    assert len(proof.episodes(proof.dropouts(proof.parse_guard(lines), []))) == 2


def test_three_clean_covered_days_pass() -> None:
    lines = [g("2026-12-04T23:00:00-05:00", "watching output=DP-4"), g("2026-12-04T23:00:05-05:00", OK_ON)]
    result = proof.verdict(proof.parse_guard(lines), [], today=dt.date(2026, 12, 8), tz=TZ, need=3)
    assert result["pass"] is True
    assert [d["day"] for d in result["days"]] == ["2026-12-05", "2026-12-06", "2026-12-07"]


def test_a_day_before_the_journal_starts_is_not_counted_clean() -> None:
    lines = [g("2026-12-06T12:00:00-05:00", OK_ON)]
    result = proof.verdict(proof.parse_guard(lines), [], today=dt.date(2026, 12, 8), tz=TZ, need=3)
    assert result["pass"] is False
    assert result["days"][0]["covered"] is False


def test_one_dropout_fails_the_run() -> None:
    lines = [g("2026-12-04T23:00:05-05:00", OK_ON), g("2026-12-06T14:00:00-05:00", BROKEN)]
    result = proof.verdict(proof.parse_guard(lines), [], today=dt.date(2026, 12, 8), tz=TZ, need=3)
    assert result["pass"] is False
    assert [d["dropouts"] for d in result["days"]] == [0, 1, 0]


def test_no_credential_writes_the_verdict_and_says_not_posted(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    result = {"pass": False, "need": 3, "days": [{"day": "2026-12-07", "dropouts": 2, "covered": True, "episodes": []}]}
    posted = proof.post(result, token_file=tmp_path / "absent", project="Curiosity-Corp/catalog", issue=222,
                        api="https://git.example.org/api/v4")
    assert posted is False
    assert "not posted: credential absent" in capsys.readouterr().out


def test_the_note_names_dropouts_and_never_tv_power() -> None:
    result = {"pass": False, "need": 3, "days": [
        {"day": "2026-12-07", "dropouts": 2, "covered": True,
         "episodes": [{"start": "2026-12-07T10:00:00-05:00", "count": 5, "kinds": ["guard-broken"]}]}]}
    body = proof.note_body(result, host="dm45s2")
    assert "RED" in body and "picture dropouts" in body and "2026-12-07" in body
    assert "standby" not in body.lower() and "tv was off" not in body.lower()


def test_tasks_install_a_daily_root_timer_and_remove_it_without_a_pin() -> None:
    tasks = yaml.safe_load(TASKS.read_text())
    text = TASKS.read_text()
    assert "/usr/local/sbin/curiosity-display-proof" in text
    assert "curiosity-display-proof.timer" in text
    assert any("Remove" in t["name"] for t in tasks)
    timer = TIMER.read_text()
    assert "OnCalendar=" in timer and "Persistent=true" in timer
    service = SERVICE.read_text()
    assert "--post" in service and "Type=oneshot" in service


def test_minimal_desktop_includes_the_proof_tasks() -> None:
    assert "display-proof.yml" in (ROLE / "tasks/minimal-desktop.yml").read_text()


def test_records_parse_from_a_jsonl_file(tmp_path: Path) -> None:
    f = tmp_path / "h.jsonl"
    f.write_text(json.dumps({"time": "2026-12-05T15:00:00Z", "status": "connected"}) + "\nnot json\n")
    assert len(proof.read_records(f)) == 1


def test_each_day_counts_the_tv_power_on_cycles_it_covered() -> None:
    lines = [g("2026-12-04T23:00:05-05:00", OK_ON),
             g("2026-12-07T09:00:00-05:00", "tv power state=on previous=off"),
             g("2026-12-07T13:00:00-05:00", "tv power state=standby previous=on"),
             g("2026-12-07T18:00:00-05:00", "tv power state=on previous=standby")]
    result = proof.verdict(proof.parse_guard(lines), [], today=dt.date(2026, 12, 8), tz=TZ, need=3)
    assert [d["tv_on_cycles"] for d in result["days"]] == [0, 0, 2]
    assert "TV power-on cycles" in proof.note_body(result, host="dm45s2")


def test_a_collector_sample_with_its_own_dpms_off_is_planned() -> None:
    lines = [g("2026-12-05T09:00:05-05:00", OK_ON)]  # stale: the screen blanked later
    records = [{"time": "2026-12-05T16:00:00Z", "status": "connected", "dpms": "Off",
                "summary": {"lane_lock": "cccc"}},
               {"time": "2026-12-05T17:00:00Z", "status": "connected", "dpms": "On",
                "summary": {"lane_lock": "cccc"}}]
    events = proof.dropouts(proof.parse_guard(lines), records)
    assert [e.when.isoformat() for e in events] == ["2026-12-05T17:00:00+00:00"]


def test_no_api_url_writes_the_verdict_and_says_not_posted(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    token = tmp_path / "token"
    token.write_text("x\n")
    result = {"pass": False, "need": 3, "days": []}
    assert proof.post(result, token_file=token, project="Curiosity-Corp/catalog", issue=222, api="") is False
    assert "not posted: no GitLab API URL configured" in capsys.readouterr().out


def test_the_service_takes_the_api_url_from_the_inventory() -> None:
    service = SERVICE.read_text()
    assert "workstation_display_proof_gitlab_api" in service
    assert "developerdojo" not in (SCRIPT.read_text() + service).lower()
