"""The release evidence of a tag, and the rule that nothing publishes (catalog#7).

A release tag runs release_evidence after every job that proves the artifact.
scripts/release_evidence.py writes release-evidence.json for a later publish
step, but no job publishes yet: that waits on catalog#4 and a separate
decision. These tests fail when

- release_evidence runs on anything but a tag, stops waiting for a job that
  proves the artifact, or lets its files expire;
- any job pushes to a registry or creates a release (ansible-galaxy collection
  publish, release-cli, a release: keyword, glab or gh release);
- the script accepts a set whose tag, version or digests do not agree, or
  writes evidence that does not link the pipeline, the files and the docs;
- the release notes lose a required section, their links from README and
  docs/collection-artifact.md, or drift from the newest platform evidence.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG: dict[str, Any] = yaml.safe_load((ROOT / ".gitlab-ci.yml").read_text())
GALAXY: dict[str, Any] = yaml.safe_load((ROOT / "galaxy.yml").read_text())
VERSION = str(GALAXY["version"])
TAG = f"v{VERSION}"
ARCHIVE = f"{GALAXY['namespace']}-{GALAXY['name']}-{VERSION}.tar.gz"
NOTES = ROOT / "docs" / "releases" / f"{VERSION}.md"
SCRIPT = ROOT / "scripts" / "release_evidence.py"

_spec = importlib.util.spec_from_file_location("release_evidence", SCRIPT)
assert _spec and _spec.loader
release_evidence = importlib.util.module_from_spec(_spec)
sys.modules["release_evidence"] = release_evidence
_spec.loader.exec_module(release_evidence)

GLOBAL_KEYS = frozenset(
    {"include", "image", "stages", "variables", "workflow", "default", "cache", "services", "before_script", "after_script"}
)
CI_ARGS = [
    "--commit", "0123456789abcdef0123456789abcdef01234567",
    "--project-url", "https://gitlab.example/curiosity/catalog",
    "--pipeline-url", "https://gitlab.example/curiosity/catalog/-/pipelines/7",
    "--job-url", "https://gitlab.example/curiosity/catalog/-/jobs/70",
    "--runner-id", "42",
    "--runner-version", "18.6.0",
    "--job-image", "public.ecr.aws/docker/library/python:3.15-slim@sha256:" + "a" * 64,
    "--started-on", "2026-11-30T03:00:00Z",
    "--default-branch", "main",
]


def _flatten(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    lines: list[str] = []
    for item in value:
        lines.extend(_flatten(item))
    return lines


def _jobs() -> dict[str, dict[str, Any]]:
    return {
        name: job
        for name, job in CONFIG.items()
        if not name.startswith(".") and name not in GLOBAL_KEYS and isinstance(job, dict)
    }


# --- The job --------------------------------------------------------------------


def test_release_evidence_runs_on_a_tag_only() -> None:
    job = CONFIG["release_evidence"]
    rules = job["rules"]
    assert rules[0].get("when") == "never" and "LS_TIER" in rules[0]["if"], "the first rule is *t1_skip"
    assert rules[1:] == [{"if": "$CI_COMMIT_TAG"}], "release_evidence runs on CI_COMMIT_TAG and nothing else"
    assert job["stage"] == "package"
    assert job["interruptible"] is False


def test_release_evidence_waits_for_every_job_that_proves_the_artifact() -> None:
    needs = {need["job"]: need.get("artifacts", True) for need in CONFIG["release_evidence"]["needs"]}
    assert needs == {
        "release_assets": True,
        "collection-verify": True,
        "platform-evidence": True,
        "collection-install": False,
        "third_party": False,
    }
    # release_assets in turn needs provenance (artifact, SBOM, toolchain) and tools.
    assert {need["job"] for need in CONFIG["release_assets"]["needs"]} == {"provenance", "tools"}


def test_release_evidence_keeps_the_whole_set_without_expiry() -> None:
    job = CONFIG["release_evidence"]
    script = _flatten(job["script"])
    assert any("scripts/release_evidence.py" in line for line in script)
    assert "sha256sum -c SHA256SUMS" in script
    artifacts = job["artifacts"]
    assert artifacts["expire_in"] == "never"
    for path in (
        "release-evidence/",
        "SHA256SUMS",
        "*.tar.gz",
        "collection.cdx.json",
        "ci-toolchain.txt",
        "collection.sha256",
        "catalog-tools",
        "evidence/",
    ):
        assert path in artifacts["paths"], f"release_evidence does not keep {path}"


# --- Nothing publishes ------------------------------------------------------------

PUBLISH = re.compile(
    r"ansible-galaxy\s+(?:collection\s+)?(?:publish|import)\b|release-cli|\bglab\s+release\b|\bgh\s+release\b"
    r"|twine\s+upload|/api/v4/projects/[^\s]*/releases|/packages/generic/",
    re.IGNORECASE,
)


def test_no_job_publishes() -> None:
    for name, job in _jobs().items():
        assert "release" not in job, f"{name} creates a release: publishing waits on a separate decision (catalog#7)"
        lines = [line for key in ("before_script", "script", "after_script") for line in _flatten(job.get(key))]
        hits = [line for line in lines if PUBLISH.search(line)]
        assert not hits, f"{name} publishes: {hits}"
    for path in (SCRIPT,):
        assert not PUBLISH.search(path.read_text()), f"{path.name} publishes"


def test_the_evidence_script_reads_files_only() -> None:
    source = SCRIPT.read_text()
    for module in ("urllib", "http.client", "requests", "socket", "subprocess"):
        assert f"import {module}" not in source and f"from {module}" not in source, module
    assert '"enabled": False' in source


def test_the_publish_guard_catches_a_publish_line() -> None:
    for line in (
        "ansible-galaxy collection publish curiosity-workstation-0.1.0.tar.gz --api-key=$TOKEN",
        "release-cli create --tag-name $CI_COMMIT_TAG",
        "glab release create v0.1.0",
        'curl --upload-file x.tar.gz "$CI_API_V4_URL/projects/1/packages/generic/c/0.1.0/x.tar.gz"',
    ):
        assert PUBLISH.search(line), line
    assert not PUBLISH.search("ansible-galaxy collection install --offline x.tar.gz")


# --- The script --------------------------------------------------------------------


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def artifacts(tmp_path: Path) -> Path:
    """What the tag pipeline's earlier jobs leave in the release_evidence job."""
    work = tmp_path / "job"
    work.mkdir()
    (work / ARCHIVE).write_bytes(b"collection tarball")
    (work / "collection.cdx.json").write_text(json.dumps({"bomFormat": "CycloneDX", "specVersion": "1.6"}))
    (work / "ci-toolchain.txt").write_text("image: python\n")
    (work / "collection.sha256").write_text(
        "".join(f"{_sha(work / name)}  {name}\n" for name in (ARCHIVE, "collection.cdx.json", "ci-toolchain.txt"))
    )
    (work / "collection-artifact.sha256").write_text(f"{_sha(work / ARCHIVE)}  {ARCHIVE}\n")
    (work / "catalog-tools").write_bytes(b"\x7fELF tools")
    (work / "catalog-tools.sha256").write_text(f"{_sha(work / 'catalog-tools')}  catalog-tools\n")
    (work / "collection-report.md").write_text("# report\n")
    (work / "collection-contents.txt").write_text("listing\n")
    (work / "evidence").mkdir()
    shutil.copyfile(_newest_platform_evidence(), work / "evidence" / "platform-packages-2026-12-01.json")
    return work


