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
- [ ] Rebuild with `scripts/build-collection.sh` from the tagged commit and
      compare its SHA-256 with the CI job's.
- [ ] Sign the Git tag and collection artifact when the release key is
      available; publish provenance/attestation metadata.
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
