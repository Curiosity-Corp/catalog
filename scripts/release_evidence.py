#!/usr/bin/env python3
"""Assemble the release evidence of a tag pipeline (catalog#7).

    python3 scripts/release_evidence.py [--root .] [--artifacts .] [--out release-evidence]

Runs in the release_evidence CI job, on a tag pipeline only. It reads what the
earlier jobs kept (release_assets, collection-verify, platform-evidence),
checks that every piece belongs to the same release, and writes:

- release-evidence/release-evidence.json: the machine-readable record a later
  publish step reads (artifact, SHA-256, SBOM, provenance, CI pipeline and job
  links, documentation links at the tag, platform evidence). Its
  "publish.enabled" is false: nothing in this repository publishes, and
  turning publishing on is a separate decision (catalog#7, catalog#4);
- release-evidence/provenance.intoto.json: an in-toto Statement v1 with a SLSA
  v1 provenance predicate whose subject is the collection tarball. It ties the
  tarball's SHA-256 to the commit, the pipeline, job and runner, the SBOM and
  the toolchain record. It is unsigned: signing waits on the release key
  (catalog#9), and the digests it carries are checked against SHA256SUMS;
- release-evidence/release-evidence.md: the same for a person;
- release-evidence/release-notes.md: the release notes of the version, copied
  from docs/releases/<version>.md;
- SHA256SUMS: sha256sum lines for every file of the release, so
  "sha256sum -c SHA256SUMS" checks a downloaded set.

With --dry-run it runs on a branch or merge request pipeline: the tag is the
one galaxy.yml would get (v<version>), documentation links point at the
commit, and every record says "dry_run": true. It checks and writes the same
files, so a pipeline on main proves the release path without a tag.

It reads local files only: no network, no credentials. Every problem is
listed, and the exit status is 1 when there is any, 2 on bad usage.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

SCHEMA = "curiosity.workstation/release-evidence/v1"
# The attestation format (https://in-toto.io/Statement/v1, https://slsa.dev/spec/v1.0/provenance).
STATEMENT_TYPE = "https://in-toto.io/Statement/v1"
PROVENANCE_TYPE = "https://slsa.dev/provenance/v1"
ATTESTATION = "provenance.intoto.json"
# What the build is, for a verifier: docs/release-checklist.md#provenance-attestation
# at the default branch. The tarball is the reproducible build of the tagged tree.
BUILD_TYPE_DOC = "docs/release-checklist.md#provenance-attestation"
PUBLISH_DECISION = (
    "Publishing is off. Turning it on (registry, release page, outside install) is a separate "
    "decision recorded on catalog#7, after the public history audit of catalog#4."
)
# Documentation a release links, relative to the repository root.
DOCS = {
    "release_notes": "docs/releases/{version}.md",
    "collection_artifact": "docs/collection-artifact.md",
    "compatibility": "docs/compatibility.md",
    "platform_differences": "docs/platform-differences.md",
    "sbom": "docs/sbom.md",
    "release_checklist": "docs/release-checklist.md",
    "changelog": "CHANGELOG.md",
}
GALAXY_KEY = re.compile(r"^(namespace|name|version):\s*[\"']?([^\"'\s#]+)", re.MULTILINE)
SUM_LINE = re.compile(r"^([0-9a-f]{64}) [ *](.+)$")


@dataclass
class Evidence:
    problems: list[str] = field(default_factory=list)

    def fail(self, message: str) -> None:
        self.problems.append(message)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_sums(path: Path, ev: Evidence) -> dict[str, str]:
    """sha256sum lines as {file name: digest}."""
    if not path.is_file():
        ev.fail(f"{path.name} is missing: the job that writes it did not pass its artifacts")
        return {}
    sums: dict[str, str] = {}
    for number, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        match = SUM_LINE.match(line)
        if not match:
            ev.fail(f"{path.name} line {number} is not a sha256sum line: {line!r}")
            continue
        sums[match[2].removeprefix("./")] = match[1]
    return sums


def galaxy_metadata(root: Path, ev: Evidence) -> dict[str, str]:
    galaxy = root / "galaxy.yml"
    if not galaxy.is_file():
        ev.fail(f"{galaxy} is missing")
        return {}
    found = {key: value for key, value in GALAXY_KEY.findall(galaxy.read_text())}
    for key in ("namespace", "name", "version"):
        if key not in found:
            ev.fail(f"galaxy.yml has no {key}")
    return found


def checked_file(artifacts: Path, name: str, sums: dict[str, str], source: str, ev: Evidence) -> dict[str, object] | None:
    """A release file, held to the digest the job that made it recorded."""
    path = artifacts / name
    if not path.is_file():
        ev.fail(f"{name} is missing from the artifacts of {source}")
        return None
    digest = sha256(path)
    recorded = sums.get(name)
    if recorded is None:
        ev.fail(f"{name} has no line in the checksums of {source}")
    elif recorded != digest:
        ev.fail(f"{name} has SHA-256 {digest}, but {source} recorded {recorded}: the file changed after it was checked")
    return {"file": name, "sha256": digest, "size": path.stat().st_size}


def platform_evidence(artifacts: Path, ev: Evidence) -> dict[str, object] | None:
    found = sorted((artifacts / "evidence").glob("platform-packages-*.json"))
    if len(found) != 1:
        ev.fail(f"expected one evidence/platform-packages-<date>.json from platform-evidence, found {len(found)}")
        return None
    path = found[0]
    try:
        data = json.loads(path.read_text())
        platforms = [
            {
                "image": result["image"],
                "codename": result.get("codename", ""),
                "architecture": result.get("architecture", ""),
                "missing": sorted(result.get("missing", [])),
            }
            for result in data["results"]
        ]
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        ev.fail(f"{path.name} is not platform-packages evidence: {error}")
        return None
    return {
        "file": f"evidence/{path.name}",
        "sha256": sha256(path),
        "date": data.get("date", ""),
        "platforms": platforms,
    }


def assemble(root: Path, artifacts: Path, out: Path, ci: dict[str, str]) -> Evidence:
    ev = Evidence()
    meta = galaxy_metadata(root, ev)
    if ev.problems:
        return ev
    version = meta["version"]
    tag = ci["tag"]
    if tag != f"v{version}":
        ev.fail(f"tag {tag!r} does not name galaxy.yml version {version}: a release tag is v{version}")
    for key, variable in (
        ("commit", "CI_COMMIT_SHA"),
        ("project_url", "CI_PROJECT_URL"),
        ("pipeline_url", "CI_PIPELINE_URL"),
        ("job_url", "CI_JOB_URL"),
        ("runner_id", "CI_RUNNER_ID"),
    ):
        if not ci[key]:
            ev.fail(f"no {key} ({variable} on a GitLab runner): the evidence must link the pipeline that built it")

    # A dry run has no tag yet: its links point at the commit it ran on.
    at = ci["commit"] if ci["dry_run"] else tag
    docs: dict[str, str] = {}
    for key, template in DOCS.items():
        relative = template.format(version=version)
        if not (root / relative).is_file():
            ev.fail(f"{relative} is missing: a release links it")
        docs[key] = f"{ci['project_url']}/-/blob/{at}/{relative}"

    archive = f"{meta['namespace']}-{meta['name']}-{version}.tar.gz"
    provenance_sums = read_sums(artifacts / "collection.sha256", ev)
    build_sums = read_sums(artifacts / "collection-artifact.sha256", ev)
    tools_sums = read_sums(artifacts / "catalog-tools.sha256", ev)
    artifact = checked_file(artifacts, archive, provenance_sums, "provenance (collection.sha256)", ev)
    if artifact and build_sums.get(archive) != artifact["sha256"]:
        ev.fail(
            f"{archive} is not the reproducible build: collection-artifact.sha256 of the collection job "
            f"records {build_sums.get(archive)}, the release has {artifact['sha256']}"
        )
    sbom = checked_file(artifacts, "collection.cdx.json", provenance_sums, "provenance (collection.sha256)", ev)
    if sbom:
        try:
            if json.loads((artifacts / "collection.cdx.json").read_text()).get("bomFormat") != "CycloneDX":
                ev.fail("collection.cdx.json is not a CycloneDX document")
        except json.JSONDecodeError as error:
            ev.fail(f"collection.cdx.json is not JSON: {error}")
    toolchain = checked_file(artifacts, "ci-toolchain.txt", provenance_sums, "provenance (collection.sha256)", ev)
    tools = checked_file(artifacts, "catalog-tools", tools_sums, "release_assets (catalog-tools.sha256)", ev)
    reports = {}
    for name in ("collection-report.md", "collection-contents.txt"):
        if (artifacts / name).is_file():
            reports[name] = {"file": name, "sha256": sha256(artifacts / name)}
        else:
            ev.fail(f"{name} is missing from the artifacts of collection-verify")
    platforms = platform_evidence(artifacts, ev)
    if ev.problems:
        return ev

    files = {
        "artifact": artifact,
        "sbom": sbom,
        "provenance": toolchain,
        "checksums": {"file": "collection.sha256", "sha256": sha256(artifacts / "collection.sha256")},
        "catalog_tools": tools,
        "collection_report": reports["collection-report.md"],
        "collection_contents": reports["collection-contents.txt"],
        "platform_evidence": platforms,
    }
    raw = f"{ci['job_url']}/artifacts/raw"
    for entry in files.values():
        entry["url"] = f"{raw}/{entry['file']}"
    out.mkdir(parents=True, exist_ok=True)
    statement = provenance_statement(meta, ci, files)
    (out / ATTESTATION).write_text(json.dumps(statement, indent=2, sort_keys=True) + "\n")
    attestation = {
        "file": Path(os.path.relpath(out / ATTESTATION, artifacts)).as_posix(),
        "sha256": sha256(out / ATTESTATION),
        "statement_type": STATEMENT_TYPE,
        "predicate_type": PROVENANCE_TYPE,
        "signed": False,
    }
    attestation["url"] = f"{raw}/{attestation['file']}"
    record = {
        "schema": SCHEMA,
        "dry_run": ci["dry_run"],
        "collection": f"{meta['namespace']}.{meta['name']}",
        "version": version,
        "tag": tag,
        "commit": ci["commit"],
        "ci": {
            "pipeline_url": ci["pipeline_url"],
            "job_url": ci["job_url"],
            "artifacts_url": f"{ci['job_url']}/artifacts/browse",
        },
        "files": files,
        "attestation": attestation,
        "docs": docs,
        "publish": {"enabled": False, "decision": PUBLISH_DECISION},
    }

    (out / "release-evidence.json").write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")
    (out / "release-evidence.md").write_text(render(record))
    shutil.copyfile(root / DOCS["release_notes"].format(version=version), out / "release-notes.md")
    # Names relative to the artifacts directory, where sha256sum -c runs.
    listed = [artifacts / entry["file"] for entry in files.values()]
    listed += [out / name for name in ("release-evidence.json", "release-evidence.md", "release-notes.md", ATTESTATION)]
    (artifacts / "SHA256SUMS").write_text(
        "".join(f"{sha256(path)}  {Path(os.path.relpath(path, artifacts)).as_posix()}\n" for path in listed)
    )
    return ev


def provenance_statement(meta: dict[str, str], ci: dict[str, str], files: dict[str, dict]) -> dict[str, object]:
    """The SLSA v1 provenance of the collection tarball, as an in-toto Statement v1.

    The subject is the tarball. The source is the commit at the release ref; the
    toolchain record is a resolved dependency; the SBOM, checksums and the
    collection-verify report are byproducts. The builder is the GitLab runner of
    this job, named the way GitLab's own SLSA provenance names it
    (<project>/-/runners/<id>), and the invocation is this job.
    """

    def described(entry: dict) -> dict[str, object]:
        return {"name": entry["file"], "digest": {"sha256": entry["sha256"]}, "uri": entry["url"]}

    artifact = files["artifact"]
    source = f"git+{ci['project_url']}.git"
    metadata = {"invocationId": ci["job_url"]}
    if ci["started_on"]:
        metadata["startedOn"] = ci["started_on"]
    builder: dict[str, object] = {"id": f"{ci['project_url']}/-/runners/{ci['runner_id']}"}
    if ci["runner_version"]:
        builder["version"] = {"gitlab-runner": ci["runner_version"]}
    return {
        "_type": STATEMENT_TYPE,
        "subject": [{"name": artifact["file"], "digest": {"sha256": artifact["sha256"]}}],
        "predicateType": PROVENANCE_TYPE,
        "predicate": {
            "buildDefinition": {
                "buildType": f"{ci['project_url']}/-/blob/{ci['default_branch']}/{BUILD_TYPE_DOC}",
                "externalParameters": {
                    "source": {"uri": source, "ref": ci["ref"], "commit": ci["commit"]},
                    "collection": f"{meta['namespace']}.{meta['name']}",
                    "version": meta["version"],
                    "tag": ci["tag"],
                    "dry_run": ci["dry_run"],
                },
                "internalParameters": {
                    "build": "scripts/build-collection.sh (two builds from git archive HEAD, one SHA-256)",
                    "pipeline": ci["pipeline_url"],
                    "job_image": ci["job_image"],
                },
                "resolvedDependencies": [
                    {"uri": f"{source}@{ci['ref']}", "digest": {"gitCommit": ci["commit"]}},
                    described(files["provenance"]),
                ],
            },
            "runDetails": {
                "builder": builder,
                "metadata": metadata,
                "byproducts": [
                    described(files["sbom"]),
                    described(files["checksums"]),
                    described(files["collection_report"]),
                ],
            },
        },
    }


def render(record: dict) -> str:
    files = record["files"]
    lines = [
        f"# Release evidence: {record['collection']} {record['version']}" + (" (dry run, no tag)" if record["dry_run"] else ""),
        "",
        f"- Tag: `{record['tag']}` at commit `{record['commit']}`",
        f"- CI pipeline: {record['ci']['pipeline_url']}",
        f"- Evidence job and its artifacts: {record['ci']['artifacts_url']}",
        f"- Provenance: [`{record['attestation']['file']}`]({record['attestation']['url']}), "
        f"SLSA v1 in-toto statement, unsigned, SHA-256 `{record['attestation']['sha256']}`",
        "- Publishing: off. " + record["publish"]["decision"],
        "",
        "## Files",
        "",
        "| What | File | SHA-256 |",
        "| --- | --- | --- |",
    ]
    for key, entry in files.items():
        lines.append(f"| {key.replace('_', ' ')} | [`{entry['file']}`]({entry['url']}) | `{entry['sha256']}` |")
    lines += ["", "## Documentation at the tag", ""]
    lines += [f"- {key.replace('_', ' ')}: {url}" for key, url in record["docs"].items()]
    platforms = files["platform_evidence"]
    lines += ["", f"## Platform package evidence ({platforms['date']})", ""]
    for platform in platforms["platforms"]:
        missing = ", ".join(f"`{name}`" for name in platform["missing"]) or "none"
        lines.append(f"- {platform['image']} ({platform['codename']}, {platform['architecture']}): missing {missing}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", type=Path, default=Path("."), help="the checkout of the tagged commit")
    parser.add_argument("--artifacts", type=Path, default=Path("."), help="where the earlier jobs' artifacts are")
    parser.add_argument("--out", type=Path, default=Path("release-evidence"), help="directory for the evidence files")
    parser.add_argument("--tag", default=os.environ.get("CI_COMMIT_TAG", ""))
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="no release tag: take v<galaxy.yml version>, link docs at the commit, mark every record a dry run",
    )
    parser.add_argument("--ref", default=os.environ.get("CI_COMMIT_REF_NAME", ""), help="the branch of a dry run")
    parser.add_argument("--commit", default=os.environ.get("CI_COMMIT_SHA", ""))
    parser.add_argument("--project-url", default=os.environ.get("CI_PROJECT_URL", ""))
    parser.add_argument("--pipeline-url", default=os.environ.get("CI_PIPELINE_URL", ""))
    parser.add_argument("--job-url", default=os.environ.get("CI_JOB_URL", ""))
    parser.add_argument("--runner-id", default=os.environ.get("CI_RUNNER_ID", ""))
    parser.add_argument("--runner-version", default=os.environ.get("CI_RUNNER_VERSION", ""))
    parser.add_argument("--job-image", default=os.environ.get("CI_JOB_IMAGE", ""))
    parser.add_argument("--started-on", default=os.environ.get("CI_JOB_STARTED_AT", ""))
    parser.add_argument("--default-branch", default=os.environ.get("CI_DEFAULT_BRANCH", "main"))
    args = parser.parse_args(argv)
    if args.dry_run:
        if args.tag:
            print("release_evidence: --dry-run is for pipelines without a tag; a tag pipeline makes the real evidence", file=sys.stderr)
            return 2
        ev = Evidence()
        meta = galaxy_metadata(args.root, ev)
        if ev.problems:
            print(f"release_evidence: {ev.problems[0]}", file=sys.stderr)
            return 1
        tag = f"v{meta['version']}"
        branch = args.ref or args.default_branch
        ref = branch if branch.startswith("refs/") else f"refs/heads/{branch}"
    elif not args.tag:
        print("release_evidence: no tag (CI_COMMIT_TAG); release evidence is made on a tag pipeline only, or use --dry-run", file=sys.stderr)
        return 2
    else:
        tag = args.tag
        ref = f"refs/tags/{tag}"
    ci = {
        "tag": tag,
        "ref": ref,
        "dry_run": args.dry_run,
        "runner_id": args.runner_id,
        "runner_version": args.runner_version,
        "job_image": args.job_image,
        "started_on": args.started_on,
        "default_branch": args.default_branch,
        "commit": args.commit,
        "project_url": args.project_url.rstrip("/"),
        "pipeline_url": args.pipeline_url,
        "job_url": args.job_url.rstrip("/"),
    }
    ev = assemble(args.root, args.artifacts, args.out, ci)
    if ev.problems:
        print(f"release_evidence: {len(ev.problems)} problem(s), no evidence written:", file=sys.stderr)
        for problem in ev.problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    kind = "dry-run evidence (no tag)" if args.dry_run else "evidence"
    print(f"release_evidence: {tag} {kind} and provenance in {args.out}/, checksums in SHA256SUMS; publishing stays off")
    return 0


if __name__ == "__main__":
    sys.exit(main())
