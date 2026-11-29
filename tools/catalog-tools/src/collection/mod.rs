//! The built collection artifact checked against what it should be (catalog#6,
//! docs/collection-artifact.md).
//!
//! [verify] reads a `namespace-name-version.tar.gz` built by
//! `ansible-galaxy collection build` and the checkout it came from, and runs six
//! checks, each reporting every problem it finds:
//!
//! - `contents`: every file is allowed by `ci/collection-contents.yml`, none
//!   matches a denied name, the required files are there, no path is unsafe,
//!   there are no links or special files, and no file holds a private key;
//! - `manifests`: `FILES.json` lists exactly the artifact's files with their
//!   SHA-256, and `MANIFEST.json` holds the digest of `FILES.json`;
//! - `collection-metadata`: `MANIFEST.json` agrees with `galaxy.yml`, the names
//!   and version are valid, the file name matches, and `meta/runtime.yml`
//!   states the Ansible versions the roles support;
//! - `role-metadata`: every role has `tasks/main.yml` and valid `meta/main.yml`
//!   galaxy information, and an argument specification, where the role has
//!   one, has a `main` entry point;
//! - `dependencies`: every dependency has a valid range with a lower bound,
//!   `requirements.yml` asks for the same, and the exact version CI tests
//!   (`ci/requirements.yml`) is inside that range;
//! - `changelog`: `CHANGELOG.md` has a section for this version and none for a
//!   later one; on a release tag the tag names this version and the section is
//!   dated.

pub mod version;

use std::collections::{BTreeMap, BTreeSet};
use std::fmt::Write as _;
use std::io::Read;
use std::path::Path;
use std::sync::LazyLock;

use anyhow::{Context, Result, bail};
use flate2::read::GzDecoder;
use regex::Regex;
use serde::Deserialize;
use serde_json::Value as Json;
use serde_norway::Value;
use sha2::{Digest, Sha256};

use version::{Constraint, Version};

/// The contents policy, relative to the checkout.
pub const POLICY: &str = "ci/collection-contents.yml";

/// What the artifact may and must contain (`ci/collection-contents.yml`).
#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Policy {
    /// Exact paths, or directory prefixes ending in `/`.
    pub allowed: Vec<String>,
    /// Name patterns (`*` matches any run of characters) that no path
    /// component may match.
    pub denied: Vec<String>,
    /// Paths that must be present as files.
    pub required: Vec<String>,
}

impl Policy {
    pub fn load(root: &Path) -> Result<Self> {
        let path = root.join(POLICY);
        let text = crate::yaml::read(&path)?;
        serde_norway::from_str(&text).with_context(|| format!("{}: invalid policy", path.display()))
    }

    fn allows(&self, path: &str) -> bool {
        self.allowed.iter().any(|allowed| {
            if allowed.ends_with('/') {
                path.starts_with(allowed.as_str())
            } else {
                path == allowed
            }
        })
    }

    /// The denied pattern a component of `path` matches, if any.
    fn denies(&self, path: &str) -> Option<&str> {
        path.split('/').find_map(|component| {
            self.denied
                .iter()
                .find(|pattern| wildcard(pattern, component))
                .map(String::as_str)
        })
    }
}

/// True when `text` matches `pattern`, where `*` matches any run of characters.
pub fn wildcard(pattern: &str, text: &str) -> bool {
    let parts: Vec<&str> = pattern.split('*').collect();
    if parts.len() == 1 {
        return pattern == text;
    }
    let first = parts[0];
    let last = parts[parts.len() - 1];
    if text.len() < first.len() + last.len() || !text.starts_with(first) || !text.ends_with(last) {
        return false;
    }
    let mut rest = &text[first.len()..text.len() - last.len()];
    for middle in &parts[1..parts.len() - 1] {
        match rest.find(middle) {
            Some(index) => rest = &rest[index + middle.len()..],
            None => return false,
        }
    }
    true
}

/// What one archive member is.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum EntryKind {
    File,
    Directory,
    /// A symbolic or hard link, with its target.
    Link(String),
    /// Anything else (device, FIFO, ...), with the tar type.
    Other(String),
}

/// One archive member.
#[derive(Debug, Clone)]
pub struct Entry {
    /// The path without a leading `./` or trailing `/`.
    pub path: String,
    pub kind: EntryKind,
    pub mode: u32,
    pub data: Vec<u8>,
}

