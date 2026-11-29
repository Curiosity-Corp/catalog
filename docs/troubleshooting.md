# Troubleshooting

The failures a new user meets first, with the exact message the role prints.
`<name>` marks a part of the message that changes from run to run. The
messages are checked against the role in CI (`tests/test_troubleshooting.py`),
so a message quoted here is still the one you will see.

To read a failed run: `journalctl -u ansible-pull.service` for a pulled
machine, or the `ansible-playbook` output for a run by hand. The run's record is
`/var/lib/curiosity/workstation-updates/last-run.json` (the manifest).

## No current upstream release

```text
Could not resolve a current upstream release for <name> with a SHA-256 digest on its assets. The lab refuses to fall back to a stale version or silently keep an old binary.
```

**Likely cause.** The GitHub releases API did not answer for that tool: the
unauthenticated rate limit (60 requests an hour per address, shared by every
machine behind one NAT), no route to `api.github.com` (a proxy or firewall), or
an upstream release published without assets, or whose assets GitHub never
hashed (`digest: null`). The role drops an asset without a SHA-256 digest
rather than install it unverified.

**Check.** `curl -sI https://api.github.com/rate_limit` from the machine shows
`x-ratelimit-remaining`; a proxy error or timeout points at the network.

**Next.** Give the role a token so it gets the authenticated limit: set
`workstation_github_api_token` from a protected variable, or export `GITHUB_TOKEN` /
`GH_TOKEN`, or sign in with `gh auth login` as root. Then run again. The role
does not install an older version instead, on purpose.

## No SHA-256 digest

```text
GitHub returned no SHA-256 asset digests. The workstation refuses to install release artifacts without a verifiable digest.
```

**Likely cause.** The releases API answered, but without the `digest` field on
the assets: a proxy or mirror that rewrites the API response, or a GitHub
Enterprise server too old to publish asset digests.

**Check.** `curl -s https://api.github.com/repos/jesseduffield/lazygit/releases/latest`
should show `"digest": "sha256:...` on each asset. Compare the same request
through your proxy.

**Next.** Let the request reach `api.github.com` unchanged. The role never
downloads a release artifact it cannot verify, so there is no switch to turn
this off.

## Python package list without ipykernel

```text
workstation_science_python_packages must be a non-empty list of pip requirements that includes ipykernel (the "Python 3 (Science)" kernel and the jupyter and ipython links depend on it); workstation_science_python_upgrade_packages must be a list, workstation_science_python_pip_extra_args a string and workstation_science_python_venv an absolute path. Requirement specifiers such as 'numpy>=2' are allowed.
```

**Likely cause.** A host or group variable replaced `workstation_science_python_packages`
with a list that leaves out `ipykernel`, or set one of the variables to the
wrong type (a single string instead of a list, a relative venv path).

**Check.** `ansible-inventory --host <host> --yaml` shows the effective values.

**Next.** Add `ipykernel` back to the list; start from
[`examples/python-research.yml`](../examples/python-research.yml). The check runs
before any venv is touched, so nothing on the machine changed. See the
[Python research profile](python-research-profile.md).

## Invalid locale or keyboard value (time zone)

```text
workstation_timezone=<value> is not an IANA zone in /usr/share/zoneinfo (for example America/New_York).
```

**Likely cause.** `workstation_timezone` holds something that is not a zone
name: a locale such as `en_US.UTF-8`, an abbreviation such as `EST`, a typo
(`America/New-York`), or a region directory such as `America` on its own.

**Check.** `timedatectl list-timezones | grep -i <city>` on the machine lists
the names it accepts.

**Next.** Set the exact name, for example `workstation_timezone: Europe/Berlin`,
or leave it empty (`""`, the default) to keep the machine's own zone. The check
runs before the zone is changed, so nothing on the machine changed.

The keyboard layout has no variable yet: `thin-client` and `byod-kiosk`
machines are always set to the US layout (`tasks/keyboard.yml`), so there is no
keyboard value to get wrong. If `@` and `"` are swapped on such a machine, the
keyboard task has not run: run the pull again and look for
`Write /etc/default/keyboard (XKBLAYOUT=us)` in its output.

## Update rolled back after a failed health check

```text
Workstation update transaction failed and was rolled back: <reason>
```

**Likely cause.** A newly installed tool failed its
health check (for example `lazygit --version`
exited non-zero), or a step of the update failed. The role put the previous
files back from the run's snapshot and the machine
works as before.

