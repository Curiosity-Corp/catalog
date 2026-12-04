//! Asking apt what a distribution's archive provides, without root and without
//! touching the system's apt state: lists and caches go to a private directory.

use std::collections::BTreeMap;
use std::fs::File;
use std::io::ErrorKind;
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::sync::LazyLock;
use std::time::{Duration, Instant};

use anyhow::{Context, Result, bail};
use regex::Regex;

static INSTALLED: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"(?m)^Inst (\S+)").expect("valid regex"));

static SELECTING: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"Note, selecting '([^']+)' instead of '([^']+)'").expect("valid regex")
});

/// The distribution a probe ran on, from `/etc/os-release` and dpkg.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct OsRelease {
    pub id: String,
    pub version: String,
    pub codename: String,
}

/// Parse `/etc/os-release` (`KEY=value`, values optionally quoted).
pub fn parse_os_release(text: &str) -> OsRelease {
    let mut fields: BTreeMap<&str, String> = BTreeMap::new();
    for line in text.lines() {
        let Some((key, value)) = line.split_once('=') else {
            continue;
        };
        let value = value.trim();
        let unquoted = value
            .strip_prefix('"')
            .and_then(|rest| rest.strip_suffix('"'))
            .or_else(|| {
                value
                    .strip_prefix('\'')
                    .and_then(|rest| rest.strip_suffix('\''))
            })
            .unwrap_or(value);
        fields.insert(key.trim(), unquoted.to_owned());
    }
    let field = |key: &str| {
        fields
            .get(key)
            .cloned()
            .unwrap_or_else(|| "unknown".to_owned())
    };
    OsRelease {
        id: field("ID"),
        version: field("VERSION_ID"),
        codename: field("VERSION_CODENAME"),
    }
}

/// Parse `apt-cache policy NAME...`: the candidate version of each package,
/// `None` when apt knows the name but has no candidate (`(none)`). Names apt
/// does not know at all are absent from the output and from the map.
pub fn parse_policy(output: &str) -> BTreeMap<String, Option<String>> {
    let mut found = BTreeMap::new();
    let mut current: Option<String> = None;
    for line in output.lines() {
        if !line.starts_with(char::is_whitespace) {
            current = line
                .strip_suffix(':')
                .filter(|name| !name.is_empty() && !name.contains(' '))
                .map(str::to_owned);
            if let Some(name) = &current {
                found.entry(name.clone()).or_insert(None);
            }
            continue;
        }
        let Some(name) = &current else {
            continue;
        };
        if let Some(candidate) = line.trim().strip_prefix("Candidate:") {
            let candidate = candidate.trim();
            let value =
                (candidate != "(none)" && !candidate.is_empty()).then(|| candidate.to_owned());
            found.insert(name.clone(), value);
        }
    }
    found
}

/// From `apt-cache showpkg NAME`: the packages that provide NAME, or `None`
/// when the output has no block for NAME itself.
///
/// apt treats a name it does not know as a pattern when the name holds a
/// regular expression character: `g++` becomes the regex `g+`, and showpkg
/// then prints a block for every matching package (catalog#192). Only the
/// block headed `Package: NAME` speaks for NAME.
pub fn parse_reverse_provides(output: &str, name: &str) -> Option<Vec<String>> {
    let mut providers: Option<Vec<String>> = None;
    let mut in_block = false;
    let mut inside = false;
    for line in output.lines() {
        if let Some(package) = line.strip_prefix("Package:") {
            in_block = package.trim() == name;
            inside = false;
            if in_block {
                providers.get_or_insert_with(Vec::new);
            }
            continue;
        }
        if !in_block {
            continue;
        }
        if line.starts_with("Reverse Provides:") {
            inside = true;
            continue;
        }
        if !inside {
            continue;
        }
        if line.trim_end().ends_with(':') && !line.starts_with(char::is_whitespace) {
            inside = false;
            continue;
        }
        if let Some(package) = line.split_whitespace().next()
            && let Some(known) = providers.as_mut()
            && !known.iter().any(|seen| seen == package)
        {
            known.push(package.to_owned());
        }
    }
    providers
}

/// The package apt picks for the virtual NAME: the one its note names (older
/// apt), else the provider a simulated install brings in, else the only one.
pub fn choose_provider(simulation: &str, name: &str, providers: &[String]) -> Option<String> {
    if let Some(captures) = SELECTING
        .captures_iter(simulation)
        .find(|captures| &captures[2] == name)
    {
        return Some(captures[1].to_owned());
    }
    let installed: Vec<&str> = INSTALLED
        .captures_iter(simulation)
        .filter_map(|captures| captures.get(1).map(|found| found.as_str()))
        .collect();
    let brought_in = providers
        .iter()
        .find(|provider| installed.contains(&provider.as_str()));
    let only = match providers {
        [only] => Some(only),
        _ => None,
    };
    brought_in.or(only).cloned()
}