impl Entry {
    pub fn sha256(&self) -> String {
        sha256_hex(&self.data)
    }
}

/// A built collection artifact, read whole.
#[derive(Debug)]
pub struct Artifact {
    /// The file name, such as `curiosity-workstation-0.1.0.tar.gz`.
    pub name: String,
    pub sha256: String,
    pub size: u64,
    pub entries: Vec<Entry>,
}

impl Artifact {
    pub fn read(path: &Path) -> Result<Self> {
        let bytes =
            std::fs::read(path).with_context(|| format!("cannot read {}", path.display()))?;
        let name = path
            .file_name()
            .map(|name| name.to_string_lossy().into_owned())
            .unwrap_or_default();
        let mut archive = tar::Archive::new(GzDecoder::new(bytes.as_slice()));
        let mut entries = Vec::new();
        let members = archive
            .entries()
            .with_context(|| format!("{} is not a gzip-compressed tar archive", path.display()))?;
        for member in members {
            let mut member =
                member.with_context(|| format!("cannot read an entry of {}", path.display()))?;
            let raw = member
                .path()
                .with_context(|| format!("an entry of {} has an unreadable path", path.display()))?
                .to_string_lossy()
                .into_owned();
            let entry_path = clean_path(&raw);
            let entry_type = member.header().entry_type();
            let mode = member.header().mode().unwrap_or(0);
            let link = member
                .link_name()
                .ok()
                .flatten()
                .map(|target| target.to_string_lossy().into_owned())
                .unwrap_or_default();
            let kind = if entry_type.is_file() {
                EntryKind::File
            } else if entry_type.is_dir() {
                EntryKind::Directory
            } else if entry_type.is_symlink() || entry_type.is_hard_link() {
                EntryKind::Link(link)
            } else {
                EntryKind::Other(format!("{entry_type:?}"))
            };
            let mut data = Vec::new();
            if kind == EntryKind::File {
                member
                    .read_to_end(&mut data)
                    .with_context(|| format!("cannot read {entry_path} in {}", path.display()))?;
            }
            entries.push(Entry {
                path: entry_path,
                kind,
                mode,
                data,
            });
        }
        Ok(Self {
            name,
            sha256: sha256_hex(&bytes),
            size: bytes.len() as u64,
            entries,
        })
    }

    /// The file at `path`, if the artifact has one.
    pub fn file(&self, path: &str) -> Option<&Entry> {
        self.entries
            .iter()
            .find(|entry| entry.kind == EntryKind::File && entry.path == path)
    }

    pub fn files(&self) -> impl Iterator<Item = &Entry> {
        self.entries
            .iter()
            .filter(|entry| entry.kind == EntryKind::File)
    }

    fn json(&self, path: &str) -> Result<Json, String> {
        let entry = self
            .file(path)
            .ok_or_else(|| format!("{path} is missing"))?;
        serde_json::from_slice(&entry.data).map_err(|error| format!("{path} is not JSON: {error}"))
    }

    fn yaml(&self, path: &str) -> Result<Value, String> {
        let entry = self
            .file(path)
            .ok_or_else(|| format!("{path} is missing"))?;
        let text =
            std::str::from_utf8(&entry.data).map_err(|_| format!("{path} is not UTF-8 text"))?;
        crate::yaml::parse(text, path).map_err(|error| format!("{error:#}"))
    }
}

fn clean_path(raw: &str) -> String {
    let mut path = raw;
    while let Some(rest) = path.strip_prefix("./") {
        path = rest;
    }
    path.trim_end_matches('/').to_owned()
}

/// Lower-case hexadecimal SHA-256 of `bytes`.
pub fn sha256_hex(bytes: &[u8]) -> String {
    Sha256::digest(bytes)
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect()
}

/// One check and the problems it found (none: it passed).
#[derive(Debug)]
pub struct Check {
    pub name: &'static str,
    pub problems: Vec<String>,
}

/// The result of [verify].
#[derive(Debug)]
pub struct Report {
    pub artifact: Artifact,
    pub checks: Vec<Check>,
}

impl Report {
    pub fn passed(&self) -> bool {
        self.checks.iter().all(|check| check.problems.is_empty())
    }

    pub fn problem_count(&self) -> usize {
        self.checks.iter().map(|check| check.problems.len()).sum()
    }
}