**Check.** The reason after the colon names the failing step. The same run's
`/var/lib/curiosity/workstation-updates/quarantine.json` records the run and the
failure, and `last-run.json` records the status.

**Next.** Nothing, if the upstream release was simply broken: the role installs
nothing new for `workstation_update_quarantine_seconds` (one hour by default,
the quarantine) and then tries the newest release
again. If it fails the same way, open an issue with the reason and the
`failure` block of `quarantine.json`.

## An update is held for observation

This one is not a failure, but it reads like one:

```text
Workstation update ring '<ring>' is holding the newest upstream release(s) for observation: <names>
```

**Cause.** The machine is on the `early` or `general`
update ring, which waits until a release is six
hours or a day old before installing it.

**Next.** Nothing; a later run installs it. Move a test machine to
`workstation_update_ring: canary` to take releases at once.

## Sending a maintainer a diagnostic bundle

When a run fails and the sections above do not cover it, a maintainer needs
the versions, the profile and the last run's status, but not your machine.
`catalog-tools diagnostics` (catalog#41, the policy from catalog#25) builds that
as a small, redacted JSON bundle, checks the machine the run left behind, and
says in plain words what needs attention (catalog#18). It runs on your machine
only: it has no network code, sends and uploads nothing, and changes no
package, service or setting (it never starts, stops or restarts StreamStack or
anything else).

The role installs it at `/usr/local/bin/catalog-tools` when
`workstation_catalog_tools_enabled` is true, from the `catalog-tools` asset of a catalog
release (`workstation_catalog_tools_install_url`, checked against
`workstation_catalog_tools_install_sha256`), together with its check list
`/etc/curiosity/diagnostics-checks.json`. Without the role, take the binary
from the `tools` CI job. Then:

```bash
catalog-tools diagnostics summary                          # what failed, as short text for an issue; writes nothing
catalog-tools diagnostics preview --tags packages,update   # shows the full bundle, writes nothing
catalog-tools diagnostics write --tags packages,update     # shows it again, asks, then saves it
catalog-tools diagnostics path                             # the bundle folder and the bundles in it
catalog-tools diagnostics delete                           # deletes every saved bundle
```

For a GPU or accelerator problem, `curiosity-gpu-status` (the same binary's
`gpu-status`) says which GPU the machine has and whether its driver and vendor
tools are present; see [GPU and accelerator support](gpu-accelerators.md).

**What it checks.** Every check only reads, and each is bounded:

| Check | How | Found when |
| --- | --- | --- |
| Managed commands: present, version, release | the manifest's application contracts: the file must exist and be executable; the version comes from the contract's own version query (`--version`, `version`, `-v` and the like, nothing else is run); the release and how it was verified come from the manifest | missing, not executable, or no version answer |
| Services | `systemctl show` of each unit in the check list (by default `ansible-pull.timer` and `.service` on pulling profiles, `logrotate.timer`, `systemd-tmpfiles-clean.timer`); never `start`, `stop` or `restart` | not installed, failed, or a timer that is not active |
| Disk space | `df -P -k` of each path in the check list (`/`, `/var`, `/usr/local`, `/tmp`) | less free than `workstation_catalog_tools_diagnostics_min_free_mib` (2048 MiB) |
| Stale files | the SHA-256 of each file the last update recorded, against what it recorded (after a rollback: what the rollback restored) | changed or gone since the update |
| Stale record | the last run's finish time | older than `workstation_catalog_tools_diagnostics_stale_after_days` (14) |

The bounds: five seconds and 64 KiB of output per program, 60 seconds for all
version queries together, at most 64 commands, 32 services, 8 disks and 256
files (files over 1 GiB are not hashed); whatever a bound leaves out is listed
under "Not checked". Anything named after StreamStack or Sunshine is left out
of every check. Without the check list, services and disk space are not
checked and the bundle says so. The other programs it runs are `ansible
--version`, `ansible-community --version` and `uname -m`.

`--tags` is the tag list the failing run used (it is not in the manifest).
`--profile` overrides the manifest's profile. `--redact WORD`, repeatable,
hides one more word wherever it appears, such as a project or colleague name
that no pattern can know. The manifest
(`/var/lib/curiosity/workstation-updates/last-run.json`) is readable by root
only. Copy it first (`sudo cp … ~/last-run.json && sudo chown $USER ~/last-run.json`)
and pass `--manifest ~/last-run.json`. Without it, the bundle says why the
last run's status is unknown.

**Where it is stored.** `write` saves one file,
`diagnostics-<UTC time>.json`, readable by you only (mode 0600), in
`$XDG_STATE_HOME/curiosity/diagnostics/`, or
`~/.local/state/curiosity/diagnostics/` when `XDG_STATE_HOME` is not set. The
folder is mode 0700. It saves nothing anywhere else and never overwrites a
file. Without a terminal to ask on, it refuses unless you pass `--yes`, after
it has printed the bundle.

**Deleting it.** `catalog-tools diagnostics delete` removes every
`diagnostics-*.json` in that folder and nothing else; `rm <file>` removes one.
Delete the bundle once the issue is closed.

**What it contains.**

| Collected | Source |
| --- | --- |
| Ansible and ansible-core versions | `ansible-community --version`, `ansible --version` (version numbers only) |
| Profile | `--profile`, else the manifest's `profile` |
| Architecture, OS name | `uname -m`, `PRETTY_NAME` in `/etc/os-release` |
| Selected tags | `--tags` |
| Last run | the manifest's `status`, start and finish time and age in days, update ring, catalog commit and whether it was verified, quarantine and install flags, failed task and failure message, failed health checks and warnings, ring blockers |
| Health | per managed command: name, path, present or not, version number, release repository and tag, verification method; per service: load, active and sub state and result; per disk path: free and total MiB; managed files: how many were compared, how many are unchanged, and the path and state of each that is not |
| Findings | one plain sentence per problem above, built from the redacted values; `summary` prints these |

Structured values (versions, profile, tags, status, times, the commit) are
kept only when they have the expected shape; anything else becomes
`[redacted: unexpected format]`. Every free-text value (the failure message,
health checks, OS name) is redacted:

| Redacted | Becomes |
| --- | --- |
| IPv4 and IPv6 addresses | `ip-<tag>` |
| Host names (this machine's, and any domain name) | `host-<tag>` |
| E-mail addresses | `email-<tag>` |
| User names (yours, and the name in any `/home/<name>` or `/Users/<name>` path) | `[user]` |
| Tokens (GitLab, GitHub, Slack, AWS, JWT, `Bearer …`, any long mixed letters-and-digits string), credentials in URLs, and values of keys named `token`, `secret`, `password`, `pass`, `psk`, `api_key`, `auth`, `credentials` | `[token]`, `[credentials]`, `[redacted]` |
| Certificates and private keys (any PEM block) | `[certificate or key]` |
| Research data: paths under `/srv/research-data`, `/srv/data`, `/data`, `/mnt`, `/media` and `~/data`, `~/datasets`, `~/research`, `~/Documents`, `~/Desktop`, `~/Downloads`, and data files (`.csv`, `.parquet`, `.h5`, `.fastq`, `.bam`, `.vcf`, `.npy`, `.xlsx` and similar) | `[research data path]`, `[research data file]` |
| MAC addresses | `[mac]` |
| Words passed with `--redact` | `[redacted]` |

A `<tag>` is a short hash. Within one bundle, the same address or host always
gets the same tag, so a maintainer can still tell that two lines name the same
machine. The hash key is random for each run and never stored, so two bundles
cannot be linked by their tags. The bundle's `redacted` field counts what was
replaced.

**Never collected:** the manifest's `host` and `run_id` (the run id includes
a hash of the host name, which would link bundles), package inventories, any
checksum (files are compared with the manifest's inventory, and only the
result is kept), the rest of the application contracts and release records,
signer fingerprints, environment variables, program output beyond the version
number, and the contents of any file other than the manifest, the check list
and `/etc/os-release`.

**Limits.** Redaction is pattern based. It cannot recognise a name it has no
pattern for, so read the preview, and use `--redact` for any word that still
identifies you. Long digests of exactly 40 or 64 hex characters, such as
commits and SHA-256 sums, are public and kept. The tests in
`tools/catalog-tools/src/diagnostics/` and
`tools/catalog-tools/tests/diagnostics.rs` run the command against a fixture
machine with documentation addresses only, never against a real host: the
health checks run against an in-memory machine (`FakeHost`) or against fake
`systemctl` and `df` programs that record every call, which the tests then
hold to `show`, `df` and version queries. They cover a missing binary, a
failed service, a stopped timer, low disk space, a stale file and a stale
record.
