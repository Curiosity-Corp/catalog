"""curiosity-display-keytest: one key press must raise the unlock prompt within 5 s (catalog#222)."""

from __future__ import annotations

import datetime as dt
import importlib.machinery
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "roles/developer_workstation/files/curiosity-display-keytest"
TZ = dt.timezone(dt.timedelta(hours=-5))


def _load() -> ModuleType:
    loader = importlib.machinery.SourceFileLoader("curiosity_display_keytest", str(SCRIPT))
    spec = importlib.util.spec_from_loader("curiosity_display_keytest", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = module
    loader.exec_module(module)
    return module


keytest = _load()

XSET_BLANKED = "DPMS is Enabled\n  Monitor is Off\n"
XSET_ON = "DPMS is Enabled\n  Monitor is On\n"


def test_blanked_only_when_dpms_reports_off() -> None:
    assert keytest.blanked(XSET_BLANKED)
    assert not keytest.blanked(XSET_ON)
    assert not keytest.blanked("DPMS is Disabled\n")
    assert keytest.dpms_state("  Monitor is Standby\n") == "Standby"


def test_dialog_seen_only_when_search_returns_a_window_id() -> None:
    assert keytest.dialog_visible("12582915\n")
    assert keytest.dialog_visible("  4194305 \n12582915\n")
    assert not keytest.dialog_visible("")
    assert not keytest.dialog_visible("xdotool: no window found\n")


@pytest.mark.parametrize(
    ("elapsed", "passed"),
    [(0.4, True), (5.0, True), (5.01, False), (None, False)],
)
def test_trial_passes_only_within_the_timeout(elapsed: float | None, passed: bool) -> None:
    assert keytest.judge(elapsed, 5.0) is passed


def _rec(day: dt.date, elapsed: float | None, passed: bool) -> dict:
    when = dt.datetime.combine(day, dt.time(10, 0), tzinfo=TZ).isoformat()
    return {"when": when, "elapsed": elapsed, "passed": passed}


def test_five_passing_trials_on_one_day_pass_the_criterion() -> None:
    day = dt.date(2026, 12, 6)
    records = [_rec(day, 1.2, True) for _ in range(5)]
    verdict = keytest.summarise(records, day)
    assert verdict["pass"] is True
    assert verdict["passed"] == 5


def test_four_trials_or_a_slow_trial_do_not_pass() -> None:
    day = dt.date(2026, 12, 6)
    assert keytest.summarise([_rec(day, 1.0, True)] * 4, day)["pass"] is False
    slow = [_rec(day, 1.0, True)] * 4 + [_rec(day, 6.0, False)]
    assert keytest.summarise(slow, day)["pass"] is False


def test_trials_on_other_days_do_not_count() -> None:
    day = dt.date(2026, 12, 6)
    other = dt.date(2026, 12, 5)
    records = [_rec(other, 1.0, True)] * 5 + [_rec(day, 1.0, True)] * 4
    assert keytest.summarise(records, day)["pass"] is False


def test_script_is_a_single_trial_with_a_harmless_key_and_no_dialog_typing() -> None:
    text = SCRIPT.read_text()
    assert '"shift"' in text
    assert "xdotool\", \"key\"" in text or "'key'" in text or '"key",' in text
    # Only one keystroke is sent, and never to the dialog window itself.
    assert text.count('"xdotool", "key"') == 1
    assert "windowactivate" not in text and "type" not in text.split("def trial")[1].split("def main")[0]