/// Check the artifact at `archive` against the checkout at `root`. On a release
/// pipeline, `release_tag` is the Git tag being released.
pub fn verify(root: &Path, archive: &Path, release_tag: Option<&str>) -> Result<Report> {
    let policy = Policy::load(root)?;
    let galaxy = crate::yaml::load(&root.join("galaxy.yml"))?;
    let ci_requirements = crate::yaml::load(&root.join("ci/requirements.yml"))?;
    let artifact = Artifact::read(archive)?;
    if artifact.entries.is_empty() {
        bail!("{} holds no files", archive.display());
    }
    let info = artifact
        .json("MANIFEST.json")
        .ok()
        .and_then(|manifest| manifest.get("collection_info").cloned())
        .unwrap_or(Json::Null);
    let checks = vec![
        Check {
            name: "contents",
            problems: check_contents(&policy, &artifact),
        },
        Check {
            name: "manifests",
            problems: check_manifests(&artifact),
        },
        Check {
            name: "collection-metadata",
            problems: check_collection_metadata(&galaxy, &info, &artifact),
        },
        Check {
            name: "role-metadata",
            problems: check_role_metadata(&info, &artifact),
        },
        Check {
            name: "dependencies",
            problems: check_dependencies(&info, &artifact, &ci_requirements),
        },
        Check {
            name: "changelog",
            problems: check_changelog(&info, &artifact, release_tag),
        },
    ];
    Ok(Report { artifact, checks })
}

/// A PEM private key with a body (a marker alone, as in a scanner rule, is not one).
static PRIVATE_KEY: LazyLock<regex::bytes::Regex> = LazyLock::new(|| {
    regex::bytes::Regex::new(
        r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----\r?\n(?:[A-Za-z-]+: [^\n]*\n)*\r?\n?[A-Za-z0-9+/=]{32,}",
    )
    .expect("valid private key pattern")
});

/// The `contents` check.
pub fn check_contents(policy: &Policy, artifact: &Artifact) -> Vec<String> {
    let mut problems = Vec::new();
    let mut seen = BTreeSet::new();
    for entry in &artifact.entries {
        let path = entry.path.as_str();
        if path.is_empty() {
            if entry.kind != EntryKind::Directory {
                problems.push("an entry has an empty path".to_owned());
            }
            continue;
        }
        if path.starts_with('/') || path.split('/').any(|part| part == ".." || part.is_empty()) {
            problems.push(format!("{path}: unsafe path (absolute, empty part or ..)"));
            continue;
        }
        if !seen.insert(path.to_owned()) {
            problems.push(format!("{path}: appears more than once"));
        }
        if let Some(pattern) = policy.denies(path) {
            problems.push(format!("{path}: denied by \"{pattern}\" ({POLICY})"));
        }
        match &entry.kind {
            EntryKind::Directory => {}
            EntryKind::Link(target) => problems.push(format!(
                "{path}: a link to {target}; the collection ships no links"
            )),
            EntryKind::Other(kind) => {
                problems.push(format!("{path}: a {kind} entry, not a file or directory"));
            }
            EntryKind::File => {
                if !policy.allows(path) {
                    problems.push(format!("{path}: not allowed by {POLICY}"));
                }
                if PRIVATE_KEY.is_match(&entry.data) {
                    problems.push(format!("{path}: holds a private key"));
                }
            }
        }
    }
    for required in &policy.required {
        if artifact.file(required).is_none() {
            problems.push(format!("{required}: required by {POLICY} but missing"));
        }
    }
    problems
}