def _run(artifacts: Path, *extra: str, tag: str = TAG) -> int:
    return release_evidence.main(
        ["--root", str(ROOT), "--artifacts", str(artifacts), "--out", str(artifacts / "release-evidence"), "--tag", tag, *CI_ARGS, *extra]
    )


def test_a_consistent_set_gives_the_evidence(artifacts: Path) -> None:
    assert _run(artifacts) == 0
    record = json.loads((artifacts / "release-evidence" / "release-evidence.json").read_text())
    assert record["schema"] == release_evidence.SCHEMA
    assert (record["version"], record["tag"]) == (VERSION, TAG)
    assert record["commit"] == CI_ARGS[1]
    assert record["publish"]["enabled"] is False
    assert record["ci"]["pipeline_url"].endswith("/pipelines/7")
    assert record["ci"]["artifacts_url"].endswith("/jobs/70/artifacts/browse")
    files = record["files"]
    assert files["artifact"]["file"] == ARCHIVE
    assert files["artifact"]["sha256"] == _sha(artifacts / ARCHIVE)
    assert files["artifact"]["url"] == f"{CI_ARGS[7]}/artifacts/raw/{ARCHIVE}"
    assert {"sbom", "provenance", "checksums", "catalog_tools", "platform_evidence"} <= set(files)
    assert files["platform_evidence"]["platforms"], "no platform in the evidence"
    assert record["docs"]["release_notes"] == f"{CI_ARGS[3]}/-/blob/{TAG}/docs/releases/{VERSION}.md"
    assert (artifacts / "release-evidence" / "release-notes.md").read_text() == NOTES.read_text()
    assert ARCHIVE in (artifacts / "release-evidence" / "release-evidence.md").read_text()
    # sha256sum -c SHA256SUMS, as the job runs it.
    listed = (artifacts / "SHA256SUMS").read_text().splitlines()
    assert any(line.endswith(f"  {ARCHIVE}") for line in listed)
    assert any(line.endswith("  release-evidence/release-evidence.json") for line in listed)
    for line in listed:
        digest, name = line.split("  ", 1)
        assert _sha(artifacts / name) == digest, name
    if shutil.which("sha256sum"):
        subprocess.run(["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd=artifacts, check=True)


def _problems(capsys: pytest.CaptureFixture[str]) -> str:
    return capsys.readouterr().err


def test_a_tag_that_does_not_name_the_version_fails(artifacts: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(artifacts, tag="v9.9.9") == 1
    assert f"does not name galaxy.yml version {VERSION}" in _problems(capsys)
    assert not (artifacts / "release-evidence").exists()
    assert not (artifacts / "SHA256SUMS").exists()


def test_a_changed_artifact_fails(artifacts: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (artifacts / ARCHIVE).write_bytes(b"something else")
    assert _run(artifacts) == 1
    assert "the file changed after it was checked" in _problems(capsys)


def test_an_artifact_that_is_not_the_reproducible_build_fails(artifacts: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (artifacts / "collection-artifact.sha256").write_text(f"{'0' * 64}  {ARCHIVE}\n")
    assert _run(artifacts) == 1
    assert "is not the reproducible build" in _problems(capsys)


def test_a_missing_piece_fails_by_name(artifacts: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (artifacts / "collection.cdx.json").unlink()
    shutil.rmtree(artifacts / "evidence")
    assert _run(artifacts) == 1
    err = _problems(capsys)
    assert "collection.cdx.json is missing" in err
    assert "platform-packages" in err


def test_no_pipeline_link_fails(artifacts: Path, capsys: pytest.CaptureFixture[str]) -> None:
    args = ["--root", str(ROOT), "--artifacts", str(artifacts), "--tag", TAG, *CI_ARGS[:6], "--job-url", ""]
    assert release_evidence.main(args) == 1
    assert "no job_url" in _problems(capsys)


def test_no_tag_is_a_usage_error(artifacts: Path) -> None:
    assert release_evidence.main(["--root", str(ROOT), "--artifacts", str(artifacts), "--tag", ""]) == 2


# --- The provenance attestation (catalog#19) ---------------------------------------


def _statement(artifacts: Path) -> dict[str, Any]:
    return json.loads((artifacts / "release-evidence" / release_evidence.ATTESTATION).read_text())


def test_the_attestation_is_slsa_provenance_of_the_tarball(artifacts: Path) -> None:
    assert _run(artifacts) == 0
    statement = _statement(artifacts)
    assert statement["_type"] == "https://in-toto.io/Statement/v1"
    assert statement["predicateType"] == "https://slsa.dev/provenance/v1"
    assert statement["subject"] == [{"name": ARCHIVE, "digest": {"sha256": _sha(artifacts / ARCHIVE)}}]
    build = statement["predicate"]["buildDefinition"]
    assert build["buildType"] == f"{CI_ARGS[3]}/-/blob/main/docs/release-checklist.md#provenance-attestation"
    assert build["externalParameters"]["source"] == {
        "uri": f"git+{CI_ARGS[3]}.git",
        "ref": f"refs/tags/{TAG}",
        "commit": CI_ARGS[1],
    }
    assert build["externalParameters"]["dry_run"] is False
    resolved = {entry.get("name", entry.get("uri")): entry["digest"] for entry in build["resolvedDependencies"]}
    assert resolved[f"git+{CI_ARGS[3]}.git@refs/tags/{TAG}"] == {"gitCommit": CI_ARGS[1]}
    assert resolved["ci-toolchain.txt"] == {"sha256": _sha(artifacts / "ci-toolchain.txt")}
    run = statement["predicate"]["runDetails"]
    assert run["builder"] == {"id": f"{CI_ARGS[3]}/-/runners/42", "version": {"gitlab-runner": "18.6.0"}}
    assert run["metadata"] == {"invocationId": CI_ARGS[7], "startedOn": "2026-11-30T03:00:00Z"}
    byproducts = {entry["name"]: entry for entry in run["byproducts"]}
    assert byproducts["collection.cdx.json"]["digest"] == {"sha256": _sha(artifacts / "collection.cdx.json")}
    assert byproducts["collection.cdx.json"]["uri"] == f"{CI_ARGS[7]}/artifacts/raw/collection.cdx.json"
    assert {"collection.sha256", "collection-report.md"} <= set(byproducts)
    # The record points at it, and SHA256SUMS covers it.
    record = json.loads((artifacts / "release-evidence" / "release-evidence.json").read_text())
    attestation = record["attestation"]
    assert attestation["file"] == f"release-evidence/{release_evidence.ATTESTATION}"
    assert attestation["sha256"] == _sha(artifacts / attestation["file"])
    assert attestation["signed"] is False
    assert attestation["predicate_type"] == "https://slsa.dev/provenance/v1"
    listed = (artifacts / "SHA256SUMS").read_text()
    assert f"{attestation['sha256']}  {attestation['file']}\n" in listed
    assert release_evidence.ATTESTATION in (artifacts / "release-evidence" / "release-evidence.md").read_text()


def test_no_runner_fails(artifacts: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(artifacts, "--runner-id", "") == 1
    assert "no runner_id" in _problems(capsys)


def _dry_run(artifacts: Path, *extra: str) -> int:
    return release_evidence.main(
        ["--root", str(ROOT), "--artifacts", str(artifacts), "--out", str(artifacts / "release-evidence"), "--tag", "", "--dry-run", "--ref", "main", *CI_ARGS, *extra]
    )


def test_a_dry_run_gives_the_evidence_and_attestation_without_a_tag(artifacts: Path) -> None:
    assert _dry_run(artifacts) == 0
    record = json.loads((artifacts / "release-evidence" / "release-evidence.json").read_text())
    assert record["dry_run"] is True
    assert record["tag"] == TAG, "a dry run takes the tag galaxy.yml would get"
    assert record["publish"]["enabled"] is False
    assert record["docs"]["release_notes"] == f"{CI_ARGS[3]}/-/blob/{CI_ARGS[1]}/docs/releases/{VERSION}.md"
    statement = _statement(artifacts)
    assert statement["subject"][0]["digest"] == {"sha256": _sha(artifacts / ARCHIVE)}
    parameters = statement["predicate"]["buildDefinition"]["externalParameters"]
    assert parameters["source"]["ref"] == "refs/heads/main"
    assert parameters["dry_run"] is True
    assert "dry run" in (artifacts / "release-evidence" / "release-evidence.md").read_text()
    if shutil.which("sha256sum"):
        subprocess.run(["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd=artifacts, check=True)


def test_a_dry_run_refuses_a_tag(artifacts: Path) -> None:
    args = ["--root", str(ROOT), "--artifacts", str(artifacts), "--tag", TAG, "--dry-run", *CI_ARGS]
    assert release_evidence.main(args) == 2


def test_a_dry_run_still_checks_every_digest(artifacts: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (artifacts / ARCHIVE).write_bytes(b"something else")
    assert _dry_run(artifacts) == 1
    assert "the file changed after it was checked" in _problems(capsys)
    assert not (artifacts / "release-evidence").exists()


def test_the_dry_run_job_proves_the_release_path_on_main_and_merge_requests() -> None:
    job = CONFIG["release_evidence_dry_run"]
    rules = job["rules"]
    assert rules[0] == CONFIG["release_evidence"]["rules"][0], "the first rule is *t1_skip"
    assert rules[1] == {"if": "$CI_COMMIT_TAG", "when": "never"}, "a tag makes the real evidence, never a dry run"
    assert rules[2:] == [{"when": "on_success"}]
    needs = {need["job"]: need.get("artifacts", True) for need in job["needs"]}
    real = {need["job"]: need.get("artifacts", True) for need in CONFIG["release_evidence"]["needs"]}
    # Everything release_evidence waits for, with release_assets' own inputs in its place.
    assert needs == {**{k: v for k, v in real.items() if k != "release_assets"}, "provenance": True, "tools": True}
    script = _flatten(job["script"])
    assert any("scripts/release_evidence.py --dry-run" in line for line in script)
    assert "sha256sum -c SHA256SUMS" in script
    # It keeps every file its record links, as release_evidence does.
    assert job["artifacts"]["paths"] == CONFIG["release_evidence"]["artifacts"]["paths"]
    assert job["artifacts"]["expire_in"] != "never", "only a tag keeps its evidence for good"


# --- The release notes ----------------------------------------------------------------


def _newest_platform_evidence() -> Path:
    found = sorted((ROOT / "docs" / "evidence").glob("platform-packages-*.json"))
    assert found, "no docs/evidence/platform-packages-*.json"
    return found[-1]


def test_release_notes_cover_what_a_release_needs() -> None:
    text = NOTES.read_text()
    headings = re.findall(r"^## (.+)$", text, re.MULTILINE)
    for heading in ("Installation from the artifact", "Supported platforms", "Migration from a git checkout", "Rollback", "Release evidence"):
        assert heading in headings, f"{NOTES.name} has no '## {heading}'"
    assert ARCHIVE in text
    assert "sha256sum -c" in text
    assert "not published" in text.lower()


def test_release_notes_are_linked() -> None:
    target = f"docs/releases/{VERSION}.md"
    assert f"({target})" in (ROOT / "README.md").read_text(), f"README.md does not link {target}"
    assert f"(releases/{VERSION}.md)" in (ROOT / "docs" / "collection-artifact.md").read_text()
    assert target in (ROOT / "docs" / "release-checklist.md").read_text()


def test_release_notes_follow_the_newest_platform_evidence() -> None:
    evidence = _newest_platform_evidence()
    data = json.loads(evidence.read_text())
    text = NOTES.read_text()
    assert f"docs/evidence/{evidence.name}" in text, f"{NOTES.name} does not cite {evidence.name}"
    vendor = set.intersection(*(set(result["missing"]) for result in data["results"]))
    rows = {line.split("|")[1].strip(): line for line in text.splitlines() if line.startswith("| ") and ":" in line.split("|")[1]}
    for result in data["results"]:
        row = next((line for name, line in rows.items() if name.startswith(result["image"] + " ")), None)
        assert row, f"{NOTES.name} has no table row for {result['image']}"
        missing = sorted(set(result["missing"]) - vendor)
        for name in missing:
            assert f"`{name}`" in row, f"the {result['image']} row does not list {name}"
        assert ("Supported" in row) == (not missing), f"{result['image']}: Supported only where nothing is missing"
    for name in vendor:
        assert f"`{name}`" in text, f"vendor package {name} is not named"
