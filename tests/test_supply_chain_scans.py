"""Secret and dependency scanning in CI (catalog#19).

The gitleaks and dependency-scan jobs gate ready merge requests, merge trains,
main and tags (tests/test_ci_draft_lane.py holds the lanes). These tests fail
when

- a scanner is fetched without its pinned version and SHA-256 check;
- a job loses its canary (a synthetic finding the scanner must report first),
  so a scanner that finds nothing at all would pass;
- gitleaks prints or keeps a finding unredacted, or stops scanning the commits
  of a merge request;
- ci/gitleaks.toml drops the default rules or gains an exception that is not a
  reviewed path or stop word;
- an exception in ci/osv-scanner.toml has no tracked reason or no expiry, or
  an expiry more than 90 days ahead.
"""

from __future__ import annotations

import datetime as dt
import re
import sys
import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG: dict[str, Any] = yaml.safe_load((ROOT / ".gitlab-ci.yml").read_text())
GITLEAKS_CONFIG = ROOT / "ci" / "gitleaks.toml"
OSV_CONFIG = ROOT / "ci" / "osv-scanner.toml"
MAX_EXCEPTION_DAYS = 90
ISSUE = re.compile(r"\b[\w./-]*#\d+")


def _script(job: str) -> str:
    return "\n".join(CONFIG[job]["script"])