/// Wall-clock limit on one `apt-get update` run. A healthy run against the
/// fleet's archives finishes well inside it; a stalled mirror would otherwise
/// hold the job to its one-hour timeout (catalog#197). Worst case with the
/// retries below: four runs of this, plus the backoff.
pub const UPDATE_DEADLINE: Duration = Duration::from_secs(300);

/// apt's own per-connection timeout (`Acquire::http::Timeout` and `https`), in seconds.
pub const HTTP_TIMEOUT_SECONDS: u32 = 30;

/// How often the probe checks whether an `update` run has finished.
const POLL: Duration = Duration::from_millis(500);

/// What the probe appends to an `update` output it stopped at the deadline.
const DEADLINE_MARKER: &str = "apt-get update did not finish";

/// Output lines that report a failed fetch or connection; the host named on
/// one of them is the archive that failed. Matched case-insensitively.
const FAILURE_LINE_MARKERS: &[&str] = &[
    "failed to fetch",
    "err:",
    "could not",
    "connection",
    "timed out",
    "temporary failure",
    "unable to connect",
];

static HOST: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"https?://([^/\s:\]]+)").expect("valid regex"));

/// How many times `update` runs before the probe gives up on a mirror.
pub const UPDATE_ATTEMPTS: u32 = 4;

/// apt's own per-file retries inside one `update` (`Acquire::Retries`).
pub const ACQUIRE_RETRIES: u32 = 3;

/// The wait before the first retry of `update`; it doubles each time.
pub const UPDATE_BACKOFF: Duration = Duration::from_secs(15);

/// What apt prints when an archive or the network failed it for the moment:
/// a mirror resync (a hash sum mismatch, a missing index), a dropped
/// connection, a timeout. Matched case-insensitively.
const TRANSIENT_MARKERS: &[&str] = &[
    "failed to fetch",
    "hash sum mismatch",
    "some index files failed to download",
    "mirror sync in progress",
    "temporary failure resolving",
    "could not resolve",
    "could not connect",
    "unable to connect",
    "connection failed",
    "connection timed out",
    "connection reset",
    "connection refused",
    "timed out",
    "timeout",
    "apt-get update did not finish",
];

/// What apt prints when it could not fetch an index. `apt-get update` reports
/// a network failure (no name resolution, no connection, a timeout) only as a
/// warning and still exits 0, with that source's lists left out; only an
/// archive fault such as a hash sum mismatch makes it exit 100 (catalog#192).
const MISSED_INDEX_MARKERS: &[&str] = &["failed to fetch", "some index files failed to download"];

/// True when apt's output shows that `update` left an index out, whatever
/// its exit status.
pub fn missed_an_index(output: &str) -> bool {
    let output = output.to_lowercase();
    MISSED_INDEX_MARKERS
        .iter()
        .any(|marker| output.contains(marker))
}

/// True when apt's output shows a failure that a later attempt can clear.
pub fn is_transient_update_failure(output: &str) -> bool {
    let output = output.to_lowercase();
    TRANSIENT_MARKERS
        .iter()
        .any(|marker| output.contains(marker))
}

/// One run of `apt-get update`, reduced to what the retry needs.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct UpdateRun {
    pub success: bool,
    /// The exit status as apt's error message shows it.
    pub status: String,
    /// stdout and stderr together: apt warns on one and errors on the other.
    pub output: String,
}

impl From<Output> for UpdateRun {
    fn from(output: Output) -> Self {
        let mut text = String::from_utf8_lossy(&output.stdout).into_owned();
        text.push_str(&String::from_utf8_lossy(&output.stderr));
        Self {
            success: output.status.success(),
            status: output.status.to_string(),
            output: text,
        }
    }
}

