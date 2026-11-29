//! End-to-end: `catalog-tools collection verify` on a small checkout and
//! artifacts built in a temporary directory.

use std::fs;
use std::path::{Path, PathBuf};

use catalog_tools::collection::{self, Report, sha256_hex};
use flate2::Compression;
use flate2::write::GzEncoder;

const GALAXY: &str = "---
namespace: curiosity
name: workstation
version: 0.1.0
readme: README.md
authors:
  - Curiosity Research Corporation
description: Test collection.
license:
  - Apache-2.0
repository: https://example.net/catalog
dependencies:
  community.general: '>=12.0.0'
";

const POLICY: &str = "---
allowed:
  - MANIFEST.json
  - FILES.json
  - README.md
  - CHANGELOG.md
  - LICENSE
  - requirements.yml
  - meta/
  - roles/
denied:
  - '*.tar.gz'
  - __pycache__
  - local-vars.yml
required:
  - MANIFEST.json
  - FILES.json
  - README.md
  - LICENSE
  - CHANGELOG.md
  - requirements.yml
  - meta/runtime.yml
";

const CI_COLLECTIONS: &str = "---
collections:
  - name: community.general
    version: '14.0.1'
";

const REQUIREMENTS: &str = "---
collections:
  - name: community.general
    version: '>=12.0.0'
";

const ROLE_META: &str = "---
galaxy_info:
  author: Curiosity Research Corporation
  description: A test role.
  license: Apache-2.0
  min_ansible_version: '2.15'
  platforms:
    - name: Ubuntu
      versions: [all]
  galaxy_tags: [linux, workstation]
dependencies: []
";

const SPECS: &str = "---
argument_specs:
  main:
    short_description: Test role
    options: {}
";

const CHANGELOG: &str = "# Changelog

## [Unreleased]

- Work in progress.

## [0.1.0] - planned

The first release.
";

fn base_files() -> Vec<(String, Vec<u8>)> {
    [
        ("README.md", "# Test\n"),
        ("LICENSE", "Apache License\n"),
        ("CHANGELOG.md", CHANGELOG),
        ("requirements.yml", REQUIREMENTS),
        ("meta/runtime.yml", "---\nrequires_ansible: '>=2.15.0'\n"),
        (
            "roles/r/tasks/main.yml",
            "---\n- name: Nothing\n  ansible.builtin.debug:\n    msg: ok\n",
        ),
        ("roles/r/meta/main.yml", ROLE_META),
        ("roles/r/meta/argument_specs.yml", SPECS),
    ]
    .into_iter()
    .map(|(name, text)| (name.to_owned(), text.as_bytes().to_vec()))
    .collect()
}

/// Write an artifact the way `ansible-galaxy collection build` lays it out:
/// MANIFEST.json and FILES.json with the digests of `files`.
fn build(path: &Path, files: &[(String, Vec<u8>)], manifest_version: &str) {
    let listed: Vec<serde_json::Value> = std::iter::once(serde_json::json!({
        "name": ".", "ftype": "dir", "chksum_type": null, "chksum_sha256": null, "format": 1
    }))
    .chain(files.iter().map(|(name, data)| {
        serde_json::json!({
            "name": name, "ftype": "file", "chksum_type": "sha256",
            "chksum_sha256": sha256_hex(data), "format": 1
        })
    }))
    .collect();
    let files_json = serde_json::to_vec(&serde_json::json!({"files": listed, "format": 1}))
        .expect("serialise FILES.json");
    let manifest = serde_json::json!({
        "collection_info": {
            "namespace": "curiosity", "name": "workstation", "version": manifest_version,
            "readme": "README.md", "authors": ["Curiosity Research Corporation"],
            "description": "Test collection.", "license": ["Apache-2.0"],
            "repository": "https://example.net/catalog",
            "dependencies": {"community.general": ">=12.0.0"},
            "tags": [], "documentation": null, "homepage": null, "issues": null
        },
        "file_manifest_file": {
            "name": "FILES.json", "ftype": "file", "chksum_type": "sha256",
            "chksum_sha256": sha256_hex(&files_json), "format": 1
        },
        "format": 1
    });
    let manifest = serde_json::to_vec(&manifest).expect("serialise MANIFEST.json");
    let file = fs::File::create(path).expect("create archive");
    let mut builder = tar::Builder::new(GzEncoder::new(file, Compression::default()));
    let mut members = vec![
        ("MANIFEST.json".to_owned(), manifest),
        ("FILES.json".to_owned(), files_json),
    ];
    members.extend(files.iter().cloned());
    for (name, data) in members {
        let mut header = tar::Header::new_gnu();
        header.set_size(data.len() as u64);
        header.set_mode(0o644);
        header.set_cksum();
        builder
            .append_data(&mut header, &name, data.as_slice())
            .expect("append entry");
    }
    builder
        .into_inner()
        .expect("finish tar")
        .finish()
        .expect("finish gzip");
}