@pytest.mark.parametrize(
    ("job", "version", "digest", "url"),
    (
        ("gitleaks", "GITLEAKS_VERSION", "GITLEAKS_SHA256", "https://github.com/gitleaks/gitleaks/releases/download/v${GITLEAKS_VERSION}/"),
        ("dependency-scan", "OSV_SCANNER_VERSION", "OSV_SCANNER_SHA256", "https://github.com/google/osv-scanner/releases/download/v${OSV_SCANNER_VERSION}/"),
    ),
)
def test_each_scanner_is_the_pinned_release_checked_by_digest(job: str, version: str, digest: str, url: str) -> None:
    variables = CONFIG[job]["variables"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", variables[version]), f"{job}: {version} is not an exact version"
    assert re.fullmatch(r"[0-9a-f]{64}", variables[digest]), f"{job}: {digest} is not a SHA-256"
    script = _script(job)
    assert url in script
    assert f'echo "${{{digest}}}  ' in script and "| sha256sum -c -" in script, f"{job} runs its scanner unchecked"
    assert script.index("sha256sum -c -") < script.index("--version" if job == "dependency-scan" else "gitleaks version")
    assert "curl -fsSL" in script
    assert not re.search(r"\|\s*(sh|bash)\b", script), f"{job} pipes a download into a shell"


@pytest.mark.parametrize(("job", "expected_exit"), (("gitleaks", "3"), ("dependency-scan", "1")))
def test_each_scanner_must_find_its_canary_first(job: str, expected_exit: str) -> None:
    script = _script(job)
    canary = script.index("canary=")
    real = script.index("ci/gitleaks.toml --no-banner --redact --exit-code 3 --report-format") if job == "gitleaks" else script.index("--lockfile ci/requirements.txt")
    assert canary < real, f"{job} scans before its canary proved the scanner finds anything"
    assert f'if [ "$rc" != {expected_exit} ]' in script
    assert 'mktemp -d' in script, "the canary lives outside the checkout"


def test_the_gitleaks_canary_is_never_a_literal_token() -> None:
    # The token is split so the repository never holds a string a scanner, or
    # GitLab's push protection, would take for a real one.
    text = (ROOT / ".gitlab-ci.yml").read_text()
    assert not re.search(r"ghp_[0-9A-Za-z]{36}", text)
    assert "'gh''p_'" in _script("gitleaks")


def test_gitleaks_redacts_and_scans_the_merge_request_commits() -> None:
    script = _script("gitleaks")
    runs = [line for line in script.splitlines() if re.search(r"\bgitleaks (dir|git) ", line)]
    assert runs and all("--redact" in line and "--config ci/gitleaks.toml" in line for line in runs), runs
    assert any(line.lstrip().startswith("gitleaks dir . ") for line in runs), "the checked-out tree is not scanned"
    assert any("gitleaks git . " in line and "CI_MERGE_REQUEST_DIFF_BASE_SHA" in line for line in runs), "merge request commits are not scanned"
    assert CONFIG["gitleaks"]["variables"]["GIT_DEPTH"] == "0", "a shallow clone hides the merge request's commits"
    assert {"gitleaks-report.json", "gitleaks-report-commits.json"} <= set(CONFIG["gitleaks"]["artifacts"]["paths"])
    assert CONFIG["gitleaks"]["artifacts"]["when"] == "always"


def test_dependency_scan_covers_both_locks() -> None:
    script = _script("dependency-scan")
    for lock in ("ci/requirements.txt", "tools/Cargo.lock"):
        assert (ROOT / lock).is_file(), lock
        assert f"--lockfile {lock}" in script, f"dependency-scan does not read {lock}"
    assert "--config ci/osv-scanner.toml" in script
    assert CONFIG["dependency-scan"]["artifacts"]["paths"] == ["dependency-scan.json"]


@pytest.mark.parametrize("job", ("gitleaks", "dependency-scan"))
def test_each_scanner_sees_only_the_checkout(job: str) -> None:
    # Without needs, a job downloads every earlier artifact and the scan reports
    # files the repository never held.
    assert CONFIG[job]["needs"] == [], f"{job} inherits other jobs' artifacts"


def test_gitleaks_config_keeps_every_default_rule() -> None:
    config = tomllib.loads(GITLEAKS_CONFIG.read_text())
    assert config["extend"] == {"useDefault": True}
    assert "rules" not in config, "custom rules replace nothing here; the defaults apply"
    assert "allowlist" not in config, "use [[allowlists]] entries, each with its own description"
    for entry in config.get("allowlists", []):
        assert ISSUE.search(entry.get("description", "")), f"exception without an issue: {entry}"
        assert set(entry) <= {"description", "paths", "stopwords"}, f"only paths or stop words may be excepted: {entry}"
        assert entry.get("paths") or entry.get("stopwords"), entry


def test_osv_exceptions_are_reviewed_and_expire() -> None:
    config = tomllib.loads(OSV_CONFIG.read_text())
    assert set(config) <= {"IgnoredVulns"}, f"only reviewed exceptions belong in {OSV_CONFIG.name}: {sorted(config)}"
    today = dt.datetime.now(dt.timezone.utc)
    for entry in config.get("IgnoredVulns", []):
        assert entry.get("id"), entry
        assert ISSUE.search(entry.get("reason", "")), f"{entry['id']}: the reason must name the issue tracking the fix"
        until = entry.get("ignoreUntil")
        assert isinstance(until, (dt.datetime, dt.date)), f"{entry['id']}: an exception without ignoreUntil never expires"
        if not isinstance(until, dt.datetime):
            until = dt.datetime.combine(until, dt.time(), dt.timezone.utc)
        if until.tzinfo is None:
            until = until.replace(tzinfo=dt.timezone.utc)
        assert until - today <= dt.timedelta(days=MAX_EXCEPTION_DAYS), f"{entry['id']}: more than {MAX_EXCEPTION_DAYS} days ahead"


def test_the_exception_rules_hold_a_bad_entry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    far = (dt.date.today() + dt.timedelta(days=400)).isoformat()
    bad = tmp_path / "osv-scanner.toml"
    for body in (
        '[[IgnoredVulns]]\nid = "GHSA-1"\nreason = "catalog#1: no fix"\n',
        f'[[IgnoredVulns]]\nid = "GHSA-1"\nignoreUntil = {far}\nreason = "catalog#1: no fix"\n',
        f'[[IgnoredVulns]]\nid = "GHSA-1"\nignoreUntil = {dt.date.today().isoformat()}\nreason = "harmless"\n',
    ):
        bad.write_text(body)
        monkeypatch.setattr(sys.modules[__name__], "OSV_CONFIG", bad)
        with pytest.raises(AssertionError):
            test_osv_exceptions_are_reviewed_and_expire()
