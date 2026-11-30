# Public Git history audit (catalog#4)

Purpose: give the maintainers the evidence to decide whether this repository's
history can be made public (catalog#7 waits on that decision). This report says
what was scanned, what was found and what is recommended. It changes nothing
about visibility and rewrites nothing: both are owner decisions, prepared on
catalog#4.

This file never contains a matched secret value, a personal email address, a
private address or a private host name. Findings are recorded by rule, path and
commit only, so this file is itself safe to publish.

Audit date: 2026-11-30. It supersedes the 2026-11-04 draft in the closed !175,
whose findings it re-checks against a larger history.

## What was scanned

| Item | Count |
|---|---|
| Commits reachable from any ref | 1,188 (424 merge commits) |
| Refs | 257: 38 branches, 1 tag, 213 `refs/merge-requests/*`, 5 `refs/pipelines/*` |
| Blobs ever committed | 5,411 (about 110 MB); 5,338 text blobs read, 73 binary blobs (images, fonts, archives) not read |
| Commit messages, author and committer identities | all 1,188 commits |
| Issue and merge request text | 190 issues, 292 merge requests, 930 texts (descriptions and human notes) |

Two independent passes:

1. **gitleaks over the full history, in CI.** The GitLab Secret Detection job
   (analyzer 7.43.0, Gitleaks 8.30.1, rules 0.27.0) in historic mode, on a
   pipeline started through the API with `SECRET_DETECTION_HISTORIC_SCAN=true`,
   `GIT_DEPTH=0` and `GIT_FETCH_EXTRA_FLAGS` fetching every branch and tag.
   It scanned 761 commits (every non-merge commit on a branch or tag; merge
   commits carry no diff of their own) and reported 16 findings. Re-run it the
   same way:

   ```sh
   glab ci run -R Curiosity-Corp/catalog -b <branch> \
     --variables-env SECRET_DETECTION_HISTORIC_SCAN:true \
     --variables-env GIT_DEPTH:0 \
     --variables-env 'GIT_FETCH_EXTRA_FLAGS:--prune --quiet --tags +refs/heads/*:refs/remotes/origin/*'
   ```

2. **A sweep of every blob, message and identity, from a `git clone --mirror`**
   (so the `refs/merge-requests/*` heads that the CI fetch does not see are
   included). Detectors: private key and certificate blocks; AWS, GitHub,
   GitLab, Slack, Google, LLM-provider and age key formats; JWTs; passwords in
   URLs; WireGuard private keys; Bitwarden session strings; generic
   `password|secret|token|api_key = value` assignments, each value classified
   by shape and entropy without printing it; RFC 1918 and CGNAT addresses;
   public IPv4 addresses; phone numbers; email addresses; the project's private
   organisation domains; and the fleet's machine names. Issue and merge request
   texts were swept with the same detectors through the GitLab API.

## Findings

### 1. Credentials: none found

Every hit from both passes was read in context (with the value redacted) and is
a synthetic test or documentation value. No working credential was found, so no
rotation is required by this audit.

| Rule (gitleaks) | Path | Commit | Classification |
|---|---|---|---|
| Password in URL | `docs/dry-run-and-preview.md` | `a4c50fb6`, `906b3ca6` | Documentation of the redaction format (`user:…@host`) |
| Password in URL | `tests/config_validation/invalid/urls.yml` | `ca00cc24`, `23c86906` | Invalid-config fixture on an `example.org` host |
| Password in URL | `tests/config_validation/invalid/workspace-credential-helper.yml` | `23c86906`, `8afa400e` | Invalid-config fixture on an `example.org` host |
| Password in URL | `tests/test_config_validation.py` | `56448535` (unmerged branch) | Fixture on an `example.org` host |
| Password in URL | `tests/test_crash.py` | `8b6af3b2` | Redaction fixture on `example.com` |
| Password in URL | `tests/test_update_summary.py` | `367ec098` | Redaction fixture on an `.example` host |
| Password in URL | `tools/catalog-tools/src/diagnostics/redact.rs` | `d8126926` | Redaction unit test on `example.org` |
| SSH private key | `tests/test_preview_vars.py` | `a4c50fb6` | Header, footer and a base64 literal of the format name; no key |
| SSH private key | `tests/test_quickstarts.py` | `e78f0849` | A file holding only the header line, to test detection |
| GitHub personal access token | `tests/test_update_summary.py` | `367ec098` | Sequential placeholder pattern, redaction fixture |
| AWS access key | `tests/test_update_summary.py` | `367ec098` | Placeholder pattern, redaction fixture |

The blob sweep also matched these, all synthetic or not secret: the high-entropy
stream-key fixture in `roles/developer_workstation/files/streamstack/tests/e2e/test_page_stream.py`
and the `tok_` fixture in `…/streamstack/tests/test_crash.py`; the password and
token fixtures in `tests/test_pia_tunnel.py`, `tests/test_fleetd.py` and
`tests/test_workspace_credential_helper.py`; and about 1,600 generic
assignments that are code expressions, secret *names* (Key Vault item names,
environment file paths) or sudoers command paths. Issue and merge request texts:
no key, token, JWT or password-in-URL pattern.

### 2. Personal data: present in history, cannot be removed without a rewrite

- **Commit identities.** The 1,188 commits carry 33 distinct author or committer
  email addresses. About 18 are real people's work or personal addresses across
  several private organisation domains, including two personal webmail
  addresses (7 commits). The rest are GitLab service-account noreply addresses,
  GitHub noreply addresses and bots. A `.mailmap` changes how they display, not
  what a clone contains; only a rewrite removes them.
- **A home public IP address** of a maintainer's workstation and the VPN exit
  address it was compared against, in `docs/pia-vpn-and-wifi.md`, added in
  `d02e5e6`. Removed from HEAD by this change; still in history.
- **A home WiFi network name**, in `docs/pia-vpn-and-wifi.md` and
  `scripts/pia-vpn-postreboot-verify.sh`, added in `0316eea` and `d02e5e6`.
  A network name can locate a home through public WiFi maps. Removed from HEAD by
  this change; still in history.
- **A named person's work email address and an account narrative** in the
  vendored `roles/developer_workstation/files/streamstack/docs/call-apps.md`
  (`5e1313e`, `23be39f`, `6d2c32f`). Removed from HEAD by this change; still in
  history. The same text lives in the StreamStack project and should be fixed
  there too, or the next subtree update brings it back (the gate below would
  then fail the pipeline).
- **Phone numbers:** one, the fictional 555 number in the vendored CycloneDX
  schema. None in issues or merge requests.
- Issue and merge request texts: no personal email address found outside
  example domains.

### 3. Private infrastructure: in history and on HEAD

- **Private organisation domains.** Ten private domains appear in 22 paths over
  history; 15 paths on HEAD. On HEAD they are: the project's own GitLab host
  (README, governance links, the dependency register; expected if this project
  stays at that host), the internal registry host inside the vendored
  StreamStack CI files (already allow-listed in `tests/test_public_contract.py`
  until StreamStack makes it configuration), the marker lists inside the
  public-surface tests themselves, and an internal vault host in two PIA docs
  and a script (removed from HEAD by this change). In history they include
  about 40 internal service host names (an older defaults file listed internal
  service hosts for Ziti intercepts) that are no longer on HEAD.
- **Two private CA certificates** ever committed:
  `roles/developer-workstation/files/harbor-internal-ca.crt` (`6cf9631`) and
  `roles/developer-workstation/files/ziti-controller-root-ca.crt` (`c64dc6c`).
  Public material, not secrets, but they identify private infrastructure. Not on
  HEAD. The certificates still on HEAD are public: PIA's published CA and the
  StreamStack package signing certificate.
- **Private and CGNAT addresses.** 30 distinct addresses. Almost all are test
  fixtures or documentation (`10.x`, `192.168.1.x`, `100.64.0.x` Ziti
  intercept ranges); one is a real home LAN address in
  `docs/evidence/notebook-loopback-check.md`, which on its own reveals nothing
  useful. Commit messages mention some of the same fixture addresses. Issues
  and merge requests: 15 items mention a private or CGNAT address.
- **Machine names.** Fleet hardware and host names (desktop, mini-PC and laptop
  model names used as test fixtures, evidence and inventory) appear in about
  130 paths over history, most of them on HEAD, and in 129 issues. They are
  model names more than addresses; they matter only if the owner wants the
  fleet's hardware to stay private.
- **Internal references.** Issue and merge request texts mention private
  domains in 76 items and machine names in 129. The GitLab issue tracker,
  merge request discussions and the `refs/merge-requests/*` heads become
  public with the project, separately from the branch history.

### 4. Not covered by this audit

- The 73 binary blobs (images, fonts, archives), which no text detector reads.
- CI job artifacts, the package and container registries, the wiki, snippets
  and CI/CD variable settings. The 2026-11-04 draft found that collection
  tarballs built before the supply-chain fix carried a secret-detection report;
  expire those artifacts before any visibility change.
- Existing clones and forks, and the GitHub mirror's own copy.

## What changed on HEAD with this audit

- `docs/pia-vpn-and-wifi.md`: the home public IP, the VPN exit IP, the home
  WiFi network name, the internal vault host and an internal tracker reference
  are replaced by neutral wording.
- `scripts/pia-vpn-postreboot-verify.sh`: no WiFi network name and no internal
  host name in the script. It checks whichever connection the WiFi device is
  using, and the internal-DNS check takes its name from
  `PIA_VERIFY_INTERNAL_HOST` (reported as SKIP when unset, never as a pass).
- `docs/pia-tunnel.md`: the internal vault host name is removed.
- The vendored StreamStack `docs/call-apps.md`: the named person's address and
  account details are removed.
- `tests/test_public_contract.py`: the private-domain gate now also covers the
  domain of that address, so it cannot come back into the role unnoticed.

## Recommendation: history rewrite needed, as a sanitised new public project

HEAD can be cleaned forward, and mostly is. The history cannot: contributor
email addresses (including personal ones), a home IP address, a home WiFi
network name, two private CA certificates and about 40 internal service host
names are in commits that every clone would carry. Making this project public
as it is would publish them. So:

| Option | Verdict |
|---|---|
| Publish as is | Not acceptable: personal data and private infrastructure in history. |
| Scrub forward only | Not enough: fixes HEAD, leaves history. |
| Rewrite in place and force-push, then publish | Not recommended. Every `refs/merge-requests/*` head, every merge request diff and note, every clone and the GitHub mirror keep the old objects, and GitLab keeps them until housekeeping. |
| **Sanitised new public project (recommended)** | Build a filtered copy of history with `git filter-repo` in a scratch clone: rewrite identities to noreply addresses with a mailmap, drop the two CA certificate paths, replace the private strings (addresses, network name, host and domain names) with `--replace-text`, and keep authorship and dates. Re-run both passes above on the copy until the only hits are the synthetic fixtures listed in section 1. Push it to a new public project with Issues and merge requests starting empty. This project stays private as the history of record. |

Squashing to one initial commit in the new project is a simpler variant if the
owner does not value public history; it loses authorship and blame.

The decision, and every step that publishes or rewrites anything, belongs to the
project owner. It is prepared on catalog#4 as one yes or no.

## Decision record (completed by the owner)

| Field | Value |
|---|---|
| Chosen option | |
| Approved by, date | |
| Re-scan of the sanitised copy: gitleaks findings and their classification | |
| Re-scan of the sanitised copy: personal data and private names at zero | |
| New public project | |