struct Checkout {
    _dir: tempfile::TempDir,
    root: PathBuf,
}

fn write(root: &Path, relative: &str, text: &str) {
    let path = root.join(relative);
    fs::create_dir_all(path.parent().expect("has a parent")).expect("create directory");
    fs::write(path, text).expect("write file");
}

fn checkout() -> Checkout {
    let dir = tempfile::tempdir().expect("temporary directory");
    let root = dir.path().to_path_buf();
    write(&root, "galaxy.yml", GALAXY);
    write(&root, "ci/collection-contents.yml", POLICY);
    write(&root, "ci/requirements.yml", CI_COLLECTIONS);
    Checkout { _dir: dir, root }
}

fn verify(checkout: &Checkout, files: &[(String, Vec<u8>)], tag: Option<&str>) -> Report {
    let archive = checkout.root.join("curiosity-workstation-0.1.0.tar.gz");
    build(&archive, files, "0.1.0");
    collection::verify(&checkout.root, &archive, tag).expect("the artifact is readable")
}

fn problems(report: &Report, check: &str) -> Vec<String> {
    report
        .checks
        .iter()
        .find(|item| item.name == check)
        .unwrap_or_else(|| panic!("{check} ran"))
        .problems
        .clone()
}

#[test]
fn a_clean_artifact_passes() {
    let checkout = checkout();
    let report = verify(&checkout, &base_files(), None);
    assert!(report.passed(), "{}", collection::render(&report));
    let listing = collection::listing(&report.artifact);
    assert!(listing.contains("roles/r/meta/main.yml"));
    assert!(collection::render(&report).contains(&report.artifact.sha256));
}

#[test]
fn unintended_files_are_named() {
    let checkout = checkout();
    let mut files = base_files();
    files.push(("ci/requirements.txt".into(), b"pins\n".to_vec()));
    files.push(("roles/r/files/__pycache__/x.pyc".into(), b"\0".to_vec()));
    files.push(("roles/r/vars/local-vars.yml".into(), b"x: 1\n".to_vec()));
    let mut key = String::from("-----BEGIN RSA ");
    key.push_str(
        "PRIVATE KEY-----\nMIIEowIBAAKCAQEAu1SU1LfVLPHCozMxH2Mo4lgOEePzNm0tRgeLezV6ffAt0gunVTLw\n",
    );
    files.push(("roles/r/files/id".into(), key.into_bytes()));
    let found = problems(&verify(&checkout, &files, None), "contents");
    let joined = found.join("\n");
    assert!(
        joined.contains("ci/requirements.txt: not allowed"),
        "{joined}"
    );
    assert!(
        joined.contains("x.pyc: denied by \"__pycache__\""),
        "{joined}"
    );
    assert!(joined.contains("local-vars.yml: denied"), "{joined}");
    assert!(
        joined.contains("roles/r/files/id: holds a private key"),
        "{joined}"
    );
    assert!(
        !joined.contains("MIIE"),
        "a problem must not print key material"
    );
}

