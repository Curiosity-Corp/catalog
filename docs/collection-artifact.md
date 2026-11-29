# The collection artifact

`curiosity.workstation` ships as one Ansible collection tarball,
`curiosity-workstation-<version>.tar.gz`. This page says how it is built, what
may be in it, what CI checks before anyone uses it, and how to check a copy you
were given (catalog#6).

## Build

```bash
scripts/build-collection.sh            # or: make collection
```

The script builds from `git archive HEAD`, a fresh export of the committed
tree, so untracked files, CI job artifacts and local state never get in. It
builds twice, the second time in another directory with umask 077 and another
time zone, normalises both (`scripts/normalize_collection_artifact.py`: fixed
order, owner, modes and `SOURCE_DATE_EPOCH`, default 0) and fails unless the
two are byte for byte the same. It writes the tarball and
`collection-artifact.sha256` (`sha256sum` format). The same commit gives the
same SHA-256 on any machine with the ansible-core of `ci/requirements.txt`.

## What may be in it

`ci/collection-contents.yml` is the policy:

- `allowed`: the top-level files and directories that may ship (roles, meta,
  playbooks, examples, docs, the licence and governance documents,
  `requirements.yml`);
- `denied`: patterns that never ship anywhere in the tree (archives, caches,
  virtual environments, CI collections, `local-vars.yml`, vault files, private
  keys, reports);
- `required`: files the artifact must have.

`galaxy.yml` `build_ignore` keeps repository tooling (`ci/`, `tests/`,
`scripts/`, `tools/`, linter and Renovate configuration) out. A file that
`build_ignore` misses and the policy does not allow fails the
`collection-verify` job by name. Content is also scanned for private key
material; a hit names the file, never the key.

## What CI checks

Every merge request and tag pipeline runs three jobs in the `package` stage:

| Job | What it proves |
| --- | --- |
| `collection` | The build is reproducible (two builds, one digest). Keeps the tarball and `collection-artifact.sha256`. |
| `collection-verify` | `catalog-tools collection verify`: contents against the policy; `MANIFEST.json` and `FILES.json` true to every file; collection metadata (`galaxy.yml` equals the manifest, `meta/runtime.yml` floor equals the roles' `min_ansible_version`); role metadata (`tasks/main.yml`, `meta/main.yml`, `argument_specs.main` when present); dependency constraints (each has a lower bound, `requirements.yml` equals the manifest, CI's pin in `ci/requirements.yml` satisfies the range); the changelog (a section for the version and none later; on a tag, the tag names the version and the section is dated). Keeps `collection-report.md` (every check and the SHA-256) and `collection-contents.txt` (SHA-256, size, mode and path of every file). |
| `collection-install` | A clean controller: an empty collection path outside the checkout, no `ansible.cfg`, dependencies as a user resolves `requirements.yml`, every install `--offline`. It installs the artifact, runs `ansible-galaxy collection verify`, lists the roles with `ansible-doc`, syntax-checks and lists the tasks of a playbook that uses every role by its fully qualified name, syntax-checks `curiosity.workstation.site`, and runs `curiosity.workstation.developer_workstation`'s read-only `validate-config` entry point with every example variables file. Logs every step in `collection-install/`. |

The `sbom`, `third_party`, `provenance` and, on a tag, `release_assets`
and `release_evidence` jobs take the same tarball.

## Release

A release tag `v<version>` adds `release_evidence` after every job above has
passed. `scripts/release_evidence.py` checks that the tag names the
`galaxy.yml` version and that the artifact, SBOM and toolchain record are the
files the earlier jobs checked, then keeps, without expiry,
`release-evidence/release-evidence.json` (each file with its SHA-256 and
download link, the CI pipeline, the documentation at the tag), a readable
`release-evidence.md`, the version's release notes and `SHA256SUMS` over the
set. No job publishes: `release-evidence.json` records
`"publish": {"enabled": false}` and is what a publish step will read once
publishing is decided (catalog#7).

How to install a release from the artifact, which platforms it supports,
migration from a git checkout and rollback:
[0.1.0 release notes](releases/0.1.0.md).

## Check a copy

```bash
sha256sum -c collection-artifact.sha256
catalog-tools collection verify --root . --archive curiosity-workstation-0.1.0.tar.gz \
  --report collection-report.md --listing collection-contents.txt
```

Run it in a checkout of the commit the artifact came from; add
`--release-tag <tag>` for a release. Exit 0 means every check passed, 1 that
the report names problems.