/// Run `update` up to `attempts` times. A run that exits 0 but left an index
/// out (see [`missed_an_index`]) is a failure too. A transient failure waits
/// `backoff`, doubled each time, then retries; any other failure, a runner
/// error, and a transient failure on the last attempt fail closed.
pub fn update_with_retry(
    mut run: impl FnMut() -> Result<UpdateRun>,
    mut sleep: impl FnMut(Duration),
    attempts: u32,
    backoff: Duration,
    sources: &[String],
) -> Result<()> {
    let attempts = attempts.max(1);
    let mut wait = backoff;
    for attempt in 1..=attempts {
        let result = run()?;
        let missed = missed_an_index(&result.output);
        if result.success && !missed {
            return Ok(());
        }
        let status = if result.success {
            format!("{}, but an index was not fetched", result.status)
        } else {
            result.status.clone()
        };
        let said = tail(result.output.as_bytes());
        let hosts = named_hosts(&result.output, sources).join(", ");
        let hosts = if hosts.is_empty() {
            "none named".to_owned()
        } else {
            hosts
        };
        if !is_transient_update_failure(&result.output) {
            bail!(
                "apt-get update failed ({status}) on attempt {attempt} of {attempts}, \
                 not a transient fetch failure, so not retried: {said}"
            );
        }
        if attempt == attempts {
            bail!(
                "apt-get update failed ({status}) on all {attempts} attempts; \
                 the archive stayed unreachable or inconsistent (archive host: {hosts}): {said}"
            );
        }
        eprintln!(
            "apt-get update hit a transient failure on attempt {attempt} of {attempts}; \
             retrying in {}s: {said}",
            wait.as_secs()
        );
        sleep(wait);
        wait = wait.saturating_mul(2);
    }
    unreachable!("the last attempt returns or fails")
}

/// How many of the file names in apt's lists directory are package indexes
/// (`..._binary-amd64_Packages`, compressed or not).
pub fn count_package_indexes<'a>(names: impl IntoIterator<Item = &'a str>) -> usize {
    names
        .into_iter()
        .filter(|name| name.contains("_Packages"))
        .count()
}

/// apt with its lists and caches in a private directory.
pub struct Apt {
    directory: PathBuf,
}

impl Apt {
    /// Prepare the private apt directory.
    pub fn new(directory: &Path) -> Result<Self> {
        for sub in ["lists/partial", "cache/archives/partial"] {
            let path = directory.join(sub);
            std::fs::create_dir_all(&path)
                .with_context(|| format!("cannot create {}", path.display()))?;
        }
        Ok(Self {
            directory: directory.to_path_buf(),
        })
    }

    fn options(&self) -> Vec<String> {
        let lists = self.directory.join("lists");
        let cache = self.directory.join("cache");
        vec![
            "-o".to_owned(),
            format!("Dir::State::Lists={}", lists.display()),
            "-o".to_owned(),
            format!("Dir::Cache={}", cache.display()),
            "-o".to_owned(),
            "Debug::NoLocking=1".to_owned(),
        ]
    }

    fn run(&self, program: &str, args: &[&str]) -> Result<Output> {
        Command::new(program)
            .args(self.options())
            .args(args)
            .env("DEBIAN_FRONTEND", "noninteractive")
            .env("LC_ALL", "C")
            .output()
            .with_context(|| format!("cannot run {program}; is this a Debian-family system?"))
    }

    /// Download the package lists of the configured archives, riding out a
    /// mirror resync or a network hiccup (see [`update_with_retry`]).
    pub fn update(&self) -> Result<()> {
        let sources = configured_archive_hosts()?;
        update_with_retry(
            || self.run_update(),
            std::thread::sleep,
            UPDATE_ATTEMPTS,
            UPDATE_BACKOFF,
            &sources,
        )?;
        let lists = self.directory.join("lists");
        if self.package_indexes()? == 0 {
            bail!(
                "apt-get update reported success but left no package index in {}; \
                 the probe would see only the image's installed packages",
                lists.display()
            );
        }
        Ok(())
    }