#[test]
fn missing_and_tampered_files_are_found() {
    let checkout = checkout();
    let files: Vec<_> = base_files()
        .into_iter()
        .filter(|(name, _)| name != "meta/runtime.yml")
        .collect();
    let report = verify(&checkout, &files, None);
    assert!(
        problems(&report, "contents")
            .iter()
            .any(|p| p.contains("meta/runtime.yml: required"))
    );
    assert!(
        problems(&report, "collection-metadata")
            .iter()
            .any(|p| p.contains("meta/runtime.yml is missing"))
    );

    // A file changed after FILES.json was written, and one FILES.json never listed.
    let archive = checkout.root.join("curiosity-workstation-0.1.0.tar.gz");
    build(&archive, &base_files(), "0.1.0");
    let mut artifact = collection::Artifact::read(&archive).expect("readable");
    for entry in &mut artifact.entries {
        if entry.path == "README.md" {
            entry.data = b"# Changed\n".to_vec();
        }
    }
    let mut extra = artifact.entries[0].clone();
    extra.path = "roles/r/files/extra.txt".into();
    artifact.entries.push(extra);
    let found = collection::check_manifests(&artifact).join("\n");
    assert!(found.contains("README.md: SHA-256"), "{found}");
    assert!(
        found.contains("roles/r/files/extra.txt: in the artifact but not in FILES.json"),
        "{found}"
    );
}

#[test]
fn metadata_dependencies_and_changelog_are_held_to_the_checkout() {
    let checkout = checkout();
    write(
        &checkout.root,
        "ci/requirements.yml",
        "---\ncollections:\n  - name: community.general\n    version: '11.0.0'\n",
    );
    let mut files = base_files();
    for (name, data) in &mut files {
        match name.as_str() {
            "requirements.yml" => *data = b"---\ncollections:\n  - community.general\n".to_vec(),
            "roles/r/meta/main.yml" => {
                *data = ROLE_META
                    .replace("min_ansible_version: '2.15'", "min_ansible_version: '2.14'")
                    .replace("license: Apache-2.0", "license: MIT")
                    .into_bytes();
            }
            "CHANGELOG.md" => *data = format!("{CHANGELOG}\n## [0.2.0]\n\nLater.\n").into_bytes(),
            _ => {}
        }
    }
    let report = verify(&checkout, &files, Some("v0.1.0"));
    let dependencies = problems(&report, "dependencies").join("\n");
    assert!(
        dependencies.contains("tests community.general 11.0.0, outside"),
        "{dependencies}"
    );
    assert!(
        dependencies.contains("requirements.yml asks for community.general *"),
        "{dependencies}"
    );
    let roles = problems(&report, "role-metadata").join("\n");
    assert!(
        roles.contains("license MIT is not one of the collection's licenses"),
        "{roles}"
    );
    let metadata = problems(&report, "collection-metadata").join("\n");
    assert!(
        metadata.contains("min_ansible_version is 2.14"),
        "{metadata}"
    );
    let changelog = problems(&report, "changelog").join("\n");
    assert!(
        changelog.contains("section for 0.2.0, later than"),
        "{changelog}"
    );
    assert!(changelog.contains("not dated"), "{changelog}");
}

#[test]
fn a_release_tag_must_name_the_version() {
    let checkout = checkout();
    let mut files = base_files();
    for (name, data) in &mut files {
        if name == "CHANGELOG.md" {
            *data = CHANGELOG.replace("- planned", "- 2026-12-01").into_bytes();
        }
    }
    assert!(verify(&checkout, &files, Some("v0.1.0")).passed());
    let wrong = problems(&verify(&checkout, &files, Some("v0.2.0")), "changelog");
    assert!(
        wrong
            .iter()
            .any(|p| p.contains("does not name the collection version"))
    );
}

#[test]
fn the_manifest_must_match_galaxy_yml() {
    let checkout = checkout();
    let archive = checkout.root.join("curiosity-workstation-0.1.0.tar.gz");
    build(&archive, &base_files(), "0.1.1");
    let report = collection::verify(&checkout.root, &archive, None).expect("readable");
    let metadata = problems(&report, "collection-metadata").join("\n");
    assert!(
        metadata.contains("MANIFEST.json version is \"0.1.1\""),
        "{metadata}"
    );
    assert!(
        metadata.contains("the build names it curiosity-workstation-0.1.1.tar.gz"),
        "{metadata}"
    );
}
