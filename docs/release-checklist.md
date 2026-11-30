# Release checklist

Use this checklist for every public collection release.

- [ ] Confirm the intended version follows semantic versioning.
- [ ] Review `git diff` for credentials, private hostnames, customer data,
      private CA certificates, mutable installer pipes, and accidental defaults.
- [ ] Run `make validate` on a clean checkout.
- [ ] Run a disposable VM test for each changed profile or integration.
- [ ] Update `CHANGELOG.md`, `docs/compatibility.md`, and migration notes.
- [ ] Review the third-party inventory (`THIRD_PARTY.md`, `REUSE.toml`,
      `NOTICE`, `LICENSES/`): every vendored file's version still matches,
      the run-time licences are re-read, `needs-review` entries and
      `build_ignore` exclusions still have an open follow-up issue, and the
      pipeline's `third_party` job (licence scan of the built tarball) is green.
- [ ] The tag pipeline's `collection` job built the artifact twice to one
      SHA-256 (`collection-artifact.sha256`), `collection-verify` passed with
      the tag (`collection-report.md`, contents in `collection-contents.txt`)
      and `collection-install` installed and ran it on a clean controller
      (`docs/collection-artifact.md`).
- [ ] Write the version's release notes in `docs/releases/<version>.md`
      (installation from the artifact, supported platforms from the newest
      platform package evidence, migration, rollback), as
      `docs/releases/0.1.0.md` does, and link them from README and
      `docs/collection-artifact.md`.