    /// One `apt-get update`, stopped at [`UPDATE_DEADLINE`]. Its output goes to
    /// files in the private directory rather than pipes: apt's transport helpers
    /// inherit the descriptors, so a pipe would stay open after apt is killed.
    fn run_update(&self) -> Result<UpdateRun> {
        let retries = format!("Acquire::Retries={ACQUIRE_RETRIES}");
        let http_timeout = format!("Acquire::http::Timeout={HTTP_TIMEOUT_SECONDS}");
        let https_timeout = format!("Acquire::https::Timeout={HTTP_TIMEOUT_SECONDS}");
        let stdout_path = self.directory.join("update.stdout");
        let stderr_path = self.directory.join("update.stderr");
        let stdout = File::create(&stdout_path)
            .with_context(|| format!("cannot write {}", stdout_path.display()))?;
        let stderr = File::create(&stderr_path)
            .with_context(|| format!("cannot write {}", stderr_path.display()))?;
        let mut child = Command::new("apt-get")
            .args(self.options())
            .args([
                "-qq",
                "-o",
                retries.as_str(),
                "-o",
                http_timeout.as_str(),
                "-o",
                https_timeout.as_str(),
                "-o",
                "APT::Update::Error-Mode=any",
                "update",
            ])
            .env("DEBIAN_FRONTEND", "noninteractive")
            .env("LC_ALL", "C")
            .stdin(Stdio::null())
            .stdout(stdout)
            .stderr(stderr)
            .spawn()
            .context("cannot run apt-get; is this a Debian-family system?")?;
        let started = Instant::now();
        let finished = loop {
            if let Some(status) = child.try_wait().context("cannot check on apt-get")? {
                break Some(status);
            }
            if started.elapsed() >= UPDATE_DEADLINE {
                break None;
            }
            std::thread::sleep(POLL);
        };
        let (exit, stopped) = match finished {
            Some(status) => (status, false),
            None => {
                child
                    .kill()
                    .context("cannot stop apt-get at its deadline")?;
                let status = child.wait().context("cannot reap apt-get")?;
                (status, true)
            }
        };
        let mut output = read_text(&stdout_path)?;
        output.push_str(&read_text(&stderr_path)?);
        if stopped {
            output.push_str(&format!(
                "\n{DEADLINE_MARKER} within {}s; stopped\n",
                UPDATE_DEADLINE.as_secs()
            ));
        }
        Ok(UpdateRun {
            success: exit.success() && !stopped,
            status: if stopped {
                format!("stopped at its {}s deadline", UPDATE_DEADLINE.as_secs())
            } else {
                exit.to_string()
            },
            output,
        })
    }

    /// The package indexes in the private lists directory.
    fn package_indexes(&self) -> Result<usize> {
        let lists = self.directory.join("lists");
        let entries = std::fs::read_dir(&lists)
            .with_context(|| format!("cannot read {}", lists.display()))?;
        let mut names = Vec::new();
        for entry in entries {
            let entry = entry.with_context(|| format!("cannot read {}", lists.display()))?;
            names.push(entry.file_name().to_string_lossy().into_owned());
        }
        Ok(count_package_indexes(names.iter().map(String::as_str)))
    }

    /// Candidate versions of the named packages.
    pub fn policy(&self, packages: &[String]) -> Result<BTreeMap<String, Option<String>>> {
        let mut args = vec!["policy"];
        args.extend(packages.iter().map(String::as_str));
        let output = self.run("apt-cache", &args)?;
        // Unknown names only print a notice; a failure with no output is a real error.
        if !output.status.success() && output.stdout.is_empty() {
            bail!(
                "apt-cache policy failed ({}): {}",
                output.status,
                tail(&output.stderr)
            );
        }
        Ok(parse_policy(&String::from_utf8_lossy(&output.stdout)))
    }

    /// What apt would install for NAME, which has no candidate of its own:
    /// `None` when apt cannot install it, else the providing package.
    pub fn installs(&self, name: &str) -> Result<Option<String>> {
        let showpkg = self.run("apt-cache", &["showpkg", name])?;
        // No block for NAME: apt does not know it, and would act on a pattern
        // match instead (`g++` as the regex `g+`), so NAME is missing.
        let listing = String::from_utf8_lossy(&showpkg.stdout);
        let Some(providers) = parse_reverse_provides(&listing, name) else {
            return Ok(None);
        };
        let output = self.run(
            "apt-get",
            &["--simulate", "--no-install-recommends", "install", name],
        )?;
        if !output.status.success() {
            return Ok(None);
        }
        // apt 2.x writes its "Note, selecting ..." line to stderr, older apt to stdout.
        let mut simulation = String::from_utf8_lossy(&output.stdout).into_owned();
        simulation.push_str(&String::from_utf8_lossy(&output.stderr));
        match choose_provider(&simulation, name, &providers) {
            Some(provider) => Ok(Some(provider)),
            None => bail!(
                "apt would install {name}, which has no candidate, but names no provider \
                 (reverse provides: {providers:?}); apt said: {}",
                tail(simulation.as_bytes())
            ),
        }
    }
}

/// The archive hosts apt named on the output lines that report a failed fetch
/// or connection. When the output names none (a run stopped at its deadline),
/// the hosts of the sources this system is configured with.
pub fn named_hosts(output: &str, configured: &[String]) -> Vec<String> {
    let mut hosts: Vec<String> = Vec::new();
    for line in output.lines() {
        let lower = line.to_lowercase();
        if !FAILURE_LINE_MARKERS
            .iter()
            .any(|marker| lower.contains(marker))
        {
            continue;
        }
        for captures in HOST.captures_iter(line) {
            let host = &captures[1];
            if !hosts.iter().any(|known| known.as_str() == host) {
                hosts.push(host.to_owned());
            }
        }
    }
    if hosts.is_empty() {
        configured.to_vec()
    } else {
        hosts
    }
}