/// The `manifests` check.
pub fn check_manifests(artifact: &Artifact) -> Vec<String> {
    let mut problems = Vec::new();
    let manifest = match artifact.json("MANIFEST.json") {
        Ok(manifest) => manifest,
        Err(problem) => return vec![problem],
    };
    let files = match artifact.json("FILES.json") {
        Ok(files) => files,
        Err(problem) => return vec![problem],
    };
    let files_digest = artifact.file("FILES.json").map(Entry::sha256);
    let declared = manifest
        .pointer("/file_manifest_file/chksum_sha256")
        .and_then(Json::as_str);
    if declared != files_digest.as_deref() {
        problems.push(format!(
            "MANIFEST.json gives FILES.json the SHA-256 {}, the file has {}",
            declared.unwrap_or("(none)"),
            files_digest.as_deref().unwrap_or("(none)")
        ));
    }
    let Some(listed) = files.get("files").and_then(Json::as_array) else {
        problems.push("FILES.json has no files list".to_owned());
        return problems;
    };
    let mut listed_files = BTreeSet::new();
    for item in listed {
        let name = clean_path(item.get("name").and_then(Json::as_str).unwrap_or_default());
        let ftype = item.get("ftype").and_then(Json::as_str).unwrap_or_default();
        match ftype {
            "dir" => {
                let prefix = format!("{name}/");
                let present = name.is_empty()
                    || name == "."
                    || artifact
                        .entries
                        .iter()
                        .any(|entry| entry.path == name || entry.path.starts_with(&prefix));
                if !present {
                    problems.push(format!(
                        "FILES.json lists the directory {name}, the artifact has none"
                    ));
                }
            }
            "file" => {
                let expected = item.get("chksum_sha256").and_then(Json::as_str);
                match artifact.file(&name) {
                    None => problems.push(format!(
                        "FILES.json lists {name}, the artifact has no such file"
                    )),
                    Some(entry) => {
                        let actual = entry.sha256();
                        if expected != Some(actual.as_str()) {
                            problems.push(format!(
                                "{name}: SHA-256 {actual}, FILES.json says {}",
                                expected.unwrap_or("(none)")
                            ));
                        }
                    }
                }
                listed_files.insert(name);
            }
            other => problems.push(format!(
                "FILES.json lists {name} with unknown ftype \"{other}\""
            )),
        }
    }
    for entry in artifact.files() {
        let path = entry.path.as_str();
        if path != "MANIFEST.json" && path != "FILES.json" && !listed_files.contains(path) {
            problems.push(format!("{path}: in the artifact but not in FILES.json"));
        }
    }
    problems
}

/// The keys of `collection_info` that `galaxy.yml` sets and the build copies.
const COPIED_KEYS: [&str; 13] = [
    "namespace",
    "name",
    "version",
    "readme",
    "authors",
    "description",
    "license",
    "tags",
    "dependencies",
    "repository",
    "documentation",
    "homepage",
    "issues",
];

static NAME: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^[a-z][a-z0-9_]*$").expect("valid name pattern"));

fn info_text<'a>(info: &'a Json, key: &str) -> &'a str {
    info.get(key).and_then(Json::as_str).unwrap_or_default()
}

/// The `collection-metadata` check.
pub fn check_collection_metadata(galaxy: &Value, info: &Json, artifact: &Artifact) -> Vec<String> {
    if !info.is_object() {
        return vec!["MANIFEST.json has no collection_info".to_owned()];
    }
    let galaxy_json = match serde_json::to_value(galaxy) {
        Ok(value) => value,
        Err(error) => return vec![format!("galaxy.yml cannot be read as data: {error}")],
    };
    let mut problems = Vec::new();
    for key in COPIED_KEYS {
        let Some(expected) = galaxy_json.get(key) else {
            continue;
        };
        let actual = info.get(key).unwrap_or(&Json::Null);
        if actual != expected {
            problems.push(format!(
                "MANIFEST.json {key} is {actual}, galaxy.yml says {expected}"
            ));
        }
    }
    let namespace = info_text(info, "namespace");
    let name = info_text(info, "name");
    let version = info_text(info, "version");
    for (what, value) in [("namespace", namespace), ("name", name)] {
        if !NAME.is_match(value) {
            problems.push(format!(
                "{what} \"{value}\" is not lower-case letters, digits and underscores starting with a letter"
            ));
        }
    }
    if Version::parse(version).is_none() {
        problems.push(format!("version \"{version}\" is not a semantic version"));
    }
    let expected_name = format!("{namespace}-{name}-{version}.tar.gz");
    if artifact.name != expected_name {
        problems.push(format!(
            "the artifact is named {}, the build names it {expected_name}",
            artifact.name
        ));
    }
    let licenses = info.get("license").and_then(Json::as_array);
    if licenses.is_none_or(|licenses| licenses.is_empty()) {
        problems.push("collection_info names no license".to_owned());
    }
    for key in ["description", "repository", "readme"] {
        if info_text(info, key).trim().is_empty() {
            problems.push(format!("collection_info has no {key}"));
        }
    }
    let readme = info_text(info, "readme");
    if !readme.is_empty() && artifact.file(readme).is_none() {
        problems.push(format!("the readme {readme} is not in the artifact"));
    }
    problems.extend(check_runtime(artifact));
    problems
}