- [ ] The tag pipeline's `release_evidence` job passed: it checks the tag
      against `galaxy.yml` and every file against the digest its job
      recorded, and keeps `release-evidence/release-evidence.json`,
      `release-evidence.md`, the release notes and `SHA256SUMS` without
      expiry. Its `publish.enabled` stays `false` until publishing is decided
      (catalog#7).
- [ ] The same job wrote `release-evidence/provenance.intoto.json`, the
      provenance attestation of the tarball, and `release-evidence.json`
      names it under `attestation`. Check its subject digest against
      `SHA256SUMS` (see [Provenance attestation](#provenance-attestation)).
      The last pipeline on `main` before the tag has a green
      `release_evidence_dry_run` job.
- [ ] The tag pipeline's `gitleaks` and `dependency-scan` jobs passed, and any
      exception in `ci/gitleaks.toml` or `ci/osv-scanner.toml` was reviewed
      and has not expired (see
      [Secret and dependency scanning](#secret-and-dependency-scanning)).
- [ ] Rebuild with `scripts/build-collection.sh` from the tagged commit and
      compare its SHA-256 with the CI job's.
- [ ] Sign the Git tag and collection artifact when the release key is
      available (catalog#9); sign the provenance attestation with them.
- [ ] Publish the GitHub/GitLab release notes and registry artifact.
- [ ] Link the tag pipeline's `release_assets` artifacts on the release page
      beside the collection: `collection.cdx.json` (the dependency-complete
      SBOM, `docs/sbom.md`), `collection.sha256` and `ci-toolchain.txt`,
      and the `catalog-tools` diagnostics binary with `catalog-tools.sha256`:
      hosts install it from that link with `workstation_catalog_tools_install_url` and
      `workstation_catalog_tools_install_sha256` (`docs/troubleshooting.md`).
      The `sbom` job has already validated the SBOM against the CycloneDX
      schema and checked that it lists every declared dependency.
- [ ] Review the dependency register (`docs/dependency-register.md`): re-read
      each entry's `support.evidence` page, update dates and status, and set
      `reviewed`. The tag pipeline's `tools` job fails on an untracked alert or
      a review older than `review_interval_days`.
- [ ] Record the release URL, artifact checksum, CI pipeline, documentation
      URL, and compatibility evidence in the dated evidence log.
- [ ] Copy the `provenance` job's `ci-toolchain.txt` (image digest, Python,
      locked tooling, collections) into the same evidence log
      (`docs/ci-toolchain.md`).
- [ ] Compare the repository description and the release page with
      `docs/project-identity.md`; `galaxy.yml`, README, `SECURITY.md` and that
      page must agree (CI checks the files, not the hosting settings).
- [ ] For a security fix, add the `### Security` changelog line with fixed and
      affected versions and link the published advisory.
- [ ] Announce breaking changes and security fixes clearly to downstream users.

## Provenance attestation

Every release tag gets a provenance attestation for its collection tarball
(catalog#19). The `release_evidence` job writes it with
`scripts/release_evidence.py`, next to `release-evidence.json`, as
`release-evidence/provenance.intoto.json`: an
[in-toto Statement v1](https://github.com/in-toto/attestation/blob/main/spec/v1/statement.md)
whose predicate is [SLSA provenance v1](https://slsa.dev/spec/v1.0/provenance).

| Field | What it holds |
| --- | --- |
| `subject` | the tarball, `<namespace>-<name>-<version>.tar.gz`, and its SHA-256: the reproducible build, held to `collection-artifact.sha256` and `collection.sha256` |
| `buildDefinition.buildType` | this section, at the default branch |
| `buildDefinition.externalParameters` | the source (`git+<project>.git`, the tag's ref, the commit), the collection, version and tag, and `dry_run` |
| `buildDefinition.internalParameters` | the build script, the pipeline URL and the job image |
| `buildDefinition.resolvedDependencies` | the commit (`gitCommit`) and `ci-toolchain.txt`, the locked toolchain, by SHA-256 |
| `runDetails.builder` | the GitLab runner of the job (`<project>/-/runners/<id>`, as GitLab's own SLSA provenance names it) and its version |
| `runDetails.metadata` | the job URL as `invocationId` and the time the job started |
| `runDetails.byproducts` | the SBOM (`collection.cdx.json`), `collection.sha256` and `collection-report.md`, each by SHA-256 and download link |

The attestation is unsigned until the release key exists (catalog#9). Until
then its integrity comes from the same place as every other release file: the
tag pipeline built it, `SHA256SUMS` lists it, and `release-evidence.json`
records its SHA-256. The tarball's digest in it can be checked by anyone with
the tarball:

```sh
sha256sum curiosity-workstation-<version>.tar.gz
python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["subject"][0]["digest"]["sha256"])' release-evidence/provenance.intoto.json
```

Nothing publishes it. `release-evidence.json` keeps `"publish": {"enabled":
false}`, and `tests/test_release_evidence.py` fails while any job pushes to a
registry or creates a release.

The release path is proven before any tag. Every ready merge request and every
pipeline on `main` runs `release_evidence_dry_run`: the same script with
`--dry-run` on the same inputs (the provenance, tools, collection-verify and
platform-evidence artifacts, after collection-install and third_party passed).
It takes the tag `galaxy.yml` would get, links the documentation at the
commit, marks `release-evidence.json` and the attestation `"dry_run": true`
with the branch as the source ref, and keeps them for 30 days. A tag never runs
it.

## Secret and dependency scanning

Two jobs gate every ready merge request, merge train, `main` and tag pipeline
(tiers T2 and T3, `docs/ci-toolchain.md`); a Draft keeps the fast lane, where
the template's `secret_detection` and `secret_hygiene` still run.

- `gitleaks` scans the checked-out tree with every gitleaks default rule
  and, in a merge request, each commit of the source branch since the merge
  base, so a secret added and removed again in the branch still stops it. It
  fails on any finding. Output and `gitleaks-report*.json` are redacted.
- `dependency-scan` runs osv-scanner over `ci/requirements.txt` (the locked
  build and CI tooling) and `tools/Cargo.lock` (`catalog-tools`, which
  ships with a release) and fails on any known vulnerability.
  `dependency-scan.json` keeps the full result.

Both download a pinned release and check it against its SHA-256. Before the
real scan, each must find a synthetic canary built at run time outside the
checkout (a fake GitHub token, a lockfile pinning requests 2.19.1); a scanner
that finds nothing, or cannot reach its database, fails closed. An exit code
that is neither clean nor a finding is reported as a scanner error, never as a
pass.

Severity. Any finding fails, whatever its severity. A leaked secret is always
treated as real: remove it, rotate it, and when it reached `main`, follow the
[vulnerability response runbook](vulnerability-response.md). A vulnerable
dependency is fixed by a bump (Renovate, or `ci/requirements.in` and the lock).
The runbook's critical and high clocks apply to a vulnerability that reaches a
released artifact.

Overrides. An exception is the last resort, reviewed by a second maintainer,
and `tests/test_supply_chain_scans.py` holds its form:

- `ci/gitleaks.toml`: an `[[allowlists]]` entry with a description that
  names its issue, excepting paths or exact stop words only, never a rule, a
  pattern over every file or a commit;
- `ci/osv-scanner.toml`: an `[[IgnoredVulns]]` entry with the advisory id,
  a reason naming the issue that tracks the fix, and `ignoreUntil` at most 90
  days ahead; when it passes, the job fails again until the exception is
  reviewed anew or the dependency is fixed.