/// The archive hosts in this system's apt sources (`sources.list` and
/// `sources.list.d`), named when a failed run names none.
fn configured_archive_hosts() -> Result<Vec<String>> {
    let mut files = vec![PathBuf::from("/etc/apt/sources.list")];
    let directory = Path::new("/etc/apt/sources.list.d");
    match std::fs::read_dir(directory) {
        Ok(entries) => {
            for entry in entries {
                let entry =
                    entry.with_context(|| format!("cannot read {}", directory.display()))?;
                files.push(entry.path());
            }
        }
        Err(error) if error.kind() == ErrorKind::NotFound => {}
        Err(error) => {
            return Err(error).with_context(|| format!("cannot read {}", directory.display()));
        }
    }
    let mut hosts: Vec<String> = Vec::new();
    for file in files {
        if !file.is_file() {
            continue;
        }
        let text = read_text(&file)?;
        for line in text.lines() {
            let line = line.trim_start();
            if !(line.starts_with("deb ")
                || line.starts_with("deb-src ")
                || line.starts_with("URIs:"))
            {
                continue;
            }
            for captures in HOST.captures_iter(line) {
                let host = &captures[1];
                if !hosts.iter().any(|known| known.as_str() == host) {
                    hosts.push(host.to_owned());
                }
            }
        }
    }
    Ok(hosts)
}

/// A file's text, lossily decoded; an unreadable file is an error that names it.
fn read_text(path: &Path) -> Result<String> {
    let bytes = std::fs::read(path).with_context(|| format!("cannot read {}", path.display()))?;
    Ok(String::from_utf8_lossy(&bytes).into_owned())
}

/// dpkg's architecture name (`amd64`, `arm64`).
pub fn dpkg_architecture() -> Result<String> {
    let output = Command::new("dpkg")
        .arg("--print-architecture")
        .output()
        .context("cannot run dpkg --print-architecture")?;
    if !output.status.success() {
        bail!("dpkg --print-architecture failed: {}", tail(&output.stderr));
    }
    Ok(String::from_utf8_lossy(&output.stdout).trim().to_owned())
}