/// `meta/runtime.yml`: `requires_ansible` is a valid range whose floor is the
/// roles' `min_ansible_version`.
fn check_runtime(artifact: &Artifact) -> Vec<String> {
    let runtime = match artifact.yaml("meta/runtime.yml") {
        Ok(runtime) => runtime,
        Err(problem) => return vec![problem],
    };
    let Some(requires) = runtime.get("requires_ansible").and_then(Value::as_str) else {
        return vec!["meta/runtime.yml has no requires_ansible".to_owned()];
    };
    let Some(floor) = version::python_floor(requires) else {
        return vec![format!(
            "meta/runtime.yml requires_ansible \"{requires}\" is not a version range with a >= floor"
        )];
    };
    let floor_text = floor.map(|part| part.to_string()).join(".");
    let mut problems = Vec::new();
    for role in roles(artifact) {
        let path = format!("roles/{role}/meta/main.yml");
        let Ok(meta) = artifact.yaml(&path) else {
            continue;
        };
        let minimum = meta
            .get("galaxy_info")
            .and_then(|info| info.get("min_ansible_version"))
            .map(crate::yaml::display)
            .unwrap_or_default();
        if version::loose(&minimum) != Some(floor) {
            problems.push(format!(
                "{path} min_ansible_version is {minimum}, meta/runtime.yml requires_ansible starts at {floor_text}"
            ));
        }
    }
    problems
}

/// The role names in the artifact (the directories under `roles/`).
pub fn roles(artifact: &Artifact) -> BTreeSet<String> {
    artifact
        .entries
        .iter()
        .filter_map(|entry| {
            let rest = entry.path.strip_prefix("roles/")?;
            let (role, _) = rest.split_once('/')?;
            Some(role.to_owned())
        })
        .collect()
}

static GALAXY_TAG: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^[a-z0-9]+$").expect("valid tag pattern"));

/// The `role-metadata` check.
pub fn check_role_metadata(info: &Json, artifact: &Artifact) -> Vec<String> {
    let mut problems = Vec::new();
    let licenses: BTreeSet<&str> = info
        .get("license")
        .and_then(Json::as_array)
        .map(|items| items.iter().filter_map(Json::as_str).collect())
        .unwrap_or_default();
    let collection = format!(
        "{}.{}",
        info_text(info, "namespace"),
        info_text(info, "name")
    );
    let dependencies: BTreeSet<String> = info
        .get("dependencies")
        .and_then(Json::as_object)
        .map(|items| items.keys().cloned().collect())
        .unwrap_or_default();
    let roles = roles(artifact);
    if roles.is_empty() {
        problems.push("the artifact holds no roles".to_owned());
    }
    for role in &roles {
        if !NAME.is_match(role) {
            problems.push(format!(
                "roles/{role}: a role name is lower-case letters, digits and underscores starting with a letter"
            ));
        }
        for required in ["tasks/main.yml", "meta/main.yml"] {
            if artifact.file(&format!("roles/{role}/{required}")).is_none() {
                problems.push(format!("roles/{role}/{required} is missing"));
            }
        }
        let path = format!("roles/{role}/meta/main.yml");
        match artifact.yaml(&path) {
            Ok(meta) => {
                problems.extend(
                    galaxy_info_problems(&meta, &licenses)
                        .into_iter()
                        .map(|problem| format!("{path}: {problem}")),
                );
                problems.extend(
                    role_dependency_problems(&meta, &collection, &dependencies, &roles)
                        .into_iter()
                        .map(|problem| format!("{path}: {problem}")),
                );
            }
            // A missing file is reported above.
            Err(problem) if artifact.file(&path).is_some() => problems.push(problem),
            Err(_) => {}
        }
        let specs_path = format!("roles/{role}/meta/argument_specs.yml");
        match artifact.yaml(&specs_path) {
            Ok(specs) => {
                let main = specs
                    .get("argument_specs")
                    .and_then(|specs| specs.get("main"));
                if !main.is_some_and(Value::is_mapping) {
                    problems.push(format!("{specs_path}: no argument_specs.main entry point"));
                }
            }
            Err(problem) if artifact.file(&specs_path).is_some() => problems.push(problem),
            Err(_) => {}
        }
    }
    problems
}