/// The last lines of a command's error output, for an error message.
fn tail(bytes: &[u8]) -> String {
    let text = String::from_utf8_lossy(bytes);
    let lines: Vec<&str> = text.lines().collect();
    lines[lines.len().saturating_sub(5)..].join(" | ")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn os_release_fields() {
        let release = parse_os_release(
            "PRETTY_NAME=\"Ubuntu 24.04.3 LTS\"\nID=ubuntu\nVERSION_ID=\"24.04\"\nVERSION_CODENAME=noble\n",
        );
        assert_eq!(
            release,
            OsRelease {
                id: "ubuntu".into(),
                version: "24.04".into(),
                codename: "noble".into()
            }
        );
        assert_eq!(parse_os_release("ID='debian'\n").version, "unknown");
    }

    #[test]
    fn policy_candidates() {
        let output = "git:
  Installed: (none)
  Candidate: 1:2.43.0-1ubuntu7.3
  Version table:
     1:2.43.0-1ubuntu7.3 500
        500 http://archive.ubuntu.com/ubuntu noble-updates/main amd64 Packages
libfuse2:
  Installed: (none)
  Candidate: (none)
  Version table:
jq:
  Installed: 1.7.1-3build1
  Candidate: 1.7.1-3build1
";
        let found = parse_policy(output);
        assert_eq!(found["git"].as_deref(), Some("1:2.43.0-1ubuntu7.3"));
        assert_eq!(found["libfuse2"], None);
        assert_eq!(found["jq"].as_deref(), Some("1.7.1-3build1"));
        assert!(!found.contains_key("tokei"));
    }

    #[test]
    fn provider_of_a_virtual_name() {
        let names = |list: &[&str]| {
            list.iter()
                .map(|name| (*name).to_owned())
                .collect::<Vec<_>>()
        };
        let note = "NOTE: This is only a simulation!\nNote, selecting 'libfuse2t64' instead of 'libfuse2'\nInst libfuse2t64 (2.9.9-8.1build1 Ubuntu:24.04/noble [amd64])\n";
        assert_eq!(
            choose_provider(note, "libfuse2", &[]).as_deref(),
            Some("libfuse2t64")
        );
        let apt3 = "Installing:\n  bind9-dnsutils\n\nInst libjson-c5 (0.18)\nInst bind9-dnsutils (1:9.20.15-1 Debian:13/trixie [amd64])\n";
        assert_eq!(
            choose_provider(apt3, "dnsutils", &names(&["bind9-dnsutils"])).as_deref(),
            Some("bind9-dnsutils")
        );
        let two = names(&["p7zip-full-a", "7zip"]);
        assert_eq!(
            choose_provider("Inst 7zip (24.09)\n", "p7zip-full", &two).as_deref(),
            Some("7zip")
        );
        assert_eq!(
            choose_provider("", "x", &names(&["only"])).as_deref(),
            Some("only")
        );
        assert_eq!(choose_provider("", "x", &two), None);
    }

    #[test]
    fn reverse_provides() {
        let output = "Package: dnsutils\nVersions: \n\nReverse Depends: \n  bind9-host,dnsutils\nDependencies: \nProvides: \nReverse Provides: \nbind9-dnsutils 1:9.20.15-1 (= )\nbind9-dnsutils 1:9.20.11-4 (= )\n";
        assert_eq!(
            parse_reverse_provides(output, "dnsutils").as_deref(),
            Some(&["bind9-dnsutils".to_owned()][..])
        );
        assert_eq!(
            parse_reverse_provides("Package: jq\nReverse Provides: \n", "jq").as_deref(),
            Some(&[][..])
        );
    }

    /// `apt-cache showpkg g++` on Ubuntu 22.04 (apt 2.4.15) when `update`
    /// fetched nothing: apt does not know `g++` and matches the regex `g+`
    /// against the image's installed packages (catalog#192, CI job 3466750).
    const SHOWPKG_GXX_AS_REGEX_2204: &str = concat!(
        "Package: libgpg-error-l10n\n",
        "Versions: \n",
        "\n",
        "Reverse Depends: \n",
        "  libgpg-error0,libgpg-error-l10n\n",
        "Dependencies: \n",
        "Provides: \n",
        "Reverse Provides: \n",
        "Package: dpkg\n",
        "Versions: \n",
        "1.21.1ubuntu2.6 (/var/lib/dpkg/status)\n",
        " Description Language: \n",
        "                 File: /var/lib/dpkg/status\n",
        "                  MD5: 2f156c6a30cc39895ad3487111e8c190\n",
        "\n",
        "\n",
        "Reverse Depends: \n",
        "  perl-base,dpkg 1.17.17\n",
        "  libapt-pkg6.0,dpkg 1.20.8\n",
        "Dependencies: \n",
        "1.21.1ubuntu2.6 - libbz2-1.0 (0 (null)) tar (2 1.28-1) apt (0 (null)) \n",
        "Provides: \n",
        "1.21.1ubuntu2.6 - \n",
        "Reverse Provides: \n",
        "Package: manpages-fr-extra\n",
        "Versions: \n",
        "\n",
        "Reverse Depends: \n",
        "  procps,manpages-fr-extra\n",
        "Dependencies: \n",
        "Provides: \n",
        "Reverse Provides: \n",
    );

    #[test]
    fn reverse_provides_of_a_name_apt_only_matched_as_a_regex() {
        assert_eq!(
            parse_reverse_provides(SHOWPKG_GXX_AS_REGEX_2204, "g++"),
            None
        );
    }

    #[test]
    fn reverse_provides_reads_only_the_named_block() {
        let output = "Package: dnsutils\nVersions: \n\nReverse Depends: \n  bind9-host,dnsutils\nDependencies: \nProvides: \nReverse Provides: \nbind9-dnsutils 1:9.20.15-1 (= )\nPackage: dnsutils-extra\nVersions: \nReverse Provides: \nunrelated 1.0 (= )\n";
        assert_eq!(
            parse_reverse_provides(output, "dnsutils").as_deref(),
            Some(&["bind9-dnsutils".to_owned()][..])
        );
        let later = format!("Package: other\nReverse Provides: \nnoise 1 (= )\n{output}");
        assert_eq!(
            parse_reverse_provides(&later, "dnsutils").as_deref(),
            Some(&["bind9-dnsutils".to_owned()][..])
        );
    }

    fn failed(output: &str) -> UpdateRun {
        UpdateRun {
            success: false,
            status: "exit status: 100".into(),
            output: output.into(),
        }
    }

    fn succeeded() -> UpdateRun {
        UpdateRun {
            success: true,
            status: "exit status: 0".into(),
            output: String::new(),
        }
    }

    /// Run `update_with_retry` over scripted runs; returns the result, how
    /// many runs it made and the waits it asked for.
    fn scripted(runs: Vec<UpdateRun>, attempts: u32) -> (Result<()>, usize, Vec<Duration>) {
        let mut runs = runs.into_iter();
        let mut made = 0;
        let mut waits = Vec::new();
        let result = update_with_retry(
            || {
                made += 1;
                Ok(runs.next().expect("no more scripted runs"))
            },
            |wait| waits.push(wait),
            attempts,
            Duration::from_secs(10),
            &[],
        );
        (result, made, waits)
    }

    const RESYNC_2204: &str = "W: Failed to fetch http://archive.ubuntu.com/ubuntu/dists/jammy-updates/InRelease  Hash Sum mismatch\nE: Some index files failed to download. They have been ignored, or old ones used instead.\n";
    const RESYNC_2604: &str = "W: Failed to fetch http://archive.ubuntu.com/ubuntu/dists/resolute-security/universe/binary-amd64/Packages.gz\nE: Some index files failed to download. They have been ignored, or old ones used instead.\n";

    #[test]
    fn transient_update_failures() {
        assert!(is_transient_update_failure(RESYNC_2204));
        assert!(is_transient_update_failure(RESYNC_2604));
        assert!(is_transient_update_failure(
            "Err:1 http://archive.ubuntu.com/ubuntu noble InRelease\n  Temporary failure resolving 'archive.ubuntu.com'\n"
        ));
        assert!(is_transient_update_failure(
            "Err:2 http://security.ubuntu.com noble-security InRelease\n  Could not connect to security.ubuntu.com:80 (91.189.91.83), connection timed out\n"
        ));
        assert!(is_transient_update_failure("E: HASH SUM MISMATCH"));
    }

    #[test]
    fn other_update_failures_are_not_transient() {
        assert!(!is_transient_update_failure(
            "E: Malformed entry 1 in list file /etc/apt/sources.list.d/x.list (Component)\nE: The list of sources could not be read.\n"
        ));
        assert!(!is_transient_update_failure(
            "E: Could not open lock file /var/lib/apt/lists/lock - open (13: Permission denied)\n"
        ));
        assert!(!is_transient_update_failure(""));
    }

    /// `apt-get -qq update` on Ubuntu 22.04 (apt 2.4.15) with an unreachable
    /// archive: exit status 0, warnings only, no lists (catalog#192).
    const UNREACHABLE_2204: &str = "W: Failed to fetch http://archive.ubuntu.com/ubuntu/dists/jammy/InRelease  Could not resolve 'archive.ubuntu.com'\nW: Some index files failed to download. They have been ignored, or old ones used instead.\n";

    fn exited_zero(output: &str) -> UpdateRun {
        UpdateRun {
            success: true,
            status: "exit status: 0".into(),
            output: output.into(),
        }
    }

    #[test]
    fn missed_indexes_are_seen_whatever_the_exit_status() {
        assert!(missed_an_index(UNREACHABLE_2204));
        assert!(missed_an_index(RESYNC_2204));
        assert!(!missed_an_index(
            "rm: cannot remove '/var/cache/apt/archives/partial/*.deb': Permission denied\n"
        ));
        assert!(!missed_an_index(""));
    }

    #[test]
    fn update_retries_when_apt_exits_zero_but_missed_an_index() {
        let (result, made, waits) = scripted(vec![exited_zero(UNREACHABLE_2204), succeeded()], 4);
        assert!(result.is_ok());
        assert_eq!(made, 2);
        assert_eq!(waits, [Duration::from_secs(10)]);
    }

    #[test]
    fn update_fails_closed_when_every_run_exits_zero_but_missed_an_index() {
        let (result, made, _) = scripted(vec![exited_zero(UNREACHABLE_2204); 3], 3);
        let message = result.unwrap_err().to_string();
        assert_eq!(made, 3);
        assert!(message.contains("on all 3 attempts"), "{message}");
        assert!(message.contains("an index was not fetched"), "{message}");
        assert!(
            message.contains("Could not resolve 'archive.ubuntu.com'"),
            "{message}"
        );
    }

    /// What §apt-get update§ prints when the probe stopped it at its deadline.
    const DEADLINE_RUN: &str = "apt-get update did not finish within 300s; stopped\n";

    #[test]
    fn a_run_stopped_at_its_deadline_is_transient() {
        assert!(is_transient_update_failure(DEADLINE_RUN));
    }

    #[test]
    fn named_hosts_are_the_failed_fetches_or_else_the_configured_sources() {
        let configured = ["archive.ubuntu.com".to_owned()];
        assert_eq!(
            named_hosts(UNREACHABLE_2204, &configured),
            ["archive.ubuntu.com"]
        );
        let connect = "Err:1 https://security.ubuntu.com/ubuntu noble-security InRelease\n  Could not connect to security.ubuntu.com:443\n";
        assert_eq!(named_hosts(connect, &[]), ["security.ubuntu.com"]);
        assert_eq!(
            named_hosts(DEADLINE_RUN, &configured),
            ["archive.ubuntu.com"]
        );
        assert!(named_hosts(DEADLINE_RUN, &[]).is_empty());
    }

    #[test]
    fn a_run_stopped_at_its_deadline_is_retried_then_names_the_hosts() {
        let sources = [
            "archive.ubuntu.com".to_owned(),
            "security.ubuntu.com".to_owned(),
        ];
        let stopped = UpdateRun {
            success: false,
            status: "stopped at its 300s deadline".into(),
            output: DEADLINE_RUN.into(),
        };
        let mut made = 0;
        let result = update_with_retry(
            || {
                made += 1;
                Ok(stopped.clone())
            },
            |_| {},
            2,
            Duration::from_secs(1),
            &sources,
        );
        let message = result.unwrap_err().to_string();
        assert_eq!(made, 2);
        assert!(message.contains("on all 2 attempts"), "{message}");
        assert!(
            message.contains("archive host: archive.ubuntu.com, security.ubuntu.com"),
            "{message}"
        );
    }

    #[test]
    fn package_indexes_are_counted_from_list_file_names() {
        assert_eq!(
            count_package_indexes([
                "archive.ubuntu.com_ubuntu_dists_jammy_InRelease",
                "archive.ubuntu.com_ubuntu_dists_jammy_main_binary-amd64_Packages.lz4",
                "security.ubuntu.com_ubuntu_dists_jammy-security_main_binary-amd64_Packages",
                "auxfiles",
                "partial",
            ]),
            2
        );
        assert_eq!(count_package_indexes(["auxfiles", "partial"]), 0);
    }

    #[test]
    fn empty_lists_directory_has_no_package_index() {
        let directory = tempfile::tempdir().unwrap();
        let apt = Apt::new(directory.path()).unwrap();
        assert_eq!(apt.package_indexes().unwrap(), 0);
        let index = directory
            .path()
            .join("lists/trixie_main_binary-amd64_Packages.lz4");
        std::fs::write(index, "").unwrap();
        assert_eq!(apt.package_indexes().unwrap(), 1);
    }

    #[test]
    fn update_succeeds_first_time_without_waiting() {
        let (result, made, waits) = scripted(vec![succeeded()], 4);
        assert!(result.is_ok());
        assert_eq!(made, 1);
        assert!(waits.is_empty());
    }

    #[test]
    fn update_retries_a_resync_with_backoff() {
        let (result, made, waits) = scripted(
            vec![failed(RESYNC_2204), failed(RESYNC_2604), succeeded()],
            4,
        );
        assert!(result.is_ok());
        assert_eq!(made, 3);
        assert_eq!(waits, [Duration::from_secs(10), Duration::from_secs(20)]);
    }

    #[test]
    fn update_fails_closed_after_the_last_attempt() {
        let (result, made, waits) = scripted(vec![failed(RESYNC_2204); 3], 3);
        let message = result.unwrap_err().to_string();
        assert_eq!(made, 3);
        assert_eq!(waits.len(), 2);
        assert!(message.contains("on all 3 attempts"), "{message}");
        assert!(
            message.contains("Some index files failed to download"),
            "{message}"
        );
    }

    #[test]
    fn update_fails_closed_at_once_on_another_error() {
        let (result, made, waits) = scripted(
            vec![failed("E: The list of sources could not be read.\n")],
            4,
        );
        let message = result.unwrap_err().to_string();
        assert_eq!(made, 1);
        assert!(waits.is_empty());
        assert!(message.contains("attempt 1 of 4"), "{message}");
        assert!(message.contains("not retried"), "{message}");
    }

    #[test]
    fn update_stops_on_a_runner_error() {
        let mut made = 0;
        let result = update_with_retry(
            || {
                made += 1;
                bail!("cannot run apt-get")
            },
            |_| panic!("must not wait"),
            4,
            Duration::from_secs(10),
            &[],
        );
        assert_eq!(made, 1);
        assert!(
            result
                .unwrap_err()
                .to_string()
                .contains("cannot run apt-get")
        );
    }

    #[test]
    fn update_runs_at_least_once() {
        let (result, made, _) = scripted(vec![succeeded()], 0);
        assert!(result.is_ok());
        assert_eq!(made, 1);
    }

    #[test]
    fn private_apt_directory_is_prepared() {
        let directory = tempfile::tempdir().unwrap();
        let apt = Apt::new(directory.path()).unwrap();
        assert!(directory.path().join("lists/partial").is_dir());
        assert!(directory.path().join("cache/archives/partial").is_dir());
        let options = apt.options();
        assert!(
            options
                .iter()
                .any(|option| option.starts_with("Dir::State::Lists="))
        );
        assert!(options.contains(&"Debug::NoLocking=1".to_owned()));
    }
}