fn galaxy_info_problems(meta: &Value, licenses: &BTreeSet<&str>) -> Vec<String> {
    let Some(galaxy_info) = meta.get("galaxy_info").filter(|info| info.is_mapping()) else {
        return vec!["no galaxy_info".to_owned()];
    };
    let text = |key: &str| -> String {
        galaxy_info
            .get(key)
            .map(crate::yaml::display)
            .unwrap_or_default()
            .trim()
            .to_owned()
    };
    let mut problems = Vec::new();
    for key in ["author", "description", "min_ansible_version"] {
        if text(key).is_empty() {
            problems.push(format!("galaxy_info.{key} is missing or empty"));
        }
    }
    let minimum = text("min_ansible_version");
    if !minimum.is_empty() && version::loose(&minimum).is_none() {
        problems.push(format!(
            "galaxy_info.min_ansible_version \"{minimum}\" is not a version"
        ));
    }
    let role_licenses: Vec<&str> = match galaxy_info.get("license") {
        Some(Value::String(license)) => vec![license.as_str()],
        Some(Value::Sequence(items)) => items.iter().filter_map(Value::as_str).collect(),
        _ => Vec::new(),
    };
    if role_licenses.is_empty() {
        problems.push("galaxy_info.license is missing".to_owned());
    }
    for license in role_licenses {
        if !licenses.contains(license) {
            problems.push(format!(
                "galaxy_info.license {license} is not one of the collection's licenses"
            ));
        }
    }
    match galaxy_info.get("platforms").and_then(Value::as_sequence) {
        Some(platforms) if !platforms.is_empty() => {
            for platform in platforms {
                let name = platform
                    .get("name")
                    .and_then(Value::as_str)
                    .unwrap_or_default();
                let versions = platform.get("versions").and_then(Value::as_sequence);
                if name.is_empty() || versions.is_none_or(|versions| versions.is_empty()) {
                    problems.push(format!(
                        "galaxy_info.platforms entry {} needs a name and versions",
                        crate::yaml::json(platform)
                    ));
                }
            }
        }
        _ => problems.push("galaxy_info.platforms is missing or empty".to_owned()),
    }
    for tag in crate::yaml::as_list(galaxy_info.get("galaxy_tags")) {
        let tag = crate::yaml::display(tag);
        if !GALAXY_TAG.is_match(&tag) {
            problems.push(format!(
                "galaxy_info.galaxy_tags \"{tag}\" is not lower-case letters and digits"
            ));
        }
    }
    problems
}

fn role_dependency_problems(
    meta: &Value,
    collection: &str,
    dependencies: &BTreeSet<String>,
    roles: &BTreeSet<String>,
) -> Vec<String> {
    let Some(listed) = meta.get("dependencies") else {
        return vec!["no dependencies list (write dependencies: [])".to_owned()];
    };
    let Some(listed) = listed.as_sequence() else {
        return vec!["dependencies is not a list".to_owned()];
    };
    let mut problems = Vec::new();
    for item in listed {
        let name = match item {
            Value::String(name) => name.as_str(),
            other => other
                .get("role")
                .or_else(|| other.get("name"))
                .and_then(Value::as_str)
                .unwrap_or_default(),
        };
        let parts: Vec<&str> = name.split('.').collect();
        let resolves = match parts.as_slice() {
            [role] => roles.contains(*role),
            [namespace, collection_name, role] => {
                let owner = format!("{namespace}.{collection_name}");
                (owner == collection && roles.contains(*role)) || dependencies.contains(&owner)
            }
            _ => false,
        };
        if !resolves {
            problems.push(format!(
                "dependency \"{name}\" is neither a role of this collection nor in a collection it depends on"
            ));
        }
    }
    problems
}

static DEPENDENCY_NAME: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$").expect("valid dependency pattern")
});

/// The `dependencies` check.
pub fn check_dependencies(
    info: &Json,
    artifact: &Artifact,
    ci_requirements: &Value,
) -> Vec<String> {
    let declared: BTreeMap<String, String> = match info.get("dependencies") {
        None | Some(Json::Null) => BTreeMap::new(),
        Some(Json::Object(items)) => items
            .iter()
            .map(|(name, range)| {
                let range = range
                    .as_str()
                    .map_or_else(|| range.to_string(), str::to_owned);
                (name.clone(), range)
            })
            .collect(),
        Some(other) => {
            return vec![format!(
                "collection_info.dependencies is {other}, not a mapping"
            )];
        }
    };
    let mut problems = Vec::new();
    let ci_pins = collection_requirements(ci_requirements);
    let user = match artifact.yaml("requirements.yml") {
        Ok(requirements) => Some(collection_requirements(&requirements)),
        Err(problem) => {
            problems.push(problem);
            None
        }
    };
    for (name, range) in &declared {
        if !DEPENDENCY_NAME.is_match(name) {
            problems.push(format!("dependency {name} is not namespace.collection"));
        }
        let constraint = match Constraint::parse(range) {
            Ok(constraint) => constraint,
            Err(problem) => {
                problems.push(format!("dependency {name} \"{range}\": {problem}"));
                continue;
            }
        };
        if !constraint.has_lower_bound() {
            problems.push(format!(
                "dependency {name} \"{range}\" has no lower bound; state the oldest version the roles work with"
            ));
        }
        match ci_pins.get(name) {
            None => problems.push(format!(
                "dependency {name} is not pinned in ci/requirements.yml, so CI never tests it"
            )),
            Some(pin) => match Version::parse(pin) {
                Some(pinned) if constraint.allows(&pinned) => {}
                Some(_) => problems.push(format!(
                    "ci/requirements.yml tests {name} {pin}, outside the declared range \"{range}\""
                )),
                None => problems.push(format!(
                    "ci/requirements.yml pins {name} to \"{pin}\", not an exact version"
                )),
            },
        }
    }
    if let Some(user) = user
        && user != declared
    {
        problems.push(format!(
            "requirements.yml asks for {}, galaxy.yml declares {}",
            describe(&user),
            describe(&declared)
        ));
    }
    problems
}

/// `{name: version}` of a requirements file's `collections` list (a bare name
/// has the version `*`).
pub fn collection_requirements(requirements: &Value) -> BTreeMap<String, String> {
    crate::yaml::as_list(requirements.get("collections"))
        .into_iter()
        .filter_map(|item| match item {
            Value::String(name) => Some((name.clone(), "*".to_owned())),
            other => {
                let name = other.get("name").and_then(Value::as_str)?;
                let range = other
                    .get("version")
                    .map_or_else(|| "*".to_owned(), crate::yaml::display);
                Some((name.to_owned(), range))
            }
        })
        .collect()
}

fn describe(items: &BTreeMap<String, String>) -> String {
    if items.is_empty() {
        return "nothing".to_owned();
    }
    items
        .iter()
        .map(|(name, range)| format!("{name} {range}"))
        .collect::<Vec<_>>()
        .join(", ")
}

static SECTION: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?m)^## \[([^\]]+)\](.*)$").expect("valid section pattern"));
static DATED: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^ - \d{4}-\d{2}-\d{2}\s*$").expect("valid date pattern"));

/// The `changelog` check.
pub fn check_changelog(info: &Json, artifact: &Artifact, release_tag: Option<&str>) -> Vec<String> {
    let version_text = info_text(info, "version");
    let Some(version) = Version::parse(version_text) else {
        return vec![format!("no valid version to look for (\"{version_text}\")")];
    };
    let Some(entry) = artifact.file("CHANGELOG.md") else {
        return vec!["CHANGELOG.md is not in the artifact".to_owned()];
    };
    let Ok(text) = std::str::from_utf8(&entry.data) else {
        return vec!["CHANGELOG.md is not UTF-8 text".to_owned()];
    };
    let mut problems = Vec::new();
    let mut current = None;
    for section in SECTION.captures_iter(text) {
        let label = section.get(1).map_or("", |label| label.as_str());
        let suffix = section.get(2).map_or("", |suffix| suffix.as_str());
        let Some(listed) = Version::parse(label) else {
            continue;
        };
        if listed > version {
            problems.push(format!(
                "CHANGELOG.md has a section for {label}, later than the collection's {version_text}"
            ));
        }
        if listed == version {
            current = Some(suffix.to_owned());
        }
    }
    match &current {
        None => problems.push(format!(
            "CHANGELOG.md has no \"## [{version_text}]\" section"
        )),
        Some(suffix) => {
            if let Some(tag) = release_tag
                && !DATED.is_match(suffix)
            {
                problems.push(format!(
                    "release {tag}: the \"## [{version_text}]\" section is \"{}\", not dated \" - YYYY-MM-DD\"",
                    suffix.trim()
                ));
            }
        }
    }
    if let Some(tag) = release_tag
        && tag != version_text
        && tag != format!("v{version_text}")
    {
        problems.push(format!(
            "the release tag {tag} does not name the collection version {version_text}"
        ));
    }
    problems
}

/// The report as Markdown: the artifact's identity, each check, the problems.
pub fn render(report: &Report) -> String {
    let artifact = &report.artifact;
    let mut text = String::new();
    let _ = writeln!(text, "# Collection artifact check\n");
    let _ = writeln!(text, "- Artifact: `{}`", artifact.name);
    let _ = writeln!(text, "- SHA-256: `{}`", artifact.sha256);
    let _ = writeln!(
        text,
        "- Size: {} bytes, {} files",
        artifact.size,
        artifact.files().count()
    );
    let result = if report.passed() {
        "passed".to_owned()
    } else {
        format!("{} problems", report.problem_count())
    };
    let _ = writeln!(text, "- Result: {result}\n");
    let _ = writeln!(text, "| Check | Result |\n| --- | --- |");
    for check in &report.checks {
        let result = if check.problems.is_empty() {
            "ok".to_owned()
        } else {
            format!("{} problems", check.problems.len())
        };
        let _ = writeln!(text, "| {} | {result} |", check.name);
    }
    for check in report
        .checks
        .iter()
        .filter(|check| !check.problems.is_empty())
    {
        let _ = writeln!(text, "\n## {}\n", check.name);
        for problem in &check.problems {
            let _ = writeln!(text, "- {problem}");
        }
    }
    text
}

/// Every member, one per line: SHA-256 (or the kind), size, mode and path,
/// sorted by path, so two artifacts can be compared with `diff`.
pub fn listing(artifact: &Artifact) -> String {
    let mut entries: Vec<&Entry> = artifact.entries.iter().collect();
    entries.sort_by(|left, right| left.path.cmp(&right.path));
    let mut text = String::new();
    for entry in entries {
        let what = match &entry.kind {
            EntryKind::File => entry.sha256(),
            EntryKind::Directory => "directory".to_owned(),
            EntryKind::Link(target) => format!("link -> {target}"),
            EntryKind::Other(kind) => kind.clone(),
        };
        let _ = writeln!(
            text,
            "{what}  {:>10}  {:04o}  {}",
            entry.data.len(),
            entry.mode & 0o7777,
            entry.path
        );
    }
    text
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn wildcard_matches_runs() {
        assert!(wildcard("*.tar.gz", "a-b-1.0.0.tar.gz"));
        assert!(wildcard("__pycache__", "__pycache__"));
        assert!(wildcard("*.vault.*", "x.vault.yml"));
        assert!(wildcard("id_*", "id_rsa"));
        assert!(!wildcard("*.tar.gz", "tar.gz.txt"));
        assert!(!wildcard("id_*", "grid_x"));
        assert!(!wildcard("a*b*c", "ac"));
    }

    #[test]
    fn paths_lose_dot_and_slash() {
        assert_eq!(clean_path("./roles/r/"), "roles/r");
        assert_eq!(clean_path("README.md"), "README.md");
    }

    // The key material is assembled at run time so that no secret scanner
    // reads this file as holding a key.
    fn marker(kind: &str) -> String {
        format!("-----BEGIN {kind}PRIVATE KEY-----")
    }

    #[test]
    fn private_key_needs_a_body() {
        let body = "b3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQAAAAAAAAAB";
        let key = format!("{}\n{body}\n", marker("OPENSSH "));
        assert!(PRIVATE_KEY.is_match(key.as_bytes()));
        let rule = "regex = '''-----BEGIN[ A-Z0-9_-]{0,100}PRIVATE KEY'''";
        assert!(!PRIVATE_KEY.is_match(rule.as_bytes()));
        let check = format!("if line == '{}':\n    pass\n", marker("RSA "));
        assert!(!PRIVATE_KEY.is_match(check.as_bytes()));
    }

    #[test]
    fn requirements_read_names_and_ranges() {
        let value = crate::yaml::parse(
            "collections:\n  - name: community.general\n    version: '>=12.0.0'\n  - ansible.posix\n",
            "test",
        )
        .expect("valid YAML");
        let found = collection_requirements(&value);
        assert_eq!(found["community.general"], ">=12.0.0");
        assert_eq!(found["ansible.posix"], "*");
    }
}
